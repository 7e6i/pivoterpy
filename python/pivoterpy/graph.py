"""The Graph container and its constructors.

The class is intentionally small: it owns the canonical edge buffer, the vertex
count and the label mapping, and nothing else. Degrees are computed on first
access by the Rust backend rather than eagerly, and edges are exposed through
a lazy view so a large graph never materializes Python tuples.

Constructors are module-level functions in this module and are not re-exported
at package level::

    import pivoterpy as pvt
    G = pvt.graph.from_file("edges.txt")
    G = pvt.graph.from_edge_list([0, 1, 1, 2])
    G = pvt.graph.from_edge_pairs([(0, 1), (1, 2)])
    G = pvt.graph.from_adj_matrix(matrix, epsilon=1e-9)
    G = pvt.graph.from_buffer(raw, n)

Every constructor returns a simple undirected graph: self-loops are dropped,
duplicate edges are removed, and the edge buffer is sorted. See
``docs/constructors.md`` for the full contract.
"""

from array import array as _array
from collections.abc import Mapping, Sequence
from gzip import open as _gzip_open
import math
import os
from time import perf_counter

from . import _backend


class _EdgeView(Sequence):
    """Lazy sequence view over a flat ``uint32`` buffer of ``u, v`` pairs."""

    __slots__ = ("_data",)

    def __init__(self, data):
        self._data = data

    def __len__(self) -> int:
        return len(self._data) // 2

    def __iter__(self):
        data = self._data
        for i in range(0, len(data), 2):
            yield (data[i], data[i + 1])

    def __getitem__(self, index):
        n = len(self)
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(n))]
        if index < 0:
            index += n
        if index < 0 or index >= n:
            raise IndexError("edge index out of range")
        pos = index * 2
        return (self._data[pos], self._data[pos + 1])

    def __repr__(self) -> str:
        preview = ", ".join(repr(e) for _, e in zip(range(5), self))
        more = ", ..." if len(self) > 5 else ""
        return f"<Graph.edges [{preview}{more}] ({len(self)} edges)>"


class Graph:
    """An undirected simple graph with contiguous internal vertex ids.

    Attributes:
        edges: lazy ``Sequence`` of ``(u, v)`` pairs with ``u < v``.
        n: number of vertices.
        m: number of edges.
        degrees: degree per internal id. Computed on first access through the
            Rust backend and returned as a compact ``array('I')``.
        nodes: ``dict`` mapping internal id -> original label, or ``None`` when
            the labels are the ids (adjacency matrices, buffers). For mapped
            inputs with ``n`` larger than the observed labels, only observed
            ids appear. Built lazily on first access.
        construction_time: seconds spent in the constructor, or ``None`` when
            it was not measured.
    """

    __slots__ = (
        "_edges",
        "_view",
        "_labels",
        "_nodes_cache",
        "_degrees",
        "_construction_time",
        "n",
        "m",
    )

    def __init__(self, edges, n: int, nodes=None):
        """Create a graph from an edge buffer or iterable of internal pairs.

        ``edges`` may be:

        * ``bytes`` / ``bytearray`` / ``memoryview`` — flat native-endian
          ``uint32`` pairs;
        * ``array('I')`` — same content;
        * any iterable of ``(u, v)`` internal pairs.

        Buffers are validated and canonicalized in Rust: out-of-range
        endpoints raise ``ValueError``, and the result is always sorted with
        self-loops and duplicates removed.

        ``nodes`` is optional label metadata: a mapping ``{id: label}`` or a
        sequence indexed by internal id. ``len(G.nodes)`` may be smaller than
        ``n`` when higher ids are isolated and unlabeled.
        """
        start = perf_counter()
        n = _check_n(n)
        labels = _normalize_nodes(nodes, n)

        if isinstance(edges, bytes):
            raw = edges
        elif isinstance(edges, _array) and edges.typecode == "I":
            raw = edges.tobytes()
        elif isinstance(edges, (bytearray, memoryview)):
            raw = bytes(edges)
        elif isinstance(edges, _array):
            raise TypeError("edge buffers must use array('I')")
        elif hasattr(edges, "__iter__"):
            raw, _ = _backend.canonicalize_pairs(edges, n)
            self._init_canonical(
                raw, n, labels, duration=perf_counter() - start
            )
            return
        else:
            raise TypeError(
                "edges must be a flat uint32 buffer or an iterable of (u, v) pairs"
            )

        raw, m = _backend.canonicalize_buffer(raw, n)
        self._init_canonical(
            raw, n, labels, m, duration=perf_counter() - start
        )

    def _init_canonical(
        self, raw: bytes, n: int, labels=None, m=None, duration=None
    ) -> None:
        self._edges = raw
        self._view = memoryview(raw).cast("I")
        self._labels = labels
        self._nodes_cache = None
        self._degrees = None
        self._construction_time = duration
        self.n = n
        self.m = len(raw) // 8 if m is None else m

    @classmethod
    def _from_canonical(
        cls, raw: bytes, n: int, labels=None, duration=None
    ) -> "Graph":
        """Wrap a buffer already produced by a Rust builder (no re-check)."""
        graph = cls.__new__(cls)
        graph._init_canonical(raw, n, labels, duration=duration)
        return graph

    @property
    def edges(self) -> _EdgeView:
        """Lazy view of internal ``(u, v)`` edges (``u < v``)."""
        return _EdgeView(self._view)

    def edge_bytes(self) -> bytes:
        """Native-endian flat ``u32`` pairs, borrowed by the Rust backend."""
        return self._edges

    def __len__(self) -> int:
        return self.n

    @property
    def construction_time(self) -> float | None:
        """Seconds spent in the constructor, or ``None`` when unmeasured."""
        return self._construction_time

    def __repr__(self) -> str:
        return f"<Graph n={self.n} m={self.m}>"

    def label(self, internal_id: int):
        """Original label for ``internal_id``, or the id itself when unlabeled."""
        if not 0 <= internal_id < self.n:
            raise IndexError("vertex id out of range")
        if self._labels is None:
            return internal_id
        if isinstance(self._labels, Mapping):
            return self._labels.get(internal_id, internal_id)
        if internal_id < len(self._labels):
            return self._labels[internal_id]
        return internal_id

    def to_edge_list(self) -> list:
        """Flat list of original labels, two per edge."""
        out = []
        for u, v in self.edges:
            out.append(self.label(u))
            out.append(self.label(v))
        return out

    def to_edge_pairs(self) -> list[tuple]:
        """List of ``(label_u, label_v)`` tuples in original labels."""
        flat = self.to_edge_list()
        return [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]

    @property
    def nodes(self):
        """Lazy ``{internal id: original label}`` map, or ``None`` for ids."""
        if self._labels is None:
            return None
        if self._nodes_cache is None:
            if isinstance(self._labels, Mapping):
                self._nodes_cache = dict(self._labels)
            else:
                self._nodes_cache = {
                    i: label for i, label in enumerate(self._labels)
                }
        return self._nodes_cache

    @property
    def degrees(self):
        """Degree per internal id, computed on first access."""
        if self._degrees is None:
            self._degrees = _backend.degrees(self)
        return self._degrees


def _check_n(n) -> int:
    if not isinstance(n, int) or isinstance(n, bool):
        raise TypeError("n must be an integer")
    if n < 0:
        raise ValueError("n must be non-negative")
    return n


def _normalize_nodes(nodes, n: int):
    if nodes is None:
        return None
    if isinstance(nodes, Mapping):
        for key in nodes:
            if not isinstance(key, int) or isinstance(key, bool) or not 0 <= key < n:
                raise ValueError("node ids must be integers in 0..n-1")
        return dict(nodes)
    if isinstance(nodes, (str, bytes)):
        raise TypeError("nodes must be a mapping or a sequence of labels")
    labels = list(nodes)
    if len(labels) > n:
        raise ValueError(f"nodes has {len(labels)} labels but n={n}")
    return labels


# ---------------------------------------------------------------------------
# Constructors
# ---------------------------------------------------------------------------


def from_buffer(raw, n: int, nodes=None) -> Graph:
    """Build a graph from a flat ``uint32`` edge buffer.

    The buffer is interleaved native-endian ``(u, v)`` pairs. It is always
    bounds-checked and canonicalized: self-loops and duplicates are removed
    and the result is sorted. ``bytes`` input is used without copying when it
    is already canonical. ``nodes`` is optional label metadata.
    """
    return Graph(raw, n, nodes)


def from_edge_list(edges, *, n: int | None = None) -> Graph:
    """Build a graph from a flat iterable of hashable labels.

    ``edges`` must supply an even number of labels, read as consecutive
    ``(u, v)`` pairs::

        from_edge_list([0, 1, 1, 2, 2, 0])

    Each distinct label gets a condensed internal id (first-seen order).
    Self-loops are dropped and duplicates are always removed.

    Args:
        edges: any iterable of hashable objects with an even length.
        n: declared vertex count. Defaults to the number of distinct labels.
            When supplied it must be at least that number; any extra vertices
            are isolated and unlabeled.
    """
    start = perf_counter()
    if n is not None:
        n = _check_n(n)
    raw, found, labels = _backend.build_from_labels(edges, n)
    return Graph._from_canonical(
        raw, found, labels, duration=perf_counter() - start
    )


def from_edge_pairs(edges, *, n: int | None = None) -> Graph:
    """Build a graph from an iterable of two-element ``(u, v)`` pairs.

    Example::

        from_edge_pairs([(0, 1), (1, 2), (2, 0)])

    Labels may be any hashable objects. Each distinct label gets a condensed
    internal id (first-seen order); self-loops are dropped and duplicates are
    always removed.

    Args:
        edges: iterable of exactly-two-element sequences.
        n: declared vertex count. Defaults to the number of distinct labels.
            When supplied it must be at least that number; any extra vertices
            are isolated and unlabeled.
    """
    start = perf_counter()
    if n is not None:
        n = _check_n(n)
    raw, found, labels = _backend.build_from_pairs(edges, n)
    return Graph._from_canonical(
        raw, found, labels, duration=perf_counter() - start
    )


def from_file(
    path,
    *,
    n: int | None = None,
    delimiter: str | bytes | None = None,
    comments: str | bytes | None = "#",
    progress=None,
) -> Graph:
    """Stream a ``u64`` edge list from disk into compact storage.

    Labels are compressed to internal ids in first-seen order. Blank lines and
    comment lines are skipped. Malformed lines raise ``ValueError`` with their
    line number. Files are read in binary mode; ``.gz`` paths are decompressed
    transparently.

    Args:
        path: file path; a ``.gz`` suffix selects gzip.
        n: declared vertex count. Defaults to the number of distinct labels.
            When supplied it must be at least that number; any extra vertices
            are isolated and unlabeled.
        delimiter: field delimiter; whitespace by default. Extra fields after
            the first two are ignored.
        comments: lines starting with this prefix are skipped.
        progress: optional ``callable(edges_read, n_hint)`` invoked about every
            million edges and once at the end.
    """
    start = perf_counter()
    if n is not None:
        n = _check_n(n)
    if progress is not None and not callable(progress):
        raise TypeError("progress must be callable or None")

    path = str(path)
    delim = _encode_optional(delimiter, "delimiter")
    prefix = _encode_optional(comments, "comments")
    if delim == b"":
        raise ValueError("delimiter must not be empty")
    opener = _gzip_open if path.endswith(".gz") else open

    with opener(path, "rb") as fh:
        try:
            raw, found, labels = _backend.build_from_file(
                fh, n, delim, prefix, progress
            )
        except ValueError as exc:
            raise ValueError(f"{exc}; file: {path}") from exc

    nodes = _array("Q")
    nodes.frombytes(labels)
    return Graph._from_canonical(
        raw, found, nodes, duration=perf_counter() - start
    )


def _encode_optional(value, name: str):
    if value is None:
        return None
    if isinstance(value, str):
        return value.encode()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    raise TypeError(f"{name} must be str, bytes or None")


def from_adj_matrix(
    matrix, *, epsilon: float | None = None, n: int | None = None
) -> Graph:
    """Build a graph from the strict upper triangle of a square matrix.

    By default a cell is an edge when it is truthy. With ``epsilon``, a cell is
    an edge when ``abs(value) > epsilon``; non-numeric or non-finite cells
    raise ``ValueError``. The diagonal is ignored.

    An empty matrix with ``n`` supplied produces an empty graph with ``n``
    isolated vertices. For a non-empty matrix, ``n`` must equal its size.
    """
    start = perf_counter()
    if epsilon is not None and (
        not isinstance(epsilon, (int, float)) or isinstance(epsilon, bool)
    ):
        raise TypeError("epsilon must be a number or None")
    if n is not None:
        n = _check_n(n)
    raw, found = _backend.build_from_adj(matrix, epsilon, n)
    return Graph._from_canonical(
        raw, found, duration=perf_counter() - start
    )


def from_networkx(G) -> Graph:
    """Build a graph from an undirected NetworkX-style graph.

    Node labels are kept in the input graph's node order. Directed graphs are
    rejected; parallel edges and self-loops are collapsed into a simple graph.
    Vertex and edge results are keyed by internal ids; use ``G.nodes`` (a dict)
    to map them back.
    """
    start = perf_counter()
    if not hasattr(G, "nodes") or not hasattr(G, "edges"):
        raise TypeError("from_networkx expects an object with .nodes and .edges")
    is_directed = getattr(G, "is_directed", None)
    if callable(is_directed) and is_directed():
        raise TypeError("from_networkx only accepts undirected graphs")

    raw, n, nodes = _backend.build_from_nodes_edges(G.nodes, G.edges)
    return Graph._from_canonical(
        raw, n, nodes, duration=perf_counter() - start
    )


def erdos_renyi(n: int, p: float, seed: int | None = None) -> Graph:
    """Generate an Erdos-Renyi ``G(n, p)`` graph.

    Every possible pair of vertices is present independently with probability
    ``p``. Vertices use identity ids ``0..n-1``; ``G.nodes`` is ``None``.

    Args:
        n: number of vertices.
        p: edge probability in ``[0, 1]``.
        seed: optional integer seed. ``None`` uses OS entropy. The exact edge
            stream is reproducible for a given package version.
    """
    start = perf_counter()
    n = _check_n(n)
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        raise TypeError("p must be a number")
    p = float(p)
    if not math.isfinite(p) or not 0.0 <= p <= 1.0:
        raise ValueError("p must be a finite probability in [0, 1]")

    if seed is None:
        seed = int.from_bytes(os.urandom(8), "little")
    elif isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer or None")
    elif not 0 <= seed < 2**64:
        raise ValueError("seed must fit in an unsigned 64-bit integer")

    raw, found = _backend.erdos_renyi(n, p, seed)
    return Graph._from_canonical(
        raw, found, duration=perf_counter() - start
    )
