"""Pure-Python reference implementation.

Used as the correctness oracle for the Rust kernels, as the fallback when the
compiled extension is unavailable, and by ``pivoter(..., backend="python")``.

The public API does not depend on this module unless you ask for it; see
``pivoterpy._dispatch`` for how the backend is selected.
"""

from . import counts, primitives
from .counts import ReferenceKernel

__all__ = ["ReferenceKernel", "counts", "primitives"]
