# tests/test_graph_io.py

"""Constructors: bulk paths, label mapping and validation."""

import gzip
from array import array

import networkx as nx
import pytest

import pivoterpy as pvt


def _flat(edges):
    return [label for edge in edges for label in edge]


# ---------------------------------------------------------------- from_buffer


def test_from_buffer_roundtrip():
    G = pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0])
    H = pvt.graph.from_buffer(G.edge_bytes(), G.n)
    assert H.n == G.n
    assert H.m == G.m
    assert list(H.edges) == list(G.edges)


def test_from_buffer_accepts_array_and_always_validates():
    raw = array("I", [0, 1, 1, 2])
    G = pvt.graph.from_buffer(raw, 3)
    assert G.m == 2 and list(G.edges) == [(0, 1), (1, 2)]

    with pytest.raises(ValueError):
        pvt.graph.from_buffer(array("I", [0, 5]).tobytes(), 2)


def test_from_buffer_canonicalizes_orientation_loops_and_duplicates():
    raw = array("I", [1, 0, 0, 0, 1, 0, 0, 1]).tobytes()
    G = pvt.graph.from_buffer(raw, 2)
    assert G.m == 1
    assert list(G.edges) == [(0, 1)]


def test_graph_accepts_internal_pairs():
    G = pvt.graph.Graph([(1, 0), (0, 0), (0, 1), (1, 2)], 3)
    assert G.m == 2
    assert list(G.edges) == [(0, 1), (1, 2)]


def test_graph_rejects_node_length_mismatch():
    with pytest.raises(ValueError):
        pvt.graph.Graph([(0, 1)], 2, nodes=["a", "b", "c"])


# ------------------------------------------------------------- from_edge_list


def test_edge_list_maps_labels_in_first_seen_order():
    G = pvt.graph.from_edge_list(["b", "a", "a", "c", "b", "c"])
    assert G.n == 3
    assert G.m == 3
    assert G.nodes == {0: "b", 1: "a", 2: "c"}
    assert list(G.edges) == [(0, 1), (0, 2), (1, 2)]


def test_edge_list_drops_self_loops_and_duplicates():
    G = pvt.graph.from_edge_list([5, 5, 5, 7, 7, 5])
    assert G.n == 2
    assert G.m == 1
    assert list(G.edges) == [(0, 1)]


def test_edge_list_accepts_big_integer_labels():
    G = pvt.graph.from_edge_list([0, 10**100])
    assert G.n == 2
    assert G.nodes[1] == 10**100


def test_edge_list_n_must_cover_distinct_labels():
    G = pvt.graph.from_edge_list([0, 1, 1, 2], n=4)
    assert G.n == 4
    assert G.nodes == {0: 0, 1: 1, 2: 2}
    with pytest.raises(ValueError):
        pvt.graph.from_edge_list([0, 1, 1, 2], n=2)


def test_edge_list_rejects_odd_length():
    with pytest.raises(ValueError):
        pvt.graph.from_edge_list([0, 1, 2])


def test_edge_list_rejects_unhashable_labels():
    with pytest.raises(TypeError):
        pvt.graph.from_edge_list([["a"], ["b"]])


def test_edge_list_empty_requires_explicit_n():
    with pytest.raises(ValueError):
        pvt.graph.from_edge_list([])
    assert pvt.graph.from_edge_list([], n=0).n == 0
    empty = pvt.graph.from_edge_list([], n=100)
    assert empty.n == 100 and empty.m == 0 and empty.nodes == {}


def test_edge_list_accepts_generators():
    G = pvt.graph.from_edge_list(x for x in [0, 1, 1, 2, 2, 0])
    assert G.n == 3 and G.m == 3


def test_edge_pairs_maps_labels():
    G = pvt.graph.from_edge_pairs([("a", "b"), ("b", "c")], n=4)
    assert G.n == 4
    assert G.m == 2
    assert G.nodes == {0: "a", 1: "b", 2: "c"}
    assert list(G.edges) == [(0, 1), (1, 2)]


def test_edge_pairs_drops_self_loops_and_duplicates():
    G = pvt.graph.from_edge_pairs([(1, 1), (1, 2), (2, 1), (1, 2)])
    assert G.n == 2 and G.m == 1
    assert list(G.edges) == [(0, 1)]


def test_edge_pairs_rejects_malformed_edges():
    with pytest.raises(ValueError):
        pvt.graph.from_edge_pairs([(0, 1, 2)])
    with pytest.raises(ValueError):
        pvt.graph.from_edge_pairs([(0,)])
    with pytest.raises(TypeError):
        pvt.graph.from_edge_pairs([iter((0, 1))])


def test_flat_edge_list_still_treats_tuples_as_labels():
    G = pvt.graph.from_edge_list([("a", 1), ("b", 2)])
    assert G.n == 2
    assert G.m == 1
    assert G.nodes == {0: ("a", 1), 1: ("b", 2)}


# --------------------------------------------------------------- from_file


def test_file_n_override_adds_isolated_vertices(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n1 2\n")
    G = pvt.graph.from_file(path, n=5)
    assert G.n == 5
    assert G.m == 2
    assert G.nodes == {0: 0, 1: 1, 2: 2}
    assert pvt.pivoter(G).global_counts[:3] == [1, 5, 2]


def test_file_default_maps_labels(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("10 20\n20 30\n")
    G = pvt.graph.from_file(path)
    assert G.n == 3
    assert G.m == 2
    assert G.nodes == {0: 10, 1: 20, 2: 30}


def test_file_n_smaller_than_labels_raises(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n1 2\n")
    with pytest.raises(ValueError):
        pvt.graph.from_file(path, n=2)


def test_file_map_accepts_one_based_labels_with_n(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("1 2\n2 3\n")
    G = pvt.graph.from_file(path, n=3)
    assert G.n == 3
    assert sorted(G.nodes.values()) == [1, 2, 3]


def test_from_file_matches_edge_list(tmp_path):
    edges = [(0, 1), (1, 2), (2, 0), (2, 3)]
    path = tmp_path / "edges.txt"
    path.write_text("\n".join(f"{u} {v}" for u, v in edges) + "\n")

    a = pvt.graph.from_edge_list(_flat(edges))
    b = pvt.graph.from_file(path, n=4)
    assert (a.n, a.m, set(a.edges)) == (b.n, b.m, set(b.edges))


def test_file_vertex_results_use_internal_ids(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("10 20\n20 30\n10 30\n")
    G = pvt.graph.from_file(path)
    P = pvt.pivoter(G, resolution="vertex")
    assert sorted(P.vertex_counts) == [0, 1, 2]
    assert sorted(G.nodes[v] for v in P.vertex_counts) == [10, 20, 30]


def test_from_file_always_deduplicates(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n0 1\n1 2\n")
    assert pvt.graph.from_file(path).m == 2


def test_from_file_strict_errors_include_line(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1\n0 nope\n")
    with pytest.raises(ValueError, match="line 2"):
        pvt.graph.from_file(path)


def test_from_file_ignores_extra_fields(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0 1 0.5\n1 2 0.25\n")
    assert pvt.graph.from_file(path).m == 2


def test_from_file_custom_delimiter(tmp_path):
    path = tmp_path / "edges.txt"
    path.write_text("0,1\n1,2\n")
    G = pvt.graph.from_file(path, delimiter=",")
    assert G.n == 3 and G.m == 2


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


def test_from_file_empty_requires_n(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("# nothing\n")
    with pytest.raises(ValueError):
        pvt.graph.from_file(path)
    assert pvt.graph.from_file(path, n=0).n == 0
    empty = pvt.graph.from_file(path, n=100)
    assert empty.n == 100 and empty.m == 0
    assert empty.nodes == {}
    assert pvt.pivoter(empty).global_ec == 100


# ------------------------------------------------------------ adjacency matrix


def test_adj_matrix_uses_upper_triangle_truthiness():
    matrix = [
        [1, 1, 0],
        [1, 1, -2],  # lower triangle and diagonal are ignored
        [0, 1, 1],
    ]
    G = pvt.graph.from_adj_matrix(matrix)
    assert G.n == 3
    assert list(G.edges) == [(0, 1), (1, 2)]


def test_adj_matrix_epsilon_uses_absolute_value():
    matrix = [
        [0, 0.01, -1.0],
        [0.01, 0, 0.5],
        [-1.0, 0.5, 0],
    ]
    G = pvt.graph.from_adj_matrix(matrix, epsilon=0.1)
    assert list(G.edges) == [(0, 2), (1, 2)]


def test_adj_matrix_rejects_non_square():
    with pytest.raises(ValueError):
        pvt.graph.from_adj_matrix([[0, 1], [1, 0, 0]])


def test_empty_adj_matrix_accepts_n():
    G = pvt.graph.from_adj_matrix([], n=100)
    assert G.n == 100 and G.m == 0
    assert G.nodes is None
    P = pvt.pivoter(G)
    assert P.global_counts[:3] == [1, 100, 0]
    assert P.global_ec == 100


def test_adj_matrix_n_must_match_size():
    with pytest.raises(ValueError):
        pvt.graph.from_adj_matrix([[0, 1], [1, 0]], n=3)
    assert pvt.graph.from_adj_matrix([[0, 1], [1, 0]], n=2).n == 2


def test_empty_buffer_accepts_n():
    G = pvt.graph.from_buffer(b"", 100)
    assert G.n == 100 and G.m == 0
    assert G.nodes is None
    assert pvt.pivoter(G).global_ec == 100


def test_adj_matrix_rejects_bad_epsilon_and_values():
    with pytest.raises(ValueError):
        pvt.graph.from_adj_matrix([[0, 1], [1, 0]], epsilon=-1)
    with pytest.raises(ValueError):
        pvt.graph.from_adj_matrix([[0, float("nan")], [0, 0]], epsilon=0.0)
    with pytest.raises(ValueError):
        pvt.graph.from_adj_matrix([[0, "x"], [0, 0]], epsilon=0.0)


# ------------------------------------------------------------------ networkx


def test_from_networkx_preserves_string_labels():
    nx_graph = nx.Graph()
    nx_graph.add_edge("a", "b")
    nx_graph.add_edge("b", "c")
    G = pvt.graph.from_networkx(nx_graph)
    assert G.n == 3
    assert G.nodes == {0: "a", 1: "b", 2: "c"}
    assert list(G.edges) == [(0, 1), (1, 2)]


def test_from_networkx_rejects_directed_graphs():
    with pytest.raises(TypeError):
        pvt.graph.from_networkx(nx.DiGraph([(0, 1)]))


def test_from_networkx_keeps_isolated_nodes():
    nx_graph = nx.Graph()
    nx_graph.add_nodes_from(["a", "b", "c"])
    nx_graph.add_edge("a", "b")
    G = pvt.graph.from_networkx(nx_graph)
    assert G.n == 3 and G.m == 1
    assert G.nodes == {0: "a", 1: "b", 2: "c"}


# -------------------------------------------------------------------- metadata


def test_degrees_are_lazy():
    G = pvt.graph.from_edge_list([0, 1, 1, 2])
    assert G._degrees is None
    degrees = G.degrees
    assert list(degrees) == [1, 2, 1]
    assert G._degrees is degrees
