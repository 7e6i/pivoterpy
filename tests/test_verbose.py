# tests/test_verbose.py

"""The PIVOTERPY_VERBOSE diagnostics must never change results."""

import networkx as nx
import pytest

import pivoterpy as pvt


@pytest.fixture
def graph():
    return pvt.graph.from_edge_list(list(nx.karate_club_graph().edges()))


@pytest.mark.parametrize("level", ["1", "2"])
def test_verbose_does_not_change_global_counts(graph, monkeypatch, level):
    monkeypatch.delenv("PIVOTERPY_VERBOSE", raising=False)
    baseline = pvt.pivoter(graph, resolution="global", backend="rust").global_counts

    monkeypatch.setenv("PIVOTERPY_VERBOSE", level)
    counts = pvt.pivoter(graph, resolution="global", backend="rust").global_counts

    assert counts == baseline
    assert counts[:4] == [1, graph.n, graph.m, 45]


@pytest.mark.parametrize("level", ["1", "2"])
def test_verbose_does_not_change_vertex_and_edge_counts(graph, monkeypatch, level):
    monkeypatch.delenv("PIVOTERPY_VERBOSE", raising=False)
    vertex = pvt.pivoter(graph, resolution="vertex", backend="rust").vertex_counts
    edge = pvt.pivoter(graph, resolution="edge", backend="rust").edge_counts

    monkeypatch.setenv("PIVOTERPY_VERBOSE", level)

    assert pvt.pivoter(graph, resolution="vertex", backend="rust").vertex_counts == vertex
    assert pvt.pivoter(graph, resolution="edge", backend="rust").edge_counts == edge


def test_verbose_env_ignored_by_python_backend(graph, monkeypatch):
    monkeypatch.setenv("PIVOTERPY_VERBOSE", "2")
    counts = pvt.pivoter(graph, resolution="global", backend="python").global_counts
    assert counts[:4] == [1, graph.n, graph.m, 45]
