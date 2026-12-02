# Graph constructors

Every constructor returns a **simple undirected graph**:

- self-loops are dropped;
- duplicate edges are removed;
- the stored edge buffer is sorted canonically (`u < v`);
- vertex ids are `0..n-1`.

Every constructor records how long it took in `G.construction_time` (seconds).
Graph/result API details and persistence are in [Usage](usage.md).

---

## `n` is the declared vertex count

Every constructor takes an optional `n`:

- if `n` is omitted, it is inferred from the distinct labels, matrix size, or
  buffer endpoints;
- if `n` is supplied, it must be **at least** the number of observed vertices;
  `Graph.n` becomes exactly `n`;
- vertices with no incident edges are isolated;
- `global_counts[1]` is `n` and `global_counts[2]` is the observed edge count,
  so the Euler characteristic uses the declared `n`.

Example:

```python
G = pvt.graph.from_edge_list([0, 1, 1, 2], n=100)
assert G.n == 100                 # 97 isolated vertices
assert G.m == 2
assert pvt.pivoter(G).global_ec == 100
```

An `n` smaller than the number of observed vertices raises `ValueError`.

---

## Labels and `.nodes`

Vertex and edge results are keyed by **internal ids**. `Graph.nodes` is metadata
for mapping them back:

```python
P = pvt.pivoter(G, resolution="vertex")
for internal_id, counts in P.vertex_counts.items():
    original = G.nodes[internal_id]
```

- `G.nodes` is a `dict` `{internal id: original label}`, built lazily.
- It contains only vertices that have an original label. Vertices added by an
  `n` override are unlabeled and therefore absent.
- `G.nodes` is `None` for graphs whose ids *are* the labels: adjacency matrices
  and raw buffers.
- `G.edges`, `vertex_counts`, and `edge_counts` all use internal ids.

`G.nodes` preserves first-seen label order for mapped inputs.

---

## `from_edge_list(edges, *, n=None)`

```python
G = pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0])
G = pvt.graph.from_edge_list(["alice", "bob", "bob", "carol"])
```

`edges` is a **flat** iterable of hashable objects, consumed two at a time:

```text
u0, v0, u1, v1, u2, v2, ...
```

Labels may be any hashable Python objects (`int`, `str`, tuples, arbitrary
big integers, ...). Each distinct label is mapped to an internal id in
first-seen order.

Assumptions and errors:

- The number of labels must be even. An odd count raises `ValueError` naming
  the position.
- Unhashable labels raise `TypeError`.
- Self-loops are dropped and duplicates are always removed.
- `n` is the declared vertex count. If omitted it is the number of distinct
  labels; if supplied it may be larger, adding unlabeled isolated vertices.
- An empty input is an error unless `n` is supplied (`n=0` gives an empty graph;
  `n=100` gives 100 isolated vertices).
- Input iterables are consumed once; generators are supported.

`G.nodes` is a `dict` mapping internal ids to the original label objects.

### `from_edge_pairs(edges, *, n=None)`

```python
G = pvt.graph.from_edge_pairs([(0, 1), (1, 2), (2, 0)])
G = pvt.graph.from_edge_pairs([("a", "b"), ("b", "c")], n=100)
```

Same semantics as `from_edge_list`, but each element is a two-element sequence
instead of a flat sequence of labels. Use this when your input is already an
edge list such as NetworkX `.edges`/SNAP-style pairs.

Tuple labels remain valid in the flat API: in `from_edge_list`, a tuple is a
single label, not an edge.

`G.nodes` is a `dict` mapping internal ids to the original label objects.

---

## `erdos_renyi(n, p, seed=None)`

```python
G = pvt.graph.erdos_renyi(1_000, 0.01, seed=42)
```

Generates an Erdos-Renyi `G(n, p)` graph: every pair of distinct vertices is
present independently with probability `p`.

- `n` is the exact vertex count; labels are identity ids `0..n-1`, so
  `G.nodes is None`.
- `p` must be finite and in `[0, 1]`.
- `seed=None` uses OS entropy; an integer seed makes the edge stream
  reproducible for a given package version.
- `p=0` returns `n` isolated vertices; `p=1` returns the complete graph.
- Generation is sparse-aware: time is roughly `O(n + m)`, not `O(n^2)`.

`G.m == 0` is valid; the graph still has `n` vertices.

---

## `from_file(path, *, n=None, delimiter=None, comments="#", progress=None)`

```python
G = pvt.graph.from_file("com-dblp.ungraph.txt")
G = pvt.graph.from_file("edges.txt", n=1000)
```

Labels are parsed as **unsigned 64-bit integers** and compressed to internal ids
in first-seen order. Anything outside `0..2^64-1` raises `ValueError` with the
line number.

Parsing rules:

- Blank lines are skipped.
- Lines whose first non-whitespace bytes match `comments` are skipped.
  Pass `comments=None` to disable.
- Fields are split on `delimiter`; whitespace is the default. Extra fields
  after the first two are ignored.
- A non-comment line with fewer than two fields, or a field that is not a
  `u64`, raises `ValueError` with the line number. Malformed data is never
  silently dropped.
- `.gz` paths are decompressed transparently.
- `progress(count, n_hint)` is called about every million parsed edges and once
  at the end.
- An empty file is an error unless `n` is supplied (`n=0` gives an empty graph;
  `n=100` gives 100 isolated vertices).

`n` is the declared vertex count and must be at least the number of distinct
labels. This works for 0-based and 1-based files; no dense/identity mode is
needed.

`G.nodes` is a `dict` mapping internal ids to the original `u64` labels.

---

## `from_adj_matrix(matrix, *, epsilon=None, n=None)`

```python
G = pvt.graph.from_adj_matrix(matrix)
G = pvt.graph.from_adj_matrix(weights, epsilon=1e-9)
G = pvt.graph.from_adj_matrix([], n=100)
```

Only the **strict upper triangle** is read; the diagonal and lower triangle are
ignored. For a non-empty matrix, `n` defaults to `len(matrix)` and must equal it
if supplied.

- **Default (`epsilon=None`).** `matrix[i][j]` is an edge when it is truthy.
  Negative values count as edges.
- **With `epsilon`.** `matrix[i][j]` is an edge when `abs(value) > epsilon`.
  `epsilon` must be finite and `>= 0`. Non-numeric, `NaN` or infinite cells
  raise `ValueError` naming the cell.

The matrix must be square; every row length must equal the matrix size,
otherwise `ValueError`. An empty matrix with `n=100` produces a 100-vertex graph
with no edges.

`G.nodes` is `None` because internal ids are the vertex ids.

---

## `from_networkx(G)`

```python
G = pvt.graph.from_networkx(nx_graph)
```

- Requires an object with iterable `.nodes` and `.edges`.
- Directed graphs are rejected with `TypeError`.
- Node labels are arbitrary hashables and are kept in the input graph's node
  order, so isolated nodes are preserved.
- Parallel edges and self-loops are collapsed.

`G.nodes` is a `dict` mapping internal ids to the original node objects.

---

## `from_buffer(raw, n, nodes=None)` and `Graph(...)`

```python
G = pvt.graph.from_buffer(raw_u32_pairs, n)
G = pvt.graph.from_buffer(raw_u32_pairs, n, nodes={0: "a", 1: "b"})
G = pvt.graph.Graph([(0, 1), (1, 2)], 3)
```

`raw` may be `bytes`, `bytearray`, `memoryview`, or `array('I')` containing
interleaved native-endian `u32` pairs. It is always bounds-checked and
canonicalized:

- endpoints must be `< n`;
- self-loops are dropped;
- reversed pairs are normalized to `u < v`;
- duplicates are removed;
- the result is sorted.

An already-canonical `bytes` buffer is returned without copying; anything else
is rebuilt once. `Graph(...)` also accepts an iterable of internal `(u, v)`
pairs and runs the same canonicalization in Rust.

`nodes` is optional metadata: a mapping `{internal id: label}` or a sequence
indexed by internal id. It may cover fewer than `n` vertices. `G.nodes` remains
`None` when no metadata is supplied.

---

## Metadata summary

| Constructor | `G.nodes` |
|---|---|
| `from_edge_list` | `dict` of observed labels |
| `from_file` | `dict` of observed `u64` labels |
| `from_networkx` | `dict` of observed labels |
| `from_buffer`, `from_adj_matrix` | `None` unless `nodes=` is given |
