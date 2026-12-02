//! Graph primitives exposed for reuse.
//!
//! These are the operations the clique counter already performs internally:
//! degrees, the degeneracy ordering with core numbers, and triangle counts.
//! Everything is computed from the same flat `u32` edge buffer that the
//! counting kernels use, so no extra representation is introduced.

use num_bigint::BigUint;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use rayon::prelude::*;

use super::utils::{build_adjacency, count_degrees, degeneracy_order, Csr};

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
    let (_, degrees) = count_degrees(raw.as_bytes(), n, &mut || py.check_signals())?;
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
    let (offsets, nbrs, degrees) =
        build_adjacency(raw.as_bytes(), n, &mut || py.check_signals())?;
    let (order, cores, degeneracy) =
        degeneracy_order(n, &offsets, &nbrs, &degrees, &mut || py.check_signals())?;

    let order: Vec<u32> = order.into_iter().map(|v| v as u32).collect();
    let cores: Vec<u32> = cores.into_iter().map(|v| v as u32).collect();

    Ok((pack_u32s(py, &order), pack_u32s(py, &cores), degeneracy))
}

/// Count the elements common to two sorted slices.
#[inline]
fn intersection_count(a: &[u32], b: &[u32]) -> u64 {
    let (mut i, mut j, mut count) = (0usize, 0usize, 0u64);
    while i < a.len() && j < b.len() {
        let (x, y) = (a[i], b[j]);
        if x < y {
            i += 1;
        } else if x > y {
            j += 1;
        } else {
            count += 1;
            i += 1;
            j += 1;
        }
    }
    count
}

/// Total number of triangles, counted directly instead of via the SCT.
///
/// Vertices are oriented by degeneracy rank: a triangle `a < b < c` is counted
/// exactly once, when processing `a` and intersecting the forward
/// neighborhoods of `a` and `b`. Rows stay sorted by vertex id, so the
/// intersection is a linear merge and no extra ordering pass is needed.
///
/// Parallel over the lowest vertex of each triangle. Partial counts are `u64`
/// (never more than `C(n, 2)` triangles touch one vertex) and are summed as
/// `u128` before being converted to `BigUint`.
#[pyfunction]
pub fn triangles(
    py: Python<'_>,
    raw: &Bound<'_, PyBytes>,
    n: usize,
    procs: usize,
) -> PyResult<BigUint> {
    let (offsets, nbrs, degrees) =
        build_adjacency(raw.as_bytes(), n, &mut || py.check_signals())?;
    let (order, _core_numbers, _degeneracy) =
        degeneracy_order(n, &offsets, &nbrs, &degrees, &mut || py.check_signals())?;

    let mut rank = vec![0u32; n];
    for (position, &v) in order.iter().enumerate() {
        rank[v] = position as u32;
    }

    // Forward-only CSR: one entry per undirected edge, rows still sorted by id.
    let mut forward_offsets = vec![0usize; n + 1];
    for u in 0..n {
        let mut count = 0;
        for &v in &nbrs[offsets[u]..offsets[u + 1]] {
            if rank[v as usize] > rank[u] {
                count += 1;
            }
        }
        forward_offsets[u + 1] = forward_offsets[u] + count;
    }

    let mut forward_nbrs = vec![0u32; forward_offsets[n]];
    let mut cursor = forward_offsets.clone();
    for u in 0..n {
        let rank_u = rank[u];
        for &v in &nbrs[offsets[u]..offsets[u + 1]] {
            if rank[v as usize] > rank_u {
                forward_nbrs[cursor[u]] = v;
                cursor[u] += 1;
            }
        }
    }

    // The full CSR is no longer needed; free it before the parallel count.
    drop(nbrs);
    drop(offsets);
    drop(degrees);
    drop(order);

    let forward = Csr {
        offsets: forward_offsets,
        nbrs: forward_nbrs,
    };

    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(procs.max(1))
        .build()
        .map_err(|err| pyo3::exceptions::PyRuntimeError::new_err(err.to_string()))?;

    let total: u128 = pool.install(|| {
        (0..n)
            .into_par_iter()
            .map(|u| {
                let fu = forward.neighbors(u);
                let mut local = 0u64;
                for &v in fu {
                    local += intersection_count(fu, forward.neighbors(v as usize));
                }
                local as u128
            })
            .sum()
    });

    Ok(BigUint::from(total))
}
