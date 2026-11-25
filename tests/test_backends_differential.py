# tests/test_backends_differential.py

"""Differential tests: the Rust kernels must match the Python reference."""

import random

import pytest

import pivoterpy as pvt
from pivoterpy import _dispatch


def _edges(seed):
    """A small random graph with duplicates and self-loops mixed in."""
    rng = random.Random(seed)
    n = rng.randint(6, 8)
    edges = [
        (u, v)
        for u in range(n)
        for v in range(u + 1, n)
        if rng.random() < 0.45
    ]
    if not edges:
        edges = [(0, 1)]
    if rng.random() < 0.5:
        edges.append(edges[0])
    if rng.random() < 0.3:
        edges.append((edges[0][0], edges[0][0]))
    return edges


SEEDS = range(8)


def _later_neighbor_counts(G, order):
    nbhds = [set() for _ in range(G.n)]
    for u, v in G.edges:
        nbhds[u].add(v)
        nbhds[v].add(u)
    position = {v: i for i, v in enumerate(order)}
    return [sum(1 for w in nbhds[v] if position[w] > position[v]) for v in order]


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("resolution", ["global", "vertex", "edge"])
@pytest.mark.parametrize("bounds", [(None, None), (3, 3), (4, 5)])
def test_counting_parity(seed, resolution, bounds):
    G = pvt.graph.from_edge_list(_edges(seed))
    min_k, max_k = bounds
    if (min_k is not None and min_k > G.n) or (max_k is not None and max_k > G.n):
        pytest.skip("bounds exceed the compressed graph size")

    rust = pvt.pivoter(
        G, resolution=resolution, backend="rust", min_k=min_k, max_k=max_k
    )
    reference = pvt.pivoter(
        G, resolution=resolution, backend="python", min_k=min_k, max_k=max_k
    )

    assert rust.global_counts == reference.global_counts
    if resolution in ("vertex", "edge"):
        assert rust.vertex_counts == reference.vertex_counts
    if resolution == "edge":
        assert rust.edge_counts == reference.edge_counts


def test_counting_parity_with_isolated_vertices():
    G = pvt.graph.Graph([(0, 1), (1, 2)], n=5)
    rust = pvt.pivoter(G, backend="rust")
    reference = pvt.pivoter(G, backend="python")
    assert rust.global_counts == reference.global_counts == [1, 5, 2]


@pytest.mark.parametrize("seed", SEEDS)
def test_degree_parity(seed):
    G = pvt.graph.from_edge_list(_edges(seed))
    rust_impl, reference_impl = _dispatch.KERNELS["degrees"]
    assert list(rust_impl(G)) == list(reference_impl(G))


@pytest.mark.parametrize("seed", SEEDS)
def test_degeneracy_parity(seed):
    G = pvt.graph.from_edge_list(_edges(seed))
    rust_impl, reference_impl = _dispatch.KERNELS["degeneracy"]

    rust_order, rust_cores, rust_value = rust_impl(G)
    ref_order, ref_cores, ref_value = reference_impl(G)

    # The ordering itself is not unique across implementations; the core
    # numbers, the degeneracy, and the validity of the order are.
    assert rust_value == ref_value
    assert list(rust_cores) == list(ref_cores)
    assert sorted(rust_order) == list(range(G.n))
    assert sorted(ref_order) == list(range(G.n))


@pytest.mark.parametrize("seed", SEEDS)
def test_degeneracy_ordering_is_valid(seed):
    G = pvt.graph.from_edge_list(_edges(seed))
    rust_impl, reference_impl = _dispatch.KERNELS["degeneracy"]

    for order, cores, value in (rust_impl(G), reference_impl(G)):
        later = _later_neighbor_counts(G, order)
        assert max(later) == value
        assert all(count <= cores[v] for v, count in zip(order, later))


@pytest.mark.parametrize("seed", SEEDS)
def test_triangle_parity(seed):
    G = pvt.graph.from_edge_list(_edges(seed))
    rust_impl, reference_impl = _dispatch.KERNELS["triangles"]
    expected = reference_impl(G)
    assert rust_impl(G) == expected
    assert rust_impl(G, procs=2) == expected
    assert pvt.algorithms.triangles(G) == expected
    assert pvt.algorithms.triangles(G, procs=2) == expected


def test_triangle_kernel_matches_global_counts():
    G = pvt.graph.from_edge_list([(0, 1), (1, 2), (2, 0), (2, 3), (3, 0), (0, 4), (1, 4), (2, 4)])
    counts = pvt.pivoter(G, min_k=3, max_k=3, backend="rust").global_counts
    expected = counts[3] if len(counts) > 3 else 0
    assert pvt.algorithms.triangles(G, procs=2) == expected


def test_env_switches_algorithms_and_pivoter(monkeypatch):
    G = pvt.graph.from_edge_list(_edges(1))
    monkeypatch.setenv("PIVOTERPY_BACKEND", "python")

    _, reference_degrees = _dispatch.KERNELS["degrees"]
    assert list(pvt.algorithms.degrees(G)) == list(reference_degrees(G))
    assert pvt.pivoter(G).global_counts == pvt.pivoter(G, backend="python").global_counts


def test_explicit_backend_overrides_env(monkeypatch):
    G = pvt.graph.from_edge_list(_edges(2))
    monkeypatch.setenv("PIVOTERPY_BACKEND", "python")
    assert pvt.pivoter(G, backend="rust").global_counts == pvt.pivoter(
        G, backend="python"
    ).global_counts
