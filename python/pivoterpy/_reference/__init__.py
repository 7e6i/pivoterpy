"""Private pure-Python reference implementation.

This package is a developer oracle for the Rust kernels and the implementation
used by the differential tests. It is not part of the public API: it is slow,
single-process, and makes no compatibility promises. Use it only for debugging
or verification.
"""

from . import counts, primitives
from .counts import ReferenceKernel

__all__ = ["ReferenceKernel", "counts", "primitives"]
