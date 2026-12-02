# pivoterpy/solver.py

from time import perf_counter

from .graph import Graph
from . import _backend
from .results import PivoterResult


class _Solver:
    """Internal clique-counting run.

    Public callers use :func:`pivoter`, which returns a ``PivoterResult``.
    """

    def __init__(
        self,
        graph: Graph,
        resolution: str = "global",
        procs: int = 1,
        min_k: None | int = None,
        max_k: None | int = None,
    ):
        if not isinstance(graph, Graph):
            raise TypeError("graph must be a Graph object")
        if not isinstance(resolution, str) or resolution.lower() not in (
            "global", "g", "vertex", "v", "edge", "e"
        ):
            raise ValueError(
                "resolution must be one of 'g[lobal]', 'v[ertex]', or 'e[dge]'"
            )
        if not isinstance(procs, int) or isinstance(procs, bool) or procs < 1:
            raise ValueError("procs must be a positive integer")
        if min_k is not None and (
            not isinstance(min_k, int) or isinstance(min_k, bool) or not 0 <= min_k <= graph.n
        ):
            raise ValueError("ensure 0 <= min_k <= n")
        if max_k is not None and (
            not isinstance(max_k, int) or isinstance(max_k, bool) or not 0 <= max_k <= graph.n
        ):
            raise ValueError("ensure 0 <= max_k <= n")
        if min_k is not None and max_k is not None and min_k > max_k:
            raise ValueError("ensure min_k <= max_k")

        self.graph = graph
        self.resolution = resolution.lower()[0]
        self.resolution_name = {
            "g": "global",
            "v": "vertex",
            "e": "edge",
        }[self.resolution]
        self.procs = procs
        self.min_k = min_k
        self.max_k = max_k

        self._global_counts = None
        self._vertex_counts = None
        self._edge_counts = None
        self.kernel_time = None

        self._run()

    def _run(self) -> None:
        self._bumped_min = max(self.min_k or 3, 3)

        # Kernels cap the effective maximum at degeneracy + 1 themselves, so
        # the solver never needs the degree list.
        self._bumped_max = self.graph.n if self.max_k is None else self.max_k

        if self._bumped_max <= 2:
            # No nontrivial clique can exist; the trivial rows are injected by
            # _cleanup below. No Rust kernel is called.
            self.kernel_time = 0.0
            raw_data = None
        elif self.resolution == "g" and self.max_k == 3:
            # The dedicated triangle kernel is much faster than the SCT for
            # max_k=3. It only provides the global total, so vertex/edge
            # resolutions still go through the counting kernel.
            start = perf_counter()
            raw_data = [0, 0, 0, _backend.triangles(self.graph, self.procs)]
            self.kernel_time = perf_counter() - start
        else:
            start = perf_counter()
            raw_data = _backend.counts(
                self.graph,
                self.resolution,
                self.procs,
                self._bumped_min,
                self._bumped_max,
            )
            self.kernel_time = perf_counter() - start

        if self.resolution == "g":
            self._global_counts = raw_data
        elif self.resolution == "v":
            self._vertex_counts = raw_data
        elif self.resolution == "e":
            self._edge_counts = raw_data

        self._coarser_counts()
        self._cleanup()

    def _coarser_counts(self) -> None:
        """Derive coarser raw counts from finer raw counts (indices 3+ only)."""

        # 1. Edges to vertices
        if self.resolution == "e" and self._edge_counts:
            self._vertex_counts = {}

            for (u, v), e_list in self._edge_counts.items():
                u_list = self._vertex_counts.setdefault(u, [])
                v_list = self._vertex_counts.setdefault(v, [])

                while len(u_list) < len(e_list):
                    u_list.append(0)
                while len(v_list) < len(e_list):
                    v_list.append(0)

                for k in range(3, len(e_list)):
                    u_list[k] += e_list[k]
                    v_list[k] += e_list[k]

            for v_list in self._vertex_counts.values():
                for k in range(3, len(v_list)):
                    v_list[k] //= k - 1

        # 2. Vertices to global
        if self.resolution in ("e", "v") and self._vertex_counts:
            max_k = max(
                (len(v_list) for v_list in self._vertex_counts.values()),
                default=0,
            )
            self._global_counts = [0] * max_k

            for v_list in self._vertex_counts.values():
                for k in range(3, len(v_list)):
                    self._global_counts[k] += v_list[k]

            for k in range(3, len(self._global_counts)):
                self._global_counts[k] //= k

    def _cleanup(self) -> None:
        """Inject trivial counts, apply min_k, and truncate to max_k."""
        tmp_min = self.min_k or 0
        tmp_max = self.max_k if self.max_k is not None else self.graph.n

        self._global_counts = self._global_counts or []
        self._global_counts[0:3] = [1, self.graph.n, self.graph.m]
        self._global_counts[:tmp_min] = [0] * tmp_min
        self._global_counts = self._global_counts[: tmp_max + 1]

        if self.resolution in ("v", "e"):
            self._vertex_counts = self._vertex_counts or {}

            for v, counts in self._vertex_counts.items():
                counts[0:3] = [1, 1, self.graph.degrees[v]]
                counts[:tmp_min] = [0] * tmp_min
                counts[:] = counts[: tmp_max + 1]

            # Sparse by contract: vertices without a clique of size >= 3 are
            # omitted (the Rust kernel already drops them).
            self._vertex_counts = {
                v: counts
                for v, counts in self._vertex_counts.items()
                if any(counts[k] for k in range(3, len(counts)))
            }

        if self.resolution == "e":
            self._edge_counts = self._edge_counts or {}

            for e in self.graph.edges:
                if e not in self._edge_counts:
                    self._edge_counts[e] = []

                counts = self._edge_counts[e]
                counts[0:3] = [0, 0, 1]
                counts[:tmp_min] = [0] * tmp_min
                counts[:] = counts[: tmp_max + 1]


def pivoter(
    graph: Graph,
    resolution: str = "global",
    procs: int = 1,
    min_k: int | None = None,
    max_k: int | None = None,
) -> PivoterResult:
    """Count cliques in ``graph``.

    Args:
        graph: a :class:`pivoterpy.graph.Graph`.
        resolution: ``"global"``, ``"vertex"`` or ``"edge"`` (or ``g``/``v``/``e``).
        procs: worker threads for the Rust kernel.
        min_k: smallest clique size to report.
        max_k: largest clique size to report.

    Returns:
        A :class:`pivoterpy.PivoterResult` with the counts and run metadata.
    """
    return PivoterResult._from_solver(
        _Solver(graph, resolution, procs, min_k, max_k)
    )
