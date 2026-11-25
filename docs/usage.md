# Usage

This page covers graph construction, running the solver, tuning parameters, and practical caveats. For install steps see [Installation](installation.md). For execution engines see [Backends](backends.md).

---

## Graph constructors

```python
import pivoterpy as pvt

G = pvt.from_file("edges.txt")    # bulk fast path; streams, .gz supported
G = pvt.from_buffer(raw, n)       # already-normalized uint32 pairs (zero-copy bytes)
G = pvt.from_adj_matrix(matrix)   # square; upper triangle only, edge if entry > 0
G = pvt.from_edge_list(edges)     # convenience; labels relabeled to 0..n-1
G = pvt.from_networkx(nx_graph)   # preserves NetworkX node labels
```

Constructors are module-level functions, re-exported at package level; `pivoterpy.graph` remains available for imports and typing. `degrees` is lazy and computed on first access, so global-count runs never build it.

Details: [`Graph` API](api/graph.md).

---

## Running the solver

```python
P = pvt.pivoter(
    G,
    resolution="global",
    backend="rust",
    procs=1,
    min_k=None,
    max_k=None,
)
```

Counting runs inside the constructor; there is no separate `.run()` call. Full parameter reference: [`pivoter` API](api/solver.md).

### `resolution`

One of `global` / `g`, `vertex` / `v`, or `edge` / `e` (case-insensitive).

- **Global** — one list: total number of $k$-cliques for each $k$.
- **Vertex** — per-vertex counts (and derived global totals).
- **Edge** — per-edge counts (and derived vertex + global).

Finer resolutions cost more work. The implementation can derive coarser summaries from finer ones (for example edge → vertex → global) in a single run, so pick the **coarsest** resolution that answers your question.

### `backend`

`rust` or `python`. Same outputs; performance differs. See [Backends](backends.md).

When omitted, the backend comes from the `PIVOTERPY_BACKEND` environment variable (`rust`/`r` or `python`/`p`). If that is unset, the Rust extension is used when it can be imported, otherwise the pure-Python reference implementation. An explicit `backend=` always wins over the variable.

### `procs`

Parallelism:

- **Rust:** forwarded as the Rayon thread count for the Rust kernel.
- **Python:** ignored. The pure-Python reference backend is single-process.

Very large `procs` is not always faster (overhead and memory). Start near your CPU core count and adjust.

### `min_k` and `max_k`

Optional bounds on clique size $k$ (integers in `[0, n]`; if both are set, require `min_k <= max_k`).

- Counts for $k < \text{min_k}$ are zeroed.
- Arrays are truncated so you only keep $k \leq \text{max_k}$.

**Important:** Euler characteristics (`global_ec`, `vertex_ec`) and **curvatures** are computed from whatever lists remain. If you truncate with `min_k` / `max_k`, those derived quantities are **not** guaranteed to match the full clique complex.

---

## Results by resolution

With **`edge`** you get `edge_counts`, `vertex_counts`, `global_counts`, and global/vertex EC where applicable.

With **`vertex`** you get `vertex_counts` (dict: original vertex id → list indexed by $k$), `vertex_ec`, `curvatures`, and `global_counts` / `global_ec`.

With **`global`** you get `global_counts` and `global_ec`.

Keys for edges are `(u, v)` with `u < v` in **original** vertex ids after any relabeling from `from_edge_list`.

---

## Graph primitives

The operations the counting pipeline already needs are available directly, on either backend:

```python
degree = pvt.algorithms.degrees(G)
deg = pvt.algorithms.degeneracy(G)
print(deg.ordering, deg.core_numbers, deg.degeneracy)
triangles = pvt.algorithms.triangles(G)
```

Results are indexed by internal ids (`0..n-1`); use `G.nodes` for the labels you passed in. See [Algorithms API](api/algorithms.md).

---

## Interrupts and errors

**Ctrl+C** is allowed to propagate and cancel the run cleanly. Other failures may print a message and exit the process from inside the solver wrapper; see [Backends](backends.md) if the Rust extension fails to import.

---

## Debug output

Long runs can report what they are doing through an environment variable. It is read once per solver call, so it can also be set at runtime with `os.environ["PIVOTERPY_VERBOSE"] = "2"` before calling `pivoter`.

```bash
PIVOTERPY_VERBOSE=1 python my_run.py   # one line per stage
PIVOTERPY_VERBOSE=2 python my_run.py   # stages plus search progress every ~2s
```

Only the **Rust** backend implements this; the pure-Python backend is unaffected and prints nothing. Output goes to **stderr**, so it will not interfere with program output or with result parsing. Level 1 prints the graph size, the setup phase breakdown (CSR, degeneracy, pruning, final CSR build, `v'`, `max_p`, degeneracy), the search time and the reduce time. Level 2 additionally prints a progress line with the percentage of estimated work completed, roots done, elapsed time, roots per second and a heuristic ETA.

Roots are processed largest-first and their cost grows superlinearly with the neighborhood size, so the percentage and ETA are weighted estimates rather than exact counts.

---

## When counts look wrong

- Confirm the graph you intended: especially **adjacency** (upper triangle only) and **NetworkX** node labels (see [Graph API](api/graph.md#from_networkx)).
- If you use **`min_k` / `max_k`**, remember partial lists and derived topology metrics.
- Compare **Python** vs **Rust** on a small graph to rule out input issues.
