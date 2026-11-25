"""Backend selection for the Rust kernels and the Python reference.

The public API is backend-free: ``pivoter()`` accepts an explicit ``backend=``
for compatibility, while the algorithms namespace follows the
``PIVOTERPY_BACKEND`` environment variable. When it is unset the Rust extension
is used if available, otherwise the reference implementation is.

``KERNELS`` is the single registry that keeps the two sides in parity. Every
publicly exposed primitive must either appear here with both implementations or
in ``RUST_ONLY`` with a documented reason; ``tests/test_api_parity.py`` enforces
that.
"""

from array import array
import os

from .reference import primitives as _reference

BACKEND_ENV = "PIVOTERPY_BACKEND"

_ALIASES = {
    "p": "python",
    "python": "python",
    "reference": "python",
    "ref": "python",
    "r": "rust",
    "rust": "rust",
}

_rust_module = None
_rust_checked = False


def rust_module():
    """Return the compiled extension, or ``None`` if it is not importable."""
    global _rust_module, _rust_checked
    if not _rust_checked:
        _rust_checked = True
        try:
            from . import pivoter_rust
        except ImportError:
            pivoter_rust = None
        _rust_module = pivoter_rust
    return _rust_module


def rust_available():
    """Whether the compiled Rust extension can be imported."""
    return rust_module() is not None


def _require_rust():
    module = rust_module()
    if module is None:
        raise ImportError(
            "the Rust extension is not available; install a wheel or build with "
            "maturin, or set PIVOTERPY_BACKEND=python to use the reference backend"
        )
    return module


def normalize_backend(name):
    """Map ``'p'``/``'python'``/``'r'``/``'rust'`` to a canonical name."""
    key = str(name).strip().lower()
    if key not in _ALIASES:
        raise ValueError(
            f"unknown backend {name!r}; use 'python'/'p' or 'rust'/'r'"
        )
    return _ALIASES[key]


def default_backend():
    """Effective backend from ``PIVOTERPY_BACKEND``, or the best available one."""
    raw = os.environ.get(BACKEND_ENV, "").strip()
    if not raw:
        return "rust" if rust_available() else "python"
    return normalize_backend(raw)


def resolve_backend(backend=None):
    """Canonical backend name for an explicit argument or the environment."""
    return default_backend() if backend is None else normalize_backend(backend)


# --- Rust adapters ---------------------------------------------------------
# They take a Graph and return the same types as the reference primitives, so
# callers never need to know which side ran.


def _rust_degrees(G):
    out = array("I")
    out.frombytes(_require_rust().degrees(G.edge_bytes(), G.n))
    return out


def _rust_degeneracy(G):
    raw_order, raw_cores, degeneracy = _require_rust().degeneracy(G.edge_bytes(), G.n)
    ordering = array("I")
    ordering.frombytes(raw_order)
    core_numbers = array("I")
    core_numbers.frombytes(raw_cores)
    return ordering, core_numbers, degeneracy


def _rust_triangles(G, procs=1):
    return int(_require_rust().triangles(G.edge_bytes(), G.n, procs))


def _reference_triangles(G, procs=1):
    # The reference implementation is single-process; `procs` is accepted so
    # both sides share one call signature.
    return _reference.triangles(G)


# --- Counting kernels ------------------------------------------------------
# Same contract as the primitives: the caller passes a Graph and the raw
# backend result, while solver.py owns all post-processing (cleanup, slicing,
# coarser derivation, id remapping).

_RESOLUTION_METHODS = {
    "g": "count_global",
    "v": "count_vertex",
    "e": "count_edge",
}


def _rust_counts(G, resolution, procs, min_k, max_k):
    method = getattr(_require_rust(), _RESOLUTION_METHODS[resolution])
    return method(G.edge_bytes(), G.n, procs, min_k, max_k)


def _reference_counts(G, resolution, procs, min_k, max_k):
    from .reference.counts import ReferenceKernel

    return ReferenceKernel(G, resolution, min_k, max_k).execute()


COUNT_KERNELS = (_rust_counts, _reference_counts)


def counts(G, resolution, procs, min_k, max_k, backend=None):
    """Run the selected counting kernel and return its raw result."""
    if resolve_backend(backend) == "python":
        return _reference_counts(G, resolution, procs, min_k, max_k)
    _require_rust()
    return _rust_counts(G, resolution, procs, min_k, max_k)


# --- Parity registry -------------------------------------------------------

KERNELS = {
    "degrees": (_rust_degrees, _reference.degrees),
    "degeneracy": (_rust_degeneracy, _reference.degeneracy),
    "triangles": (_rust_triangles, _reference_triangles),
}

# Public names that are derived from a kernel rather than having their own.
ALIASES = {"core_numbers": "degeneracy"}

# Primitives that exist only in Rust and are therefore exempt from parity.
# Add an entry as ``name: "reason"`` and document it for users.
RUST_ONLY = {}


def select(name):
    """Return the callable for ``name`` under the current backend."""
    try:
        rust_fn, reference_fn = KERNELS[name]
    except KeyError:
        raise KeyError(f"no kernel registered for {name!r}") from None

    if default_backend() == "python":
        return reference_fn
    _require_rust()
    return rust_fn
