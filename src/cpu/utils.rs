use num_bigint::BigUint;
use num_traits::{One, Zero};
use pyo3::exceptions::PyValueError;
use pyo3::PyResult;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

const INVALID: u32 = u32::MAX;

/// A cooperative cancellation checkpoint.
///
/// Long-running setup loops call this periodically. The caller decides what a
/// checkpoint does, so the same routines can poll Python signals on the main
/// thread or an atomic flag on a worker thread.
pub type Checkpoint<'a> = &'a mut dyn FnMut() -> PyResult<()>;

/// How many iterations run between checkpoint calls.
const CHECK_STRIDE: usize = 1 << 20;

/// How many rows/vertices run between checkpoint calls while precomputing or
/// building adjacency rows.
const SMALL_STRIDE: usize = 1 << 12;

/// Wall-clock breakdown of [`setup_graph`], used by the diagnostics output.
#[derive(Debug, Default, Clone, Copy)]
pub struct SetupStats {
    pub csr_s: f64,
    pub degen_s: f64,
    pub prune_s: f64,
    pub build_s: f64,
    pub degeneracy: usize,
}

/// Precomputes combinations (n choose r) up to `n` and `max_k` using Pascal's identity.
///
/// Returns a 2D table where `table[i][j]` equals `i` choose `j` as a `BigUint`,
/// preventing overflow during the combinatorial counting at the leaf nodes.
///
/// Returns `None` if `cancel` is observed before the table is complete.
pub fn precompute_ncr(n: usize, max_k: usize, cancel: &AtomicBool) -> Option<Vec<Vec<BigUint>>> {
    if cancel.load(Ordering::Relaxed) {
        return None;
    }
    let mut table = vec![vec![BigUint::zero(); max_k + 1]; n + 1];

    for i in 0..=n {
        if i % SMALL_STRIDE == 0 && cancel.load(Ordering::Relaxed) {
            return None;
        }
        table[i][0] = BigUint::one();
        for j in 1..=std::cmp::min(i, max_k) {
            if i == j {
                table[i][j] = BigUint::one();
            } else {
                let prev1 = table[i - 1][j - 1].clone();
                let prev2 = table[i - 1][j].clone();
                table[i][j] = prev1 + prev2;
            }
        }
    }
    Some(table)
}


// ███████ ███████ ████████ ██    ██ ██████  
// ██      ██         ██    ██    ██ ██   ██ 
// ███████ █████      ██    ██    ██ ██████  
//      ██ ██         ██    ██    ██ ██      
// ███████ ███████    ██     ██████  ██  

#[inline]
fn read_edge(raw: &[u8], i: usize) -> (u32, u32) {
    let pos = i * 8;
    let u = u32::from_ne_bytes(raw[pos..pos + 4].try_into().unwrap());
    let v = u32::from_ne_bytes(raw[pos + 4..pos + 8].try_into().unwrap());
    (u, v)
}

/// Validate the buffer shape and return the number of edges.
fn check_buffer(raw: &[u8], n: usize) -> PyResult<usize> {
    if n > u32::MAX as usize {
        return Err(PyValueError::new_err(
            "graph has too many vertices for the uint32 backend",
        ));
    }
    if raw.len() % 8 != 0 {
        return Err(PyValueError::new_err(
            "edge buffer length is not a multiple of 8 bytes",
        ));
    }
    Ok(raw.len() / 8)
}

/// A flat compressed-sparse-row adjacency structure.
///
/// `offsets` has `n + 1` entries and `nbrs` holds every neighbor exactly once,
/// so there is no per-vertex allocation and no capacity slack.
pub struct Csr {
    pub offsets: Vec<usize>,
    pub nbrs: Vec<u32>,
}

impl Csr {
    #[inline]
    pub fn neighbors(&self, v: usize) -> &[u32] {
        &self.nbrs[self.offsets[v]..self.offsets[v + 1]]
    }
}

/// Count degrees in one pass over the edge buffer.
///
/// Self-loops are skipped, matching the CSR builder, so `degrees` and the
/// adjacency structure always agree.
pub fn count_degrees(
    raw: &[u8],
    n: usize,
    check: Checkpoint<'_>,
) -> PyResult<(usize, Vec<u32>)> {
    let m = check_buffer(raw, n)?;
    let mut degrees = vec![0u32; n];
    for i in 0..m {
        if i % CHECK_STRIDE == 0 {
            check()?;
        }
        let (u, v) = read_edge(raw, i);
        let (u, v) = (u as usize, v as usize);
        if u >= n || v >= n {
            return Err(PyValueError::new_err(
                "edge endpoint is outside the node range",
            ));
        }
        if u == v {
            continue;
        }
        degrees[u] += 1;
        degrees[v] += 1;
    }
    Ok((m, degrees))
}

/// Build a full CSR adjacency from the raw edge buffer.
///
/// Returns `(offsets, nbrs, degrees)`. Rows are sorted ascending.
pub fn build_adjacency(
    raw: &[u8],
    n: usize,
    check: Checkpoint<'_>,
) -> PyResult<(Vec<usize>, Vec<u32>, Vec<u32>)> {
    let (m, degrees) = count_degrees(raw, n, &mut *check)?;

    let mut offsets = vec![0usize; n + 1];
    for v in 0..n {
        if v % CHECK_STRIDE == 0 {
            check()?;
        }
        offsets[v + 1] = offsets[v] + degrees[v] as usize;
    }

    let mut nbrs = vec![0u32; offsets[n]];
    let mut cursor = offsets.clone();
    for i in 0..m {
        if i % CHECK_STRIDE == 0 {
            check()?;
        }
        let (u, v) = read_edge(raw, i);
        let (u, v) = (u as usize, v as usize);
        if u == v {
            continue;
        }
        nbrs[cursor[u]] = v as u32;
        cursor[u] += 1;
        nbrs[cursor[v]] = u as u32;
        cursor[v] += 1;
    }

    for v in 0..n {
        if v % SMALL_STRIDE == 0 {
            check()?;
        }
        nbrs[offsets[v]..offsets[v + 1]].sort_unstable();
    }

    Ok((offsets, nbrs, degrees))
}

/// Batagelj-Zaversnik degeneracy ordering.
///
/// Returns `(ordering, core_numbers, degeneracy)`, where `ordering[p]` is the
/// vertex removed at position `p`. Core numbers match the running-maximum
/// definition used by NetworkX and by the Python reference implementation.
pub fn degeneracy_order(
    n: usize,
    offsets: &[usize],
    nbrs: &[u32],
    degrees: &[u32],
    check: Checkpoint<'_>,
) -> PyResult<(Vec<usize>, Vec<usize>, usize)> {
    let mut degrees = degrees.to_vec();

    let mut max_deg = 0;
    for &d in &degrees {
        if d as usize > max_deg {
            max_deg = d as usize;
        }
    }

    let mut bin = vec![0; max_deg + 1];
    for &d in &degrees {
        bin[d as usize] += 1;
    }

    let mut start = 0;
    for d in 0..=max_deg {
        let num = bin[d];
        bin[d] = start;
        start += num;
    }

    let mut vert = vec![0usize; n];
    let mut pos = vec![0usize; n];
    for v in 0..n {
        let d = degrees[v] as usize;
        let p = bin[d];
        vert[p] = v;
        pos[v] = p;
        bin[d] += 1;
    }

    for d in (1..=max_deg).rev() {
        bin[d] = bin[d - 1];
    }
    bin[0] = 0;

    let mut core_numbers = vec![0usize; n];
    let mut degeneracy = 0;

    for i in 0..n {
        if i % SMALL_STRIDE == 0 {
            check()?;
        }
        let v = vert[i];
        let v_deg = degrees[v];

        degeneracy = std::cmp::max(degeneracy, v_deg as usize);
        core_numbers[v] = degeneracy;

        for idx in offsets[v]..offsets[v + 1] {
            let u = nbrs[idx] as usize;
            if degrees[u] > degrees[v] {
                let u_deg = degrees[u] as usize;
                let u_pos = pos[u];
                let bin_start = bin[u_deg];

                let w = vert[bin_start];

                if u != w {
                    vert[u_pos] = w;
                    pos[w] = u_pos;
                    vert[bin_start] = u;
                    pos[u] = bin_start;
                }

                bin[u_deg] += 1;
                degrees[u] -= 1;
            }
        }
    }

    Ok((vert, core_numbers, degeneracy))
}

/// Prepares the graph for processing from a flat native-endian `u32` edge buffer.
///
/// The buffer contains interleaved ``(u, v)`` pairs. This function builds a CSR
/// adjacency structure, computes the Batagelj-Zaversnik degeneracy ordering,
/// prunes vertices that cannot participate in a clique of size `min_k`, and
/// relabels the survivors in degeneracy-rank order so a vertex's forward
/// neighborhood is a suffix of its sorted CSR row.
///
/// # Arguments
/// * `raw` - Flat native-endian `u32` pairs, ``[u0, v0, u1, v1, ...]``.
/// * `n` - The total number of vertices in the original graph.
/// * `min_k` - The minimum clique size to compute.
/// * `max_k` - The maximum clique size to compute.
///
/// # Returns
/// A tuple containing one CSR over the valid roots (whose forward neighborhoods
/// are the suffix of each sorted row), the mapping from new IDs back to original
/// roots, the effective `max_k`, and the phase timings.
pub fn setup_graph(
    raw: &[u8],
    n: usize,
    min_k: usize,
    max_k: usize,
    check: Checkpoint<'_>,
) -> PyResult<(Csr, Vec<usize>, usize, SetupStats)> {
    let m = check_buffer(raw, n)?;
    let mut stats = SetupStats::default();

    let phase = Instant::now();
    let (offsets, nbrs, degrees) = build_adjacency(raw, n, &mut *check)?;
    stats.csr_s = phase.elapsed().as_secs_f64();

    let phase = Instant::now();
    let (order, core_numbers, degeneracy) =
        degeneracy_order(n, &offsets, &nbrs, &degrees, &mut *check)?;
    let mut degen_ranks = vec![0usize; n];
    for (rank, &v) in order.iter().enumerate() {
        degen_ranks[v] = rank;
    }
    drop(order);
    stats.degen_s = phase.elapsed().as_secs_f64();
    stats.degeneracy = degeneracy;

    let phase = Instant::now();
    let effective_max_k = std::cmp::min(max_k, degeneracy + 1);
    let core_threshold = if min_k > 0 { min_k - 1 } else { 0 };

    // Survivors are relabeled in degeneracy-rank order. With that numbering a
    // vertex's forward (higher-rank) neighbors are exactly the larger ids in
    // its sorted row, so one CSR serves as both the full and the forward
    // neighborhood and no second adjacency copy is needed.
    let mut valid_roots = Vec::new();
    for v in 0..n {
        if v % CHECK_STRIDE == 0 {
            check()?;
        }
        if core_numbers[v] >= core_threshold {
            valid_roots.push(v);
        }
    }
    valid_roots.sort_unstable_by_key(|&v| degen_ranks[v]);

    let v_prime = valid_roots.len();
    let mut old_to_new = vec![INVALID; n];
    for (new_id, &old_v) in valid_roots.iter().enumerate() {
        if new_id % CHECK_STRIDE == 0 {
            check()?;
        }
        old_to_new[old_v] = new_id as u32;
    }

    stats.prune_s = phase.elapsed().as_secs_f64();
    let phase = Instant::now();

    // The original CSR is only needed for the degeneracy ordering. Free it
    // before rebuilding the final one so the two never coexist at peak.
    drop(nbrs);
    drop(offsets);
    drop(degrees);
    drop(core_numbers);
    drop(degen_ranks);

    // Two passes over the edge buffer build the final CSR: count, then fill.
    let mut new_offsets = vec![0usize; v_prime + 1];
    for i in 0..m {
        if i % CHECK_STRIDE == 0 {
            check()?;
        }
        let (u, v) = read_edge(raw, i);
        let (u, v) = (u as usize, v as usize);
        if u == v {
            continue;
        }
        let new_u = old_to_new[u];
        let new_v = old_to_new[v];
        if new_u != INVALID && new_v != INVALID {
            new_offsets[new_u as usize + 1] += 1;
            new_offsets[new_v as usize + 1] += 1;
        }
    }
    for v in 0..v_prime {
        new_offsets[v + 1] += new_offsets[v];
    }

    let mut new_nbrs = vec![0u32; new_offsets[v_prime]];
    let mut cursor = new_offsets.clone();
    for i in 0..m {
        if i % CHECK_STRIDE == 0 {
            check()?;
        }
        let (u, v) = read_edge(raw, i);
        let (u, v) = (u as usize, v as usize);
        if u == v {
            continue;
        }
        let new_u = old_to_new[u];
        let new_v = old_to_new[v];
        if new_u != INVALID && new_v != INVALID {
            new_nbrs[cursor[new_u as usize]] = new_v;
            cursor[new_u as usize] += 1;
            new_nbrs[cursor[new_v as usize]] = new_u;
            cursor[new_v as usize] += 1;
        }
    }

    // Ascending new-id order puts the forward neighborhood at the row's end.
    for v in 0..v_prime {
        if v % SMALL_STRIDE == 0 {
            check()?;
        }
        new_nbrs[new_offsets[v]..new_offsets[v + 1]].sort_unstable();
    }

    stats.build_s = phase.elapsed().as_secs_f64();
    Ok((
        Csr {
            offsets: new_offsets,
            nbrs: new_nbrs,
        },
        valid_roots,
        effective_max_k,
        stats,
    ))
}
