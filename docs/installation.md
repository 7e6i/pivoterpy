# Getting started

## Requirements

- **Python** 3.8 or newer
- **Rust toolchain** (stable), only if you build the extension from source. Pre-built wheels include the compiled backend.

Optional:

- **NetworkX** if you use `pvt.graph.from_networkx`
- **NumPy** if you build graphs from `ndarray` adjacency matrices (anything that indexes like a square matrix works)

## Install from PyPI

When [releases](https://github.com/7e6i/pivoterpy/releases) are published, prebuilt wheels are uploaded to PyPI. Because the extension is built for the CPython stable ABI (`abi3-py38`), one wheel per platform covers Python 3.8 and newer; there is no per-version build.

| Platform | Wheel |
|---|---|
| Linux x86_64 | `manylinux_2_17_x86_64` (glibc 2.17+) |
| Linux aarch64 | `manylinux_2_17_aarch64` (glibc 2.17+) |
| Linux x86_64, musl libc | `musllinux_1_2_x86_64` (Alpine and similar) |
| macOS Intel + Apple Silicon | `macosx_11_0_universal2`, macOS 11+ |
| Windows x64 | `win_amd64` |

A source distribution is published alongside the wheels. On platforms without a matching wheel, `pip` builds from that sdist, which requires a Rust toolchain and a C linker. That includes Linux aarch64 with musl, Windows on ARM, 32-bit platforms, FreeBSD, and free-threaded CPython (`3.13t`/`3.14t`); `abi3` wheels are not compatible with free-threaded builds.

```bash
pip install pivoterpy
```

## Install from source

Clone the repository, then build and install the PyO3 extension with [Maturin](https://www.maturin.rs/):

```bash
cd pivoterpy
pip install maturin
maturin develop --release
```

That installs the package in editable mode with the Rust extension (`pivoter_rust`) linked for your current virtual environment.

To produce wheels without installing:

```bash
maturin build --release --out dist
```

## Python reference backend

If you cannot build or import the Rust extension, the pure-Python reference implementation is used automatically. You can also select it explicitly (per call or globally):

```python
import pivoterpy as pvt

G = pvt.graph.from_edge_list([(0, 1), (1, 2), (2, 0)])
P = pvt.pivoter(G, backend="python")
```

```bash
PIVOTERPY_BACKEND=python python my_run.py
```

The reference implementation is also importable as `pivoterpy.reference` for reading and for the parity tests. The Rust backend is the default when the extension is available.

## Development dependencies

For tests and local packaging:

```bash
pip install -e ".[dev]"
```

Run the test suite:

```bash
pytest
```

## Quick start

```python
import pivoterpy as pvt

G = pvt.graph.from_adj_matrix(
    [
        [0, 1, 1],
        [1, 0, 1],
        [1, 1, 0],
    ]
)

P = pvt.pivoter(G)
print(P.global_counts)  # counts of k-cliques by k
```

See [Usage](usage.md) for resolution options (`global` / `vertex` / `edge`), Rust parallelism (`procs`), and result fields.
