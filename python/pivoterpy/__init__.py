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

from .graph import (
    Graph,
    from_adj_matrix,
    from_buffer,
    from_edge_list,
    from_file,
    from_networkx,
)
from .solver import pivoter

from . import algorithms
from . import reference

__all__ = [
    "Graph",
    "pivoter",
    "algorithms",
    "reference",
    "from_edge_list",
    "from_file",
    "from_buffer",
    "from_adj_matrix",
    "from_networkx",
]
