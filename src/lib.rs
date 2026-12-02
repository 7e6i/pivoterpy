//! The main PyO3 entry point for the Rust backend.
//!
//! This module exposes the high-performance clique counting functions
//! (global, vertex, and edge resolutions) to Python.

use pyo3::prelude::*;

mod cpu;
mod graph_build;

use cpu::{count_edge, count_global, count_vertex, degeneracy, degrees, triangles};
use graph_build::{
    build_from_adj, build_from_file, build_from_labels, build_from_nodes_edges, build_from_pairs,
    canonicalize_buffer, canonicalize_pairs, erdos_renyi,
};

/// Initializes the `pivoter_rust` Python module.
///
/// This function binds the counting kernels, the reusable primitives, and the
/// private graph-construction helpers used by `pivoterpy.graph`.
#[pymodule]
fn pivoter_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // CPU functions
    m.add_function(wrap_pyfunction!(count_global, m)?)?;
    m.add_function(wrap_pyfunction!(count_vertex, m)?)?;
    m.add_function(wrap_pyfunction!(count_edge, m)?)?;

    // Reusable primitives
    m.add_function(wrap_pyfunction!(degrees, m)?)?;
    m.add_function(wrap_pyfunction!(degeneracy, m)?)?;
    m.add_function(wrap_pyfunction!(triangles, m)?)?;

    // Graph construction (private helpers used by pivoterpy.graph)
    m.add_function(wrap_pyfunction!(build_from_file, m)?)?;
    m.add_function(wrap_pyfunction!(build_from_labels, m)?)?;
    m.add_function(wrap_pyfunction!(build_from_pairs, m)?)?;
    m.add_function(wrap_pyfunction!(build_from_adj, m)?)?;
    m.add_function(wrap_pyfunction!(build_from_nodes_edges, m)?)?;
    m.add_function(wrap_pyfunction!(erdos_renyi, m)?)?;
    m.add_function(wrap_pyfunction!(canonicalize_buffer, m)?)?;
    m.add_function(wrap_pyfunction!(canonicalize_pairs, m)?)?;

    Ok(())
}