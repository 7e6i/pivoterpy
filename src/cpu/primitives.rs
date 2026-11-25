//! Graph primitives exposed for reuse.
//!
//! These are the operations the clique counter already performs internally:
//! degrees, the degeneracy ordering with core numbers, and triangle counts.
//! Everything is computed from the same flat `u32` edge buffer that the
//! counting kernels use, so no extra representation is introduced.

use num_bigint::BigUint;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use super::core::count_global;
use super::utils::{build_adjacency, count_degrees, degeneracy_order};

/// Pack `u32` values as native-endian bytes so Python can wrap them in a
/// compact `array('I')` without building a list of Python ints.
fn pack_u32s<'py>(py: Python<'py>, values: &[u32]) -> Bound<'py, PyBytes> {
    let mut buf = Vec::with_capacity(values.len() * 4);
    for v in values {
        buf.extend_from_slice(&v.to_ne_bytes());
    }
    PyBytes::new(py, &buf)
}

/// Degree of every vertex, as native-endian `u32` bytes.
#[pyfunction]
pub fn degrees<'py>(
    py: Python<'py>,
    raw: &Bound<'_, PyBytes>,
    n: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    let (_, degrees) = count_degrees(raw.as_bytes(), n)?;
    Ok(pack_u32s(py, &degrees))
}

/// Degeneracy ordering and core numbers.
///
/// Returns `(ordering, core_numbers, degeneracy)`, with both arrays packed as
/// native-endian `u32` bytes.
#[pyfunction]
pub fn degeneracy<'py>(
    py: Python<'py>,
    raw: &Bound<'_, PyBytes>,
    n: usize,
) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyBytes>, usize)> {
    let (offsets, nbrs, degrees) = build_adjacency(raw.as_bytes(), n)?;
    let (order, cores, degeneracy) = degeneracy_order(n, &offsets, &nbrs, &degrees);

    let order: Vec<u32> = order.into_iter().map(|v| v as u32).collect();
    let cores: Vec<u32> = cores.into_iter().map(|v| v as u32).collect();

    Ok((pack_u32s(py, &order), pack_u32s(py, &cores), degeneracy))
}

/// Total number of triangles, via the global count restricted to `k = 3`.
#[pyfunction]
pub fn triangles(
    py: Python<'_>,
    raw: &Bound<'_, PyBytes>,
    n: usize,
    procs: usize,
) -> PyResult<BigUint> {
    let counts = count_global(py, raw, n, procs, 3, 3)?;
    Ok(counts.get(3).cloned().unwrap_or_default())
}
