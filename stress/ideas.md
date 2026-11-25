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
- Graph construction is split into a convenience tier and a bulk tier sharing
  one builder: `from_edge_list` / `from_adj_matrix` / `from_networkx` keep the
  kid gloves (labels, self-loops, dedup), while `from_file` and `from_buffer`
  are the fast paths. `from_file` reads binary, supports `labels="dense"` to
  skip the dictionary and a `progress` callback, and keeps dedup opt-in;
  `from_buffer` wraps an already-normalized buffer (zero-copy for `bytes`).
  Constructors and `Graph` live only in `pivoterpy.graph` (`pvt.graph.from_file`, `pvt.graph.Graph`); there are no top-level aliases.
- Rust kernels take `&Bound<PyBytes>`; `setup_graph` builds flat CSR
  (`offsets` + `nbrs`, `u32` neighbors) and compacts full neighborhoods in place,
  so there is no PyO3 edge copy, no `Vec<Vec<u32>>`, and no `by_degrees`.
- The Python backend is single-process; `procs` only controls Rayon.
- The stress harness streams through `from_file` and writes indented JSON.
- The three Rust resolutions share one driver and one SCT traversal
  (`src/cpu/engine.rs`); each only supplies leaf attribution and output mapping.
- `PIVOTERPY_VERBOSE=1|2` prints stage timings and weighted search progress to
  stderr (Rust only), including setup phase timings from `setup_graph`.
- The docs are plain Markdown in `docs/`; the Zensical site, Pages workflow,
  theme config and `zensical` dev dependency are gone.
- `setup_graph` relabels survivors in degeneracy-rank order and keeps a single
  CSR: the forward neighborhood is the suffix of each sorted row, so the second
  adjacency copy is gone (as-skitter peak 500 MB → 419 MB).
- `algorithms.triangles` is a dedicated parallel kernel (degeneracy-oriented
  forward intersection, one linear merge per oriented edge), not a wrapper around
  the SCT: as-skitter drops from ~32 s (`min_k=3, max_k=3`, `procs=4`) to ~1.2 s.
- Backend parity is enforced, not just claimed: `pivoterpy._dispatch.KERNELS`
  registers both implementations of every primitive and `COUNT_KERNELS` does the
  same for counting, `tests/test_api_parity.py` checks the registry against the
  public namespace, and `tests/test_backends_differential.py` compares Rust
  against the reference on generated graphs (all resolutions, several `k`
  windows, isolated vertices). `PIVOTERPY_BACKEND` selects either side for
  `pivoter()` and the algorithms.
- The dispatcher owns both the counting kernels and the primitives, so solver.py
  has no backend branching and the `_rs_backend` shim plus the unreachable CUDA
  wrapper are gone.
- `Graph.degrees` is lazy and compact (`array('I')`), computed on first access by
  the selected backend; global-count runs never build it. `nodes` is a `range`
  when labels are already `0..n-1`, and the solver no longer needs degrees to
  bound `max_k`.

Remaining known gaps from that work:

- `from_file` still builds an `array('I')` and copies it to `bytes` at the end,
  a transient second full edge buffer (~0.94 GB at orkut). Loading directly into
  an immutable buffer, or a mmap-backed representation, is blocked by PyO3's
  `PyBytes` borrow (abi3 cannot use the buffer protocol).
- `deduplicate=True` on `from_file`/`from_edge_list` still holds one 64-bit key
  per edge until the end (~1.9 GB at orkut).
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
is one register, so no shared memory is needed and occupancy is excellent.
The CPU counterpart already exists as `algorithms.triangles` (merge-based, not
bitmask), so a GPU port has a direct baseline to beat and a correctness oracle.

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

Ordered by expected impact, using the orkut peak as the reference (2.76 GB before
the single-CSR change).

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

1. original labels → `0..n-1` (Python, `from_edge_list` / `from_file`);
2. internal IDs → compressed valid roots (Rust `setup_graph`, a residency
   optimization for dense bitsets);
3. valid roots → original labels on output (`valid_roots` + `solver._remapping`).

---

## 3. CI: build wheels on pull requests

The wheel matrix currently runs only on `release: published` (via
`publish.yml`) and on manual `workflow_dispatch` (via `test-build.yml`). A broken
tag, a missing platform, or a packaging regression is therefore discovered *after*
the release is created, and PyPI will not accept a re-upload of the same version.

Cheap fix: add a `pull_request` trigger with path filters so the build only runs
when it can actually be affected:

```yaml
on:
  workflow_dispatch:
  pull_request:
    paths:
      - 'src/**'
      - 'python/**'
      - 'Cargo.toml'
      - 'Cargo.lock'
      - 'build.rs'
      - 'pyproject.toml'
      - '.github/workflows/**'
```

Full matrix cost is roughly 4 builds (x86_64/aarch64 gnu, x86_64 musl, macOS
universal2, Windows x64, sdist) plus 3 install tests. If that is too much for
every PR, split it:

- **PR**: build one wheel (linux x86_64) plus sdist, install it on ubuntu, run
  `pytest`. Catches the common breakages (missing module, bad `[tool.maturin]`
  config, extension not linked) in one job pair.
- **Release/manual**: the full `wheels.yml` matrix and all three install tests.

Other cheap wins once this exists: `concurrency: {group: wheels-${{ github.head_ref }},
cancel-in-progress: true}` so force-pushes do not queue redundant builds, and
caching via the existing `Swatinem/rust-cache` keys (already per target).

This is packaging hygiene, independent of the performance work below.

---

## 4. Expanding the differential suite

Today the suite covers: random sparse graphs (seeded, with duplicates and
self-loops in the input), all three resolutions, `(min_k, max_k)` in
`{(None, None), (3, 3), (4, 5)}`, isolated vertices, degrees, degeneracy
(value + core numbers + structural validity of the ordering), triangles, env
switching, and explicit-backend-overrides-env. Cheap additions with good
bug-per-line:

### Broader graph corpus

- Closed-form families: `K_n` for `n = 0..8`, complete bipartite, complete
  multipartite, stars, paths, cycles, wheels.
- Chordal / interval graphs, where clique counts follow from the clique tree.
- Dense `G(n, p)` at `p ∈ {0.1, 0.5, 0.9, 1.0}`; dense cases exercise
  `BigUint` and the `k = max_k` leaf guards hardest.
- Disjoint unions of two random graphs (also used for the additivity check
  below).
- One or two small induced SNAP subgraphs (karate plus a 2k–5k edge slice of
  dblp), marked `slow` so they run on demand rather than every PR.

### Meta-properties (backend-independent oracles)

These catch classes of bugs that Rust-vs-reference equality alone will not,
because both sides could share the mistake through the semantic layer:

1. **Relabeling invariance**: permuting the original labels (via a shuffled
   `from_edge_list` input) must not change any count.
2. **Edge-order invariance**: shuffling edge lines in `from_file` must produce
   the same counts as the ordered input.
3. **Union additivity**: for disjoint `G1`, `G2`,
   `global_counts(G1 ⊔ G2)[k] = gc1[k] + gc2[k]`, and the vertex/edge result
   keys are disjoint.
4. **Slicing consistency**: `pivoter(min_k=a, max_k=b)` must equal the
   corresponding slice of the unrestricted result (after the documented
   zeroing/truncation rules).
5. **Derivation consistency**: vertex→global and edge→vertex→global derivations
   must match a direct global run.
6. **Handshake identities**: `Σ_v vc[v][k] = k·gc[k]` and
   `Σ_e ec[e][k] = C(k,2)·gc[k]`.
7. **EC / curvature identities** on those same generated graphs.

### Fuzzing

- Add Hypothesis as a dev-only dependency for graph generation with shrinking,
  or keep it dependency-free with a deterministic seed sweep (a few hundred
  tiny graphs run in well under a second).
- Fuzz the *constructors* as well as the kernels: unsorted lines, arbitrary
  label ranges (negative/very large), duplicates, self-loops, CRLF input, and
  a graph with a single vertex; compare against the canonical graph.

### Degeneracy-specific checks

- Independently compute core numbers for tiny graphs by k-core peeling and
  compare against `algorithms.core_numbers`.
- Assert the ordering property directly: removing vertices in order never
  raises a remaining vertex's later-neighbor count above `degeneracy`, and the
  maximum later-neighbor count equals `degeneracy` (already partially covered).
- Cross-check `algorithms.degrees` against adjacency row lengths and
  `Graph.degrees`.

### Registry and API guards

- Scan the `pivoterpy.algorithms` module attributes (not only `__all__`) and
  fail if a public callable is neither registered in `KERNELS`/`ALIASES` nor in
  `RUST_ONLY`.
- Assert signatures stay aligned: both implementations accept `G` and return
  the same container category (`array`, tuple, int), so adapters cannot drift.
- Keep `RUST_ONLY` empty; if a Rust-only primitive is ever added, require a
  reason string and a docs entry in the same test.

### CI wiring

- Run the suite twice in the wheel smoke job: as installed normally, and with
  `PIVOTERPY_BACKEND=python`, so the env path is exercised end-to-end against
  the shipped artifact.
- Keep a manual/nightly `pytest -m slow` tier for the SNAP-subgraph cases.
- Optional: golden counts for a handful of canonical graphs (karate, `K_7`, one
  fixed seed) committed with the tests, regenerated only deliberately, so a
  regression is visible even if the reference backend is temporarily broken.

None of this needs new Rust code; the payoff is catching semantic-layer
regressions (cleanup, derivation, remapping) that the current equality tests
only see by accident.

---

## Suggested order

1. **Root batching for the tail.** Cuts per-root allocation and scheduling
   overhead now that only one adjacency copy exists.
2. **Fix `_cleanup`/`_remapping` and add a compact `edge` output.** Only if
   local resolutions matter at SNAP scale.
3. **GPU prototype for `k=3` tail roots**, using a per-root cost histogram from
   the `PIVOTERPY_VERBOSE` path, then decide whether kernel B is worth it.
4. Width-adaptive `u64`/`BigUint` if profiling shows big-int cost is real
   (profile first; do not assume).
5. **Wheel builds on pull requests (section 3).** Independent of the above and
   cheap; do it before the next release so packaging failures stop surfacing
   after upload.
6. **Expand the differential suite (section 4).** Mostly test-only work; the
   meta-properties (relabeling, edge order, union additivity, slicing) are the
   highest value per line.
