# pivoterpy/__init__.py

"""
pivoterpy: exact clique counting with a Rust kernel.

Clique counts are computed at global, vertex, or edge resolution by a Rust
implementation of the Pivoter algorithm. Graph primitives that the pipeline
already computes (degrees, degeneracy ordering, core numbers, triangles) are
exposed in ``pivoterpy.algorithms``.

Graph construction lives in ``pivoterpy.graph``::

    import pivoterpy as pvt
    G = pvt.graph.from_file("edges.txt")
    G = pvt.graph.from_edge_list([0, 1, 1, 2])
    P = pvt.pivoter(G)

The compiled extension is required; if it is missing, the first kernel call
raises an ImportError explaining how to get a wheel. The pure-Python reference
implementation lives in ``pivoterpy._reference`` and is private: it exists for
debugging and differential tests, not for user code.
"""

from .solver import pivoter
from .results import PivoterResult, load_result

from . import algorithms
from . import graph

__all__ = ["pivoter", "PivoterResult", "load_result", "graph", "algorithms"]
