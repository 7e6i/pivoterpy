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

The stress/speed harness is `stress/run_stress.py`. Datasets are not committed;
see [stress/stress.md](../stress/stress.md) for SNAP download links and expected
graph sizes.

Put the files in `stress/data/`, for example:

```bash
mkdir -p stress/data
curl -L -o stress/data/com-dblp.ungraph.txt.gz \
    https://snap.stanford.edu/data/bigdata/communities/com-dblp.ungraph.txt.gz
gunzip -k stress/data/com-dblp.ungraph.txt.gz
```

Start with the smoke-scale graph:

```bash
python stress/run_stress.py --graphs com-dblp
python stress/run_stress.py --graphs com-dblp --min-k 3 --max-k 3 --procs 1
```

Then the medium graphs:

```bash
python stress/run_stress.py --graphs as-skitter com-lj
```

Useful options:

| Option | Meaning |
|---|---|
| `--graphs ...` | One or more names from the table in `stress/stress.md`; `all` uses every downloaded graph. |
| `--procs 1 2 4` | Thread counts to test. |
| `--min-k`, `--max-k` | Clique-size window. |
| `--repeat N` | Repetitions per configuration. |
| `--timeout S` | Per-run timeout; `0` disables it. |
| `--mem-limit-gb G` | Address-space limit for the worker process. |

Results are written to `stress/results/` and printed as a summary table. Both
`stress/data/` and `stress/results/` are gitignored.

Notes:

- Run from the repository root, or use the full path to the script.
- `com-friendster` is extreme-scale; do not run it casually.
- Parallel runs compete for memory and CPU; run configurations one at a time.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ImportError: pivoterpy requires its compiled Rust extension` | Run `maturin develop --release` in the active environment. |
| Speedtest reports missing data | Put the `.txt` or `.txt.gz` file in `stress/data/`. |
| `pytest` is missing | `pip install -e ".[dev]"` |
| Slow results after editing Rust | Rebuild with `--release`; debug builds are much slower. |
| Linux extension load error | `patchelf` is included in the dev extra; reinstall it if needed. |
