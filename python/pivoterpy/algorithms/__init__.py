"""Graph primitives built on the same kernels as the clique counter.

These are the operations the counting pipeline already performs: degrees, the
degeneracy ordering with core numbers, and triangle counts. They are exact and
return compact results where it matters.

Vertex identifiers are internal ids (``0..n-1``); use ``Graph.nodes`` (a
``dict`` of internal id -> original label) to map them back.
"""

from array import array
from typing import NamedTuple

from .. import _backend

__all__ = ["degrees", "degeneracy", "core_numbers", "triangles"]


class Degeneracy(NamedTuple):
    """Result of :func:`degeneracy`."""

    ordering: array
    """Vertices in removal order, as internal ids."""

    core_numbers: array
    """Core number of every internal vertex id."""

    degeneracy: int
    """Largest core number (the graph's degeneracy)."""


def degrees(G):
    """Degree of every internal vertex id, as a compact ``array('I')``."""
    return _backend.degrees(G)


def degeneracy(G):
    """Return a :class:`Degeneracy` for ``G``."""
    ordering, core_numbers, value = _backend.degeneracy(G)
    return Degeneracy(ordering, core_numbers, value)


def core_numbers(G):
    """Core number of every internal vertex id, as a compact ``array('I')``."""
    return degeneracy(G).core_numbers


def triangles(G, procs=1):
    """Total number of triangles in ``G``.

    ``procs`` sets the thread count of the parallel intersection counter.
    """
    return int(_backend.triangles(G, procs))
