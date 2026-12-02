# tests/test_public_api.py

"""The public surface is Rust-only; the reference stays private."""

import inspect

import pivoterpy as pvt


def test_public_surface_is_rust_only():
    assert pvt.__all__ == [
        "pivoter",
        "PivoterResult",
        "graph",
        "algorithms",
    ]
    assert not hasattr(pvt, "reference")
    assert not hasattr(pvt, "load_result")
    assert "backend" not in inspect.signature(pvt.pivoter).parameters


def test_constructor_signatures_have_no_flags():
    edge_list = inspect.signature(pvt.graph.from_edge_list).parameters
    source = inspect.signature(pvt.graph.from_file).parameters
    buffered = inspect.signature(pvt.graph.from_buffer).parameters
    adjacency = inspect.signature(pvt.graph.from_adj_matrix).parameters
    assert "deduplicate" not in edge_list
    assert "deduplicate" not in source and "labels" not in source
    assert "dense" not in source
    assert "validate" not in buffered
    assert "n" in adjacency


def test_reference_is_private_but_importable_for_debugging():
    from pivoterpy import _reference

    assert hasattr(_reference, "ReferenceKernel")
    assert "pivoterpy._reference" not in pvt.__all__
