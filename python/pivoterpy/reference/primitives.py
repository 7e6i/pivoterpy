"""Pure-Python reference implementations of the graph primitives.

These are the correctness oracle for the Rust kernels and the implementations
used by ``backend="python"``. They favor clarity over speed and are only meant
for small and medium graphs.

All vertex identifiers here are the graph's internal ids (``0..n-1``); use
``Graph.nodes`` to map them back to the labels you supplied.
"""

from array import array


def _adjacency(G):
    """Build undirected adjacency sets from the graph's edges."""
    nbhds = [set() for _ in range(G.n)]
    for u, v in G.edges:
        nbhds[u].add(v)
        nbhds[v].add(u)
    return nbhds


def _degeneracy_from_adjacency(nbhds, n):
    """Matula-Beck degeneracy ordering over adjacency sets.

    Returns ``(ordering, core_numbers, degeneracy)`` where ``ordering[i]`` is
    the vertex removed at position ``i`` and ``core_numbers[v]`` is the running
    maximum degree, matching NetworkX and the Rust implementation.
    """
    if n == 0:
        return array("I"), array("I"), 0

    degrees = [len(set_) for set_ in nbhds]
    by_degree = [set() for _ in range(max(degrees) + 1)]
    for v, deg in enumerate(degrees):
        by_degree[deg].add(v)

    ordering = []
    core_numbers = [0] * n
    processed = [False] * n
    current = 0
    min_deg = 0

    for _ in range(n):
        while not by_degree[min_deg]:
            min_deg += 1

        v = by_degree[min_deg].pop()
        processed[v] = True
        ordering.append(v)

        if min_deg > current:
            current = min_deg
        core_numbers[v] = current

        for w in nbhds[v]:
            if not processed[w]:
                by_degree[degrees[w]].remove(w)
                degrees[w] -= 1
                by_degree[degrees[w]].add(w)
                if degrees[w] < min_deg:
                    min_deg = degrees[w]

    return array("I", ordering), array("I", core_numbers), current


def degrees(G):
    """Degree of every internal vertex id, as a compact ``array('I')``."""
    out = array("I", [0]) * G.n
    for u, v in G.edges:
        out[u] += 1
        out[v] += 1
    return out


def degeneracy(G):
    """Return ``(ordering, core_numbers, degeneracy)`` for ``G``."""
    return _degeneracy_from_adjacency(_adjacency(G), G.n)


def triangles(G):
    """Total number of triangles in ``G``."""
    nbhds = _adjacency(G)
    total = 0
    for u in range(G.n):
        for v in nbhds[u]:
            if v > u:
                total += len(nbhds[u] & nbhds[v])
    return total // 3
