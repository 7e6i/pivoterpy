"""Loader and adapters for the compiled Rust extension.

The extension is a hard requirement: there is no Python fallback. Every
public kernel call goes through this module, so a missing or mismatched
extension produces one actionable error instead of an ImportError from deep
inside the package.
"""

from array import array
import platform

__all__ = [
    "extension",
    "counts",
    "degrees",
    "degeneracy",
    "triangles",
    "build_from_file",
    "build_from_labels",
    "build_from_pairs",
    "build_from_adj",
    "build_from_nodes_edges",
    "erdos_renyi",
    "canonicalize_buffer",
    "canonicalize_pairs",
]


_RESOLUTION_METHODS = {
    "g": "count_global",
    "v": "count_vertex",
    "e": "count_edge",
}

_extension = None


def _missing_extension() -> ImportError:
    return ImportError(
        "pivoterpy requires its compiled Rust extension, but it could not be "
        f"imported on {platform.platform()} ({platform.machine()}, "
        f"CPython {platform.python_version()}).\n\n"
        "Prebuilt wheels cover CPython 3.10+ on Linux x86_64/aarch64 "
        "(glibc 2.17+), macOS 11+ (Intel and Apple Silicon), and Windows x64.\n\n"
        "Try reinstalling:\n"
        "    pip install --force-reinstall --upgrade pivoterpy\n\n"
        "If your platform has no wheel, build from source instead:\n"
        "    pip install maturin\n"
        "    pip install --no-binary pivoterpy pivoterpy"
    )


def extension():
    """Return the imported extension module, or raise a helpful ImportError."""
    global _extension
    if _extension is None:
        try:
            from . import pivoter_rust as ext
        except ImportError as exc:
            raise _missing_extension() from exc
        _extension = ext
    return _extension


def counts(G, resolution, procs, min_k, max_k):
    """Run the counting kernel for ``resolution`` (``g``/``v``/``e``)."""
    method = getattr(extension(), _RESOLUTION_METHODS[resolution])
    return method(G.edge_bytes(), G.n, procs, min_k, max_k)


def degrees(G):
    """Degree of every internal vertex id, as a compact ``array('I')``."""
    out = array("I")
    out.frombytes(extension().degrees(G.edge_bytes(), G.n))
    return out


def degeneracy(G):
    """Return ``(ordering, core_numbers, degeneracy)`` for ``G``."""
    raw_order, raw_cores, value = extension().degeneracy(G.edge_bytes(), G.n)
    ordering = array("I")
    ordering.frombytes(raw_order)
    core_numbers = array("I")
    core_numbers.frombytes(raw_cores)
    return ordering, core_numbers, int(value)


def triangles(G, procs=1):
    """Total number of triangles in ``G``."""
    return int(extension().triangles(G.edge_bytes(), G.n, procs))


def build_from_file(reader, n, delimiter, comments, progress):
    """Parse an open binary reader into a canonical edge buffer."""
    return extension().build_from_file(reader, n, delimiter, comments, progress)


def build_from_labels(labels, n):
    """Compress a flat iterable of hashable labels into a canonical buffer."""
    return extension().build_from_labels(labels, n)


def build_from_pairs(edges, n):
    """Compress an iterable of (u, v) label pairs into a canonical buffer."""
    return extension().build_from_pairs(edges, n)


def build_from_adj(matrix, epsilon, n):
    """Build the upper triangle of an adjacency matrix."""
    return extension().build_from_adj(matrix, epsilon, n)


def build_from_nodes_edges(nodes, edges):
    """Build a graph from NetworkX-style node and edge iterables."""
    return extension().build_from_nodes_edges(nodes, edges)


def erdos_renyi(n, p, seed):
    """Generate a G(n, p) edge buffer in Rust."""
    return extension().erdos_renyi(n, p, seed)


def canonicalize_buffer(raw, n):
    """Validate and canonicalize a flat ``uint32`` pair buffer."""
    return extension().canonicalize_buffer(raw, n)


def canonicalize_pairs(edges, n):
    """Validate and canonicalize an iterable of internal ``(u, v)`` pairs."""
    return extension().canonicalize_pairs(edges, n)
