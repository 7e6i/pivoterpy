"""Graph primitives built on the same kernels as the clique counter.

These are the operations the counting pipeline already performs: degrees, the
degeneracy ordering with core numbers, and triangle counts. They are exact and
return compact results where it matters.

Vertex identifiers are internal ids (``0..n-1``); use ``Graph.nodes`` to map
back to the labels passed to the constructor. ``PIVOTERPY_BACKEND=python``
selects the reference implementation for every call.
"""

from array import array
from typing import NamedTuple

from .. import _dispatch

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
    return _dispatch.select("degrees")(G)


def degeneracy(G):
    """Return a :class:`Degeneracy` for ``G``."""
    ordering, core_numbers, value = _dispatch.select("degeneracy")(G)
    return Degeneracy(ordering, core_numbers, value)


def core_numbers(G):
    """Core number of every internal vertex id, as a compact ``array('I')``."""
    return degeneracy(G).core_numbers


def triangles(G, procs=1):
    """Total number of triangles in ``G``.

    The Rust kernel is a dedicated parallel intersection counter; ``procs``
    sets its thread count. The reference implementation is single-process and
    ignores it.
    """
    return int(_dispatch.select("triangles")(G, procs))
