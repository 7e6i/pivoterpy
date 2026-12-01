# tests/test_reference_parity.py

"""Differential tests: the Rust kernels must match the private reference.

`pivoterpy._reference` is a developer oracle, not a public backend. These tests
are the only place that uses it.
"""

import random

import pytest

import pivoterpy as pvt
from pivoterpy import _backend
from pivoterpy._reference import primitives as reference_primitives
from pivoterpy._reference.counts import ReferenceKernel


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


def _flat(edges):
    return [label for edge in edges for label in edge]


def _normalize(counts):
    """Keep only nontrivial (k >= 3) counts; the solver injects k < 3."""

    def sparse(values):
        return {k: value for k, value in enumerate(values) if k >= 3 and value}

    if isinstance(counts, dict):
        return {
            key: nontrivial
            for key, values in counts.items()
            if (nontrivial := sparse(values))
        }
    return sparse(counts)


def _later_neighbor_counts(G, order):
    nbhds = [set() for _ in range(G.n)]
    for u, v in G.edges:
        nbhds[u].add(v)
        nbhds[v].add(u)
    position = {v: i for i, v in enumerate(order)}
    return [sum(1 for w in nbhds[v] if position[w] > position[v]) for v in order]


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("resolution", ["g", "v", "e"])
def test_counting_parity(seed, resolution):
    G = pvt.graph.from_edge_list(_flat(_edges(seed)))
    rust = _backend.counts(G, resolution, 1, 3, G.n)
    reference = ReferenceKernel(G, resolution, 3, G.n).execute()
    assert _normalize(rust) == _normalize(reference)


@pytest.mark.parametrize("seed", SEEDS)
def test_degree_parity(seed):
    G = pvt.graph.from_edge_list(_flat(_edges(seed)))
    assert list(_backend.degrees(G)) == list(reference_primitives.degrees(G))


@pytest.mark.parametrize("seed", SEEDS)
def test_degeneracy_parity(seed):
    G = pvt.graph.from_edge_list(_flat(_edges(seed)))

    rust_order, rust_cores, rust_value = _backend.degeneracy(G)
    ref_order, ref_cores, ref_value = reference_primitives.degeneracy(G)

    # The ordering itself is not unique across implementations; the core
    # numbers, the degeneracy, and the validity of the order are.
    assert rust_value == ref_value
    assert list(rust_cores) == list(ref_cores)
    assert sorted(rust_order) == list(range(G.n))
    assert sorted(ref_order) == list(range(G.n))


@pytest.mark.parametrize("seed", SEEDS)
def test_degeneracy_ordering_is_valid(seed):
    G = pvt.graph.from_edge_list(_flat(_edges(seed)))

    for order, cores, value in (_backend.degeneracy(G), reference_primitives.degeneracy(G)):
        later = _later_neighbor_counts(G, order)
        assert max(later) == value
        assert all(count <= cores[v] for v, count in zip(order, later))


@pytest.mark.parametrize("seed", SEEDS)
def test_triangle_parity(seed):
    G = pvt.graph.from_edge_list(_flat(_edges(seed)))
    expected = reference_primitives.triangles(G)
    assert _backend.triangles(G) == expected
    assert _backend.triangles(G, procs=2) == expected
    assert pvt.algorithms.triangles(G) == expected
    assert pvt.algorithms.triangles(G, procs=2) == expected


def test_triangle_kernel_matches_global_counts():
    G = pvt.graph.from_edge_list(_flat([(0, 1), (1, 2), (2, 0), (2, 3), (3, 0), (0, 4), (1, 4), (2, 4)]))
    counts = pvt.pivoter(G, min_k=3, max_k=3).global_counts
    expected = counts[3] if len(counts) > 3 else 0
    assert pvt.algorithms.triangles(G, procs=2) == expected
