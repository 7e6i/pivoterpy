# Performance, memory, and GPU ideas

Written against the post-P0 code (compact graph storage, unified Rust engine,
`PIVOTERPY_VERBOSE` diagnostics). Items that have already landed are summarized
once under [Already landed](#already-landed) and should not be re-proposed;
everything else is open work.

Measurements below are global counts, `min_k=3, max_k=3`, Rust backend, `procs=4`,
on this machine unless noted. Triangle totals were checked against SNAP.

| Graph | Edges | Peak RSS | Solve |
|---|---:|---:|---:|
| `com-dblp` | 1.05M | 90 MB | 0.17 s |
| `as-skitter` | 11.1M | 500 MB | 39 s |
| `com-lj` | 34.7M | 1.58 GB | 34 s |
| `com-orkut` | 117M | 2.76 GB | 188 s |
| `com-friendster` | 1.8B | untested | untested |

The current pain is **not memory** anymore, and long runs now report their stage
through `PIVOTERPY_VERBOSE`. `com-lj` with default `min_k=None, max_k=None` (all
clique sizes) still takes a very long time, which motivates the GPU idea (section
1) and the remaining search work (section 2).

---

## Already landed

- `Graph` stores one native-endian `uint32` buffer (`bytes`, 8 bytes/edge);
  `Graph.edges` is a lazy `Sequence` view; `G.edge_bytes()` is borrowed by Rust.
- `pvt.from_edge_file()` streams plain or `.gz` edge lists directly into that
  buffer; `from_edge_list(deduplicate=True)` packs 64-bit keys and uses NumPy
  `unique` when available.
- Rust kernels take `&Bound<PyBytes>`; `setup_graph` builds flat CSR
  (`offsets` + `nbrs`, `u32` neighbors) and compacts full neighborhoods in place,
  so there is no PyO3 edge copy, no `Vec<Vec<u32>>`, and no `by_degrees`.
- The Python backend is single-process; `procs` only controls Rayon.
- The stress harness streams through `from_edge_file` and writes indented JSON.
- The three Rust resolutions share one driver and one SCT traversal
  (`src/cpu/engine.rs`); each only supplies leaf attribution and output mapping.
- `PIVOTERPY_VERBOSE=1|2` prints stage timings and weighted search progress to
  stderr (Rust only), including setup phase timings from `setup_graph`.

Remaining known gaps from that work:

- `Graph.degrees` is still a `list[int]` (~110 MB at orkut: 3M Python ints plus
  list slots). An `array('I')` would cut it ~10x, but it is a public attribute and
  some tests compare it to a list, so it needs an API decision.
- `setup_graph` still uses several `usize` `n`-sized arrays (`pos`, `vert`,
  `degen_ranks`, `core_numbers`, cursors). `u32` would save ~60-80 MB at orkut;
  low priority now that peak is under 3 GB.

---

## 1. GPU idea: offload short-but-wide roots

### What would fit a GPU

The SCT search is recursive, branchy, and uses growing bitsets — a poor fit.
But two properties make a *subset* of the work GPU-friendly:

1. **Roots are independent.** Every root produces a partial count vector that is
   summed at the end. No cross-root dependencies.
2. **The tail is short and wide.** Degeneracy ordering means most roots have few
   candidates (`c` small), so their recursion is shallow and their local
   adjacency is tiny: for `c <= 64`, a local neighborhood row is a single `u64`
   bitmask; the whole local subgraph is `64 x 64` bits = 512 bytes. There are
   millions of such roots on graphs like `com-lj`/`com-orkut`, which is exactly
   the shape GPUs like: many identical, small, independent problems.

Meanwhile the *head* of the distribution (a few roots with `c` in the thousands)
is where the current CPU code already spends most of its time and where its
pivoting/pruning is strongest. Those roots do not fit on a GPU well (`c^2/8`
bytes of local bitsets alone). So the realistic design is **hybrid**: CPU keeps
the heavy roots, GPU takes the tail. That also means the payoff depends entirely
on the root-cost distribution, which `PIVOTERPY_VERBOSE=2` now reports as weighted
search progress — but it does not yet emit the per-root histogram itself.

### Kernel shapes that are plausible

**A. Bitset intersection kernels (`k=3`, and level-1 of any root).**
Pack each local row into `u32`/`u64` masks. One thread handles one candidate
pair; counting triangles is `popcount(row_u & row_v)`. For `c <= 64` a whole row
is one register, so no shared memory is needed and occupancy is excellent. This
is the best first prototype: simple, exact, and directly replaces the `k=3`
work for tail roots.

**B. Batched per-root wedge enumeration (`k=4..6`).**
One block per root (or per (root, first-level pivot)). Load the root's local
bitmask rows into shared memory, expand level by level, and accumulate counts per
`k` in block-local `u64` counters. Frontier arrays live in shared memory for
`c <= ~256`; larger roots stay on CPU. Level-synchronous expansion avoids the
recursive stack entirely.

**C. Dense local subgraphs via batched linear algebra.**
For roots where the local subgraph is dense (high core, small `c`), the adjacency
matrix is small and dense. Counting `k`-cliques can be expressed through
repeated sparse/dense products or `A^k` traces, which GPUs do well. Exactness is
the catch: integer counts overflow quickly, so this is only viable with
`u64`/`u128` accumulation and explicit bounds checks, or as a denser variant of
kernel B. Lower priority than A/B.

Sketch of the offload policy:

```
for each root v:
    if c(v) <= GPU_MAX_C and root_work(v) <= GPU_MAX_WORK:
        enqueue for GPU batch
    else:
        run on CPU (Rayon, unchanged)
batch GPU roots in groups of >= a few ms of work
sum per-root u64 partials on CPU into the BigUint accumulator
```

### Exactness and accumulation

Per-root counts for tail roots are small: with `c <= 64` and `k <= 8`,
`sum_i C(c, i) < 2^53`, comfortably inside `u64`; even `C(64,8) ~ 4.4e9`. So the
GPU can accumulate in `u64` per block/root with **no big integers on device**.
The CPU sums per-root `u64`s and only falls back to `BigUint` if the running
total would overflow (or simply always sums into `BigUint`, which is cheap once
per root rather than per leaf). Enforce the bound with a saturating check when
building the batch and reject roots that do not satisfy it.

### Data movement and launch overhead

- Upload the CSR once (orkut ~1.4 GB → tens to ~150 ms over PCIe at 10-25 GB/s);
  keep it resident across roots for the whole run.
- Tail-root bitmask rows can be generated on the fly from the CSR in a small
  kernel per batch, or uploaded compactly.
- Batch enough roots per launch to amortize ~5-10 µs launch latency; sub-ms
  batches will be dominated by overhead.
- Per-root counts come back as a `u64` vector; the reduce is O(roots) and tiny.

### Risks and engineering constraints

- `src/gpu_backend.rs` is a stub (`run_cuda_dfs_stub`) and the `cuda` Cargo
  feature is unused; `count_global_cuda()` is bound but commented out in
  `src/lib.rs`. There is no real backend to extend yet.
- The Python module is built with `abi3-py38`; use runtime kernel compilation
  (`cudarc`/NVRTC) or `wgpu` rather than a build-time `nvcc` dependency, or CI and
  most users break.
- `wgpu` is portable (Vulkan/Metal/DX12) but slower and more restrictive than
  CUDA for atomics and warp intrinsics; decide the target audience first.
- Divergence and occupancy for tiny roots; warp-level work distribution matters
  more than raw FLOPs.
- BigUint is unavailable on device by design; keep the exactness plan above.
- Rayon already parallelizes across roots on CPU, so the GPU only wins if it
  beats the CPU *on the tail's throughput* — measure before building.

### Experiment sequence

1. Emit a root-cost histogram and per-root timings (behind
   `PIVOTERPY_VERBOSE`, alongside the existing weighted progress) on
   `as-skitter`, `com-lj`, `com-orkut`.
2. Answer: what fraction of wall time is in roots with `c <= 64`? If it is under
   ~10-20%, a GPU backend cannot matter much; if it is 50%+, it is promising.
3. Prototype kernel A (`k=3` only) behind an opt-in feature. Compare per-root
   throughput against one CPU thread on the same tail.
4. If that wins clearly, generalize to kernel B for `k=4..6` and add the hybrid
   scheduler (CPU head, GPU tail).
5. Keep `resolution="v"/"e"` on CPU; their output size makes GPU accumulation
   pointless at scale.

### Cheaper alternatives to try first

Before a GPU backend, the same insight ("short and wide") points at cheap CPU
wins:

- **Batch tiny roots into one Rayon task** so the per-root `FixedBitSet`
  allocations and task overhead are amortized (today each root allocates
  `c` bitsets plus a stack).
- **Use sorted `Vec<u32>` local rows for sparse roots** and bitsets only when the
  local density crosses a threshold, avoiding `c^2/8` allocations for the tail.
- **Precompute per-root `u64` masks** when `c <= 64` and run a specialized
  intersection loop that avoids `FixedBitSet` entirely.

Each is a contained change, benchmarkable on the same histogram, and they can be
combined with a GPU later (the GPU bitmask layout is identical).

---

## 2. Remaining CPU and memory work

Ordered by expected impact given the current 2.76 GB peak on orkut.

### P1 — Remove the second adjacency copy with degeneracy-rank relabeling

`setup_graph` currently returns two flat CSRs: full neighborhoods and forward
(degeneracy) neighborhoods, both resident for the search (~0.9 GB + ~0.4 GB at
orkut). If survivors are relabeled in **degeneracy-rank order** and each CSR row
is sorted ascending, then:

- full neighborhood = the whole row;
- forward neighborhood = the suffix where `neighbor_id > v` (a
  `partition_point` on a sorted row).

This removes one adjacency copy and the separate sort pass, keeps all pruning,
and keeps `valid_roots` for output mapping. It also shrinks the per-root `cands`
slice plumbing.

### P1 — Root batching with a memory budget

- Process roots in batches and merge each batch into the accumulator, then drop
  batch state. Peak then scales with the largest batch, not with all roots.
- A single huge root still needs `c^2/8` bytes of local bitsets (10k candidates
  ~12.5 MB; 100k ~1.25 GB), so a memory-aware scheduler should keep `procs` high
  for small roots and throttle the giants.
- For `vertex`/`edge`, Rayon keeps one `HashMap<_, Vec<BigUint>>` accumulator
  **per thread** (the `fold`/`reduce` step in `engine::run`), so nearly-final
  result memory is multiplied by `procs` during reduction. Batch merging avoids
  that.
- Optional `components=True` for multi-component graphs: exact (`global_counts`
  is additive, and vertex/edge key sets are disjoint), but it does not help a
  giant component like orkut's. Root batching is the general answer.

### P1 — Local-resolution output memory

Independent of the search, and it can dominate for `edge` resolution:

- `solver._cleanup` (around `solver.py:250`) creates an empty `list` for **every**
  edge that has no counts: 117M lists at orkut. Only create entries for nonzero
  counts.
- `solver._remapping` (around `solver.py:268-290`) builds a second full dict while
  the first is alive, roughly doubling peak.
- `counts[:tmp_max+1]` allocates a new list per row; truncate in place.
- At orkut scale, `dict[(u, v) -> list[int]]` for edge resolution is
  fundamentally infeasible. Offer a compact mode (flat key array + offsets) or a
  streaming callback for `edge` resolution.

### P2 — Search-loop refinements

- Reuse scratch bitsets instead of `label.clone()` per candidate in
  `engine::branch` (pivot probe, `p_label`, `h_cands`, `h_label`).
- Replace the `pv`/`hv` clones per child in `engine::branch` with a
  parent-linked path structure; on dense graphs this is a large transient cost.
- Hybrid local adjacency: sorted `Vec<u32>` rows for sparse local subgraphs,
  bitsets only when dense (overlaps with the "cheaper alternatives" above).
- `precompute_ncr` allocates `(max_p+1) x (max_k+1)` `BigUint`s and is stored as
  `Vec<Vec<_>>`. Flatten the table into one buffer, and use `u64`/`u128` cells
  below a bound with `BigUint` only above it.

### P2 — Width-adaptive counting (BigUint fast path)

`BigUint` is used for clique **counts**, not node IDs. Counts can genuinely
exceed `u128` (`K_128` has `C(128,64) ~ 2.4e37`), so a blanket `u64` switch is
wrong for exactly the dense graphs used to stress a clique counter.

Exact fast path:

1. Per root with `c` candidates, bound the contribution by
   `sum_{i=0}^{min(c, max_k-1)} C(c, i)` using saturating `u128`, early-exiting
   once it passes `u64::MAX`. O(`max_k`) per root, negligible.
2. Dispatch per root: `u64` counters when the bound fits, `BigUint` otherwise.
   The traversal is now shared, so this is a count-type parameter on `Resolution`
   rather than triplicated code.
3. Simpler variant: accumulate in `u64` with `checked_add` plus a per-root
   overflow flag; recompute only overflowing roots with `BigUint`.

This is also what makes a future GPU tail possible without device-side big ints.

### Leave alone

The three ID mappings are fine and none forces `BigUint`:

1. original labels → `0..n-1` (Python, `Graph.from_edge_list` / `from_edge_file`);
2. internal IDs → compressed valid roots (Rust `setup_graph`, a residency
   optimization for dense bitsets);
3. valid roots → original labels on output (`valid_roots` + `solver._remapping`).

---

## 3. Remove the docs website; keep plain Markdown in `docs/`

The documentation currently depends on a static-site generator, GitHub Pages, and
a separate build workflow:

- `zensical.toml` (~100 lines): Material theme, palettes, MathJax extra JS,
  search plugin, nav, and a long list of Markdown extensions (emoji, superfences,
  mermaid, tabbed, arithmatex, …).
- `.github/workflows/docs.yml`: manual `workflow_dispatch` job that installs
  Zensical, builds `site/`, uploads a Pages artifact and deploys it.
- `zensical>=0.0.34` in `[project.optional-dependencies].dev`.
- `site/` in `.gitignore`.
- `[project.urls] Documentation = "https://7e6i.github.io/pivoterpy/"` and several
  README links to that host.
- Content: `docs/index.md`, `installation.md`, `usage.md`, `backends.md`,
  `algorithm.md`, `changelog.md`, `api/solver.md`, `api/graph.md`, plus
  `docs/javascripts/mathjax.js`.

The prose is the valuable part; the site is plumbing that must be kept in sync,
adds a dependency to the dev extra, and only deploys manually anyway.

### Proposal

Keep `docs/` as ordinary Markdown and read it on GitHub:

- Delete `zensical.toml`, `.github/workflows/docs.yml`,
  `docs/javascripts/mathjax.js`, and the `zensical` dev dependency; drop `site/`
  from `.gitignore`.
- Add a short `docs/README.md` (or a top-of-folder table of contents) that links
  the pages, since GitHub has no rendered nav.
- Point `[project.urls].Documentation` at the repo's `docs/` directory (or remove
  it) and change README links from
  `https://7e6i.github.io/pivoterpy/installation/` to relative `docs/installation.md`.
  PyPI renders `project.urls` as a link, so a GitHub URL is fine.
- Check every intra-doc link: they are already relative (`solver.md`, `graph.md`,
  `usage.md`, …), which works on GitHub as long as paths are correct relative to
  the containing file; verify `docs/api/*.md` → `../usage.md` style links.
- Math: GitHub does not render `$...$` or `$$...$$`. The formulas live mainly in
  `algorithm.md` (and some in `backends.md`/`usage.md`). Either accept literal
  LaTeX, or convert the handful of essential display formulas to fenced text or
  plain notation. Simpler than keeping a renderer just for that page.
- Optional: keep Mermaid/emoji syntax only where GitHub natively renders it
  (fenced ` ```mermaid ` blocks and `:emoji:` shortcodes work on GitHub), and drop
  the extensions that do not.

### Trade-offs

- Lost: site search, themes, per-page nav, rendered math, custom permalinks.
- Gained: no generator version to track, no `zensical.toml` to maintain, no Pages
  settings/workflow, no `site/` build artifacts, docs always match the repo, and
  one less dev dependency for contributors.
- If a site is wanted later, GitHub Pages can render the same `docs/` folder with
  a built-in Jekyll theme and zero local build (add `.nojekyll` only if needed);
  no content rewrite required.

Verification: `grep -rn "7e6i.github.io\|zensical\|site/"` across the repo, make
sure the README/PyPI links resolve, and click through `docs/` on GitHub.

---

## Suggested order

1. **Root batching for the tail + degeneracy-rank relabeling.** Cuts both time
   overhead and the remaining adjacency memory.
2. **Fix `_cleanup`/`_remapping` and add a compact `edge` output.** Only if
   local resolutions matter at SNAP scale.
3. **GPU prototype for `k=3` tail roots**, using a per-root cost histogram from
   the `PIVOTERPY_VERBOSE` path, then decide whether kernel B is worth it.
4. Width-adaptive `u64`/`BigUint` if profiling shows big-int cost is real
   (profile first; do not assume).
5. **Drop the docs website (section 3).** Independent of everything above and
   can happen at any time; it is pure maintenance removal.
