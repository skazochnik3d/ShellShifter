//! Packing preparation for ShellShifter: plain C ABI, called through ctypes.
//! The caller owns every buffer. A panic never crosses into Maya: it becomes status 1.
use std::collections::{HashMap, HashSet};
use std::hash::{BuildHasherDefault, Hasher};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::slice::{from_raw_parts, from_raw_parts_mut};
use std::sync::{Mutex, OnceLock};

const FAILED: i32 = 1;
const NOT_FINITE: i32 = 2;

type P = [f64; 2];
type Tri = [P; 3];

#[derive(Default)]
struct Fx(u64);
impl Hasher for Fx {
    fn finish(&self) -> u64 { self.0 ^ (self.0 >> 29) }
    fn write(&mut self, bytes: &[u8]) { for &b in bytes { self.write_u64(b as u64) } }
    fn write_u64(&mut self, v: u64) { self.0 = (self.0.rotate_left(5) ^ v).wrapping_mul(0x517c_c1b7_2722_0a95) }
    fn write_i64(&mut self, v: i64) { self.write_u64(v as u64) }
    fn write_usize(&mut self, v: usize) { self.write_u64(v as u64) }
}
type Build = BuildHasherDefault<Fx>;

fn guard(work: impl FnOnce() -> i32) -> i32 {
    catch_unwind(AssertUnwindSafe(work)).unwrap_or(FAILED)
}

/// Run jobs on `threads` threads, taking them in the given order.
fn parallel<J: Send>(jobs: Vec<J>, threads: usize, work: impl Fn(J) + Sync) {
    let queue = Mutex::new(jobs.into_iter());
    let next = || queue.lock().unwrap().next();
    std::thread::scope(|scope| {
        for _ in 0..threads.max(1) {
            scope.spawn(|| while let Some(job) = next() { work(job) });
        }
    });
}

/// Triangles of one mesh grouped by UV shell, shells in order of first appearance.
/// `shells_out` and `offsets_out` hold up to `faces` and `faces + 1` values.
#[no_mangle]
pub unsafe extern "C" fn ss_triangles(
    faces: usize, uv_counts: *const i32, uv_ids: *const i32, uv_len: usize,
    vertex_counts: *const i32, vertex_ids: *const i32, vertex_len: usize,
    tri_counts: *const i32, tri_vertices: *const i32, tri_len: usize,
    points: *const P, shell_ids: *const i32, point_len: usize,
    out: *mut Tri, shells_out: *mut i32, offsets_out: *mut i64, shell_count: *mut i64,
) -> i32 {
    guard(|| {
        let uv_counts = from_raw_parts(uv_counts, faces);
        let uv_ids = from_raw_parts(uv_ids, uv_len);
        let vertex_counts = from_raw_parts(vertex_counts, faces);
        let vertex_ids = from_raw_parts(vertex_ids, vertex_len);
        let tri_counts = from_raw_parts(tri_counts, faces);
        let tri_vertices = from_raw_parts(tri_vertices, tri_len);
        let points = from_raw_parts(points, point_len);
        let shell_ids = from_raw_parts(shell_ids, point_len);
        let out = from_raw_parts_mut(out, tri_len / 3);
        let shells_out = from_raw_parts_mut(shells_out, faces);
        let offsets_out = from_raw_parts_mut(offsets_out, faces + 1);

        let mut slots: HashMap<i64, usize, Build> = HashMap::default();
        let mut sizes: Vec<usize> = Vec::new();
        let mut face_slot = vec![usize::MAX; faces];
        let mut at = 0;
        for f in 0..faces {
            let count = uv_counts[f] as usize;
            // Faces without UVs keep their triangles out, as the Python code does.
            if count > 0 && uv_counts[f] == vertex_counts[f] {
                let shell = shell_ids[uv_ids[at] as usize];
                let slot = *slots.entry(shell as i64).or_insert_with(|| {
                    shells_out[sizes.len()] = shell;
                    sizes.push(0);
                    sizes.len() - 1
                });
                sizes[slot] += tri_counts[f] as usize;
                face_slot[f] = slot;
            }
            at += count;
        }
        let mut cursor = Vec::with_capacity(sizes.len());
        let mut total = 0;
        offsets_out[0] = 0;
        for (i, size) in sizes.iter().enumerate() {
            cursor.push(total);
            total += size;
            offsets_out[i + 1] = total as i64;
        }
        let (mut uv_at, mut vertex_at, mut tri_at) = (0, 0, 0);
        for f in 0..faces {
            let corners = vertex_counts[f] as usize;
            let end = tri_at + tri_counts[f] as usize * 3;
            if face_slot[f] != usize::MAX {
                let face = &vertex_ids[vertex_at..vertex_at + corners];
                let uvs = &uv_ids[uv_at..uv_at + corners];
                for tri in tri_vertices[tri_at..end].chunks_exact(3) {
                    // Last match wins, like dict(zip(corners, uvs)).
                    let uv = |v: i32| points[uvs[face.iter().rposition(|&c| c == v).unwrap()] as usize];
                    let slot = &mut cursor[face_slot[f]];
                    out[*slot] = [uv(tri[0]), uv(tri[1]), uv(tri[2])];
                    *slot += 1;
                }
            }
            uv_at += uv_counts[f] as usize;
            vertex_at += corners;
            tri_at = end;
        }
        *shell_count = sizes.len() as i64;
        0
    })
}

#[derive(Clone, Copy)]
struct Bounds { low: P, high: P }
impl Bounds {
    fn of(tris: &[Tri]) -> Self {
        let mut b = Bounds { low: [f64::INFINITY; 2], high: [f64::NEG_INFINITY; 2] };
        for p in tris.iter().flatten() {
            for k in 0..2 { b.low[k] = b.low[k].min(p[k]); b.high[k] = b.high[k].max(p[k]); }
        }
        b
    }
    fn overlaps(&self, o: &Self) -> bool {
        (0..2).all(|k| self.high[k].min(o.high[k]) > self.low[k].max(o.low[k]))
    }
    fn area(&self) -> f64 { (self.high[0] - self.low[0]) * (self.high[1] - self.low[1]) }
}

enum Kind { Leaf(Vec<Tri>), Split(Box<(Tree, Tree)>) }
struct Tree { bounds: Bounds, kind: Kind }

fn tree(tris: Vec<Tri>) -> Tree {
    let bounds = Bounds::of(&tris);
    if tris.len() <= 8 { return Tree { bounds, kind: Kind::Leaf(tris) }; }
    let axis = usize::from(bounds.high[1] - bounds.low[1] > bounds.high[0] - bounds.low[0]);
    let mut keyed: Vec<(f64, Tri)> = tris.into_iter().map(|t| ((t[0][axis] + t[1][axis] + t[2][axis]) / 3., t)).collect();
    keyed.sort_by(|a, b| a.0.total_cmp(&b.0));
    let right = keyed.split_off(keyed.len() / 2);
    let plain = |v: Vec<(f64, Tri)>| v.into_iter().map(|e| e.1).collect();
    Tree { bounds, kind: Kind::Split(Box::new((tree(plain(keyed)), tree(plain(right))))) }
}

/// Separating axis test with the same tolerance as uv_straight_pack_stacks.intersects.
fn triangles_overlap(a: &Tri, b: &Tri) -> bool {
    for t in [a, b] {
        for k in 0..3 {
            let (p, q) = (t[k], t[(k + 1) % 3]);
            let axis = [-(q[1] - p[1]), q[0] - p[0]];
            let range = |t: &Tri| {
                let d = t.map(|p| p[0] * axis[0] + p[1] * axis[1]);
                (d[0].min(d[1]).min(d[2]), d[0].max(d[1]).max(d[2]))
            };
            let ((a0, a1), (b0, b1)) = (range(a), range(b));
            let size = a0.abs().max(a1.abs()).max(b0.abs()).max(b1.abs());
            if !(a1.min(b1) - a0.max(b0) > f64::EPSILON * 32. * size) { return false; }
        }
    }
    true
}

fn leaves_overlap(a: &Tree, b: &Tree, x: &[Tri], y: &[Tri]) -> bool {
    // Work near the common origin to keep precision in distant UDIMs.
    let o = [a.bounds.low[0].min(b.bounds.low[0]), a.bounds.low[1].min(b.bounds.low[1])];
    let local = |t: &Tri| t.map(|p| [p[0] - o[0], p[1] - o[1]]);
    let y: Vec<Tri> = y.iter().map(local).collect();
    x.iter().map(local).any(|s| y.iter().any(|t| triangles_overlap(&s, t)))
}

fn trees_overlap(a: &Tree, b: &Tree) -> bool {
    let mut pending = vec![(a, b)];
    while let Some((a, b)) = pending.pop() {
        if !a.bounds.overlaps(&b.bounds) { continue; }
        match (&a.kind, &b.kind) {
            (Kind::Leaf(x), Kind::Leaf(y)) => if leaves_overlap(a, b, x, y) { return true },
            (Kind::Split(s), Kind::Leaf(_)) => pending.extend([(&s.0, b), (&s.1, b)]),
            (Kind::Split(s), _) if a.bounds.area() >= b.bounds.area() => pending.extend([(&s.0, b), (&s.1, b)]),
            (_, Kind::Split(s)) => pending.extend([(a, &s.0), (a, &s.1)]),
        }
    }
    false
}

fn root(parents: &mut [usize], mut i: usize) -> usize {
    while parents[i] != i { parents[i] = parents[parents[i]]; i = parents[i]; }
    i
}

/// Sweep over X; join every pair whose bounds overlap and which passes `test`.
fn sweep(ids: &[usize], bounds: &[Option<Bounds>], parents: &mut [usize], mut test: impl FnMut(usize, usize) -> bool) {
    let mut active: Vec<usize> = Vec::new();
    for (at, &i) in ids.iter().enumerate() {
        let b = bounds[i].unwrap();
        active.retain(|&j| bounds[ids[j]].unwrap().high[0] > b.low[0]);
        for &j in &active {
            let o = bounds[ids[j]].unwrap();
            if o.high[1] > b.low[1] && o.low[1] < b.high[1] {
                let (x, y) = (root(parents, at), root(parents, j));
                if x != y && test(i, ids[j]) { parents[x] = y; }
            }
        }
        active.push(at);
    }
}

/// Label every surface with the lowest index of its group of positive-area overlaps.
#[no_mangle]
pub unsafe extern "C" fn ss_overlaps(tris: *const Tri, offsets: *const i64, count: usize, threads: usize, labels: *mut i64) -> i32 {
    guard(|| {
        let offsets = from_raw_parts(offsets, count + 1);
        let tris = from_raw_parts(tris, offsets[count] as usize);
        let labels = from_raw_parts_mut(labels, count);
        if tris.iter().flatten().flatten().any(|v| !v.is_finite()) { return NOT_FINITE; }
        let mut first: HashMap<Vec<u64>, usize, Build> = HashMap::default();
        let mut same = Vec::with_capacity(count);
        let mut surfaces: Vec<Vec<Tri>> = Vec::with_capacity(count);
        for i in 0..count {
            let kept: Vec<Tri> = tris[offsets[i] as usize..offsets[i + 1] as usize].iter().copied().filter(|t| {
                let (a, b) = ([t[1][0] - t[0][0], t[1][1] - t[0][1]], [t[2][0] - t[0][0], t[2][1] - t[0][1]]);
                (a[0] * b[1] - a[1] * b[0]).abs() > 0.
            }).collect();
            let key = kept.iter().flatten().flatten().map(|v| v.to_bits()).collect();
            same.push(*first.entry(key).or_insert(i));
            surfaces.push(kept);
        }
        drop(first);
        let bounds: Vec<Option<Bounds>> = surfaces.iter().map(|s| (!s.is_empty()).then(|| Bounds::of(s))).collect();
        let mut order: Vec<usize> = (0..count).filter(|&i| bounds[i].is_some()).collect();
        order.sort_by(|&a, &b| bounds[a].unwrap().low[0].total_cmp(&bounds[b].unwrap().low[0]).then(a.cmp(&b)));

        // Groups of touching bounding boxes are independent, so they run in parallel.
        let mut parents: Vec<usize> = (0..order.len()).collect();
        sweep(&order, &bounds, &mut parents, |_, _| true);
        let mut boxes: HashMap<usize, Vec<usize>, Build> = HashMap::default();
        for at in 0..order.len() { let r = root(&mut parents, at); boxes.entry(r).or_default().push(order[at]); }
        let mut jobs: Vec<Vec<usize>> = boxes.into_values().filter(|ids| ids.len() > 1).collect();
        jobs.sort_by_key(|ids| std::cmp::Reverse(ids.len() * ids.iter().map(|&i| surfaces[i].len()).sum::<usize>()));

        for (i, label) in labels.iter_mut().enumerate() { *label = i as i64; }
        let labels = Mutex::new(labels);
        let trees: Vec<OnceLock<Tree>> = (0..count).map(|_| OnceLock::new()).collect();
        let built = |i: usize| trees[i].get_or_init(|| tree(surfaces[i].clone()));
        parallel(jobs, threads, |ids| {
            let mut parents: Vec<usize> = (0..ids.len()).collect();
            let mut known: HashMap<(usize, usize), bool, Build> = HashMap::default();
            sweep(&ids, &bounds, &mut parents, |i, j| {
                let (a, b) = (same[i].min(same[j]), same[i].max(same[j]));
                *known.entry((a, b)).or_insert_with(|| trees_overlap(built(a), built(b)))
            });
            let mut lowest = vec![usize::MAX; ids.len()];
            for at in 0..ids.len() { let r = root(&mut parents, at); lowest[r] = lowest[r].min(ids[at]); }
            let mut labels = labels.lock().unwrap();
            for at in 0..ids.len() { labels[ids[at]] = lowest[root(&mut parents, at)] as i64; }
        });
        0
    })
}

/// Sort intervals and join the ones that touch.
fn merge(runs: &mut Vec<(f64, f64)>) {
    runs.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut kept = 0;
    for i in 0..runs.len() {
        let run = runs[i];
        if kept > 0 && run.0 <= runs[kept - 1].1 {
            runs[kept - 1].1 = runs[kept - 1].1.max(run.1);
        } else {
            runs[kept] = run;
            kept += 1;
        }
    }
    runs.truncate(kept);
}

/// Area of a union of triangles on horizontal scanlines (uv_straight_pack_metrics.union_area).
/// `part` selects a band of rows, so bands can be measured in parallel and added.
fn union_area(tris: &[Tri], grid: f64, size: P, part: (usize, usize)) -> f64 {
    let [width, height] = size;
    let count = (height * grid).ceil() as usize;
    let (start, end) = (count * part.0 / part.1, count * (part.0 + 1) / part.1);
    // Each row keeps its intervals and the length at which they are merged, which bounds memory.
    let mut rows: Vec<(Vec<(f64, f64)>, usize)> = vec![(Vec::new(), 4096); end - start];
    for t in tris {
        let (low, high) = (t[0][1].min(t[1][1]).min(t[2][1]), t[0][1].max(t[1][1]).max(t[2][1]));
        let first = ((low.clamp(0., height) * grid).floor() as usize).max(start);
        let last = ((high.clamp(0., height) * grid).ceil() as usize).min(end);
        for row in first..last {
            let y = ((row as f64 + 0.5) / grid).min((row as f64 / grid + height) * 0.5);
            let (mut left, mut right) = (f64::INFINITY, f64::NEG_INFINITY);
            for k in 0..3 {
                let (a, b) = (t[k], t[(k + 1) % 3]);
                if (a[1] <= y && y < b[1]) || (b[1] <= y && y < a[1]) {
                    let x = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]);
                    left = left.min(x);
                    right = right.max(x);
                }
            }
            let (left, right) = (left.max(0.), right.min(width));
            if right > left {
                let (runs, limit) = &mut rows[row - start];
                runs.push((left, right));
                if runs.len() >= *limit { merge(runs); *limit = (runs.len() * 2).max(4096); }
            }
        }
    }
    let mut total = 0.;
    for (at, (runs, _)) in rows.iter_mut().enumerate() {
        let row = start + at;
        merge(runs);
        let length: f64 = runs.iter().map(|run| run.1 - run.0).sum();
        total += length * (1. / grid).min((height - row as f64 / grid).max(0.));
    }
    total
}

struct GroupJob<'a> { tris: &'a [Tri], scale: f64, stacked: bool, out: &'a mut [Tri], kept: &'a mut i64, low: &'a mut P, size: &'a mut P, area: &'a mut f64 }

/// Normalize each packing group, drop repeated stack triangles (first one stays) and measure it.
/// Kept triangles of group g start at offsets[g] in `out`. `areas` is filled for stacks only.
#[no_mangle]
pub unsafe extern "C" fn ss_groups(
    tris: *const Tri, offsets: *const i64, count: usize, scales: *const f64, stacked: *const u8, threads: usize,
    out: *mut Tri, kept: *mut i64, lows: *mut P, sizes: *mut P, areas: *mut f64,
) -> i32 {
    guard(|| {
        let offsets = from_raw_parts(offsets, count + 1);
        let total = offsets[count] as usize;
        let tris = from_raw_parts(tris, total);
        let scales = from_raw_parts(scales, count);
        let stacked = from_raw_parts(stacked, count);
        let mut rest = from_raw_parts_mut(out, total);
        let mut jobs = Vec::with_capacity(count);
        for (g, (((kept, low), size), area)) in from_raw_parts_mut(kept, count).iter_mut()
            .zip(from_raw_parts_mut(lows, count)).zip(from_raw_parts_mut(sizes, count)).zip(from_raw_parts_mut(areas, count)).enumerate() {
            let (start, end) = (offsets[g] as usize, offsets[g + 1] as usize);
            let (out, tail) = std::mem::take(&mut rest).split_at_mut(end - start);
            rest = tail;
            jobs.push(GroupJob { tris: &tris[start..end], scale: scales[g], stacked: stacked[g] != 0, out, kept, low, size, area });
        }
        jobs.sort_by_key(|job| std::cmp::Reverse(job.tris.len()));
        parallel(jobs, threads, |job| {
            let b = Bounds::of(job.tris);
            *job.low = b.low;
            *job.size = [(b.high[0] - b.low[0]) * job.scale, (b.high[1] - b.low[1]) * job.scale];
            let mut seen: HashSet<[[u64; 2]; 3], Build> = HashSet::with_capacity_and_hasher(job.tris.len(), Build::default());
            let mut n = 0;
            for t in job.tris {
                let mut key = t.map(|p| p.map(|v| ((v * 1e9).round_ties_even() + 0.).to_bits()));
                key.sort_unstable();
                if seen.insert(key) {
                    job.out[n] = t.map(|p| [(p[0] - b.low[0]) * job.scale, (p[1] - b.low[1]) * job.scale]);
                    n += 1;
                }
            }
            *job.kept = n as i64;
            if job.stacked {
                let extent = job.size[0].max(job.size[1]);
                let unit: Vec<Tri> = job.out[..n].iter().map(|t| t.map(|p| p.map(|v| v / extent))).collect();
                *job.area = union_area(&unit, 1024., job.size.map(|v| v / extent), (0, 1)) * (extent * extent);
            }
        });
        0
    })
}

#[no_mangle]
pub unsafe extern "C" fn ss_union(tris: *const Tri, count: usize, grid: f64, width: f64, height: f64, threads: usize, area: *mut f64) -> i32 {
    guard(|| {
        let tris = from_raw_parts(tris, count);
        if tris.iter().flatten().flatten().any(|v| !v.is_finite()) { return NOT_FINITE; }
        let bands = threads.max(1);
        let mut parts = vec![0.; bands];
        let jobs = parts.iter_mut().enumerate().collect();
        parallel(jobs, bands, |(band, part): (usize, &mut f64)| *part = union_area(tris, grid, [width, height], (band, bands)));
        *area = parts.iter().sum();
        0
    })
}
