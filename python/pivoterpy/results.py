"""Result object and persistence for clique-count runs."""

from __future__ import annotations

from dataclasses import dataclass, field
import gzip
import json
import math
import os
from pathlib import Path
import pickle
from typing import Any


FORMAT = "pivoterpy.result"
FORMAT_VERSION = 1


def _package_version() -> str:
    try:
        from importlib.metadata import version

        return version("pivoterpy")
    except Exception:
        return "unknown"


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

    def vertex_counts_by_label(self) -> dict[Any, list[int]] | None:
        """Local count lists keyed by original vertex labels."""
        if self.vertex_counts is None:
            return None
        return {
            self.label(v): list(counts)
            for v, counts in self.vertex_counts.items()
        }

    def edge_counts_by_label(self) -> dict[tuple[Any, Any], list[int]] | None:
        """Local count lists keyed by original endpoint labels."""
        if self.edge_counts is None:
            return None
        return {
            (self.label(u), self.label(v)): list(counts)
            for (u, v), counts in self.edge_counts.items()
        }

    def summary(self) -> str:
        """Human-readable multi-line summary."""
        parts = [
            f"resolution={self.resolution}",
            f"n={self.n}",
            f"m={self.m}",
            f"min_k={self.min_k}",
            f"max_k={self.max_k}",
            f"procs={self.procs}",
        ]
        lines = ["PivoterResult(" + ", ".join(parts) + ")"]
        if self.global_counts is not None:
            lines.append(f"global_counts={self.global_counts}")
            lines.append(f"global_ec={self.global_ec}")
        if self.vertex_counts is not None:
            lines.append(f"vertex_counts={len(self.vertex_counts)} entries")
        if self.edge_counts is not None:
            lines.append(f"edge_counts={len(self.edge_counts)} entries")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return (
            f"PivoterResult(resolution={self.resolution!r}, n={self.n}, "
            f"m={self.m}, min_k={self.min_k}, max_k={self.max_k}, "
            f"procs={self.procs})"
        )

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def to_dict(self, *, include_labels: bool = True) -> dict:
        """Plain Python representation; labels keep their original objects."""
        return {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "resolution": self.resolution,
            "n": self.n,
            "m": self.m,
            "min_k": self.min_k,
            "max_k": self.max_k,
            "procs": self.procs,
            "labels": self.labels if include_labels else None,
            "global_counts": self.global_counts,
            "vertex_counts": self.vertex_counts,
            "edge_counts": self.edge_counts,
        }

    def _json_payload(self, *, include_labels: bool) -> dict:
        labels = None
        if include_labels and self.labels is not None:
            labels = {}
            for internal_id, label in self.labels.items():
                if not _is_json_label(label):
                    raise ValueError(
                        "labels contain a non-JSON value "
                        f"(internal id {internal_id}, type {type(label).__name__}); "
                        "use save(..., format='pickle') or include_labels=False"
                    )
                labels[str(internal_id)] = label

        vertex = None
        if self.vertex_counts is not None:
            vertex = {
                str(v): list(counts)
                for v, counts in self.vertex_counts.items()
            }

        edges = None
        if self.edge_counts is not None:
            edges = [
                {"u": u, "v": v, "counts": list(counts)}
                for (u, v), counts in sorted(self.edge_counts.items())
            ]

        return {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "package_version": _package_version(),
            "resolution": self.resolution,
            "n": self.n,
            "m": self.m,
            "min_k": self.min_k,
            "max_k": self.max_k,
            "procs": self.procs,
            "labels": labels,
            "global_counts": self.global_counts,
            "vertex_counts": vertex,
            "edge_counts": edges,
        }

    @classmethod
    def _from_state(cls, state: dict) -> "PivoterResult":
        if state.get("format") != FORMAT:
            raise ValueError("not a pivoterpy result file")
        if state.get("format_version") != FORMAT_VERSION:
            raise ValueError(
                "unsupported pivoterpy result format version: "
                f"{state.get('format_version')!r}"
            )
        labels = state.get("labels")
        if labels is not None:
            labels = {int(k): v for k, v in labels.items()}
        vertex = state.get("vertex_counts")
        if vertex is not None:
            vertex = {int(k): list(v) for k, v in vertex.items()}
        edges = state.get("edge_counts")
        if edges is not None:
            if isinstance(edges, list):
                edges = {
                    (int(item["u"]), int(item["v"])): list(item["counts"])
                    for item in edges
                }
            else:
                edges = {(int(u), int(v)): list(c) for (u, v), c in edges.items()}
        return cls(
            resolution=state["resolution"],
            n=int(state["n"]),
            m=int(state["m"]),
            min_k=state.get("min_k"),
            max_k=state.get("max_k"),
            procs=int(state.get("procs", 1)),
            global_counts=(
                None
                if state.get("global_counts") is None
                else list(state["global_counts"])
            ),
            vertex_counts=vertex,
            edge_counts=edges,
            _labels=labels,
        )

    def save(
        self,
        path,
        *,
        format: str | None = None,
        include_labels: bool = True,
    ) -> Path:
        """Save the result atomically.

        ``format="json"`` (default) is human-readable. ``format="pickle"`` is
        needed for labels that JSON cannot represent; only load pickles you
        trust. A ``.gz`` suffix compresses either format.
        """
        target = Path(path)
        name = str(target).lower()
        if format is None:
            if name.endswith((".pkl", ".pickle", ".pkl.gz", ".pickle.gz")):
                format = "pickle"
            else:
                format = "json"
        if format not in ("json", "pickle"):
            raise ValueError("format must be 'json', 'pickle' or None")

        compressed = name.endswith(".gz")
        tmp = target.with_name(target.name + ".tmp")
        try:
            if format == "json":
                text = json.dumps(
                    self._json_payload(include_labels=include_labels),
                    indent=2,
                )
                if compressed:
                    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                        fh.write(text)
                else:
                    tmp.write_text(text, encoding="utf-8")
            else:
                state = self.to_dict(include_labels=include_labels)
                if compressed:
                    with gzip.open(tmp, "wb") as fh:
                        pickle.dump(state, fh, protocol=pickle.HIGHEST_PROTOCOL)
                else:
                    with open(tmp, "wb") as fh:
                        pickle.dump(state, fh, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return target

    @classmethod
    def load(cls, path) -> "PivoterResult":
        """Load a result saved by :meth:`save`.

        Pickle files are only safe for trusted inputs.
        """
        source = Path(path)
        name = str(source).lower()
        compressed = name.endswith(".gz")
        pickle_format = name.endswith((".pkl", ".pkl.gz", ".pickle", ".pickle.gz"))

        if pickle_format:
            opener = gzip.open if compressed else open
            with opener(source, "rb") as fh:
                state = pickle.load(fh)
            return cls._from_state(state)

        opener = gzip.open if compressed else open
        with opener(source, "rt", encoding="utf-8") as fh:
            state = json.load(fh)
        return cls._from_state(state)


def _is_json_label(label) -> bool:
    if label is None or isinstance(label, (str, bool, int)):
        return True
    if isinstance(label, float):
        return math.isfinite(label)
    return False


def load_result(path) -> PivoterResult:
    """Load a :class:`PivoterResult` saved with :meth:`PivoterResult.save`."""
    return PivoterResult.load(path)
