# pivoterpy.graph

The `graph` module defines the `Graph` container and its constructors. It is the **only** place they live:

```python
import pivoterpy as pvt

G = pvt.graph.from_file("edges.txt")
H = pvt.graph.from_edge_list([(0, 1), (1, 2)])
assert isinstance(G, pvt.graph.Graph)
```

> **3.0 changes:** `Graph` and the constructors are no longer re-exported at package level (`pvt.Graph`, `pvt.from_file`, … are gone). Use `pivoterpy.graph.*`. Classmethods (`Graph.from_edge_list`) are also gone, and `from_edge_file` is renamed to `from_file`. `degrees` is lazy and `nodes` may be a `range` rather than a list.

---

## `Graph`

An undirected simple graph with contiguous internal vertex ids `0 .. n-1`.

### Attributes

| Name | Type | Description |
|------|------|-------------|
| `edges` | `Sequence[tuple[int, int]]` | Lazy view over internal edges as `(u, v)` with `u < v`. Supports `len`, iteration, indexing, slicing and set comparison; it is **not** a list. |
| `n` | `int` | Number of vertices |
| `m` | `int` | Number of edges |
| `degrees` | `array('I')` | Degree per internal id. Computed on first access by the selected backend; never built for global-count runs. |
| `nodes` | `Sequence` | `nodes[i]` is the original label for internal id `i`. A `range` when the labels were already `0..n-1`; a list otherwise. |

`G.edge_bytes()` returns the native-endian flat `uint32` buffer. The Rust kernels borrow it directly; `bytes` input stays zero-copy.

### Constructor

```python
Graph(edges, n, nodes=None, *, degrees=None, validate=False)
```

`edges` may be:

- `bytes` — flat native-endian `uint32` pairs, taken as-is (no copy);
- `bytearray` / `memoryview` — same content, copied once into an immutable buffer;
- `array('I')` — same content, copied once;
- any iterable of `(u, v)` internal pairs — normalized to `u < v` and bounds-checked.

`validate=True` additionally checks every endpoint of a byte buffer. Prefer the constructors below; they handle labels, self-loops and duplicates.

---

## `from_edge_list`

```python
from_edge_list(edges, *, deduplicate=True) -> Graph
```

Builds a graph from an iterable of arbitrary integer label pairs. Labels are compressed to `0 .. n-1`, self-loops are dropped, and duplicates are removed unless `deduplicate=False`. This is the convenience path, not the bulk path: it touches every pair in Python.

```python
import pivoterpy as pvt
G = pvt.graph.from_edge_list([(0, 1), (1, 2), (5, 0)])
```

Duplicate removal uses NumPy `unique` on packed 64-bit keys when NumPy is installed, and a compact `set` otherwise. Raises `ValueError` if no valid edges remain.

---

## `from_file`

```python
from_file(path, *, n=None, labels="auto", deduplicate=False,
          delimiter=None, comments="#", progress=None) -> Graph
```

The bulk fast path. Streams an edge list straight into the compact buffer; it never builds a list of tuples and never materializes the input file. Files are read in binary mode and `.gz` paths are decompressed transparently.

| Argument | Meaning |
|---|---|
| `n` | Vertex count. With `labels="auto"` this also selects the dense fast path. |
| `labels` | `"auto"` (dense when `n` is given, else label compression), `"dense"` (labels must already be `0..n-1`), `"map"` (compress arbitrary labels; `n` is inferred). |
| `deduplicate` | Drop duplicate edges. Off by default because SNAP-style files are simple; when on, 64-bit keys are retained until the end. |
| `delimiter` | Field delimiter; arbitrary whitespace by default. |
| `comments` | Lines starting with this prefix are skipped. |
| `progress` | Optional `callable(edges_read, n_hint)` called about every million edges and once at the end. |

```python
G = pvt.graph.from_file("stress/data/com-orkut.ungraph.txt.gz")            # labels compressed
G = pvt.graph.from_file("normalized.bin.txt", n=3_072_441, labels="dense") # no label map
```

`labels="dense"` is the fastest path but requires the ids in the file to already be `0..n-1`. Many SNAP files use sparse labels (for example `com-dblp` has 317,080 vertices but labels up to 425,956), so they need `labels="map"` or the default `auto` without `n`.

Raises `ValueError` if no valid edges remain, if `n` does not match the number of distinct labels in `"map"` mode, or if an endpoint is out of range in dense mode.

---

## `from_buffer`

```python
from_buffer(raw, n, nodes=None, *, validate=False) -> Graph
```

Wraps an already-normalized flat `uint32` edge buffer: interleaved `u, v` pairs with `u < v`, no self-loops, no duplicates.

```python
G = pvt.graph.from_buffer(open("edges.u32", "rb").read(), n=1_000_000)
```

`bytes` input is used without copying; other buffer objects are copied once. This is how to load a pre-normalized binary file with no parsing at all. With `validate=True` every endpoint is bounds-checked (O(m)).

---

## `from_adj_matrix`

```python
from_adj_matrix(matrix) -> Graph
```

Expects a square matrix. Only the **strict upper triangle** is read; an edge `(i, j)` is added when `matrix[i][j] > 0`. Diagonal and lower triangle are ignored. Vertex `i` stays internal vertex `i`.

```python
matrix = [[0, 1, 0], [1, 0, 1], [0, 1, 0]]
G = pvt.graph.from_adj_matrix(matrix)
```

---

## `from_networkx`

```python
from_networkx(G) -> Graph
```

Imports `G.edges` and preserves the NetworkX node labels in `Graph.nodes`, so arbitrary labels (strings, non-contiguous integers) work. Internal ids follow the order of `G.nodes`.

```python
import networkx as nx
G = pvt.graph.from_networkx(nx.karate_club_graph())
```

NetworkX is optional; install it when you use this constructor.

---

## Notes

- `edges` and `degrees` are lazy. Reading them materializes data, so avoid them on very large graphs unless you need them.
- `set(G.edges)` works but materializes every tuple; prefer the buffer when you can.
- Use `from_file` / `from_buffer` for large graphs, and `from_edge_list` / `from_adj_matrix` / `from_networkx` when convenience matters more than memory.
