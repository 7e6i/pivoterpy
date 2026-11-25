# pivoterpy/__init__.py

"""
pivoterpy: exact clique counting in Python and Rust.

Clique counts are computed at global, vertex, or edge resolution by a Rust
implementation of the Pivoter algorithm. A readable pure-Python reference
implementation lives in ``pivoterpy.reference`` and can be selected with
``backend="python"``. Graph primitives that the pipeline already computes
(degrees, degeneracy ordering, core numbers, triangles) are exposed in
``pivoterpy.algorithms``.
"""

from .graph import Graph
from .solver import pivoter

from . import algorithms
from . import reference

# Alias the graph constructors directly to the package level
from_edge_list = Graph.from_edge_list
from_edge_file = Graph.from_edge_file
from_adj_matrix = Graph.from_adj_matrix
from_networkx = Graph.from_networkx

__all__ = [
    "Graph",
    "pivoter",
    "algorithms",
    "reference",
    "from_edge_list",
    "from_edge_file",
    "from_adj_matrix",
    "from_networkx",
]
