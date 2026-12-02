"""Timing values recorded by graph construction and pivoter."""

import networkx as nx
import pytest

import pivoterpy as pvt


def _assert_graph_timed(graph):
    assert isinstance(graph.construction_time, float)
    assert graph.construction_time >= 0.0


@pytest.mark.parametrize(
    "factory",
    [
        lambda: pvt.graph.Graph([(0, 1), (1, 2)], 3),
        lambda: pvt.graph.from_buffer(b"", 3),
        lambda: pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0]),
        lambda: pvt.graph.from_edge_pairs([(0, 1), (1, 2)]),
        lambda: pvt.graph.from_adj_matrix([[0, 1], [0, 0]]),
        lambda: pvt.graph.erdos_renyi(20, 0.1, seed=1),
        lambda: pvt.graph.from_networkx(nx.path_graph(4)),
    ],
)
def test_constructors_record_time(factory):
    _assert_graph_timed(factory())


def test_from_file_records_time(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n1 2\n")
    _assert_graph_timed(pvt.graph.from_file(path))


def _graph():
    return pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0, 2, 3, 3, 0])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"resolution": "global"},
        {"resolution": "global", "max_k": 3},
        {"resolution": "global", "max_k": 4},
        {"resolution": "vertex"},
        {"resolution": "edge"},
    ],
)
def test_pivoter_records_kernel_time(kwargs):
    result = pvt.pivoter(_graph(), **kwargs)
    assert isinstance(result.kernel_time, float)
    assert result.kernel_time >= 0.0


def test_kernel_time_is_zero_without_a_backend_call():
    result = pvt.pivoter(_graph(), max_k=2)
    assert result.kernel_time == 0.0
