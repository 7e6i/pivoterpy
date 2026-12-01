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
| `G.edge_bytes()` | Native-endian flat `uint32` pair buffer. Low-level/performance path. |

`G.nodes` contains only vertices with an original label. Vertices created by an
`n` override are isolated and unlabeled; `G.label(v)` returns the id itself for
them.

### Methods

| Method | Meaning |
|---|---|
| `len(G)` | Same as `G.n`. |
| `G.number_of_nodes()` | NetworkX-style alias for `G.n`. |
| `G.number_of_edges()` | NetworkX-style alias for `G.m`. |
| `G.is_directed()` | Always `False`. |
| `G.label(v)` | Original label for internal id `v`, or `v` if unlabeled. |
| `G.to_edge_list()` | Flat list of original labels, two per edge. |
| `G.to_edge_pairs()` | List of `(label_u, label_v)` tuples. |
| `G.degrees` | Degree per internal id. |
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

### Serializing a graph

There is no graph file format yet. For JSON-safe labels:

```python
G2 = pvt.graph.from_edge_list(G.to_edge_list(), n=G.n)
```

`G.edge_bytes()` is a binary buffer tied to the native `uint32` layout; treat it
as a performance primitive, not a portable file format.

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
| `P.labels` | `dict[int, label]` or `None`; maps internal ids back to original objects. |
| `P.global_ec` | Euler characteristic of the clique complex. |
| `P.vertex_ec` | Local Euler characteristic per internal vertex id. |
| `P.curvatures` | Fractional curvature per internal vertex id. |

`vertex_counts` and `edge_counts` are sparse: vertices/edges with no clique of
size `>= 3` are omitted.

### Methods

| Method | Meaning |
|---|---|
| `P.label(v)` | Original label for an internal id, or the id if unlabeled. |
| `P.vertex_counts_by_label()` | `vertex_counts` keyed by original labels. |
| `P.edge_counts_by_label()` | `edge_counts` keyed by original endpoint labels. |
| `P.summary()` | Multi-line human-readable summary. |
| `P.to_dict()` | Plain Python dictionary of the result. |
| `P.save(path, ...)` | Save the result atomically. |
| `PivoterResult.load(path)` | Load a saved result. |
| `pvt.load_result(path)` | Module-level loader for `P.save(path)`. |

Example:

```python
G = pvt.graph.from_edge_list(["a", "b", "b", "c", "c", "a"], n=5)
P = pvt.pivoter(G, resolution="vertex")

P.global_counts                 # [1, 5, 3, 1]
P.global_ec                     # 3
P.vertex_counts                 # {0: [...], 1: [...], 2: [...]}
P.labels                        # {0: 'a', 1: 'b', 2: 'c'}
P.vertex_counts_by_label()      # {'a': [...], ...}
P.summary()
```

### Local results and labels

Vertex and edge keys are internal ids. Use `P.labels` or the `*_by_label`
helpers to get the original objects:

```python
for internal_id, counts in P.vertex_counts.items():
    print(P.labels[internal_id], counts)

# or
for label, counts in P.vertex_counts_by_label().items():
    print(label, counts)
```

Unlabeled isolated vertices from an `n=` override do not appear in local
results because they have no cliques.

---

## Saving and loading results

```python
P.save("result.json")       # human-readable JSON
Q = pvt.load_result("result.json")

P.save("result.json.gz")    # gzip-compressed JSON
Q = pvt.load_result("result.json.gz")
```

`save` is atomic: it writes a temporary file and renames it into place.

### JSON limitations

JSON can store the counts and run metadata, but **labels must be JSON scalars**
(`None`, `bool`, `int`, `float`, `str`). If labels are tuples, custom objects,
etc., JSON saving raises `ValueError`. Use pickle for those:

```python
P.save("result.pkl")        # pickle; only load files you trust
Q = pvt.load_result("result.pkl")
```

You can also omit labels:

```python
P.save("result.json", include_labels=False)
```

The counts and `P.n`/`P.m` are still saved; `Q.labels` is then `None`.

### JSON schema

```json
{
  "format": "pivoterpy.result",
  "format_version": 1,
  "package_version": "2.1.1",
  "resolution": "vertex",
  "n": 100,
  "m": 2,
  "min_k": null,
  "max_k": null,
  "procs": 8,
  "labels": {"0": 10, "1": 20},
  "global_counts": [1, 100, 2],
  "vertex_counts": {"0": [1, 1, 2], "1": [1, 1, 1]},
  "edge_counts": [{"u": 0, "v": 1, "counts": [0, 0, 1]}]
}
```

Vertex/edge keys are serialized as strings/entries and converted back to
integers on load. `format_version` is checked; unsupported versions raise
`ValueError`.

### Pickle

Pickle preserves arbitrary labels and is the full-fidelity option. It is not
safe for untrusted files, and files may not survive Python/class changes. Use
JSON when you need a stable interchange format.
