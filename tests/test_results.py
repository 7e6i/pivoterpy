# tests/test_results.py

"""The result object and graph helpers."""

import pivoterpy as pvt


def _labeled_graph():
    # Three labeled vertices in a triangle, plus two unlabeled isolated ids.
    return pvt.graph.from_edge_list(["a", "b", "b", "c", "c", "a"], n=5)


def test_graph_helpers():
    G = _labeled_graph()
    assert len(G) == 5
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
    assert P.vertex_ec is not None
    assert P.curvatures is not None


def test_edge_results_use_internal_ids():
    G = pvt.graph.from_edge_list(["a", "b", "b", "c", "c", "a"])
    P = pvt.pivoter(G, resolution="edge")
    assert P.edge_counts is not None
    assert set(P.edge_counts) == {(0, 1), (0, 2), (1, 2)}
    assert P.edge_counts[(0, 1)] == [0, 0, 1, 1]
    assert P.labels == {0: "a", 1: "b", 2: "c"}


def test_repr():
    P = pvt.pivoter(_labeled_graph())
    assert "PivoterResult(resolution='global'" in repr(P)
