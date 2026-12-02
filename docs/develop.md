# Development

This page covers the local setup for working on pivoterpy itself.

## Requirements

- Python **3.10 or newer**
- A stable **Rust** toolchain (`rustc` and `cargo`)
- A C linker (Xcode Command Line Tools on macOS, `build-essential`/`gcc` on Linux)
- Git

Check the toolchains:

```bash
python --version
rustc --version
cargo --version
```

## Clone and install

```bash
git clone https://github.com/7e6i/pivoterpy.git
cd pivoterpy

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -e ".[dev]"
maturin develop --release
```

The `dev` extra installs:

- `pytest`
- `maturin`
- `networkx`
- `numpy`
- `patchelf` (Linux)

`pip install -e ".[dev]"` builds and installs the package in editable mode.
`maturin develop --release` builds the Rust extension and installs it into the
active environment. Use the **release** build for anything performance-related;
debug builds are much slower.

### Rust edit loop

After changing Rust code:

```bash
maturin develop --release
```

Python files are picked up from the editable install without rebuilding. If
Python imports fail with a missing `pivoter_rust`, run `maturin develop
--release` again.

To check the Rust side without installing:

```bash
cargo check
cargo check -j 1     # if the machine is busy
```

## Tests

```bash
pytest
pytest -q
pytest tests/test_graph_io.py
pytest -k "edge_pairs or max_k"
```

The suite uses the package installed in the active environment, so rebuild the
extension after Rust changes before judging test failures.

## Speedtests

Datasets are not committed; see [docs/stress.md](../docs/stress.md) for the
graph list. Download them with:

```bash
python stress/stress_download.py
```

Run benchmarks from a notebook or a small script. Every `Graph` records
`G.construction_time` and every `PivoterResult` records `P.kernel_time`, both
in seconds, so no wrapper timing is required. Both `stress/data/` and
`stress/results/` are gitignored.

Notes:

- Run from the repository root, or use the full path to the script.
- `com-friendster` is extreme-scale; keep it out of the default runs.
- Parallel runs compete for memory and CPU; run configurations one at a time.
- Set `PIVOTERPY_VERBOSE=1` or `2` for kernel stage timings and progress.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ImportError: pivoterpy requires its compiled Rust extension` | Run `maturin develop --release` in the active environment. |
| Speedtest reports missing data | Put the `.txt` or `.txt.gz` file in `stress/data/`. |
| `pytest` is missing | `pip install -e ".[dev]"` |
| Slow results after editing Rust | Rebuild with `--release`; debug builds are much slower. |
| Linux extension load error | `patchelf` is included in the dev extra; reinstall it if needed. |
