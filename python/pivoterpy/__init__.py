# pivoterpy/__init__.py

"""
pivoterpy: exact clique counting in Python and Rust.

Clique counts are computed at global, vertex, or edge resolution by a Rust
implementation of the Pivoter algorithm. A readable pure-Python reference
implementation lives in ``pivoterpy.reference`` and can be selected with
``backend="python"``. Graph primitives that the pipeline already computes
(degrees, degeneracy ordering, core numbers, triangles) are exposed in
``pivoterpy.algorithms``.

Graph construction lives in ``pivoterpy.graph``::

    import pivoterpy as pvt
    G = pvt.graph.from_file("edges.txt")
    G = pvt.graph.from_edge_list([(0, 1), (1, 2)])
    P = pvt.pivoter(G)
"""

from .solver import pivoter

from . import algorithms
from . import graph
from . import reference

__all__ = ["pivoter", "graph", "algorithms", "reference"]
