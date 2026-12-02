# Usage

```python
import pivoterpy as pvt

G = pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0])
P = pvt.pivoter(G)

print(P.global_counts)   # [1, 3, 3, 1]
print(P.global_ec)       # 1
```

The public API has three pieces:

- `pvt.graph.*` constructors
- `pvt.pivoter(G, ...)`, which returns a `PivoterResult`
- `pvt.algorithms.*` for individual graph primitives

---

## The Graph object

A `Graph` is an undirected simple graph. Vertices are stored as internal ids
`0..n-1`; the original labels (if any) are kept as metadata.

```python
G = pvt.graph.from_edge_list(["alice", "bob", "bob", "carol"], n=5)
```

### Values

| Name | Meaning |
|---|---|
| `G.n` | Number of vertices, including isolated vertices added by `n=`. |
| `G.m` | Number of edges. |
| `G.edges` | Lazy sequence of internal `(u, v)` pairs, `u < v`. |
| `G.nodes` | `dict` mapping internal id -> original label, or `None` when the ids are the labels. Built lazily. |
| `G.degrees` | `array('I')` of degrees by internal id. |
| `G.construction_time` | Seconds spent in the constructor, or `None` when unmeasured. |
| `G.edge_bytes()` | Native-endian flat `uint32` pair buffer. Low-level/performance path. |

`construction_time` covers validation, parsing, and the Rust build. Lazy work
such as `G.nodes` and `G.degrees` is not included.

`G.nodes` contains only vertices with an original label. Vertices created by an
`n` override are isolated and unlabeled; `G.label(v)` returns the id itself for
them.

### Methods

| Method | Meaning |
|---|---|
| `len(G)` | Same as `G.n`. |
| `G.label(v)` | Original label for internal id `v`, or `v` if unlabeled. |
| `G.to_edge_list()` | Flat list of original labels, two per edge. |
| `G.to_edge_pairs()` | List of `(label_u, label_v)` tuples. |
| `repr(G)` | `"<Graph n=..., m=...>"`. |

Examples:

```python
G = pvt.graph.from_edge_list(["a", "b", "b", "c"], n=5)

len(G)                    # 5
G.n, G.m                  # 5, 2
G.nodes                   # {0: 'a', 1: 'b', 2: 'c'}
G.label(0)                # 'a'
G.label(4)                # 4
G.to_edge_list()          # ['a', 'b', 'b', 'c']
list(G.edges)             # [(0, 1), (1, 2)]
```

`G.edges` is intentionally internal-id based because every algorithm result is
also internal-id based. Use `G.to_edge_pairs()` or `G.nodes` when you need the
original labels.

---

## Running algorithms

### `pvt.pivoter`

```python
P = pvt.pivoter(
    G,
    resolution="global",   # "global"/"g", "vertex"/"v", "edge"/"e"
    procs=1,               # Rust worker threads
    min_k=None,            # smallest k to report
    max_k=None,            # largest k to report
)
```

`pivoter` returns a [`PivoterResult`](#the-pivoterresult-object); it does not
mutate the graph.

Resolutions:

- `"global"`: total number of `k`-cliques for every `k`.
- `"vertex"`: per-vertex counts, keyed by internal id.
- `"edge"`: per-edge counts, keyed by internal `(u, v)` ids.

For `resolution="global"` with `max_k=3`, pivoter uses the dedicated triangle
kernel instead of the SCT. That is much faster when you only need triangles.

### `pvt.algorithms`

```python
pvt.algorithms.degrees(G)
pvt.algorithms.degeneracy(G)       # ordering, core numbers, degeneracy
pvt.algorithms.core_numbers(G)
pvt.algorithms.triangles(G, procs=8)
```

These are the primitives the counting pipeline already needs. They use internal
ids and compact `array` results where possible.

---

## The PivoterResult object

`pvt.pivoter(...)` returns a `PivoterResult`.

### Values

| Name | Meaning |
|---|---|
| `P.resolution` | `"global"`, `"vertex"`, or `"edge"`. |
| `P.n`, `P.m` | Vertex/edge count of the input graph. |
| `P.min_k`, `P.max_k` | Requested clique-size bounds (`None` if omitted). |
| `P.procs` | Requested worker count. |
| `P.global_counts` | `list[int]` where index `k` is the number of `k`-cliques. |
| `P.vertex_counts` | `dict[int, list[int]]`, keyed by internal vertex id. |
| `P.edge_counts` | `dict[(int, int), list[int]]`, keyed by internal edge ids. |
| `P.kernel_time` | Seconds spent inside the Rust backend call, or `0.0` when no call was needed. |
| `P.labels` | `dict[int, label]` or `None`; maps internal ids back to original objects. |
| `P.global_ec` | Euler characteristic of the clique complex. |
| `P.vertex_ec` | Local Euler characteristic per internal vertex id. |
| `P.curvatures` | Fractional curvature per internal vertex id. |

`vertex_counts` and `edge_counts` are sparse: vertices/edges with no clique of
size `>= 3` are omitted.

`kernel_time` measures only the Rust backend call. Python-side work such as
deriving coarser resolutions and cleanup is excluded.

### Methods

| Method | Meaning |
|---|---|
| `P.label(v)` | Original label for an internal id, or the id if unlabeled. |

Example:

```python
G = pvt.graph.from_edge_list(["a", "b", "b", "c", "c", "a"], n=5)
P = pvt.pivoter(G, resolution="vertex")

P.global_counts                 # [1, 5, 3, 1]
P.global_ec                     # 3
P.vertex_counts                 # {0: [...], 1: [...], 2: [...]}
P.labels                        # {0: 'a', 1: 'b', 2: 'c'}
```

### Local results and labels

Vertex and edge keys are internal ids. Use `P.labels` to get the original
objects:

```python
for internal_id, counts in P.vertex_counts.items():
    print(P.labels[internal_id], counts)
```

Unlabeled isolated vertices from an `n=` override do not appear in local
results because they have no cliques.
