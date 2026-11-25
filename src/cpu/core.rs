//! The three public resolution entry points.
//!
//! All graph setup, scheduling, cancellation and merging live in
//! [`super::engine`]; each resolution here only supplies its leaf attribution
//! and its output mapping.

use fixedbitset::FixedBitSet;
use num_bigint::BigUint;
use num_traits::Zero;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::collections::HashMap;

use super::engine::{self, History, Ncr, Resolution, SctNode, truncate_and_nonzero};

#[inline]
fn normalize_edge(u: usize, v: usize) -> (usize, usize) {
    if u < v {
        (u, v)
    } else {
        (v, u)
    }
}

/// Global clique counts: one total per `k`.
pub struct Global;

impl Resolution for Global {
    type Acc = Vec<BigUint>;
    type Out = Vec<BigUint>;

    fn empty_acc(max_k: usize) -> Self::Acc {
        vec![BigUint::zero(); max_k + 1]
    }

    fn root_node(&self, _new_v: usize, label: FixedBitSet) -> SctNode {
        SctNode {
            label,
            p: 0,
            h: 1,
            history: None,
        }
    }

    fn record_leaf(
        &self,
        _history: Option<&History>,
        p: usize,
        h: usize,
        k_lo: usize,
        k_hi: usize,
        _max_k: usize,
        ncr: &Ncr,
        acc: &mut Self::Acc,
    ) {
        for k in k_lo..=k_hi {
            acc[k] += &ncr[p][k - h];
        }
    }

    fn finish(mut acc: Self::Acc, _valid_roots: &[usize]) -> Self::Out {
        truncate_and_nonzero(&mut acc);
        acc
    }
}

/// Per-vertex clique counts.
pub struct Vertex;

impl Resolution for Vertex {
    type Acc = HashMap<usize, Vec<BigUint>>;
    type Out = HashMap<usize, Vec<BigUint>>;

    fn empty_acc(_max_k: usize) -> Self::Acc {
        HashMap::new()
    }

    fn root_node(&self, new_v: usize, label: FixedBitSet) -> SctNode {
        SctNode {
            label,
            p: 0,
            h: 1,
            history: Some(History {
                pv: Vec::new(),
                hv: vec![new_v],
            }),
        }
    }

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
    ) {
        let Some(history) = history else { return };

        for k in k_lo..=k_hi {
            let i = k - h;
            let ncr_0 = &ncr[p][i];
            if ncr_0.is_zero() {
                continue;
            }

            for &v_hold in &history.hv {
                let target = acc
                    .entry(v_hold)
                    .or_insert_with(|| vec![BigUint::zero(); max_k + 1]);
                target[k] += ncr_0;
            }

            if i > 0 && p > 0 {
                let ncr_p = &ncr[p - 1][i - 1];
                if !ncr_p.is_zero() {
                    for &v_pivot in &history.pv {
                        let target = acc
                            .entry(v_pivot)
                            .or_insert_with(|| vec![BigUint::zero(); max_k + 1]);
                        target[k] += ncr_p;
                    }
                }
            }
        }
    }

    fn finish(acc: Self::Acc, valid_roots: &[usize]) -> Self::Out {
        let mut out = HashMap::new();
        for (new_id, mut counts) in acc {
            if truncate_and_nonzero(&mut counts) {
                out.insert(valid_roots[new_id], counts);
            }
        }
        out
    }
}

/// Per-edge clique counts.
pub struct Edge;

impl Resolution for Edge {
    type Acc = HashMap<(usize, usize), Vec<BigUint>>;
    type Out = HashMap<(usize, usize), Vec<BigUint>>;

    const MIN_K: usize = 2;

    fn empty_acc(_max_k: usize) -> Self::Acc {
        HashMap::new()
    }

    fn root_node(&self, new_v: usize, label: FixedBitSet) -> SctNode {
        SctNode {
            label,
            p: 0,
            h: 1,
            history: Some(History {
                pv: Vec::new(),
                hv: vec![new_v],
            }),
        }
    }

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
    ) {
        let Some(history) = history else { return };

        for k in k_lo..=k_hi {
            let i = k - h;
            let ncr_0 = &ncr[p][i];
            let ncr_1 = if p > 0 && i > 0 {
                &ncr[p - 1][i - 1]
            } else {
                &ncr[0][0]
            };
            let ncr_2 = if p > 1 && i > 1 {
                &ncr[p - 2][i - 2]
            } else {
                &ncr[0][0]
            };

            if !ncr_0.is_zero() && history.hv.len() >= 2 {
                for x in 0..history.hv.len() {
                    for y in (x + 1)..history.hv.len() {
                        let e = normalize_edge(history.hv[x], history.hv[y]);
                        let target = acc
                            .entry(e)
                            .or_insert_with(|| vec![BigUint::zero(); max_k + 1]);
                        target[k] += ncr_0;
                    }
                }
            }

            if !ncr_1.is_zero() && !history.hv.is_empty() && !history.pv.is_empty() {
                for &hold in &history.hv {
                    for &pivot in &history.pv {
                        let e = normalize_edge(hold, pivot);
                        let target = acc
                            .entry(e)
                            .or_insert_with(|| vec![BigUint::zero(); max_k + 1]);
                        target[k] += ncr_1;
                    }
                }
            }

            if !ncr_2.is_zero() && history.pv.len() >= 2 {
                for x in 0..history.pv.len() {
                    for y in (x + 1)..history.pv.len() {
                        let e = normalize_edge(history.pv[x], history.pv[y]);
                        let target = acc
                            .entry(e)
                            .or_insert_with(|| vec![BigUint::zero(); max_k + 1]);
                        target[k] += ncr_2;
                    }
                }
            }
        }
    }

    fn finish(acc: Self::Acc, valid_roots: &[usize]) -> Self::Out {
        let mut out = HashMap::new();
        for ((new_u, new_v), mut counts) in acc {
            let e = normalize_edge(valid_roots[new_u], valid_roots[new_v]);
            if truncate_and_nonzero(&mut counts) {
                out.insert(e, counts);
            }
        }
        out
    }
}

//  ██████  ██       ██████  ██████   █████  ██      
// ██       ██      ██    ██ ██   ██ ██   ██ ██      
// ██   ███ ██      ██    ██ ██████  ███████ ██      
// ██    ██ ██      ██    ██ ██   ██ ██   ██ ██      
//  ██████  ███████  ██████  ██████  ██   ██ ███████ 

#[pyfunction]
pub fn count_global(
    py: Python<'_>,
    edges: &Bound<'_, PyBytes>,
    n: usize,
    procs: usize,
    min_k: usize,
    max_k: usize,
) -> PyResult<Vec<BigUint>> {
    engine::run(
        py,
        edges.as_bytes(),
        n,
        procs,
        min_k,
        max_k,
        engine::verbose_level(),
        Global,
        "global",
    )
}

// ██    ██ ███████ ██████  ████████ ███████ ██   ██ 
// ██    ██ ██      ██   ██    ██    ██       ██ ██  
// ██    ██ █████   ██████     ██    █████     ███   
//  ██  ██  ██      ██   ██    ██    ██       ██ ██  
//   ████   ███████ ██   ██    ██    ███████ ██   ██ 

#[pyfunction]
pub fn count_vertex(
    py: Python<'_>,
    edges: &Bound<'_, PyBytes>,
    n: usize,
    procs: usize,
    min_k: usize,
    max_k: usize,
) -> PyResult<HashMap<usize, Vec<BigUint>>> {
    engine::run(
        py,
        edges.as_bytes(),
        n,
        procs,
        min_k,
        max_k,
        engine::verbose_level(),
        Vertex,
        "vertex",
    )
}

// ███████ ██████   ██████  ███████ 
// ██      ██   ██ ██       ██      
// █████   ██   ██ ██   ███ █████   
// ██      ██   ██ ██    ██ ██      
// ███████ ██████   ██████  ███████ 

#[pyfunction]
pub fn count_edge(
    py: Python<'_>,
    edges: &Bound<'_, PyBytes>,
    n: usize,
    procs: usize,
    min_k: usize,
    max_k: usize,
) -> PyResult<HashMap<(usize, usize), Vec<BigUint>>> {
    engine::run(
        py,
        edges.as_bytes(),
        n,
        procs,
        min_k,
        max_k,
        engine::verbose_level(),
        Edge,
        "edge",
    )
}
