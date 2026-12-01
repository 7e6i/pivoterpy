# tests/test_global.py

import pytest
import networkx as nx
import pivoterpy as pvt
from math import comb


def _flat(edges):
    return [label for edge in edges for label in edge]


@pytest.fixture
def complete_graph():
    """Generates K_7 complete graph."""
    n = 7
    edges = [(i, j) for i in range(n) for j in range(i + 1, n)]
    counts = [comb(n, i) for i in range(n + 1)]
    return n, edges, counts


@pytest.fixture
def karate_graph():
    """Generates the Karate Club graph. Max clique size is 5."""
    edges = list(nx.karate_club_graph().edges())
    counts = [1, 34, 78, 45, 11, 2]
    return 34, edges, counts


# --- THE TESTS ---

def test_singleton():
    """Tests extreme contiguous ID compression and base trivial counts."""
    # Using 1e100 proves the Graph object successfully compresses massive ID gaps
    n, edges, counts = 2, [(0, int(1e100))], [1, 2, 1]
    G = pvt.graph.from_edge_list(_flat(edges))

    P = pvt.pivoter(G)
    assert P.global_counts == counts
    
    # Since N=2, this nested loop only runs 6 times. Perfectly fine.
    for i in range(n + 1):
        for j in range(i, n + 1):
            P = pvt.pivoter(G, min_k=i, max_k=j)
            assert P.global_counts == [0] * i + counts[i : j + 1]


def test_complete(complete_graph):
    """Tests a dense graph where every possible combination is a clique."""
    n, edges, counts = complete_graph
    G = pvt.graph.from_edge_list(_flat(edges))

    # 1. Default Run
    P = pvt.pivoter(G)
    assert P.global_counts == counts
    
    # 2. Test Min K only
    for i in range(n + 1):
        P = pvt.pivoter(G, min_k=i)
        assert P.global_counts == [0] * i + counts[i:]

    # 3. Test Max K only
    for i in range(n + 1):
        P = pvt.pivoter(G, max_k=i)
        assert P.global_counts == counts[: i + 1]


@pytest.mark.parametrize("min_k, max_k, expected", [
    # (min_k, max_k, expected_array)
    (None, None, [1, 34, 78, 45, 11, 2]),       # Default
    (4, None,    [0, 0, 0, 0, 11, 2]),          # Min prune
    (None, 3,    [1, 34, 78, 45]),              # Max prune
    (3, 4,       [0, 0, 0, 45, 11]),            # Targeted window
    (4, 4,       [0, 0, 0, 0, 11]),             # Exact order
    (6, 8,       [0, 0, 0, 0, 0, 0]),  # Above max clique (should zero-pad)
])
def test_karate_slices(karate_graph, min_k, max_k, expected):
    """
    Tests specific combinatorial slicing boundaries on a real-world sparse graph
    without doing 600+ redundant DFS runs.
    """
    _, edges, _ = karate_graph
    G = pvt.graph.from_edge_list(_flat(edges))

    P = pvt.pivoter(G, min_k=min_k, max_k=max_k)
    
    assert P.global_counts == expected


def test_global_max_k_3_skips_sct(monkeypatch):
    from pivoterpy import _backend

    def fail(*args, **kwargs):
        raise AssertionError("the SCT kernel must not run for global max_k=3")

    monkeypatch.setattr(_backend, "counts", fail)
    G = pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0])
    P = pvt.pivoter(G, max_k=3)
    assert P.global_counts == [1, 3, 3, 1]


def test_global_max_k_below_3_returns_trivial_counts():
    G = pvt.graph.from_edge_list([0, 1, 1, 2, 2, 0])
    assert pvt.pivoter(G, max_k=2).global_counts == [1, 3, 3]
    assert pvt.pivoter(G, max_k=1).global_counts == [1, 3]