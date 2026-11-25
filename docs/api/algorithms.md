# pivoterpy.algorithms

Graph primitives that the clique pipeline already computes, exposed for reuse. They are exact and run on the same kernels as [`pivoter`](solver.md): the Rust extension by default, or the pure-Python reference implementation when `PIVOTERPY_BACKEND=python` is set (or when the extension is unavailable).

```python
import pivoterpy as pvt

G = pvt.graph.from_file("graph.txt")

degree = pvt.algorithms.degrees(G)          # array('I'), indexed by internal id
deg = pvt.algorithms.degeneracy(G)          # Degeneracy(ordering, core_numbers, degeneracy)
cores = pvt.algorithms.core_numbers(G)      # array('I')
triangles = pvt.algorithms.triangles(G)     # int
```

All vertex identifiers are the graph's **internal** ids (`0 .. n-1`). Use `G.nodes[i]` to recover the label you supplied to the constructor.

---

## `degrees`

```python
degrees(G) -> array('I')
```

Degree of every internal vertex id, as a compact stdlib `array('I')` (4 bytes per vertex rather than a Python `int` per entry). Self-loops are ignored, matching the counting kernels.

---

## `degeneracy`

```python
degeneracy(G) -> Degeneracy
```

A named tuple with:

| Field | Type | Meaning |
|---|---|---|
| `ordering` | `array('I')` | Vertices in removal order (a degeneracy ordering), as internal ids |
| `core_numbers` | `array('I')` | Core number of every internal vertex id |
| `degeneracy` | `int` | Largest core number; equals the graph's degeneracy |

The ordering is a valid degeneracy ordering but is **not unique**: the Rust and reference implementations may return different valid orders for the same graph. The core numbers and the degeneracy value are unique and always agree. Concretely, for any order `ordering`, the maximum number of later neighbors is the degeneracy, and no vertex has more later neighbors than its core number.

`core_numbers(G)` is shorthand for `degeneracy(G).core_numbers`.

---

## `triangles`

```python
triangles(G, procs=1) -> int
```

Total number of triangles. This is a **dedicated kernel**, not a restatement of the clique counter: vertices are oriented by degeneracy rank, forward neighborhoods are intersected with a linear merge, and the work is split across `procs` threads. A triangle `a < b < c` is counted exactly once, when `a` and `b` are processed.

Equivalent to `pivoter(G, min_k=3, max_k=3).global_counts[3]`, but substantially faster (on `as-skitter`, ~1.2 s at `procs=4` versus ~32 s through the SCT). The reference implementation is single-process and ignores `procs`.

---

## Backend selection

There is no per-call `backend=` argument here; the primitives follow the same global switch as `pivoter`:

```bash
PIVOTERPY_BACKEND=python python my_run.py   # reference implementations
PIVOTERPY_BACKEND=rust   python my_run.py   # default when the extension is present
```

Every primitive in this module must exist on both sides. The registry in `pivoterpy._dispatch` (and `tests/test_api_parity.py`) enforces that when a new primitive is added.

## Cost

Each call rebuilds the adjacency/ordering it needs from the graph's edge buffer; on large graphs this is seconds, not milliseconds. For repeated use, compute the primitive once and keep the result rather than calling it in a loop.
