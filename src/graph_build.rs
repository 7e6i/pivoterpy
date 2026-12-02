//! Graph construction: parsing, label compression, normalization and dedup.
//!
//! These helpers are implementation details of `pivoterpy.graph`; they are not
//! part of the public API. Every constructor returns the same canonical
//! artifact: a native-endian `u32` buffer of strictly increasing `(u, v)` pairs
//! with `u < v`, plus `n` and (optionally) the original labels.

use pyo3::exceptions::{PyOverflowError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyBytes, PyDict, PyList};

const READ_CHUNK: usize = 1 << 20;
const PROGRESS_EVERY: usize = 1_000_000;

fn invalid(msg: impl Into<String>) -> PyErr {
    PyValueError::new_err(msg.into())
}

fn check_n(n: usize) -> PyResult<()> {
    if n > u32::MAX as usize {
        return Err(PyOverflowError::new_err(
            "graph has too many vertices for the uint32 backend",
        ));
    }
    Ok(())
}

#[inline]
fn pack_key(key: u64) -> [u8; 8] {
    let mut out = [0u8; 8];
    out[..4].copy_from_slice(&((key >> 32) as u32).to_ne_bytes());
    out[4..].copy_from_slice(&((key & 0xFFFF_FFFF) as u32).to_ne_bytes());
    out
}

fn keys_to_bytes<'py>(py: Python<'py>, keys: &mut Vec<u64>) -> (Bound<'py, PyBytes>, usize) {
    keys.sort_unstable();
    keys.dedup();
    let mut buf = Vec::with_capacity(keys.len() * 8);
    for &key in keys.iter() {
        buf.extend_from_slice(&pack_key(key));
    }
    (PyBytes::new(py, &buf), keys.len())
}

fn labels_to_bytes<'py>(py: Python<'py>, labels: &[u64]) -> Bound<'py, PyBytes> {
    let mut buf = Vec::with_capacity(labels.len() * 8);
    for &label in labels {
        buf.extend_from_slice(&label.to_ne_bytes());
    }
    PyBytes::new(py, &buf)
}

#[inline]
fn normalized_key(u: u32, v: u32) -> Option<u64> {
    if u == v {
        return None;
    }
    let (lo, hi) = if u < v { (u, v) } else { (v, u) };
    Some(((lo as u64) << 32) | hi as u64)
}

// ███████ ██████   ██████  ███    ███     ██       █████  ██████  ███████ ██      ███████
// ██      ██   ██ ██    ██ ████  ████     ██      ██   ██ ██   ██ ██      ██      ██
// █████   ██████  ██    ██ ██ ████ ██     ██      ███████ ██████  █████   ██      ███████
// ██      ██   ██ ██    ██ ██  ██  ██     ██      ██   ██ ██   ██ ██      ██           ██
// ██      ██   ██  ██████  ██      ██     ███████ ██   ██ ██████  ███████ ███████ ███████

fn intern_py<'py>(
    map: &Bound<'py, PyDict>,
    nodes: &Bound<'py, PyList>,
    next_id: &mut u32,
    label: &Bound<'py, PyAny>,
    pos: usize,
) -> PyResult<u32> {
    if let Some(id) = map
        .get_item(label)
        .map_err(|err| PyTypeError::new_err(format!("label at position {pos}: {err}")))?
    {
        return id.extract::<u32>();
    }
    if *next_id == u32::MAX {
        return Err(PyOverflowError::new_err(
            "graph has too many vertices for the uint32 backend",
        ));
    }
    map.set_item(label, *next_id)
        .map_err(|err| PyTypeError::new_err(format!("label at position {pos}: {err}")))?;
    nodes.append(label)?;
    let id = *next_id;
    *next_id += 1;
    Ok(id)
}

fn finish_label_build<'py>(
    py: Python<'py>,
    n: Option<usize>,
    found: usize,
    mut keys: Vec<u64>,
    nodes: Bound<'py, PyList>,
) -> PyResult<(Bound<'py, PyBytes>, usize, Bound<'py, PyList>)> {
    let n_out = match n {
        Some(expected) => {
            check_n(expected)?;
            if expected < found {
                return Err(invalid(format!(
                    "n={expected} is smaller than the {found} distinct labels"
                )));
            }
            expected
        }
        None => {
            if found == 0 && keys.is_empty() {
                return Err(invalid(
                    "edge list is empty; pass n=0 to build an empty graph",
                ));
            }
            found
        }
    };
    let (raw, _) = keys_to_bytes(py, &mut keys);
    Ok((raw, n_out, nodes))
}

/// Build a graph from a flat iterable of hashable labels.
///
/// The iterable is consumed two labels at a time. Labels are compressed to
/// `0..n-1` in first-seen order; self-loops are dropped and duplicates removed.
#[pyfunction]
pub fn build_from_labels<'py>(
    py: Python<'py>,
    labels: &Bound<'py, PyAny>,
    n: Option<usize>,
) -> PyResult<(Bound<'py, PyBytes>, usize, Bound<'py, PyList>)> {
    let map = PyDict::new(py);
    let nodes = PyList::empty(py);
    let mut next_id = 0u32;
    let mut keys: Vec<u64> = Vec::new();
    let mut iter = labels.try_iter()?;
    let mut pos = 0usize;

    loop {
        let Some(u) = iter.next() else { break };
        let u = u?;
        let Some(v) = iter.next() else {
            return Err(invalid(format!(
                "edge list must contain an even number of labels; got an odd count at position {pos}"
            )));
        };
        let v = v?;

        let iu = intern_py(&map, &nodes, &mut next_id, &u, pos)?;
        let iv = intern_py(&map, &nodes, &mut next_id, &v, pos + 1)?;
        if let Some(key) = normalized_key(iu, iv) {
            keys.push(key);
        }
        pos += 2;
    }

    finish_label_build(py, n, next_id as usize, keys, nodes)
}

/// Build a graph from an iterable of `(u, v)` label pairs.
#[pyfunction]
pub fn build_from_pairs<'py>(
    py: Python<'py>,
    edges: &Bound<'py, PyAny>,
    n: Option<usize>,
) -> PyResult<(Bound<'py, PyBytes>, usize, Bound<'py, PyList>)> {
    let map = PyDict::new(py);
    let nodes = PyList::empty(py);
    let mut next_id = 0u32;
    let mut keys: Vec<u64> = Vec::new();

    for (index, edge) in edges.try_iter()?.enumerate() {
        let edge = edge?;
        let width = edge.len().map_err(|_| {
            PyTypeError::new_err(format!("edge {index} must be a two-element pair"))
        })?;
        if width != 2 {
            return Err(invalid(format!(
                "edge {index} must have exactly two endpoints, got {width}"
            )));
        }
        let u = edge
            .get_item(0)
            .map_err(|_| PyTypeError::new_err(format!("edge {index} must be indexable")))?;
        let v = edge
            .get_item(1)
            .map_err(|_| PyTypeError::new_err(format!("edge {index} must be indexable")))?;
        let iu = intern_py(&map, &nodes, &mut next_id, &u, index)?;
        let iv = intern_py(&map, &nodes, &mut next_id, &v, index)?;
        if let Some(key) = normalized_key(iu, iv) {
            keys.push(key);
        }
    }

    finish_label_build(py, n, next_id as usize, keys, nodes)
}

// ███████ ██ ██      ███████     ██████  ███████  █████  ██████
// ██      ██ ██      ██          ██   ██ ██      ██   ██ ██   ██
// █████   ██ ██      █████       ██████  █████   ███████ ██   ██
// ██      ██ ██      ██          ██   ██ ██      ██   ██ ██   ██
// ██      ██ ███████ ███████     ██   ██ ███████ ██   ██ ██████

fn trim_ascii(mut bytes: &[u8]) -> &[u8] {
    while let Some((first, rest)) = bytes.split_first() {
        if !first.is_ascii_whitespace() {
            break;
        }
        bytes = rest;
    }
    while let Some((last, rest)) = bytes.split_last() {
        if !last.is_ascii_whitespace() {
            break;
        }
        bytes = rest;
    }
    bytes
}

fn parse_u64(field: &[u8], line_no: usize, which: &str) -> PyResult<u64> {
    let text = std::str::from_utf8(field).map_err(|_| {
        invalid(format!(
            "line {line_no}: {which} endpoint is not valid UTF-8"
        ))
    })?;
    text.parse::<u64>().map_err(|_| {
        invalid(format!(
            "line {line_no}: {which} endpoint {text:?} is not a u64"
        ))
    })
}

fn first_two_fields<'a>(line: &'a [u8], delimiter: Option<&[u8]>) -> Option<(&'a [u8], &'a [u8])> {
    if let Some(delim) = delimiter {
        if delim.is_empty() {
            return None;
        }
        let first = line.windows(delim.len()).position(|w| w == delim)?;
        let rest_start = first + delim.len();
        let rest = &line[rest_start..];
        let second_end = rest
            .windows(delim.len())
            .position(|w| w == delim)
            .map(|pos| rest_start + pos)
            .unwrap_or(line.len());
        Some((&line[..first], &line[rest_start..second_end]))
    } else {
        let mut fields = line
            .split(|b| b.is_ascii_whitespace())
            .filter(|f| !f.is_empty());
        let first = fields.next()?;
        let second = fields.next()?;
        Some((first, second))
    }
}

struct FileBuilder {
    keys: Vec<u64>,
    map: std::collections::HashMap<u64, u32>,
    labels: Vec<u64>,
    line_no: usize,
    edges: usize,
}

impl FileBuilder {
    fn new() -> Self {
        Self {
            keys: Vec::new(),
            map: std::collections::HashMap::new(),
            labels: Vec::new(),
            line_no: 0,
            edges: 0,
        }
    }

    fn intern(&mut self, label: u64) -> PyResult<u32> {
        if let Some(&id) = self.map.get(&label) {
            return Ok(id);
        }
        let id = self.labels.len();
        check_n(id + 1)?;
        let id = id as u32;
        self.map.insert(label, id);
        self.labels.push(label);
        Ok(id)
    }

    fn add(&mut self, u: u64, v: u64, line_no: usize) -> PyResult<()> {
        self.line_no = line_no;
        let iu = self.intern(u)?;
        let iv = self.intern(v)?;
        if let Some(key) = normalized_key(iu, iv) {
            self.keys.push(key);
        }
        self.edges += 1;
        Ok(())
    }
}

/// Build a graph from an open binary reader (plain or gzip).
///
/// Labels are `u64` and are compressed to internal ids in first-seen order.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn build_from_file<'py>(
    py: Python<'py>,
    reader: &Bound<'py, PyAny>,
    n: Option<usize>,
    delimiter: Option<Bound<'py, PyBytes>>,
    comments: Option<Bound<'py, PyBytes>>,
    progress: Option<Bound<'py, PyAny>>,
) -> PyResult<(Bound<'py, PyBytes>, usize, Bound<'py, PyBytes>)> {
    if let Some(expected) = n {
        check_n(expected)?;
    }
    let delimiter = delimiter.as_ref().map(|b| b.as_bytes());
    let comments = comments.as_ref().map(|b| b.as_bytes());
    let read = reader.getattr("read")?;
    let mut builder = FileBuilder::new();
    let mut pending: Vec<u8> = Vec::new();
    let mut next_progress = PROGRESS_EVERY;

    loop {
        let chunk = read.call1((READ_CHUNK,))?;
        if chunk.is_none() {
            return Err(PyTypeError::new_err("edge file reader returned None"));
        }
        let chunk = chunk.cast::<PyBytes>()?;
        let bytes = chunk.as_bytes();
        if bytes.is_empty() {
            break;
        }
        pending.extend_from_slice(bytes);

        let mut start = 0usize;
        while let Some(rel) = pending[start..].iter().position(|&b| b == b'\n') {
            let end = start + rel;
            let line = &pending[start..end];
            builder.line_no += 1;
            process_line(line, &mut builder, delimiter, comments)?;
            start = end + 1;
            if let Some(cb) = progress.as_ref() {
                if builder.edges >= next_progress {
                    cb.call1((builder.edges, n.unwrap_or(0)))?;
                    next_progress += PROGRESS_EVERY;
                }
            }
        }
        pending.drain(..start);
    }

    if !pending.is_empty() {
        builder.line_no += 1;
        let line = pending.clone();
        process_line(&line, &mut builder, delimiter, comments)?;
    }

    let found = builder.labels.len();
    let n_out = match n {
        Some(expected) => {
            if expected < found {
                return Err(invalid(format!(
                    "n={expected} is smaller than the {found} distinct labels in the file"
                )));
            }
            expected
        }
        None => {
            if found == 0 && builder.keys.is_empty() {
                return Err(invalid(
                    "no valid edges found; pass n to build an empty graph",
                ));
            }
            found
        }
    };

    if let Some(cb) = progress.as_ref() {
        cb.call1((builder.edges, n.unwrap_or(0)))?;
    }

    let labels = labels_to_bytes(py, &builder.labels);
    let (raw, _) = keys_to_bytes(py, &mut builder.keys);
    Ok((raw, n_out, labels))
}

fn process_line(
    line: &[u8],
    builder: &mut FileBuilder,
    delimiter: Option<&[u8]>,
    comments: Option<&[u8]>,
) -> PyResult<()> {
    let line = trim_ascii(line);
    if line.is_empty() {
        return Ok(());
    }
    if let Some(prefix) = comments {
        if !prefix.is_empty() && line.starts_with(prefix) {
            return Ok(());
        }
    }
    let Some((first, second)) = first_two_fields(line, delimiter) else {
        return Err(invalid(format!(
            "line {}: expected two fields, found fewer",
            builder.line_no
        )));
    };
    let first = trim_ascii(first);
    let second = trim_ascii(second);
    if first.is_empty() || second.is_empty() {
        return Err(invalid(format!(
            "line {}: expected two non-empty fields",
            builder.line_no
        )));
    }
    let u = parse_u64(first, builder.line_no, "first")?;
    let v = parse_u64(second, builder.line_no, "second")?;
    builder.add(u, v, builder.line_no)
}

// ███████ ██    ██ ███    ███ ███    ███ ███████ ████████ ██████  ██    ██
// ██      ██    ██ ████  ████ ████  ████ ██         ██    ██   ██  ██  ██
// ███████ ██    ██ ██ ████ ██ ██ ████ ██ █████      ██    ██████    ████
//      ██ ██    ██ ██  ██  ██ ██  ██  ██ ██         ██    ██   ██    ██
// ███████  ██████  ██      ██ ██      ██ ███████    ██    ██   ██    ██

/// Build the upper triangle of a square adjacency matrix.
///
/// With `epsilon = None` a cell is an edge when it is truthy. With an epsilon,
/// a cell is an edge when `abs(value) > epsilon`; non-finite values are rejected.
/// An empty matrix with `n` supplied produces an empty graph with `n` vertices.
#[pyfunction]
pub fn build_from_adj<'py>(
    py: Python<'py>,
    matrix: &Bound<'py, PyAny>,
    epsilon: Option<f64>,
    n: Option<usize>,
) -> PyResult<(Bound<'py, PyBytes>, usize)> {
    if let Some(eps) = epsilon {
        if !eps.is_finite() || eps < 0.0 {
            return Err(invalid("epsilon must be a finite value >= 0"));
        }
    }
    let matrix_n = matrix.len()?;
    check_n(matrix_n)?;
    let n = match n {
        Some(expected) => {
            check_n(expected)?;
            if matrix_n != 0 && expected != matrix_n {
                return Err(invalid(format!(
                    "n={expected} does not match the {matrix_n}x{matrix_n} adjacency matrix"
                )));
            }
            if matrix_n == 0 {
                expected
            } else {
                matrix_n
            }
        }
        None => matrix_n,
    };
    if matrix_n == 0 {
        return Ok((PyBytes::new(py, &[]), n));
    }
    let mut buf = Vec::new();
    for i in 0..matrix_n {
        let row = matrix.get_item(i)?;
        let width = row.len()?;
        if width != matrix_n {
            return Err(invalid(format!(
                "adjacency matrix must be square: row {i} has length {width}, expected {matrix_n}"
            )));
        }
        for j in (i + 1)..matrix_n {
            let value = row.get_item(j)?;
            let is_edge = match epsilon {
                None => value.is_truthy()?,
                Some(eps) => {
                    let x: f64 = value.extract().map_err(|_| {
                        invalid(format!("adjacency matrix cell ({i}, {j}) is not numeric"))
                    })?;
                    if !x.is_finite() {
                        return Err(invalid(format!(
                            "adjacency matrix cell ({i}, {j}) is not finite"
                        )));
                    }
                    x.abs() > eps
                }
            };
            if is_edge {
                buf.extend_from_slice(&(i as u32).to_ne_bytes());
                buf.extend_from_slice(&(j as u32).to_ne_bytes());
            }
        }
    }
    Ok((PyBytes::new(py, &buf), n))
}

// ███    ██ ███████ ████████ ██     ██  ██████  ██████  ██   ██
// ████   ██ ██         ██    ██     ██ ██    ██ ██   ██  ██ ██
// ██ ██  ██ █████      ██    ██  █  ██ ██    ██ ██████    ███
// ██  ██ ██ ██         ██    ██ ███ ██ ██    ██ ██   ██  ██ ██
// ██   ████ ███████    ██     ███ ███   ██████  ██   ██ ██   ██

/// Build a graph from a NetworkX-style node iterable and edge iterable.
#[pyfunction]
pub fn build_from_nodes_edges<'py>(
    py: Python<'py>,
    nodes: &Bound<'py, PyAny>,
    edges: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyBytes>, usize, Bound<'py, PyList>)> {
    let map = PyDict::new(py);
    let node_list = PyList::empty(py);
    let mut next_id = 0u32;
    for (pos, node) in nodes.try_iter()?.enumerate() {
        let node = node?;
        intern_py(&map, &node_list, &mut next_id, &node, pos)?;
    }

    let mut keys: Vec<u64> = Vec::new();
    for edge in edges.try_iter()? {
        let edge = edge?;
        let u = edge
            .get_item(0)
            .map_err(|_| PyTypeError::new_err("each edge must be a pair (u, v)"))?;
        let v = edge
            .get_item(1)
            .map_err(|_| PyTypeError::new_err("each edge must be a pair (u, v)"))?;
        let iu = map
            .get_item(&u)?
            .ok_or_else(|| invalid("edge endpoint is not in the node list"))?
            .extract::<u32>()?;
        let iv = map
            .get_item(&v)?
            .ok_or_else(|| invalid("edge endpoint is not in the node list"))?
            .extract::<u32>()?;
        if let Some(key) = normalized_key(iu, iv) {
            keys.push(key);
        }
    }

    let (raw, _) = keys_to_bytes(py, &mut keys);
    Ok((raw, next_id as usize, node_list))
}

// ██████  ██    ██ ███████ ███████ ███████ ██████
// ██   ██ ██    ██ ██      ██      ██      ██   ██
// ██████  ██    ██ █████   █████   █████   ██████
// ██   ██ ██    ██ ██      ██      ██      ██   ██
// ██████   ██████  ███████ ██      ███████ ██   ██

/// Canonicalize a flat `u32` pair buffer: bounds-check, normalize, dedup.
///
/// Already canonical input is returned as-is (zero copy). Anything else is
/// rebuilt into a sorted, duplicate-free buffer.
#[pyfunction]
pub fn canonicalize_buffer<'py>(
    py: Python<'py>,
    raw: &Bound<'py, PyBytes>,
    n: usize,
) -> PyResult<(Bound<'py, PyBytes>, usize)> {
    check_n(n)?;
    let bytes = raw.as_bytes();
    if bytes.len() % 8 != 0 {
        return Err(invalid("edge buffer length is not a multiple of 8 bytes"));
    }
    let count = bytes.len() / 8;
    let mut keys = Vec::with_capacity(count);
    let mut canonical = true;
    let mut previous: Option<u64> = None;

    for i in 0..count {
        let pos = i * 8;
        let u = u32::from_ne_bytes(bytes[pos..pos + 4].try_into().unwrap());
        let v = u32::from_ne_bytes(bytes[pos + 4..pos + 8].try_into().unwrap());
        if u as usize >= n || v as usize >= n {
            return Err(invalid(format!(
                "edge {i} has an endpoint outside the node range 0..{n}"
            )));
        }
        if u == v {
            canonical = false;
            continue;
        }
        if u > v {
            canonical = false;
        }
        let key = normalized_key(u, v).unwrap();
        if previous.is_some_and(|prev| key <= prev) {
            canonical = false;
        }
        previous = Some(key);
        keys.push(key);
    }

    if canonical && keys.len() == count {
        return Ok((raw.clone(), count));
    }
    let (out, m) = keys_to_bytes(py, &mut keys);
    Ok((out, m))
}

/// Canonicalize an iterable of `(u, v)` internal-id pairs.
#[pyfunction]
pub fn canonicalize_pairs<'py>(
    py: Python<'py>,
    edges: &Bound<'py, PyAny>,
    n: usize,
) -> PyResult<(Bound<'py, PyBytes>, usize)> {
    check_n(n)?;
    let mut keys: Vec<u64> = Vec::new();
    for (i, edge) in edges.try_iter()?.enumerate() {
        let edge = edge?;
        let u = edge
            .get_item(0)
            .map_err(|_| PyTypeError::new_err(format!("edge {i} is not a (u, v) pair")))?
            .extract::<usize>()
            .map_err(|_| PyTypeError::new_err(format!("edge {i}: endpoints must be integers")))?;
        let v = edge
            .get_item(1)
            .map_err(|_| PyTypeError::new_err(format!("edge {i} is not a (u, v) pair")))?
            .extract::<usize>()
            .map_err(|_| PyTypeError::new_err(format!("edge {i}: endpoints must be integers")))?;
        if u >= n || v >= n {
            return Err(invalid(format!(
                "edge {i} has an endpoint outside the node range 0..{n}"
            )));
        }
        if let Some(key) = normalized_key(u as u32, v as u32) {
            keys.push(key);
        }
    }
    let (raw, m) = keys_to_bytes(py, &mut keys);
    Ok((raw, m))
}

/// Small deterministic PRNG for graph generation.
///
/// SplitMix64 is more than enough for Bernoulli edge samples and keeps the
/// generated graph reproducible without adding another dependency.
struct SplitMix64 {
    state: u64,
}

impl SplitMix64 {
    fn new(seed: u64) -> Self {
        Self { state: seed }
    }

    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    /// Uniform in [0, 1).
    fn next_f64(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 * (1.0 / 9_007_199_254_740_992.0)
    }
}

fn push_edge(buf: &mut Vec<u8>, u: u32, v: u32) {
    buf.extend_from_slice(&u.to_ne_bytes());
    buf.extend_from_slice(&v.to_ne_bytes());
}

/// Generate an Erdos-Renyi G(n, p) graph.
///
/// Edges are sampled by geometric skipping over the `n(n-1)/2` possible pairs,
/// so sparse graphs are generated in O(n + m) rather than O(n^2). The output is
/// sorted and duplicate-free.
#[pyfunction]
pub fn erdos_renyi<'py>(
    py: Python<'py>,
    n: usize,
    p: f64,
    seed: u64,
) -> PyResult<(Bound<'py, PyBytes>, usize)> {
    check_n(n)?;
    if !p.is_finite() || !(0.0..=1.0).contains(&p) {
        return Err(invalid("p must be a finite probability in [0, 1]"));
    }

    let mut buf = Vec::new();
    if n > 1 && p > 0.0 {
        if p >= 1.0 {
            for u in 0..n {
                for v in (u + 1)..n {
                    push_edge(&mut buf, u as u32, v as u32);
                }
            }
        } else {
            let mut rng = SplitMix64::new(seed);
            let total = (n as u128) * ((n - 1) as u128) / 2;
            let log_miss = (1.0 - p).ln();
            let mut index: u128 = 0;
            let mut row_start: u128 = 0;
            let mut row_vertex: u32 = 0;
            let mut row_len: u128 = (n - 1) as u128;

            while index < total {
                // Number of non-edges before the next edge. next_f64 is in
                // [0, 1); 1 - u is in (0, 1], so ln is finite.
                let gap = ((1.0 - rng.next_f64()).ln() / log_miss).floor();
                let gap = if gap.is_finite() { gap as u128 } else { total };
                if gap >= total - index {
                    break;
                }
                index += gap;

                while index >= row_start + row_len {
                    row_start += row_len;
                    row_vertex += 1;
                    row_len -= 1;
                }
                let v = row_vertex + 1 + (index - row_start) as u32;
                push_edge(&mut buf, row_vertex, v);
                index += 1;
            }
        }
    }

    Ok((PyBytes::new(py, &buf), n))
}
