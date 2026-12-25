"""Unconstrained geometry seeds and quality checks for Unwrap Mesh.

Only UV coordinates change here. The caller owns seams, pin removal, Undo,
orientation and packing. Temporary gauge coordinates never become Maya pins.
"""
import heapq
import math
from collections import defaultdict

from uv_straight_deps import np
import maya.api.OpenMaya as om
import maya.cmds as cmds


class Surface:
    def __init__(self, mesh, shell_ids=None):
        self.mesh = mesh
        world = np.array([(p.x, p.y, p.z) for p in mesh.fn.getPoints(om.MSpace.kWorld)])
        triangles, vertices = [], []
        iterator = om.MItMeshPolygon(mesh.path)
        while not iterator.isDone():
            if shell_ids is not None:
                try:
                    first = iterator.getUVIndex(0, mesh.uv_set)
                except RuntimeError:
                    iterator.next()
                    continue
                if mesh.shell_ids[first] not in shell_ids:
                    iterator.next()
                    continue
            face_vertices = list(iterator.getVertices())
            uv_ids = [iterator.getUVIndex(i, mesh.uv_set) for i in range(len(face_vertices))]
            mapping = dict(zip(face_vertices, uv_ids))
            _, indices = iterator.getTriangles(om.MSpace.kWorld)
            for j in range(0, len(indices), 3):
                corners = list(indices[j:j+3])
                triangles.append([mapping[v] for v in corners])
                vertices.append(corners)
            iterator.next()
        self.triangles = np.array(triangles, dtype=int).reshape(-1, 3)
        xyz = world[np.array(vertices, dtype=int).reshape(-1, 3)]
        ab, ac = xyz[:, 1]-xyz[:, 0], xyz[:, 2]-xyz[:, 0]
        length = np.linalg.norm(ab, axis=1)
        height = np.linalg.norm(np.cross(ab, ac), axis=1)/np.maximum(length, 1e-30)
        self.x = np.sum(ab*ac, axis=1)/np.maximum(length, 1e-30)
        self.length, self.height = length, height
        self.area = length*height*.5
        self.valid = (length > 1e-12) & (height > length*1e-10)
        self.xyz = xyz
        self.by_shell = defaultdict(list)
        for n, first in enumerate(self.triangles[:, 0].tolist()):
            self.by_shell[mesh.shell_ids[first]].append(n)
        self.disks = set()
        for owner, rows in self.by_shell.items():
            triangles = self.triangles[rows]
            pairs = np.sort(triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
            edges, uses = np.unique(pairs, axis=0, return_counts=True)
            degree = np.unique(edges[uses == 1], return_counts=True)[1]
            # A partial slit can have disk Euler characteristic but a pinched
            # boundary. Unfold3D may crash there; require a manifold contour.
            if (len(np.unique(triangles))-len(edges)+len(rows) == 1 and len(degree)
                    and np.all(degree == 2) and uses.max() <= 2):
                self.disks.add(owner)

    def lengths(self, owner):
        """3D edge and diagonal lengths of one shell."""
        lengths = {}
        for triangle, points in zip(self.triangles[self.by_shell[owner]].tolist(), self.xyz[self.by_shell[owner]]):
            for k in range(3):
                length = float(np.linalg.norm(points[k]-points[(k+1) % 3]))
                if triangle[k] != triangle[(k+1) % 3] and length > 1e-12:
                    lengths[tuple(sorted((triangle[k], triangle[(k+1) % 3])))] = length
        return lengths

    def stretch_energy(self, shell, positions):
        """Symmetric stretch/compression cost, with the best uniform UV scale."""
        rows = np.array(self.by_shell[self.mesh.shell_ids[min(shell)]], dtype=int)
        rows = rows[self.valid[rows]]
        if not len(rows):
            return 4.
        points = np.array([positions[int(i)] for i in self.triangles[rows].ravel()]).reshape(-1, 3, 2)
        p = (points[:, 1]-points[:, 0])/self.length[rows, None]
        q = (points[:, 2]-points[:, 0]-p*self.x[rows, None])/self.height[rows, None]
        singular = np.linalg.svd(np.stack((p, q), axis=2), compute_uv=False)
        weights = self.area[rows]/self.area[rows].sum()
        forward = float(np.dot(weights, np.sum(singular**2, axis=1)))
        inverse = float(np.dot(weights, np.sum(1./np.maximum(singular**2, 1e-30), axis=1)))
        return 2.*math.sqrt(forward*inverse)

    def quality(self, shell, positions):
        """Scale-independent mean/worst stretch, with explicit inversion checks."""
        owner = self.mesh.shell_ids[min(shell)]
        rows = np.array(self.by_shell[owner], dtype=int)
        rows = rows[self.valid[rows]]
        if not len(rows):
            return (0, 1., 1.)
        points = np.array([positions[int(i)] for i in self.triangles[rows].ravel()]).reshape(-1, 3, 2)
        if not np.isfinite(points).all():
            return (len(rows), float('inf'), float('inf'))
        ab, ac = points[:, 1]-points[:, 0], points[:, 2]-points[:, 0]
        p = ab/self.length[rows, None]
        q = (ac-p*self.x[rows, None])/self.height[rows, None]
        jacobian = np.stack((p, q), axis=2)
        singular = np.linalg.svd(jacobian, compute_uv=False)
        ratios = singular[:, 0]/np.maximum(singular[:, 1], 1e-30)
        det = ab[:, 0]*ac[:, 1]-ab[:, 1]*ac[:, 0]
        span = max(float(np.ptp(points[:, :, 0])), float(np.ptp(points[:, :, 1])), 1e-30)
        collapsed = int(np.count_nonzero(abs(det) < span*span*1e-12))
        flipped = min(int(np.count_nonzero(det > 0.)), int(np.count_nonzero(det < 0.)))
        return (collapsed+flipped, float(np.average(ratios, weights=self.area[rows])), float(ratios.max()))

    def conformal(self, rows, labels, free, values, winding=1.):
        """Exact least-squares conformal map of some triangles around the values that are not free.

        labels holds the unknowns (u, v, u, v, u, v) of each triangle.
        """
        length, height, tx = self.length[rows], self.height[rows], self.x[rows]
        weight = np.sqrt(length*height)
        gx = np.stack((-height, height, np.zeros(len(rows))), axis=1)/weight[:, None]
        gy = np.stack((tx-length, -tx, length), axis=1)/weight[:, None]
        coefficients = np.empty((len(rows), 2, 6))
        coefficients[:, 0, 0::2] = gx; coefficients[:, 0, 1::2] = -winding*gy
        coefficients[:, 1, 0::2] = gy; coefficients[:, 1, 1::2] = winding*gx
        rhs = -np.einsum('tjk,tk->tj', coefficients, values[labels])
        def transpose(residual):
            weights = np.einsum('tj,tjk->tk', residual, coefficients)
            return np.bincount(labels.ravel(), weights=weights.ravel(), minlength=len(values))
        from uv_straight_solver import block_solver
        solve = block_solver(labels, free)(coefficients.transpose(0, 2, 1) @ coefficients)
        if solve is None:
            return None
        # Normal equations square the condition number: repeat on the true residual.
        for _ in range(8):
            step = solve(transpose(rhs))
            values = values+step
            rhs -= np.einsum('tjk,tk->tj', coefficients, step[labels])
            if not np.abs(step).max() > 1e-10*np.abs(values).max():
                break
        return values if np.isfinite(values).all() else None

    def stretch(self, rows, positions, density):
        """Folded triangles, and the mean stretch energy (4 is ideal), at a signed UV area per 3D area."""
        points = np.array([positions[i] for i in self.triangles[rows].ravel().tolist()], dtype=float).reshape(-1, 3, 2)
        p = (points[:, 1]-points[:, 0])/self.length[rows, None]
        q = (points[:, 2]-points[:, 0]-p*self.x[rows, None])/self.height[rows, None]
        det = (p[:, 0]*q[:, 1]-p[:, 1]*q[:, 0])/density
        good = det > 1e-7
        if not good.all():
            return int(np.count_nonzero(~good)), float('inf')
        norm = np.sum(p*p+q*q, axis=1)/abs(density)
        return 0, float(np.average(norm*(1.+det**-2), weights=self.area[rows]))

    def density(self, rows, positions):
        points = np.array([positions[i] for i in self.triangles[rows].ravel().tolist()], dtype=float).reshape(-1, 3, 2)
        ab, ac = points[:, 1]-points[:, 0], points[:, 2]-points[:, 0]
        return float((ab[:, 0]*ac[:, 1]-ab[:, 1]*ac[:, 0]).sum()/(2.*self.area[rows].sum()))

    def seed(self, shell):
        """Least-squares conformal map, using Maya's actual face triangulation."""
        ids = sorted(shell)
        owner = self.mesh.shell_ids[ids[0]]
        rows = np.array(self.by_shell[owner], dtype=int)
        rows = rows[self.valid[rows]]
        if not len(rows):
            return None
        index = {i: j for j, i in enumerate(ids)}
        tri = np.array([[index[int(i)] for i in t] for t in self.triangles[rows]])
        labels = np.stack((2*tri, 2*tri+1), axis=2).reshape(-1, 6)

        # Two geodesic sweeps find well-separated boundary anchors even when
        # the mesh folds in 3D (for example, the two sides of a cylinder seam).
        graph = defaultdict(dict)
        counts = defaultdict(int)
        for triangle, xyz in zip(tri, self.xyz[rows]):
            for k in range(3):
                a, b = int(triangle[k]), int(triangle[(k+1) % 3])
                if a == b:
                    continue
                distance = float(np.linalg.norm(xyz[k]-xyz[(k+1) % 3]))
                graph[a][b] = graph[b][a] = distance
                counts[tuple(sorted((a, b)))] += 1
        boundary = {i for pair, count in counts.items() if count == 1 for i in pair}
        candidates = boundary or set(graph)
        if len(candidates) < 2:
            return None
        def farthest(start):
            distances, pending = {start: 0.}, [(0., start)]
            while pending:
                distance, a = heapq.heappop(pending)
                if distance != distances[a]:
                    continue
                for b, length in graph[a].items():
                    value = distance+length
                    if value < distances.get(b, float('inf')):
                        distances[b] = value
                        heapq.heappush(pending, (value, b))
            return max((distances.get(i, -1.), i) for i in candidates)
        _, a = farthest(min(candidates))
        distance, b = farthest(a)
        if distance <= 1e-12:
            return None
        fixed = np.array([2*a, 2*a+1, 2*b, 2*b+1])
        count = 2*len(ids)
        free = np.setdiff1d(np.arange(count), fixed)
        values = np.zeros(count)
        # A unit gauge keeps the numerical solve independent of scene units.
        values[fixed] = [0., 0., 1., 0.]
        values = self.conformal(rows, labels, np.bincount(free, minlength=count) > 0, values)
        if values is None:
            return None
        points = values.reshape(-1, 2)
        span = float(np.ptp(points, axis=0).max())
        if span <= 1e-12:
            return None
        points = (points-np.mean(points, axis=0))/span
        return {i: tuple(points[j]) for j, i in enumerate(ids)}


def _better(candidate, reference):
    if candidate[0] != reference[0]:
        return candidate[0] < reference[0]
    # Retain the earlier map if native unfolding sacrifices a narrow face to
    # improve the area-weighted mean. Tolerate numerical noise near 1:1.
    return candidate[1] <= reference[1]+1e-5 and candidate[2] <= reference[2]*1.05+1e-5


def fit_shells(mesh, surface, shells, current, steps=30, reseed=True, keep_place=False):
    """Least distorted simple layout of each shell as {smallest UV: positions}.

    Starts from the better of the current UVs and an exact conformal map. A
    shell is missing from the result when neither gives a valid start.
    """
    # Place before refining: the refinement certifies the coordinates Maya stores.
    moved = lambda shell, positions: place(surface, shell, positions, current) if keep_place else positions
    from uv_straight_solver import _border_edges, _refine_chart, _ring_seed, simple_boundary
    fitted, crossed = {}, {}
    for shell in shells:
        key, owner = min(shell), mesh.shell_ids[min(shell)]
        rows = surface.by_shell[owner]
        border = _border_edges(surface.triangles[rows].tolist())
        if not border:
            continue
        original = {i: current[i] for i in shell}
        folded = surface.quality(shell, original)[0]
        energy = float('inf')
        if not folded and simple_boundary(border, original):
            energy = surface.stretch_energy(shell, original)
            if energy <= 4.000001:
                fitted[key] = original
                continue
        elif not folded and not reseed:
            crossed[key] = original
        starts = [(energy, original)] if math.isfinite(energy) else []
        if reseed or folded:
            seed = surface.seed(shell)
            if (seed is None or surface.quality(shell, seed)[0]) and owner not in surface.disks and len(shell) <= 384:
                seed = _ring_seed([f for f in mesh.faces if mesh.shell_ids[f[0]] == owner], surface.lengths(owner))
            if seed is not None and seed.keys() == shell:
                seed = moved(shell, seed)
            if seed is not None and seed.keys() == shell and not surface.quality(shell, seed)[0]:
                if simple_boundary(border, seed):
                    starts.append((surface.stretch_energy(shell, seed), seed))
                elif owner in surface.disks:
                    crossed[key] = seed
        for _, start in sorted(starts, key=lambda entry: entry[0]):
            result = _refine_chart(surface, shell, start, steps)
            if result is None and start is not original:
                result = start  # Zero-area 3D triangles: keep the valid map as it is.
            if result is not None:
                fitted[key] = result
                break
    # Without distortion the remaining shells lie across themselves. Maya's solver
    # bends disks apart on a disposable copy, away from the user's mesh.
    crossed = {key: seed for key, seed in crossed.items() if key not in fitted}
    start = {i: p for key, seed in crossed.items() if mesh.shell_ids[key] in surface.disks for i, p in seed.items()}
    apart = {}
    if start:
        from uv_straight_unfold_bridge import separate
        try:
            apart = separate(mesh, start)
        except (RuntimeError, ValueError) as error:
            cmds.warning('ShellShifter: overlapping shells kept: {}'.format(error))
    for key, seed in crossed.items():
        shell = set(seed)
        fitted[key] = _refine_chart(surface, shell, seed, steps, overlap=True) or seed
        if key in apart:
            result = _refine_chart(surface, shell, moved(shell, {i: apart[i] for i in shell}), steps)
            # A crumpled shell is worse than an overlap the user can see and cut.
            if result and surface.stretch_energy(shell, result) <= 1.5*surface.stretch_energy(shell, fitted[key]):
                fitted[key] = result
    return fitted


def fit_selection(mesh, surface, shell, start, fixed, groups=()):
    """Least distorted layout of the UVs that are not fixed, or None when only folded ones are found.

    Only triangles touching a loose UV count, at the texel density of the triangles that stay.
    start holds straight guides and the exact fixed UVs.
    """
    from uv_straight_solver import GUIDED_STEPS, _border_edges, _refine_chart, _shared_axes, simple_boundary
    if len(fixed) == 1 and not groups:
        # One UV holds neither angle nor size: fit the whole shell, then bring that UV back.
        hold, = fixed
        result = fit_shells(mesh, surface, [shell], start, keep_place=True).get(min(shell))
        return result and {i: start[i] if i == hold else tuple(np.float32(np.add(np.subtract(p, result[hold]), start[hold])).tolist())
                           for i, p in result.items()}
    ids, owner = sorted(shell), mesh.shell_ids[min(shell)]
    rows = np.array(surface.by_shell[owner], dtype=int)
    touched = np.isin(surface.triangles[rows], sorted(shell-fixed)).any(axis=1)
    rows, still = rows[touched], rows[~touched]
    still = still[surface.valid[still]]
    if not len(rows) or not surface.valid[rows].all():
        return None
    density = surface.density(still if len(still) else rows, start)
    if not math.isfinite(density) or abs(density) < 1e-30:
        return None
    border = _border_edges(surface.triangles[surface.by_shell[owner]].tolist())
    tri = np.searchsorted(ids, surface.triangles[rows])
    (across, loose_u), (up, loose_v) = _shared_axes(ids, groups, fixed)
    labels = np.stack((2*across[tri], 2*up[tri]+1), axis=2).reshape(-1, 6)
    free = np.zeros(2*len(ids), dtype=bool)
    free[labels] = True
    free[0::2] &= loose_u; free[1::2] &= loose_v
    values = np.array([start[i] for i in ids], dtype=float)
    values = np.stack((values[across, 0], values[up, 1]), axis=1).ravel()
    values = surface.conformal(rows, labels, free, values, math.copysign(1., density))
    starts = []
    def offer(positions):
        positions = {i: tuple(start[i] if i in fixed else positions[i]) for i in ids}
        # Without untouched triangles the fixed UVs alone set the size.
        scale = density if len(still) or positions == start else surface.density(rows, positions)
        if scale/density > 1e-12:
            folded, energy = surface.stretch(rows, positions, scale)
            if not folded:
                starts.append((not simple_boundary(border, positions), energy, positions, scale))
    offer(start)
    if values is not None:
        offer(dict(zip(ids, np.stack((values[2*across], values[2*up+1]), axis=1).tolist())))
    if not starts and not groups and owner in surface.disks:
        from uv_straight_unfold_bridge import separate
        try:
            offer(separate(mesh, start, shell-fixed))
        except (RuntimeError, ValueError) as error:
            cmds.warning('ShellShifter: Unfold3D skipped: {}'.format(error))
    for crossed, _, positions, scale in sorted(starts, key=lambda entry: entry[:2]):
        result = _refine_chart(surface, shell, positions, GUIDED_STEPS, groups, fixed, crossed, rows, scale)
        if result is not None:
            return result
    return None


def place(surface, shell, positions, original):
    """Move a fitted shell onto its old UVs: same centre, direction, size and winding."""
    ids = sorted(shell)
    local = np.searchsorted(ids, surface.triangles[surface.by_shell[surface.mesh.shell_ids[ids[0]]]])
    old, uv = (np.array([p[i] for i in ids], dtype=float) for p in (original, positions))
    def areas(points):
        a, b = points[local[:, 1]]-points[local[:, 0]], points[local[:, 2]]-points[local[:, 0]]
        return a[:, 0]*b[:, 1]-a[:, 1]*b[:, 0]
    before, fitted = areas(old), areas(uv)
    span = float(np.ptp(old, axis=0).max())
    limit = max(span, 1e-12)**2*1e-12
    signs = before[np.abs(before) > limit]
    if (np.count_nonzero(signs < 0) > np.count_nonzero(signs > 0)) != (fitted.sum() < 0):
        uv[:, 1] *= -1
    center = old.mean(axis=0)
    uv -= uv.mean(axis=0)
    left, _, right = np.linalg.svd(uv.T @ (old-center))
    left[:, -1] *= np.linalg.det(left @ right)
    area = np.abs(before).sum()
    # A completely flattened line has a useful span but no UV area.
    scale = np.sqrt(area if area > limit else (span if span > 1e-12 else 1.)**2) / np.sqrt(np.abs(fitted).sum())
    uv = (uv @ (left @ right)*scale + center).astype(np.float32).astype(float)
    return dict(zip(ids, map(tuple, uv)))


def unfold(mesh):
    from uv_straight import Mesh
    from uv_straight_pack_commit import commit

    surface = Surface(mesh)
    shells = mesh.all_shells()
    positions = dict(mesh.points)
    fitted = fit_shells(mesh, surface, shells, positions)
    # Closed shells and shells with several holes may have no valid start yet.
    rest = [shell for shell in shells if min(shell) not in fitted]
    for result in fitted.values():
        positions.update(result)
    seeded = 0
    for shell in rest:
        seed = surface.seed(shell)
        if seed and _better(surface.quality(shell, seed), surface.quality(shell, positions)):
            positions.update(seed); seeded += 1
    _write(mesh, positions, commit)
    # Degenerate 3D triangles are unsafe for Maya's solver even when the
    # selected UV island itself has a valid outline.
    if rest and len(surface.valid) and np.all(surface.valid):
        for shell in rest:
            # Maya's legacy global solver safely supports periodic UV topology.
            # This is also the fallback for partial slits; it never adds seams.
            cmds.unfold(mesh.components(shell), iterations=100, pinSelected=False,
                        pinUvBorder=False, applyToShell=True, useScale=False,
                        globalBlend=1., globalMethodBlend=.5)
        legacy = Mesh(mesh.path)
        for shell in rest:
            if _better(surface.quality(shell, legacy.points), surface.quality(shell, positions)):
                positions.update({i: legacy.points[i] for i in shell})
        for result in fit_shells(mesh, surface, rest, positions, reseed=False).values():
            positions.update(result)
        _write(legacy, positions, commit)
    return dict(fitted=len(fitted), seeded=seeded, legacy=len(rest))


def _write(mesh, positions, commit):
    ids = [i for i in positions if tuple(mesh.points[i]) != tuple(positions[i])]
    if not ids:
        return
    before = [list(values) for values in mesh.fn.getUVs(mesh.uv_set)]
    after = [list(values) for values in before]
    for i in ids:
        after[0][i], after[1][i] = positions[i]
    commit([dict(handle=om.MObjectHandle(mesh.fn.object()), uv_set=mesh.uv_set,
                 before=before, after=after, ids=ids, shells=len(mesh.all_shells()))])
