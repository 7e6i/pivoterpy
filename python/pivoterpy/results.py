"""Result object for clique-count runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _labels_to_dict(labels):
    if labels is None:
        return None
    if isinstance(labels, dict):
        return dict(labels)
    return {i: label for i, label in enumerate(labels)}


@dataclass
class PivoterResult:
    """Clique counts and metadata from one :func:`pivoterpy.pivoter` call.

    Vertex and edge keys are internal ids. Use :attr:`labels` to recover the
    original objects supplied to the constructor.

    ``kernel_time`` is the seconds spent inside the Rust backend call, or
    ``0.0`` when no kernel call was needed.
    """

    resolution: str
    n: int
    m: int
    min_k: int | None
    max_k: int | None
    procs: int
    global_counts: list[int] | None
    vertex_counts: dict[int, list[int]] | None
    edge_counts: dict[tuple[int, int], list[int]] | None
    kernel_time: float | None = None
    _labels: Any = field(default=None, repr=False)
    _labels_cache: dict[int, Any] | None = field(default=None, init=False, repr=False)

    @classmethod
    def _from_solver(cls, solver) -> "PivoterResult":
        return cls(
            resolution=solver.resolution_name,
            n=solver.graph.n,
            m=solver.graph.m,
            min_k=solver.min_k,
            max_k=solver.max_k,
            procs=solver.procs,
            global_counts=solver._global_counts,
            vertex_counts=solver._vertex_counts,
            edge_counts=solver._edge_counts,
            kernel_time=solver.kernel_time,
            _labels=solver.graph._labels,
        )

    @property
    def labels(self) -> dict[int, Any] | None:
        """``{internal id: original label}`` or ``None`` for identity graphs."""
        if self._labels is None:
            return None
        if self._labels_cache is None:
            self._labels_cache = _labels_to_dict(self._labels)
        return self._labels_cache

    def label(self, internal_id: int):
        """Original label for ``internal_id``, or the id itself when unlabeled."""
        if self._labels is None:
            return internal_id
        if isinstance(self._labels, dict):
            return self._labels.get(internal_id, internal_id)
        if internal_id < len(self._labels):
            return self._labels[internal_id]
        return internal_id

    @property
    def global_ec(self) -> int | None:
        """Euler characteristic of the clique complex, or ``None``."""
        if not self.global_counts:
            return None
        ec = 0
        for k, count in enumerate(self.global_counts):
            if k == 0 or count == 0:
                continue
            ec += ((-1) ** (k + 1)) * count
        return ec

    @property
    def vertex_ec(self) -> dict[int, int] | None:
        """Local Euler characteristic per internal vertex id."""
        if not self.vertex_counts:
            return None
        out = {}
        for v, counts in self.vertex_counts.items():
            ec = 0
            for k, count in enumerate(counts):
                if k == 0 or count == 0:
                    continue
                ec += ((-1) ** (k + 1)) * count
            out[v] = ec
        return out

    @property
    def curvatures(self) -> dict[int, float] | None:
        """Fractional curvature per internal vertex id."""
        if not self.vertex_counts:
            return None
        out = {}
        for v, counts in self.vertex_counts.items():
            curvature = 0.0
            for k, count in enumerate(counts):
                if k == 0 or count == 0:
                    continue
                curvature += ((-1) ** (k + 1)) * (count / k)
            out[v] = curvature
        return out

    def __repr__(self) -> str:
        return (
            f"PivoterResult(resolution={self.resolution!r}, n={self.n}, "
            f"m={self.m}, min_k={self.min_k}, max_k={self.max_k}, "
            f"procs={self.procs})"
        )
