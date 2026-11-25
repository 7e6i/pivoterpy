# tests/test_api_parity.py

"""The public algorithms surface must stay in parity with the reference."""

import pytest

from pivoterpy import _dispatch
from pivoterpy import algorithms


def test_every_public_algorithm_has_a_kernel_or_alias():
    for name in algorithms.__all__:
        assert name in _dispatch.KERNELS or name in _dispatch.ALIASES, name


def test_aliases_point_at_real_kernels():
    for name, target in _dispatch.ALIASES.items():
        assert target in _dispatch.KERNELS, name
        assert name in algorithms.__all__, name


def test_every_kernel_is_public():
    assert set(_dispatch.KERNELS) <= set(algorithms.__all__)


def test_kernels_have_both_implementations():
    for name, (rust_impl, reference_impl) in _dispatch.KERNELS.items():
        assert callable(rust_impl), name
        assert callable(reference_impl), name


def test_rust_only_entries_are_documented_and_not_kernels():
    for name, reason in _dispatch.RUST_ONLY.items():
        assert isinstance(reason, str) and reason.strip(), name
        assert name not in _dispatch.KERNELS, name


def test_no_tier1_primitive_is_rust_only():
    # Tier 1 (degrees/degeneracy/triangles and anything derived from them) is
    # required on both sides; the allowlist is reserved for future Rust-only work.
    assert _dispatch.RUST_ONLY == {}


@pytest.mark.parametrize(
    "value, expected",
    [
        ("python", "python"),
        ("p", "python"),
        ("reference", "python"),
        ("ref", "python"),
        ("RUST", "rust"),
        ("r", "rust"),
    ],
)
def test_backend_aliases(value, expected):
    assert _dispatch.normalize_backend(value) == expected


def test_unknown_backend_raises():
    with pytest.raises(ValueError):
        _dispatch.normalize_backend("cuda")


def test_default_backend_follows_availability(monkeypatch):
    monkeypatch.delenv("PIVOTERPY_BACKEND", raising=False)
    expected = "rust" if _dispatch.rust_available() else "python"
    assert _dispatch.default_backend() == expected


def test_env_selects_reference(monkeypatch):
    monkeypatch.setenv("PIVOTERPY_BACKEND", "python")
    assert _dispatch.default_backend() == "python"
