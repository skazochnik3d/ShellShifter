"""UV validation helpers that select complete shells needing attention."""
from dataclasses import dataclass
import math
import numpy as np
import maya.api.OpenMaya as om
import maya.cmds as cmds


HARD_EDGE_OWNER = 'uv_checks_hard_edges'
_close = []  # Shells just above the limit of the last Find, see select_small_shells.


@dataclass(frozen=True)
class SmallShell:
    mesh: object
    uv_ids: tuple
    width_pixels: float
    height_pixels: float
    local_thickness_pixels: float

    @property
    def limiting_size_pixels(self):
        return min(self.width_pixels, self.height_pixels,
                   self.local_thickness_pixels)


@dataclass(frozen=True)
class HardEdgeWithoutSeam:
    mesh: object
    edge_id: int
    uv_pair: tuple
    world_segment: tuple
    vertices: tuple
    faces: tuple
    crease: float  # Signed angle between the faces in degrees, negative when concave.


@dataclass
class HardEdgeMesh:
    name: str
    fn: object
    uv_set: str
    points: dict


def _shell_thickness(mesh, shell):
    """Tessellation-independent band thickness estimate: 2 * area / perimeter."""
    from uv_straight import _faces_near
    edge_counts = {}
    area = 0.
    for face in _faces_near(mesh, shell):
        if not set(face) <= shell:
            continue
        points = [mesh.points[index] for index in face]
        twice_area = sum(first[0]*second[1]-second[0]*first[1]
                         for first, second in zip(points, points[1:]+points[:1]))
        area += abs(twice_area)*.5
        for first, second in zip(face, face[1:]+face[:1]):
            pair = tuple(sorted((first, second)))
            edge_counts[pair] = edge_counts.get(pair, 0)+1
    perimeter = 0.
    for (first, second), count in edge_counts.items():
        if count == 1:
            a, b = mesh.points[first], mesh.points[second]
            perimeter += math.hypot(b[0]-a[0], b[1]-a[1])
    return 2.*area/perimeter if perimeter > 1e-12 else 0.


def shell_size(mesh, shell):
    """Width, height and local thickness of a UV shell in UV units."""
    u_values = [mesh.points[index][0] for index in shell]
    v_values = [mesh.points[index][1] for index in shell]
    return (max(u_values)-min(u_values), max(v_values)-min(v_values),
            _shell_thickness(mesh, shell))


def find_small_shells(minimum_pixels=1.0, texture_size=2048):
    """Find shells with a small bounding side or a locally thin UV face."""
    import uv_straight as uv
    minimum_pixels = float(minimum_pixels)
    texture_size = int(texture_size)
    if minimum_pixels <= 0:
        raise ValueError('Minimum shell size must be greater than zero pixels.')
    if texture_size <= 0:
        raise ValueError('Texture size must be greater than zero.')
    _, meshes = uv._selection()
    result = []
    for mesh in meshes:
        for shell in mesh.shells():
            if not uv._faces_near(mesh, shell):
                continue  # Loose UV points: no polygon uses them, so there is nothing to fix or pack.
            width, height, local_width = (value*texture_size for value in shell_size(mesh, shell))
            if min(width, height, local_width) < minimum_pixels:
                result.append(SmallShell(mesh, tuple(sorted(shell)), width, height,
                                         local_width))
    return result


def _members(shells):
    """Small shells as members of a UV group, one per mesh."""
    from uv_straight_groups import shell_member
    owners = {}
    for shell in shells:
        owners.setdefault(shell.mesh, set()).add(shell.mesh.shell_ids[shell.uv_ids[0]])
    return [shell_member(mesh, found) for mesh, found in owners.items()]


def select_small_shells(minimum_pixels=1.0, texture_size=2048):
    """Select complete UV shells smaller than the requested pixel threshold."""
    global _close
    import uv_straight as uv
    found = find_small_shells(float(minimum_pixels)*1.5, texture_size)
    shells = [shell for shell in found if shell.limiting_size_pixels < minimum_pixels]
    # The next layout can be smaller than this one, so Fix protects these shells as well.
    _close = _members(shell for shell in found if shell.limiting_size_pixels >= minimum_pixels)
    components = [shell.mesh.component(index)
                  for shell in shells for index in shell.uv_ids]
    uv.select_uv_shell_components(components)
    return shells


def fix_small_shells(minimum_pixels=1.0, texture_size=2048):
    """Scale each selected small/thin shell by the smallest factor that brings it to the threshold.
    Pack UVs keeps that size: one density for all shells would make them small again."""
    import uv_straight as uv
    from uv_straight_groups import keep_size
    # A hair above the limit so float rounding cannot leave a shell just under it.
    target = float(minimum_pixels)*1.001
    plans, fixed, skipped = {}, [], 0
    for shell in find_small_shells(minimum_pixels, texture_size):
        limit = shell.limiting_size_pixels
        if limit <= 1e-9:
            skipped += 1  # collapsed to a line or point: scaling cannot give it width
            continue
        points = [shell.mesh.points[index] for index in shell.uv_ids]
        # UVs are 32-bit floats: far from 0 their step is coarser than that hair.
        step = int(texture_size)*float(np.spacing(np.float32(max(abs(value) for point in points for value in point))))
        scale = (target+2.*step)/limit
        center = (sum(point[0] for point in points)/len(points),
                  sum(point[1] for point in points)/len(points))
        fixed.append(shell)
        plans.setdefault(shell.mesh, {}).update(
            {index: (center[0]+(shell.mesh.points[index][0]-center[0])*scale,
                     center[1]+(shell.mesh.points[index][1]-center[1])*scale)
             for index in shell.uv_ids})
    if plans:
        with uv._undo('ShellShifter Fix Small Shells'):
            for mesh, positions in plans.items():
                mesh.write(positions)
            for members in filter(None, (_members(fixed), _close)):
                keep_size(members, float(minimum_pixels)/int(texture_size))
    return len(fixed), skipped


def select_zero_area_shells():
    """Select shells whose mapped triangles all have zero UV area."""
    import uv_straight as uv
    from uv_straight_pack import _triangle_area, _triangles_by_shell

    _, meshes = uv._selection(build_edges=False)
    collapsed = []
    for mesh in meshes:
        owners = {mesh.shell_ids[index] for index in mesh.selected}
        triangles_by_shell = _triangles_by_shell(mesh, owners=owners)
        for shell in mesh.shells():
            triangles = triangles_by_shell.get(mesh.shell_ids[next(iter(shell))])
            # Test triangle areas separately so opposite winding cannot cancel.
            if triangles and all(_triangle_area(triangle) == 0.0 for triangle in triangles):
                collapsed.append(mesh.components(shell))
    uv.select_uv_shell_components([component for shell in collapsed for component in shell])
    return collapsed


def find_hard_edges_without_seams():
    """Find selected meshes' internal hard edges that still share one UV edge."""
    from uv_straight_move_overlaps import _selected_mesh_shapes
    result = []
    for shape in _selected_mesh_shapes():
        path = om.MSelectionList().add(shape).getDagPath(0)
        if not path.isVisible():
            continue
        fn = om.MFnMesh(path)
        uv_set = fn.currentUVSetName()
        u,v = fn.getUVs(uv_set)
        if not len(u):
            continue
        mesh = HardEdgeMesh(shape,fn,uv_set,{})
        edges = om.MItMeshEdge(path)
        polygons = om.MItMeshPolygon(path)
        face_uvs = {}
        world = None
        while not edges.isDone():
            edge_id = edges.index()
            adjacent = list(edges.getConnectedFaces())
            edges.next()
            if len(adjacent) != 2 or fn.isEdgeSmooth(edge_id):
                continue
            first,second = fn.getEdgeVertices(edge_id)
            pairs = []
            for face_id in adjacent:
                if face_id not in face_uvs:
                    polygons.setIndex(face_id)
                    try:
                        face_uvs[face_id] = {vertex:polygons.getUVIndex(local,uv_set)
                                            for local,vertex in enumerate(polygons.getVertices())}
                    except RuntimeError:
                        face_uvs[face_id] = None
                mapping = face_uvs[face_id]
                if mapping is None:
                    break
                # Compare UV IDs at the SAME mesh vertices on both faces.
                # Separate IDs are a seam even if their coordinates coincide.
                pairs.append((mapping[first],mapping[second]))
            if len(pairs) != 2 or pairs[0] != pairs[1]:
                continue
            uv_pair = pairs[0]
            for uv_id in uv_pair:
                mesh.points[uv_id] = (u[uv_id],v[uv_id])
            if world is None:
                world = fn.getPoints(om.MSpace.kWorld)
            segment = (tuple(world[first])[:3], tuple(world[second])[:3])
            normals = [fn.getPolygonNormal(face, om.MSpace.kWorld) for face in adjacent]
            order = list(face_uvs[adjacent[0]])
            forward = order[(order.index(first)+1) % len(order)] == second
            along = om.MVector(world[second]-world[first])*(1 if forward else -1)
            crease = math.degrees(normals[0].angle(normals[1]))
            if (normals[0] ^ normals[1])*along < 0:
                crease = -crease
            result.append(HardEdgeWithoutSeam(mesh, edge_id, uv_pair, segment,
                                              (first, second), tuple(adjacent), crease))
    return result


def hard_edge_loops(issues):
    """Group the found edges into the loops they form, in scan order.

    Two edges meeting at a vertex always continue each other. At a junction the
    straightest pair with an equal crease goes first, so a bolt's rim stays apart
    from its side edges; equally good pairs (a cube corner) all join.
    """
    parent = list(range(len(issues)))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    corners = {}
    for index, issue in enumerate(issues):
        for end, vertex in enumerate(issue.vertices):
            here, there = issue.world_segment[end], issue.world_segment[1-end]
            away = om.MVector(there)-om.MVector(here)
            corners.setdefault((issue.mesh.name, vertex), []).append((index, away))
    for meeting in corners.values():
        pairs = []
        for place, (first, away) in enumerate(meeting):
            for second, other in meeting[place+1:]:
                turn = 180-math.degrees(away.angle(other))
                same = abs(issues[first].crease-issues[second].crease) <= 5
                if len(meeting) == 2 or same or turn <= 60:
                    pairs.append((not same, round(turn), first, second))
        used = {}
        for differs, turn, first, second in sorted(pairs):
            score = (differs, turn)
            if used.get(first, score) == score and used.get(second, score) == score:
                used[first] = used[second] = score
                parent[root(second)] = root(first)
    loops = {}
    for index, issue in enumerate(issues):
        loops.setdefault(root(index), []).append(issue)
    return list(loops.values())


def show_hard_edges_without_seams(select_edges=True):
    """Select hard edges missing UV cuts, without adding a color overlay."""
    clear_hard_edge_highlights()
    issues = find_hard_edges_without_seams()
    if issues and select_edges:
        owners = list(dict.fromkeys(issue.mesh.name for issue in issues))
        cmds.selectMode(component=True)
        cmds.selectType(allComponents=False)
        cmds.selectType(polymeshEdge=True)
        cmds.hilite(owners,replace=True)
        cmds.select(['{}.e[{}]'.format(issue.mesh.name,issue.edge_id) for issue in issues],replace=True)
    return issues


def clear_hard_edge_highlights():
    import uv_straight_native as native
    native.clear_check_overlay(HARD_EDGE_OWNER)
