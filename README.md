# pivoterpy

> *"I fear not the man who has implemented 1000 clique counting algorithms, I fear the man who has implemented 1 clique counting algorithm a thousand times" - Sun Tzu, The Art of War*

**pivoterpy** — exact clique counting powered by the Rust [Pivoter](https://arxiv.org/abs/2001.06784) algorithm of Jain & Seshadhri (2020). You get a small Python API: build a graph, run `pivoter`, read counts at **global**, **vertex**, or **edge** resolution. The work is done by a compiled Rust extension.

**Repo:** [github.com/7e6i/pivoterpy](https://github.com/7e6i/pivoterpy)

---

## Install

```bash
pip install pivoterpy
```

In a notebook (including Google Colab):

```python
!pip install -q pivoterpy
```

Prebuilt wheels cover **CPython 3.10+** on:

- Linux x86_64 and aarch64 (glibc 2.17+)
- macOS 11+ (Intel and Apple Silicon)
- Windows x64

A source distribution is published for other platforms. Building it needs a Rust toolchain and [Maturin](https://www.maturin.rs/):

```bash
pip install maturin
pip install --no-binary pivoterpy pivoterpy
```

The compiled extension is required. If it cannot be imported, pivoterpy raises an `ImportError` with the platform details and install commands instead of silently falling back to a slow path.

---

## Quick start

```python
import pivoterpy as pvt

G = pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0])
P = pvt.pivoter(G)  # resolution="global" by default

# P.global_counts[k] == number of k-cliques
print(P.global_counts)
```

Use `resolution="vertex"` or `"edge"` for local counts, and `procs=N` for parallelism. Constructor rules live in [`docs/constructors.md`](docs/constructors.md); the full graph/result API is in [`docs/usage.md`](docs/usage.md); local development setup is in [`docs/develop.md`](docs/develop.md).

---

## Citation

Always cite the original **Pivoter** paper: [arXiv:2001.06784](https://arxiv.org/abs/2001.06784).

BibTeX for this package:

```bibtex
@software{anderson_pivoterpy_2026,
  author       = {Spencer Anderson},
  title        = {{pivoterpy}},
  year         = {2026},
  version      = {2.1.1},
  url          = {https://github.com/7e6i/pivoterpy}
}
```
