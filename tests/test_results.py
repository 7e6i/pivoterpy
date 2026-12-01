# tests/test_results.py

"""The result object, graph helpers and result persistence."""

import json

import pytest

import pivoterpy as pvt


def _labeled_graph():
    # Three labeled vertices in a triangle, plus two unlabeled isolated ids.
    return pvt.graph.from_edge_list(["a", "b", "b", "c", "c", "a"], n=5)


def test_graph_helpers():
    G = _labeled_graph()
    assert len(G) == 5
    assert G.number_of_nodes() == 5
    assert G.number_of_edges() == 3
    assert G.is_directed() is False
    assert repr(G) == "<Graph n=5 m=3>"
    assert G.nodes == {0: "a", 1: "b", 2: "c"}
    assert G.label(0) == "a"
    assert G.label(4) == 4
    assert G.to_edge_list() == ["a", "b", "a", "c", "b", "c"]
    assert G.to_edge_pairs() == [("a", "b"), ("a", "c"), ("b", "c")]


def test_identity_graph_helpers():
    G = pvt.graph.from_buffer(b"", 3)
    assert G.nodes is None
    assert G.label(2) == 2
    assert G.to_edge_list() == []
    assert G.to_edge_pairs() == []


def test_result_metadata_and_derived_values():
    G = _labeled_graph()
    P = pvt.pivoter(G, resolution="vertex")

    assert isinstance(P, pvt.PivoterResult)
    assert P.resolution == "vertex"
    assert (P.n, P.m) == (5, 3)
    assert (P.min_k, P.max_k, P.procs) == (None, None, 1)
    assert P.labels == {0: "a", 1: "b", 2: "c"}
    assert P.global_counts == [1, 5, 3, 1]
    assert P.global_ec == 3
    assert P.vertex_counts is not None
    assert sorted(P.vertex_counts) == [0, 1, 2]
    assert P.vertex_counts_by_label() == {
        "a": [1, 1, 2, 1],
        "b": [1, 1, 2, 1],
        "c": [1, 1, 2, 1],
    }
    assert P.vertex_ec is not None
    assert P.curvatures is not None


def test_edge_results_have_labeled_view():
    G = pvt.graph.from_edge_list(["a", "b", "b", "c", "c", "a"])
    P = pvt.pivoter(G, resolution="edge")
    assert P.edge_counts is not None
    by_label = P.edge_counts_by_label()
    assert set(by_label) == {("a", "b"), ("b", "c"), ("a", "c")}
    assert by_label[("a", "b")] == [0, 0, 1, 1]


def test_summary_and_repr():
    P = pvt.pivoter(_labeled_graph())
    text = P.summary()
    assert "resolution=global" in text
    assert "n=5" in text and "m=3" in text
    assert "global_ec=3" in text
    assert "PivoterResult(resolution='global'" in repr(P)


def test_json_roundtrip(tmp_path):
    P = pvt.pivoter(_labeled_graph(), resolution="vertex")
    path = tmp_path / "result.json"
    P.save(path)
    Q = pvt.load_result(path)

    assert isinstance(Q, pvt.PivoterResult)
    assert Q.resolution == P.resolution
    assert (Q.n, Q.m) == (P.n, P.m)
    assert Q.labels == P.labels
    assert Q.global_counts == P.global_counts
    assert Q.vertex_counts == P.vertex_counts
    assert Q.global_ec == P.global_ec


def test_json_gzip_roundtrip(tmp_path):
    P = pvt.pivoter(_labeled_graph(), resolution="edge")
    path = tmp_path / "result.json.gz"
    P.save(path)
    Q = pvt.load_result(path)
    assert Q.edge_counts == P.edge_counts
    assert Q.edge_counts_by_label() == P.edge_counts_by_label()


def test_json_can_omit_labels(tmp_path):
    P = pvt.pivoter(_labeled_graph(), resolution="vertex")
    path = tmp_path / "result.json"
    P.save(path, include_labels=False)
    Q = pvt.load_result(path)
    assert Q.labels is None
    assert Q.vertex_counts == P.vertex_counts


def test_non_json_labels_require_pickle(tmp_path):
    G = pvt.graph.from_edge_list([(1, 2), (2, 3)])
    P = pvt.pivoter(G, resolution="vertex")

    with pytest.raises(ValueError, match="non-JSON"):
        P.save(tmp_path / "result.json")

    path = tmp_path / "result.pkl"
    P.save(path)
    Q = pvt.load_result(path)
    assert Q.labels == P.labels
    assert Q.vertex_counts == P.vertex_counts


def test_invalid_result_version(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps({"format": "pivoterpy.result", "format_version": 999})
    )
    with pytest.raises(ValueError, match="unsupported"):
        pvt.load_result(path)
