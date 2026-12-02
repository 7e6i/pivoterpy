//! Shared Succinct Clique Tree engine.
//!
//! `count_global`, `count_vertex` and `count_edge` differ only in how a
//! finished SCT leaf is attributed. Everything else — graph setup, Rayon
//! dispatch, cancellation, accumulator merging and diagnostics — lives here,
//! so each resolution only supplies its leaf math and its output mapping.
//!
//! Diagnostics are enabled through the `PIVOTERPY_VERBOSE` environment variable
//! (see [`verbose_level`]) and are written to stderr, never stdout.

use fixedbitset::FixedBitSet;
use num_bigint::BigUint;
use num_traits::Zero;
use pyo3::prelude::*;
use rayon::prelude::*;
use std::collections::HashMap;
use std::hash::Hash;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{mpsc, Arc};
use std::time::{Duration, Instant};

use super::utils::{precompute_ncr, setup_graph, Csr};

/// Enables diagnostics on stderr.
///
/// - unset / `0` — silent (default)
/// - `1` — one line per stage, with timings and sizes
/// - `2` — level 1 plus a search progress line every couple of seconds
pub const VERBOSE_ENV: &str = "PIVOTERPY_VERBOSE";

/// How often level-2 progress is printed.
const PROGRESS_INTERVAL: Duration = Duration::from_secs(2);

/// How long the main thread waits between signal/progress polls. The GIL is
/// released while waiting so other Python threads keep running.
const WAIT_INTERVAL: Duration = Duration::from_millis(50);

/// How many SCT nodes run between cancellation checks.
const CANCEL_STRIDE: usize = 1024;

/// How many candidates run between cancellation checks inside one SCT node.
const INNER_CANCEL_STRIDE: usize = 256;

/// Read the diagnostics level for this call.
///
/// Called once per entry point, so the environment is not touched inside the
/// Rayon workers.
pub fn verbose_level() -> u8 {
    std::env::var(VERBOSE_ENV)
        .ok()
        .and_then(|v| v.trim().parse::<u8>().ok())
        .unwrap_or(0)
}

/// Combinations table, indexed as `ncr[n][r]`.
pub type Ncr = Vec<Vec<BigUint>>;

/// Pivot/hold history required to attribute a count to vertices or edges.
pub struct History {
    pub pv: Vec<usize>,
    pub hv: Vec<usize>,
}

/// A node of the Succinct Clique Tree.
///
/// Global counting leaves `history` as `None`, so the hot path never allocates
/// history vectors; vertex and edge counting carry `Some(..)`.
pub struct SctNode {
    pub label: FixedBitSet,
    pub p: usize,
    pub h: usize,
    pub history: Option<History>,
}

/// A thread-local accumulator that can be combined across roots.
pub trait Mergeable: Send {
    fn merge(&mut self, other: Self);
}

impl Mergeable for Vec<BigUint> {
    fn merge(&mut self, other: Self) {
        if self.len() < other.len() {
            self.resize(other.len(), BigUint::zero());
        }
        for (a, b) in self.iter_mut().zip(other) {
            *a += b;
        }
    }
}

impl<K: Eq + Hash + Send> Mergeable for HashMap<K, Vec<BigUint>> {
    fn merge(&mut self, other: Self) {
        for (key, counts) in other {
            let width = counts.len();
            let target = self
                .entry(key)
                .or_insert_with(|| vec![BigUint::zero(); width]);
            if target.len() < width {
                target.resize(width, BigUint::zero());
            }
            for (a, b) in target.iter_mut().zip(counts) {
                *a += b;
            }
        }
    }
}

/// The per-resolution differences, expressed in one place.
pub trait Resolution: Send + Sync + 'static {
    type Acc: Mergeable + Send + 'static;
    type Out;

    /// Smallest clique size this resolution can attribute to (edge needs k >= 2).
    const MIN_K: usize = 0;

    /// An empty accumulator sized for clique sizes `0..=max_k`.
    fn empty_acc(max_k: usize) -> Self::Acc;

    /// Seed node for the root `new_v`.
    fn root_node(&self, new_v: usize, label: FixedBitSet) -> SctNode;

    /// Attribute one finished SCT leaf to the accumulator.
    ///
    /// `k_lo..=k_hi` is the already-filtered range of clique sizes this leaf
    /// contributes to; `max_k` is the accumulator row width minus one.
    /// `history` is `None` for global counting and `Some(..)` otherwise.
    #[allow(clippy::too_many_arguments)]
    fn record_leaf(
        &self,
        history: Option<&History>,
        p: usize,
        h: usize,
        k_lo: usize,
        k_hi: usize,
        max_k: usize,
        ncr: &Ncr,
        acc: &mut Self::Acc,
    );

    /// Convert the merged accumulators into the public output.
    fn finish(acc: Self::Acc, valid_roots: &[usize]) -> Self::Out;
}

/// Truncate trailing zero counts; returns whether any nonzero count remains.
pub fn truncate_and_nonzero(counts: &mut Vec<BigUint>) -> bool {
    let mut actual_max = counts.len().saturating_sub(1);
    while actual_max > 0 && counts[actual_max].is_zero() {
        actual_max -= 1;
    }
    counts.truncate(actual_max + 1);
    counts.iter().any(|c| !c.is_zero())
}

/// A node in the forward (degeneracy) neighborhood mapped to a local bitset index.
fn build_local_nbhds(cands: &[u32], full: &Csr, cancel: &AtomicBool) -> Option<Vec<FixedBitSet>> {
    let mut local = vec![FixedBitSet::with_capacity(cands.len()); cands.len()];
    for (local_u, &global_u) in cands.iter().enumerate() {
        if local_u % INNER_CANCEL_STRIDE == 0 && cancel.load(Ordering::Relaxed) {
            return None;
        }
        for &global_w in full.neighbors(global_u as usize) {
            if let Ok(local_w) = cands.binary_search(&global_w) {
                local[local_u].insert(local_w);
            }
        }
    }
    Some(local)
}

/// Run one resolution to completion.
///
/// Prints diagnostics to stderr when `verbose >= 1`.
#[allow(clippy::too_many_arguments)]
pub fn run<R: Resolution>(
    py: Python<'_>,
    raw: &[u8],
    n: usize,
    procs: usize,
    min_k: usize,
    max_k: usize,
    verbose: u8,
    resolution: R,
    label: &'static str,
) -> PyResult<R::Out> {
    if verbose >= 1 {
        eprintln!(
            "[pivoter] rust {label} n={n} m={} procs={procs} min_k={min_k} max_k={max_k}",
            raw.len() / 8
        );
    }

    let t_setup = Instant::now();
    let (nbhds, valid_roots, effective_max_k, stats) =
        setup_graph(raw, n, min_k, max_k, &mut || py.check_signals())?;
    let setup_s = t_setup.elapsed().as_secs_f64();
    let v_prime = valid_roots.len();

    // Survivors are numbered in degeneracy-rank order, so the forward
    // neighborhood of `v` is the suffix of its sorted row with ids above `v`.
    let fwd_start: Vec<usize> = (0..v_prime)
        .map(|v| nbhds.neighbors(v).partition_point(|&u| (u as usize) <= v))
        .collect();
    let forward_len = |v: usize| nbhds.neighbors(v).len() - fwd_start[v];
    let max_p = (0..v_prime).map(forward_len).max().unwrap_or(0);

    if verbose >= 1 {
        eprintln!(
            "[pivoter] setup {:.1}s: csr {:.1}s degen {:.1}s prune {:.1}s build {:.1}s \
             | v'={v_prime} max_p={max_p} degeneracy={} effective_max_k={effective_max_k}",
            setup_s, stats.csr_s, stats.degen_s, stats.prune_s, stats.build_s, stats.degeneracy
        );
    }

    // Cost proxy for progress/ETA: root cost is superlinear in the forward
    // neighborhood size, so weight by c^2 instead of counting roots.
    let mut weights = vec![0u64; v_prime];
    let mut total_work: u64 = 0;
    for (v, weight) in weights.iter_mut().enumerate() {
        let c = forward_len(v) as u64;
        let w = c.saturating_mul(c).max(1);
        *weight = w;
        total_work = total_work.saturating_add(w);
    }

    let progress = Arc::new(Progress::default());
    let progress_worker = Arc::clone(&progress);
    let cancel = Arc::new(AtomicBool::new(false));
    let cancel_worker = Arc::clone(&cancel);
    let (tx, rx) = mpsc::channel();

    let search_start = Instant::now();
    let handle = std::thread::spawn(move || {
        let pool = rayon::ThreadPoolBuilder::new()
            .num_threads(procs)
            .build()
            .unwrap();

        let acc = pool.install(|| {
            let Some(ncr) = precompute_ncr(max_p, effective_max_k, &cancel_worker) else {
                return R::empty_acc(effective_max_k);
            };

            // Roots are numbered in degeneracy-rank order: low ids have the
            // largest forward neighborhoods, so ascending order starts the
            // expensive roots first and lets Rayon steal the rest.
            (0..v_prime)
                .into_par_iter()
                .map(|new_v| {
                    let mut acc = R::empty_acc(effective_max_k);
                    if cancel_worker.load(Ordering::Relaxed) {
                        return acc;
                    }

                    let row = nbhds.neighbors(new_v);
                    let cands = &row[fwd_start[new_v]..];
                    if 1 + cands.len() >= min_k {
                        let Some(local_nbhds) = build_local_nbhds(cands, &nbhds, &cancel_worker)
                        else {
                            return acc;
                        };
                        let mut label = FixedBitSet::with_capacity(cands.len());
                        label.insert_range(..);

                        branch(
                            &resolution,
                            resolution.root_node(new_v, label),
                            &cands,
                            &local_nbhds,
                            min_k,
                            effective_max_k,
                            &cancel_worker,
                            &ncr,
                            &mut acc,
                        );
                    }

                    progress_worker.roots_done.fetch_add(1, Ordering::Relaxed);
                    progress_worker
                        .work_done
                        .fetch_add(weights[new_v], Ordering::Relaxed);
                    acc
                })
                .fold(
                    || R::empty_acc(effective_max_k),
                    |mut acc, local| {
                        if !cancel_worker.load(Ordering::Relaxed) {
                            acc.merge(local);
                        }
                        acc
                    },
                )
                .reduce(
                    || R::empty_acc(effective_max_k),
                    |mut acc, local| {
                        if !cancel_worker.load(Ordering::Relaxed) {
                            acc.merge(local);
                        }
                        acc
                    },
                )
        });

        let _ = tx.send(acc);
    });

    let mut last_report = Instant::now();
    let acc = loop {
        match rx.try_recv() {
            Ok(acc) => break acc,
            Err(mpsc::TryRecvError::Empty) => {}
            Err(mpsc::TryRecvError::Disconnected) => {
                let _ = handle.join();
                return Err(pyo3::exceptions::PyRuntimeError::new_err(
                    "Rust worker thread crashed.",
                ));
            }
        }

        // Release the GIL while waiting so other Python threads can run. A
        // pending SIGINT is picked up by check_signals as soon as we reattach.
        py.detach(|| std::thread::sleep(WAIT_INTERVAL));

        if let Err(e) = py.check_signals() {
            cancel.store(true, Ordering::Relaxed);
            // Do not surface the interrupt until every worker has stopped, so
            // a retry cannot pile a second pool on top of this one.
            let _ = handle.join();
            return Err(e);
        }

        if verbose >= 2 && last_report.elapsed() >= PROGRESS_INTERVAL {
            report_progress(&progress, v_prime, total_work, search_start);
            last_report = Instant::now();
        }
    };

    // The worker sends its accumulator just before returning, so this join is
    // effectively immediate, but it guarantees the pool is gone.
    let _ = handle.join();
    let search_s = search_start.elapsed().as_secs_f64();

    if verbose >= 1 {
        eprintln!("[pivoter] search {} roots={v_prime}", fmt_secs(search_s));
    }

    let t_reduce = Instant::now();
    let out = R::finish(acc, &valid_roots);
    let reduce_s = t_reduce.elapsed().as_secs_f64();

    if verbose >= 1 {
        eprintln!(
            "[pivoter] reduce {reduce_s:.2}s | total {}",
            fmt_secs(setup_s + search_s + reduce_s)
        );
    }

    Ok(out)
}

#[derive(Default)]
struct Progress {
    roots_done: AtomicUsize,
    work_done: AtomicU64,
}

fn report_progress(progress: &Progress, total_roots: usize, total_work: u64, started: Instant) {
    let done = progress.roots_done.load(Ordering::Relaxed);
    let work = progress.work_done.load(Ordering::Relaxed);
    let elapsed = started.elapsed().as_secs_f64();

    let fraction = if total_work > 0 {
        (work as f64 / total_work as f64).min(1.0)
    } else {
        0.0
    };
    let rate = if elapsed > 0.0 {
        done as f64 / elapsed
    } else {
        0.0
    };
    let eta = if fraction > 0.0 {
        fmt_secs(elapsed * (1.0 - fraction) / fraction)
    } else {
        "?".to_string()
    };

    eprintln!(
        "[pivoter] search {:.1}% work ({}/{} roots) {} {:.1} roots/s eta ~{}",
        fraction * 100.0,
        done,
        total_roots,
        fmt_secs(elapsed),
        rate,
        eta
    );
}

fn fmt_secs(secs: f64) -> String {
    let total = secs.max(0.0).round() as u64;
    if total >= 3600 {
        format!("{}h{:02}m", total / 3600, (total % 3600) / 60)
    } else if total >= 60 {
        format!("{}m{:02}s", total / 60, total % 60)
    } else {
        format!("{total}s")
    }
}

/// Depth-first Succinct Clique Tree traversal shared by all resolutions.
#[allow(clippy::too_many_arguments)]
fn branch<R: Resolution>(
    resolution: &R,
    root: SctNode,
    cands: &[u32],
    local_nbhds: &[FixedBitSet],
    min_k: usize,
    max_k: usize,
    cancel: &AtomicBool,
    ncr: &Ncr,
    acc: &mut R::Acc,
) {
    let mut stack = vec![root];
    let mut iteration = 0usize;

    while let Some(node) = stack.pop() {
        iteration = iteration.wrapping_add(1);
        if iteration % CANCEL_STRIDE == 0 && cancel.load(Ordering::Relaxed) {
            return;
        }

        let SctNode {
            label,
            p,
            h,
            history,
        } = node;

        let size = label.count_ones(..);

        if size == 0 {
            let max_i = std::cmp::min(p, max_k.saturating_sub(h));
            let k_lo = std::cmp::max(min_k, h).max(R::MIN_K);
            let k_hi = std::cmp::min(max_k, h + max_i);
            if k_lo <= k_hi {
                resolution.record_leaf(
                    history.as_ref(),
                    p,
                    h,
                    k_lo,
                    k_hi,
                    max_k,
                    ncr,
                    acc,
                );
            }
            continue;
        }

        if h + p + size < min_k {
            continue;
        }

        let mut pivot = 0;
        let mut max_degree = 0;
        let mut visited = 0usize;
        for w in label.ones() {
            visited += 1;
            if visited % INNER_CANCEL_STRIDE == 0 && cancel.load(Ordering::Relaxed) {
                return;
            }
            let mut isect = label.clone();
            isect.intersect_with(&local_nbhds[w]);
            let deg = isect.count_ones(..);
            if deg >= max_degree {
                max_degree = deg;
                pivot = w;
                if max_degree == size - 1 {
                    break;
                }
            }
        }

        let mut p_label = label.clone();
        p_label.intersect_with(&local_nbhds[pivot]);

        let pivot_history = history.as_ref().map(|hist| {
            let mut pv = hist.pv.clone();
            pv.push(cands[pivot] as usize);
            History {
                pv,
                hv: hist.hv.clone(),
            }
        });
        stack.push(SctNode {
            label: p_label,
            p: p + 1,
            h,
            history: pivot_history,
        });

        if h + 1 <= max_k {
            let mut h_cands = label.clone();
            h_cands.difference_with(&local_nbhds[pivot]);
            h_cands.set(pivot, false);

            let mut excluded_holds = FixedBitSet::with_capacity(label.len());

            let mut visited = 0usize;
            for w in h_cands.ones() {
                visited += 1;
                if visited % INNER_CANCEL_STRIDE == 0 && cancel.load(Ordering::Relaxed) {
                    return;
                }
                let mut h_label = label.clone();
                h_label.intersect_with(&local_nbhds[w]);
                h_label.difference_with(&excluded_holds);

                let hold_history = history.as_ref().map(|hist| {
                    let mut hv = hist.hv.clone();
                    hv.push(cands[w] as usize);
                    History {
                        pv: hist.pv.clone(),
                        hv,
                    }
                });
                stack.push(SctNode {
                    label: h_label,
                    p,
                    h: h + 1,
                    history: hold_history,
                });
                excluded_holds.insert(w);
            }
        }
    }
}
