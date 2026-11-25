# Backends

**pivoterpy** dispatches clique counting to one of two implementations: the **Rust** kernels (default) or the pure-Python **reference** implementation. You can choose per call with `backend=` on [`pivoter`](api/solver.md), or globally with the `PIVOTERPY_BACKEND` environment variable (`rust`/`r` or `python`/`p`). With neither set, the Rust extension is used if it can be imported, and the reference otherwise.

Both implementations are kept in parity by a shared semantic layer (cleanup, `min_k`/`max_k` slicing, derivation of coarser resolutions, id remapping) and by differential tests that compare the two on generated graphs. Graph primitives live behind the same dispatch: see [Algorithms API](api/algorithms.md).

---

## Rust (`backend="rust"`)

- **What it is:** A PyO3 extension module (`pivoter_rust`) built from the crate in this repository, using **Rayon** for parallelism when `procs > 1`.
- **When to use it:** Default choice for speed on non-trivial graphs; same resolutions as Python (global, vertex, edge).
- **Requirement:** A wheel or a local `maturin develop` / `maturin build` install so `import pivoter_rust` succeeds.

If the extension is missing and Rust was selected explicitly, you will see an **ImportError** pointing at `pivoter_rust`. Fix by installing a wheel or building from source ([Installation](installation.md)), or select the reference backend with `PIVOTERPY_BACKEND=python`.

Implementation notes (high level): degeneracy ordering, neighborhood representations tuned for the Rust code paths, and parallel work over the search structure as described in the upstream Pivoter line of work—not identical line-by-line to the Python kernel, but intended to match **counts** for the same graph and parameters.

---

## Python (`backend="python"`, `pivoterpy.reference`)

- **What it is:** The pure-Python reference implementation: degeneracy ordering and Succinct Clique Tree (SCT) exploration. Single-process only; `procs` is ignored.
- **When to use it:** No Rust toolchain, debugging, teaching, or double-checking results on small instances.
- **Tradeoff:** Much slower on large or dense graphs than Rust, but no compiled extension.
- **Where it lives:** `pivoterpy.reference`. The reference primitives are also the oracle used by the parity tests.

---

## Choosing a backend

| | Rust | Python |
|---|------|--------|
| **Speed** | Fast | Reference speed |
| **Setup** | Needs compiled module | `pip install` / source without Rust |
| **Parallelism** | Rayon (`procs`) | None (single-process) |
| **Resolutions** | global, vertex, edge | global, vertex, edge |

Outputs are **identical** between backends for the same graph and parameters; this is enforced by `tests/test_backends_differential.py`. Both go through the same post-processing, including the sparse rule that omits vertices with no clique of size 3 or larger.

---

## CUDA

The repository contains experimental **CUDA** wrapper code (`CUDAKernel` / `_cu_backend`), but the public **`pivoter`** constructor only accepts **`python`** and **`rust`**. There is no supported `backend="cuda"` in the current API. Treat CUDA-related modules as internal or future work.

---

## Troubleshooting

| Symptom | Things to check |
|--------|------------------|
| `ImportError` for `pivoter_rust` | Build or install the extension; or use `backend="python"` / `PIVOTERPY_BACKEND=python`. |
| Rust path slower than expected | Try adjusting `procs`; ensure release build (`maturin develop --release`). |
| Python backend slow | Expected: it is a single-process reference implementation; use the Rust backend for real workloads. |
| Mismatch Rust vs Python on tiny graph | File a bug with graph + parameters; both backends should agree. |
