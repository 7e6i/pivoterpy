# Changelog

All notable changes to **pivoterpy** are summarized here. Release versions follow `Cargo.toml` / package metadata where applicable.

---

## Unreleased

### Changed

- **Graph API (3.0):** `Graph` and the constructors now live only in `pivoterpy.graph` (`pvt.graph.Graph`, `pvt.graph.from_file`, `pvt.graph.from_buffer`, `pvt.graph.from_edge_list`, `pvt.graph.from_adj_matrix`, `pvt.graph.from_networkx`). The top-level `pvt.Graph` / `pvt.from_*` re-exports and the `Graph.from_*` classmethods are gone. `from_edge_file` is renamed to `from_file`. `degrees` is now lazy (computed on first access by the selected backend), and `nodes` is a `range` when the labels are already `0..n-1`.
- **Bulk graph input:** `from_file` reads binary, accepts `labels="dense"` to skip label compression, supports a `progress` callback, and keeps deduplication opt-in. New `from_buffer` wraps an already-normalized `uint32` buffer (zero-copy for `bytes`) with optional validation. `from_networkx` now preserves arbitrary node labels instead of requiring `0..n-1`.
- **Dispatcher:** the counting kernels moved into `pivoterpy._dispatch` (`COUNT_KERNELS` / `counts()`), removing the `_rs_backend` shim and the unreachable CUDA wrapper. Solver no longer needs the degree list to bound `max_k`; each kernel caps at degeneracy + 1 itself.
- **Python backend:** the pure-Python kernel now lives in `pivoterpy.reference` (`ReferenceKernel`) and serves as both the fallback and the test oracle; `pivoterpy._py_backend` is gone. Degeneracy ordering is shared between the reference kernel and `algorithms.degeneracy`.
- **Vertex results:** both backends now apply the same sparse rule, omitting vertices with no clique of size 3 or larger. Previously the reference backend could include trivial-only entries.
- **`pivoter(backend=...)`:** defaults to `None`, meaning the environment variable when set, otherwise Rust if the extension imports, otherwise the reference implementation. The unreachable CUDA branch was removed from the solver.
- **Rust adjacency:** survivors are relabeled in degeneracy-rank order and stored in a single CSR; a vertex's forward (higher-rank) neighborhood is the suffix of its sorted row, so the second adjacency copy is gone. Roots are visited in rank order so the expensive low-rank roots start first.
- **Rust engine:** the three resolutions now share one driver and one SCT traversal (`src/cpu/engine.rs`); `count_global` / `count_vertex` / `count_edge` only supply their leaf attribution and output mapping. Global still runs without history vectors, so its hot path is unchanged. `setup_graph` also reports a phase breakdown.
- **Docs:** the documentation is now plain Markdown under `docs/`, read directly on GitHub. Removed `zensical.toml`, the Pages deploy workflow, the MathJax asset and the `zensical` dev dependency.
- **Wheels:** added Linux aarch64 (manylinux_2_17) and x86_64 musllinux builds, pinned the macOS universal2 deployment target to 11.0, and moved the build into a reusable workflow that install-tests every wheel on Linux, macOS and Windows before publishing.

### Added

- **`pivoterpy.algorithms`:** `degrees`, `degeneracy` (ordering + core numbers + degeneracy value), `core_numbers`, and `triangles`, implemented by the Rust kernels and by the pure-Python reference. Results are compact `array('I')` values indexed by internal ids.
- **Parallel triangle kernel:** `algorithms.triangles(G, procs=...)` uses a dedicated degeneracy-oriented intersection counter instead of the SCT; it counts each triangle exactly once and scales with `procs` (as-skitter: ~1.2 s at `procs=4`).
- **`PIVOTERPY_BACKEND`:** `rust`/`r` or `python`/`p` selects the implementation for `pivoter()` (when `backend=` is omitted) and for every algorithm.
- **Parity scaffolding:** `pivoterpy._dispatch` keeps a registry of every primitive with both implementations, and `tests/test_api_parity.py` plus `tests/test_backends_differential.py` enforce it.
- **`PIVOTERPY_VERBOSE`:** `1` prints setup/search/reduce timings to stderr, `2` adds weighted search progress. Rust backend only; results are never affected.

### Changed (graph storage)

- **Graph storage:** `Graph` now keeps edges in a flat native-endian `uint32` buffer instead of a `list[tuple[int, int]]`, cutting edge storage from ~64 bytes per edge to 8. `Graph.edges` is now a lazy `Sequence` view; use `list(G.edges)` to materialize it, or `G.edge_bytes()` for the raw buffer the Rust backend borrows.
- **`from_edge_file()`:** new streaming constructor that reads a whitespace-delimited (optionally gzipped) edge list straight into compact storage without building a tuple list.
- **`from_edge_list()`:** gained `deduplicate=False`; deduplication now uses NumPy when available.
- **Rust backend:** kernels accept the raw `uint32` edge buffer as a borrowed `PyBytes` instead of `Vec<(usize, usize)>` and build flat CSR adjacency structures (`offsets` + `nbrs`). Removes the per-edge PyO3 copy, the `Vec<Vec<u32>>` adjacency, the 2x capacity slack from per-vertex `Vec`s, and the unused `by_degrees` structure.

---

## 2.1.1

### Fixed

- Forgot to mute my timing println statements in the Rust backend. Might add them as a feature in a future release.

## 2.1.0

### Changed

- **Graph API:** `from_edge_list()` infers the number of vertices from **unique** endpoints; vertex IDs are mapped to a contiguous internal range `0 .. n-1` with the original labels preserved on the `Graph` object.
- **`vertex_counts`:** Now a **`dict[int, list[int]]`** keyed by the **original** node id (after any compression), not a nested list indexed only by internal ids.

### Rust backend

- Neighborhood representation moved from bitsets to a **neighbor list** layout suited to the current kernels.
- Global counting: level-1 recursion uses a **compressed bitset** where applicable.
- **Degeneracy:** Matula–Beck ordering replaced by **Batagelj–Završnik** degeneracy processing.
- **Parallelism:** Order of parallel work for global/vertex passes was revised.
- **Combinatorics:** Precomputed **Pascal’s triangle** for binomial-style work in the pipeline.

### Removed

- **Experimental Rust global backend** (the alternate global path toggled via graph flags) was removed in favor of a single supported Rust pipeline.

### Python

- **Unified entry points** for calling backends from the solver layer.
- **Rust backend** module refactor for clearer FFI boundaries.

### Tests

- Expanded **test suite** for graph constructors and global / vertex / edge counts.

---

## Earlier history

For older development notes not yet folded into this changelog, see the commit history in the repository.
