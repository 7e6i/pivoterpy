# Stress tests

`stress/stress_download.py` fetches the SNAP datasets. Running benchmarks is
left to a notebook or a small script; the graph and solver results expose their
own timings, so no wrapper timing is needed.

```text
stress/
  stress_download.py   # download the SNAP datasets
  data/                # datasets (gitignored)
  results/             # optional output for custom runners (gitignored)
```

## Download

Edit `GRAPHS` at the top of `stress/stress_download.py` if needed, then run:

```bash
python stress/stress_download.py
```

Each entry maps a name to a SNAP URL. Files already present — either the
compressed `.gz` or an unpacked `.txt` — are skipped. Set `FORCE = True` to
download again.

| Name | Nodes | Edges | Triangles |
|---|---:|---:|---:|
| `com-dblp` | 317,080 | 1,049,866 | 2,224,385 |
| `as-skitter` | 1,696,415 | 11,095,298 | 28,769,868 |
| `com-lj` | 3,997,962 | 34,681,189 | 177,820,130 |
| `com-orkut` | 3,072,441 | 117,185,083 | 627,584,181 |
| `com-friendster` | 65,608,366 | 1,806,067,135 | 4,173,724,142 |

`com-friendster` is an extreme-scale case (~33 GB compressed). It is commented
out in `stress_download.py`; uncomment it if you have the space.

## Timing

Every constructor records its duration in seconds:

```python
import pivoterpy as pvt

G = pvt.graph.from_file("stress/data/com-dblp.ungraph.txt")
P = pvt.pivoter(G, resolution="global", procs=4)

print(G.construction_time)  # load + parse + Rust build
print(P.kernel_time)        # Rust backend call only
```

`construction_time` covers validation, parsing, and the Rust build; lazy work
such as `G.nodes` and `G.degrees` is excluded. `kernel_time` measures only the
Rust call; Python-side derivation of coarser resolutions and cleanup is
excluded. It is `0.0` when no kernel call was needed.

A simple repeated benchmark:

```python
for _ in range(5):
    print(pvt.pivoter(G, procs=4).kernel_time)
```

Use the same pattern for generated graphs:

```python
G = pvt.graph.erdos_renyi(5_000, 0.01, seed=42)
P = pvt.pivoter(G, min_k=3, max_k=5, procs=4)
```
