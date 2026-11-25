# tests/test_graph_io.py

"""Constructors: bulk paths, label modes and lazy metadata."""

import gzip
from array import array

import networkx as nx
import pytest

import pivoterpy as pvt


def test_from_buffer_roundtrip():
    G = pvt.graph.from_edge_list([(0, 1), (1, 2), (2, 0)])
    H = pvt.graph.from_buffer(G.edge_bytes(), G.n)
    assert H.n == G.n
    assert H.m == G.m
    assert list(H.edges) == list(G.edges)


def test_from_buffer_accepts_array_and_validates():
    raw = array("I", [0, 1, 1, 2])
    G = pvt.graph.from_buffer(raw, 3)
    assert G.m == 2 and list(G.edges) == [(0, 1), (1, 2)]

    bad = array("I", [0, 5])
    with pytest.raises(ValueError):
        pvt.graph.from_buffer(bad.tobytes(), 2, validate=True)


def test_dense_file_gives_range_nodes(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n1 2\n")
    G = pvt.graph.from_file(path, n=3)
    assert isinstance(G.nodes, range)
    assert list(G.nodes) == [0, 1, 2]


def test_dense_file_rejects_out_of_range(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 9\n")
    with pytest.raises(ValueError):
        pvt.graph.from_file(path, n=3)


def test_map_mode_compresses_labels(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("10 20\n20 30\n")
    G = pvt.graph.from_file(path, labels="map")
    assert G.n == 3
    assert sorted(G.nodes) == [10, 20, 30]
    assert G.m == 2


def test_map_mode_n_mismatch(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n1 2\n")
    with pytest.raises(ValueError):
        pvt.graph.from_file(path, n=4, labels="map")


def test_from_file_matches_from_edge_list(tmp_path):
    edges = [(0, 1), (1, 2), (2, 0), (2, 3)]
    path = tmp_path / "edges.txt"
    path.write_text("\n".join(f"{u} {v}" for u, v in edges) + "\n")

    a = pvt.graph.from_edge_list(edges)
    b = pvt.graph.from_file(path, n=4)
    assert (a.n, a.m, set(a.edges)) == (b.n, b.m, set(b.edges))


def test_from_file_deduplicate(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n0 1\n1 2\n")
    assert pvt.graph.from_file(path).m == 3
    assert pvt.graph.from_file(path, deduplicate=True).m == 2


def test_from_file_gzip_and_comments(tmp_path):
    path = tmp_path / "edges.txt.gz"
    with gzip.open(path, "wt") as fh:
        fh.write("# comment\n0 1\n1 2\n2 0\n")
    G = pvt.graph.from_file(path)
    assert G.n == 3 and G.m == 3


def test_from_file_progress(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n1 2\n")
    seen = []
    pvt.graph.from_file(path, progress=lambda count, n_hint: seen.append(count))
    assert seen[-1] == 2


def test_from_file_empty_raises(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("# nothing\n")
    with pytest.raises(ValueError):
        pvt.graph.from_file(path)


def test_degrees_are_lazy():
    G = pvt.graph.from_edge_list([(0, 1), (1, 2)])
    assert G._degrees is None
    degrees = G.degrees
    assert list(degrees) == [1, 2, 1]
    assert G._degrees is degrees


def test_from_networkx_preserves_string_labels():
    nx_graph = nx.Graph()
    nx_graph.add_edge("a", "b")
    nx_graph.add_edge("b", "c")
    G = pvt.graph.from_networkx(nx_graph)
    assert G.n == 3
    assert sorted(G.nodes) == ["a", "b", "c"]
    assert list(G.edges) == [(0, 1), (1, 2)]
