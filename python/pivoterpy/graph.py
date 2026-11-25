"""The Graph container and its constructors.

The class is intentionally small: it owns the canonical edge buffer, the vertex
count and the label mapping, and nothing else. Degrees are computed on first
access (by the selected backend) rather than eagerly, and edges are exposed
through a lazy view so a large graph never materializes Python tuples.

Constructors are module-level functions in this module and are not re-exported
at package level::

    import pivoterpy as pvt
    G = pvt.graph.from_file("edges.txt")          # bulk fast path
    G = pvt.graph.from_edge_list([(0, 1), (1, 2)])  # convenience
    G = pvt.graph.from_buffer(raw, n)             # already-normalized buffer
"""

from array import array as _array
from collections.abc import Sequence
from gzip import open as _gzip_open


_U32_MAX = 0xFFFFFFFF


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


def _new_edge_buffer() -> _array:
    buf = _array("I")
    if buf.itemsize != 4:
        raise RuntimeError("this platform does not provide 32-bit unsigned ints")
    return buf


def _unique_keys(keys: _array):
    """Return the unique encoded edge keys, using NumPy when available."""
    if not keys:
        return ()
    if keys.itemsize != 8:
        raise RuntimeError("this platform does not provide 64-bit unsigned ints")
    try:
        import numpy as np
    except ImportError:
        # Fallback: still much smaller than a set of Python tuples.
        return sorted(set(keys))
    return np.unique(np.frombuffer(keys, dtype=np.uint64))


def _pack_edges(buf: _array, keys) -> None:
    append = buf.append
    for key in keys:
        key = int(key)
        append(key >> 32)
        append(key & _U32_MAX)


class _Builder:
    """Accumulate edges, compressing labels and optionally deduplicating.

    Two label modes:

    * ``dense=False``: arbitrary hashable labels are mapped to ``0..n-1`` as
      they are encountered.
    * ``dense=True``: labels are assumed to already be the internal ids. If
      ``n`` is supplied, endpoints are bounds-checked; otherwise ``n`` becomes
      ``max_label + 1``.
    """

    __slots__ = (
        "_buf",
        "_keys",
        "_dense",
        "_n",
        "_max_label",
        "_old_to_new",
        "_new_to_old",
    )

    def __init__(self, *, deduplicate: bool = False, dense: bool = False, n=None):
        self._buf = _new_edge_buffer()
        self._keys = _array("Q") if deduplicate else None
        self._dense = dense
        self._n = n
        self._max_label = -1
        self._old_to_new = None if dense else {}
        self._new_to_old = None if dense else []

    def add(self, u, v) -> None:
        if u == v:
            return

        if self._dense:
            if self._n is not None and (u >= self._n or v >= self._n):
                raise ValueError("edge endpoint is outside the node range")
            if u > self._max_label:
                self._max_label = u
            if v > self._max_label:
                self._max_label = v
            internal_u, internal_v = u, v
        else:
            internal_u = self._label(u)
            internal_v = self._label(v)

        if internal_u > internal_v:
            internal_u, internal_v = internal_v, internal_u

        if self._keys is not None:
            self._keys.append((internal_u << 32) | internal_v)
        else:
            self._buf.append(internal_u)
            self._buf.append(internal_v)

    def _label(self, label) -> int:
        mapping = self._old_to_new
        new_id = mapping.get(label)
        if new_id is None:
            new_id = len(self._new_to_old)
            if new_id >= _U32_MAX:
                raise OverflowError(
                    "graph has too many vertices for a uint32 edge buffer"
                )
            mapping[label] = new_id
            self._new_to_old.append(label)
        return new_id

    def finish(self):
        """Return ``(raw_bytes, n, nodes)``; ``nodes`` is None for dense mode."""
        if self._keys is not None:
            _pack_edges(self._buf, _unique_keys(self._keys))

        if self._dense:
            n = self._n if self._n is not None else self._max_label + 1
            nodes = None
        else:
            n = len(self._new_to_old)
            nodes = self._new_to_old

        return self._buf.tobytes(), n, nodes


class Graph:
    """An undirected simple graph with contiguous internal vertex ids.

    Attributes:
        edges: lazy ``Sequence`` of ``(u, v)`` pairs with ``u < v``.
        n: number of vertices.
        m: number of edges.
        degrees: degree per internal id. Computed on first access through the
            selected backend and returned as a compact ``array('I')``.
        nodes: ``nodes[i]`` is the original label of internal id ``i``. When the
            input labels were already ``0..n-1`` this is a ``range`` (no list
            is built).
    """

    __slots__ = ("_edges", "_view", "_nodes", "_degrees", "n", "m")

    def __init__(self, edges, n: int, nodes=None, *, degrees=None, validate: bool = False):
        """Create a graph from an edge buffer or iterable of internal pairs.

        ``edges`` may be:

        * ``bytes`` / ``bytearray`` / ``memoryview`` — flat native-endian
          ``uint32`` pairs, taken as-is (no copy for ``bytes``);
        * ``array('I')`` — same content, copied once into an immutable buffer;
        * any iterable of ``(u, v)`` internal pairs — normalized to ``u < v``
          and bounds-checked.

        ``validate=True`` additionally checks every endpoint in a byte buffer.
        """
        if isinstance(edges, bytes):
            raw = edges
        elif isinstance(edges, _array) and edges.typecode == "I":
            raw = edges.tobytes()
        elif isinstance(edges, (bytearray, memoryview)):
            raw = bytes(edges)
        elif isinstance(edges, _array):
            raise TypeError("edge buffers must use array('I')")
        else:
            buf = _new_edge_buffer()
            append = buf.append
            for u, v in edges:
                if not (0 <= u < n and 0 <= v < n):
                    raise ValueError("edge endpoint is outside the node range")
                if u > v:
                    u, v = v, u
                append(u)
                append(v)
            raw = buf.tobytes()

        if len(raw) % 8:
            raise ValueError("edge buffer length is not a multiple of 8 bytes")

        view = memoryview(raw).cast("I")
        if validate:
            for i in range(0, len(view), 2):
                if view[i] >= n or view[i + 1] >= n:
                    raise ValueError("edge endpoint is outside the node range")

        self._edges = raw
        self._view = view
        self._nodes = nodes
        self._degrees = degrees
        self.n = n
        self.m = len(raw) // 8

    @property
    def edges(self) -> _EdgeView:
        """Lazy view of internal ``(u, v)`` edges (``u < v``)."""
        return _EdgeView(self._view)

    def edge_bytes(self) -> bytes:
        """Native-endian flat ``u32`` pairs, borrowed by the Rust backend."""
        return self._edges

    @property
    def nodes(self):
        """Original label for each internal id (``range(n)`` when identity)."""
        return self._nodes if self._nodes is not None else range(self.n)

    @property
    def degrees(self):
        """Degree per internal id, computed on first access."""
        if self._degrees is None:
            from . import _dispatch

            self._degrees = _dispatch.select("degrees")(self)
        return self._degrees


# ---------------------------------------------------------------------------
# Constructors
# ---------------------------------------------------------------------------


def from_buffer(raw, n: int, nodes=None, *, validate: bool = False) -> Graph:
    """Build a graph from an already-normalized flat ``uint32`` edge buffer.

    ``raw`` is interleaved ``u, v`` pairs (``u < v``, no self-loops or
    duplicates). ``bytes`` input is used without copying; other buffer objects
    are copied once. Set ``validate=True`` to bounds-check every endpoint.
    """
    return Graph(raw, n, nodes, validate=validate)


def from_edge_list(edges, *, deduplicate: bool = True) -> Graph:
    """Build a graph from an iterable of ``(u, v)`` label pairs.

    Labels are compressed to ``0..n-1``; self-loops are dropped and duplicates
    removed unless ``deduplicate=False``.
    """
    builder = _Builder(deduplicate=deduplicate)
    for u, v in edges:
        if not isinstance(u, int) or not isinstance(v, int):
            raise TypeError("node indices must be integers")
        builder.add(u, v)

    raw, n, nodes = builder.finish()
    if not raw:
        raise ValueError("No valid edges provided")
    return Graph(raw, n, nodes)


def from_file(
    path,
    *,
    n: int | None = None,
    labels: str = "auto",
    deduplicate: bool = False,
    delimiter: str | None = None,
    comments: str | None = "#",
    progress=None,
) -> Graph:
    """Stream an edge list from disk into compact storage.

    This is the bulk fast path: no tuple list and no Python set are built.
    Files are read in binary mode; ``.gz`` paths are decompressed transparently.

    Args:
        path: file path; a ``.gz`` suffix selects gzip.
        n: vertex count. With ``labels="auto"`` this also selects the dense
            fast path (labels must already be ``0..n-1``). Ignored for
            ``labels="map"``, where ``n`` is inferred.
        labels: ``"auto"`` (dense when ``n`` is given, else label compression),
            ``"dense"`` (skip compression), or ``"map"`` (compress labels).
        deduplicate: drop duplicate edges (memory-heavy: keeps 64-bit keys).
        delimiter: field delimiter; whitespace by default.
        comments: lines starting with this prefix are skipped.
        progress: optional ``callable(edges_read, n_hint)`` invoked about every
            million edges and once at the end.
    """
    if labels not in ("auto", "dense", "map"):
        raise ValueError("labels must be 'auto', 'dense' or 'map'")

    path = str(path)
    dense = labels == "dense" or (labels == "auto" and n is not None)
    builder = _Builder(deduplicate=deduplicate, dense=dense, n=n if dense else None)

    prefix = comments.encode() if isinstance(comments, str) else comments
    delim = delimiter.encode() if isinstance(delimiter, str) else delimiter
    opener = _gzip_open if path.endswith(".gz") else open

    count = 0
    with opener(path, "rb") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            if prefix and stripped.startswith(prefix):
                continue
            parts = stripped.split(delim) if delim is not None else stripped.split()
            if len(parts) < 2:
                continue
            try:
                u = int(parts[0])
                v = int(parts[1])
            except ValueError:
                continue

            builder.add(u, v)
            count += 1
            if progress is not None and count % 1_000_000 == 0:
                progress(count, n or 0)

    if progress is not None:
        progress(count, n or 0)

    raw, inferred_n, nodes = builder.finish()
    if not dense and n is not None and n != inferred_n:
        raise ValueError(
            f"n={n} does not match the {inferred_n} distinct labels in {path}"
        )
    if not raw:
        raise ValueError("No valid edges provided")
    return Graph(raw, inferred_n, nodes)


def from_adj_matrix(matrix) -> Graph:
    """Build a graph from the strict upper triangle of a square matrix."""
    n = len(matrix)
    for row in matrix:
        if len(row) != n:
            raise ValueError("adjacency matrix must be square")

    buf = _new_edge_buffer()
    append = buf.append
    for i in range(n):
        row = matrix[i]
        for j in range(i + 1, n):
            if row[j] > 0:
                append(i)
                append(j)

    return Graph(buf.tobytes(), n)


def from_networkx(G) -> Graph:
    """Build a graph from a NetworkX graph, preserving its node labels."""
    nodes = list(G.nodes)
    index = {label: internal for internal, label in enumerate(nodes)}

    buf = _new_edge_buffer()
    append = buf.append
    for u, v in G.edges:
        internal_u = index[u]
        internal_v = index[v]
        if internal_u > internal_v:
            internal_u, internal_v = internal_v, internal_u
        append(internal_u)
        append(internal_v)

    return Graph(buf.tobytes(), len(nodes), nodes)
