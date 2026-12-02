# tests/test_random_graph.py

"""Erdos-Renyi graph generation."""

import math

import pytest

import pivoterpy as pvt


def test_p_zero_gives_isolated_vertices():
    G = pvt.graph.erdos_renyi(5, 0, seed=1)
    assert G.n == 5
    assert G.m == 0
    assert G.nodes is None
    assert list(G.edges) == []
    assert pvt.pivoter(G).global_ec == 5


def test_p_one_gives_complete_graph():
    G = pvt.graph.erdos_renyi(5, 1, seed=1)
    assert G.n == 5
    assert G.m == 10
    assert G.nodes is None
    P = pvt.pivoter(G)
    assert P.global_counts == [1, 5, 10, 10, 5, 1]


def test_seed_is_reproducible():
    a = pvt.graph.erdos_renyi(100, 0.1, seed=42)
    b = pvt.graph.erdos_renyi(100, 0.1, seed=42)
    c = pvt.graph.erdos_renyi(100, 0.1, seed=43)
    assert a.edge_bytes() == b.edge_bytes()
    assert a.edge_bytes() != c.edge_bytes()


def test_edges_are_sorted_and_simple():
    G = pvt.graph.erdos_renyi(200, 0.05, seed=7)
    edges = list(G.edges)
    assert edges == sorted(edges)
    assert len(edges) == len(set(edges))
    assert all(0 <= u < v < G.n for u, v in edges)


def test_tiny_graphs():
    assert pvt.graph.erdos_renyi(0, 0.5, seed=0).n == 0
    assert pvt.graph.erdos_renyi(1, 0.5, seed=0).m == 0
    assert pvt.graph.erdos_renyi(2, 0.5, seed=0).m in (0, 1)


def test_large_sparse_graph():
    G = pvt.graph.erdos_renyi(100_000, 1e-9, seed=3)
    assert G.n == 100_000
    assert G.m < 100  # expected ~5, with a generous bound
    assert all(0 <= u < v < G.n for u, v in G.edges)


def test_validation():
    with pytest.raises(ValueError):
        pvt.graph.erdos_renyi(-1, 0.5)
    with pytest.raises(TypeError):
        pvt.graph.erdos_renyi(1.5, 0.5)
    for p in (-0.1, 1.1, math.nan, math.inf):
        with pytest.raises(ValueError):
            pvt.graph.erdos_renyi(10, p, seed=1)
    with pytest.raises(TypeError):
        pvt.graph.erdos_renyi(10, True, seed=1)
    with pytest.raises(TypeError):
        pvt.graph.erdos_renyi(10, "0.5", seed=1)
    with pytest.raises(TypeError):
        pvt.graph.erdos_renyi(10, 0.5, seed=1.5)
    with pytest.raises(TypeError):
        pvt.graph.erdos_renyi(10, 0.5, seed=True)
    with pytest.raises(ValueError):
        pvt.graph.erdos_renyi(10, 0.5, seed=-1)
    with pytest.raises(ValueError):
        pvt.graph.erdos_renyi(10, 0.5, seed=2**64)
