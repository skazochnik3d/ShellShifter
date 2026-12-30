"""Move stacked UV shells out of a baking tile in Autodesk Maya 2025.

Usage in Maya's Python tab::

    import move_overlaps
    move_overlaps.show()

The tool deliberately handles *stacked* shells (the same UV polygons at the same
coordinates).  Merely intersecting, unrelated shells are reported neither as a
stack nor moved.
"""

from __future__ import annotations

from collections import Counter,defaultdict,OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple
import hashlib
import json
import math

import maya.api.OpenMaya as om
import maya.cmds as cmds


WINDOW = "moveOverlapsForBakeWindow"
TITLE = "Move UV Overlaps for Bake"
VERSION = "1.3.3"
OVERLAP_THRESHOLD = 0.5
GEOMETRY_EPSILON = 1.0e-10
TILE_EPSILON = 1.0e-6
ORIGINAL_RGBA = (1.0, 0.72, 0.04, 1.0)
ORIGINAL_ATTR = "uvStraightMoveOverlapOriginals"
ORIGINAL_COLOR_HIDDEN_ATTR = "uvStraightMoveOverlapColorHidden"
ORIGINAL_FILL_ATTR = "uvStraightOriginalFillBackup"
ORIGINAL_FILL_PREFIX = "uvStraightOriginal_"


@dataclass(frozen=True)
class Shell:
    shape: str
    transform: str
    owner: str
    shell_id: int
    uv_ids: Tuple[int, ...]
    face_ids: Tuple[int, ...]
    triangles: Tuple[Tuple[Tuple[float, float], ...], ...]
    bbox: Tuple[float, float, float, float]
    area: float
    signed_area: float

    @property
    def is_blue(self) -> bool:
        """Positive UV winding (shown blue with Maya UV orientation shading)."""
        return self.signed_area >= 0.0

    @property
    def label(self) -> str:
        return "{}.uvShell[{}]".format(self.transform, self.shell_id)


@dataclass
class Plan:
    shells: List[Shell]
    groups: List[List[Shell]]
    keepers: List[Shell]
    movers: List[Shell]
    anchors: List[str]
    preferred_keepers: List[Shell]
    ignored_outside_tile: int
    skipped_without_anchor: int


# Keep the session choice across importlib.reload() when the panel is reopened.
# UUID keys cannot leak into another scene because Maya assigns new node UUIDs.
if "_preferred_originals" not in globals():
    _preferred_originals = set()
if "_legacy_originals_migrated" not in globals():
    _legacy_originals_migrated = False


def _selected_mesh_shapes(selection=None) -> List[str]:
    """Return selected polygon shapes, preserving selection order."""
    selected = (cmds.ls(selection=True, long=True, objectsOnly=True) or []) if selection is None else selection
    shapes: List[str] = []
    seen_shapes = set()

    for node in selected:
        if not cmds.objExists(node):
            continue
        node_type = cmds.nodeType(node)
        if node_type == "mesh":
            candidates = [node]
        else:
            candidates = cmds.listRelatives(
                node, allDescendents=True, fullPath=True, type="mesh"
            ) or []
        for shape in reversed(candidates):
            if cmds.getAttr(shape + ".intermediateObject"):
                continue
            long_name = (cmds.ls(shape, long=True) or [shape])[0]
            if long_name not in seen_shapes:
                shapes.append(long_name)
                seen_shapes.add(long_name)

    if not shapes:
        raise RuntimeError("Select one or more polygon meshes.")
    return shapes


def _uv_editor_shapes() -> List[str]:
    """The UV Editor shows highlighted meshes along with the selected ones."""
    return _selected_mesh_shapes((cmds.ls(selection=True, long=True, objectsOnly=True) or []) +
                                 (cmds.ls(hilite=True, long=True) or []))


def _mesh_fn(shape: str) -> om.MFnMesh:
    selection = om.MSelectionList()
    selection.add(shape)
    return om.MFnMesh(selection.getDagPath(0))


def _shell_key(shell: Shell) -> Tuple[str, Tuple[int, ...]]:
    uuids = cmds.ls(shell.shape, uuid=True) or []
    return (uuids[0] if uuids else shell.shape, shell.face_ids)


def _original_data(shape: str) -> dict:
    plug = shape + "." + ORIGINAL_ATTR
    if not cmds.objExists(plug):
        return {}
    try:
        value = cmds.getAttr(plug)
        data = json.loads(value) if value else {}
        return data if isinstance(data, dict) else {}
    except (RuntimeError, TypeError, ValueError):
        return {}


def _original_face_sets(shape: str) -> set:
    uv_set = _mesh_fn(shape).currentUVSetName()
    return {tuple(sorted(int(face) for face in faces))
            for faces in _original_data(shape).get(uv_set, [])}


def _write_original_face_sets(shape: str, face_sets) -> None:
    data = _original_data(shape)
    uv_set = _mesh_fn(shape).currentUVSetName()
    normalized = sorted({tuple(sorted(int(face) for face in faces))
                         for faces in face_sets})
    if normalized:
        data[uv_set] = [list(faces) for faces in normalized]
    else:
        data.pop(uv_set, None)
    plug = shape + "." + ORIGINAL_ATTR
    if not data:
        if cmds.objExists(plug):
            cmds.deleteAttr(plug)
        color_hidden = shape + "." + ORIGINAL_COLOR_HIDDEN_ATTR
        if cmds.objExists(color_hidden):
            cmds.deleteAttr(color_hidden)
        return
    if not cmds.attributeQuery(ORIGINAL_ATTR, node=shape, exists=True):
        cmds.addAttr(shape, longName=ORIGINAL_ATTR, dataType="string", hidden=True)
    cmds.setAttr(plug, json.dumps(data, sort_keys=True), type="string")


def _original_shapes() -> List[str]:
    return sorted(set(cmds.ls("*.{}".format(ORIGINAL_ATTR),
                              objectsOnly=True, long=True, recursive=True) or []))


def _migrate_legacy_originals() -> None:
    """Persist originals assigned by 1.4.83 before its in-memory list is lost."""
    global _preferred_originals, _legacy_originals_migrated
    if _legacy_originals_migrated:
        return
    _legacy_originals_migrated = True
    legacy = set(_preferred_originals)
    _preferred_originals = set()
    if not legacy:
        return
    grouped = defaultdict(set)
    for node_uuid, face_ids in legacy:
        for node in cmds.ls(node_uuid, long=True) or []:
            if cmds.objExists(node) and cmds.nodeType(node) == "mesh":
                grouped[node].add(tuple(face_ids))
                break
    if not grouped:
        return
    undo_enabled = cmds.undoInfo(query=True, state=True)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        for shape, face_sets in grouped.items():
            _write_original_face_sets(shape, _original_face_sets(shape) | face_sets)
    finally:
        cmds.undoInfo(stateWithoutFlush=undo_enabled)


def _stored_original_keys() -> set:
    _migrate_legacy_originals()
    result = set()
    for shape in _original_shapes():
        uuids = cmds.ls(shape, uuid=True) or []
        identity = uuids[0] if uuids else shape
        result.update((identity, faces) for faces in _original_face_sets(shape))
    return result


def _shells_from_selection() -> List[Shell]:
    selected_uvs = _selected_uv_ids_by_shape()
    if not selected_uvs:
        raise RuntimeError("Select one or more polygon meshes or UV shells.")
    chosen = []
    for shape, uv_ids in selected_uvs.items():
        shells, _ = _extract_shells(shape, (0, 0), False)
        chosen.extend(shell for shell in shells
                      if any(uv_id in uv_ids for uv_id in shell.uv_ids))
    if not chosen:
        raise RuntimeError("The selection has no measurable UV shells.")
    return chosen


def original_color_visible() -> bool:
    from uv_straight_colors import originals_visible
    return originals_visible()


def _original_fill(shape: str):
    """The display under the original color; None when the mesh does not show it."""
    if not cmds.attributeQuery(ORIGINAL_FILL_ATTR, node=shape, exists=True):
        return None
    return json.loads(cmds.getAttr(shape + "." + ORIGINAL_FILL_ATTR))


def base_display_colors(shape: str) -> bool:
    state = _original_fill(shape)
    return cmds.getAttr(shape + ".displayColors") if state is None else state["displayColors"]


def _original_faces(shape: str) -> list:
    """Faces of the originals that are still whole UV shells."""
    face_sets = _original_face_sets(shape)
    shells, _ = _extract_shells(shape, (0, 0), False)
    return sorted(face for shell in shells if shell.face_ids in face_sets for face in shell.face_ids)


def _original_under(shape: str) -> Tuple[bool, bool]:
    """Is there a visible Done color and a checker under the original color?"""
    from uv_straight_colors import finished_visible
    return (finished_visible() and cmds.attributeQuery("uvStraightDoneFillBackup", node=shape, exists=True),
            cmds.attributeQuery("uvStraightCheckerState", node=shape, exists=True))


def _original_look(shape: str):
    """Fingerprint of the original color a mesh has to show; None for no color."""
    hidden = shape + "." + ORIGINAL_COLOR_HIDDEN_ATTR
    if not original_color_visible() or cmds.objExists(hidden) and cmds.getAttr(hidden):
        return None
    fn = _mesh_fn(shape)
    uv_set = fn.currentUVSetName()
    faces = _original_data(shape).get(uv_set)
    if not faces:
        return None
    return hashlib.md5(repr((uv_set, fn.numPolygons, faces, _original_under(shape))).encode()).hexdigest()


def _original_color_plan(*, only_new=False) -> list:
    """(shape, look, faces) of the meshes whose original color is out of date."""
    plan = []
    originals = set(_original_shapes())
    filled = set(cmds.ls("*." + ORIGINAL_FILL_ATTR, objectsOnly=True, long=True, recursive=True) or [])
    for shape in sorted(originals - filled if only_new else originals | filled):
        if cmds.attributeQuery("uvStraightViewportPreviewState", node=shape, exists=True):
            continue  # A preview of an older version; the display manager removes it first.
        look, state = _original_look(shape), _original_fill(shape)
        if state is None and look is None:
            continue
        if (state is not None and state["look"] == look and cmds.getAttr(shape + ".displayColors") and
                cmds.polyColorSet(shape, query=True, currentColorSet=True) == [state["set"]]):
            continue
        faces = _original_faces(shape) if look else []
        if faces or state is not None:
            plan.append((shape, look, faces))
    return plan


def _remove_original_fill(shape: str) -> None:
    import uv_straight as uv
    state = _original_fill(shape)
    if state is not None:
        uv._restore_fill(shape, state)
        cmds.deleteAttr(shape + "." + ORIGINAL_FILL_ATTR)
        return
    # Separate and Combine copy the color set to a new mesh, but not the hidden attribute.
    names = [name for name in cmds.polyColorSet(shape, query=True, allColorSets=True) or []
             if name.startswith(ORIGINAL_FILL_PREFIX)]
    if names:
        shown = (cmds.polyColorSet(shape, query=True, currentColorSet=True) or [None])[0] in names
        for name in names:
            cmds.polyColorSet(shape, delete=True, colorSet=name)
        if shown:
            cmds.setAttr(shape + ".displayColors", False)


def _paint_originals(plan) -> None:
    """Color sets lie on the mesh itself, so nearby objects are never covered. Runs in the caller's undo chunk."""
    import uv_straight as uv
    from uv_straight_checker import _face_components
    from uv_straight_colors import done_surface
    for shape, look, faces in plan:
        _remove_original_fill(shape)
        if not faces:
            continue
        state = dict(uv._fill_state(shape, ORIGINAL_FILL_PREFIX), look=look)
        cmds.addAttr(shape, longName=ORIGINAL_FILL_ATTR, dataType="string", hidden=True)
        cmds.setAttr(shape + "." + ORIGINAL_FILL_ATTR, json.dumps(state), type="string")
        done, checker = _original_under(shape)
        uv._show_fill(shape, state["set"], done and checker)
        if done:
            color = done_surface(checker)
            cmds.polyColorPerVertex(shape + ".vtx[*]", rgb=color[:3], alpha=color[3])
        # Faces without a color of their own show the material.
        cmds.polyColorPerVertex(_face_components(shape, faces), rgb=ORIGINAL_RGBA[:3], alpha=ORIGINAL_RGBA[3])


@contextmanager
def originals_lifted(shapes):
    """Take the original color off while the display under it changes, inside the caller's undo chunk."""
    lifted = [shape for shape in shapes if _original_fill(shape) is not None]
    for shape in lifted:
        _remove_original_fill(shape)
    yield
    looks = [(shape, _original_look(shape)) for shape in lifted]
    _paint_originals([(shape, look, _original_faces(shape)) for shape, look in looks if look])


def color_old_originals() -> None:
    """Scenes from older versions keep the originals without their color."""
    plan = _original_color_plan(only_new=True)
    if not plan:
        return
    import uv_straight as uv
    with uv._undo('ShellShifter Originals Color'):
        _paint_originals(plan)


def hide_original_colors(shapes) -> None:
    """Persist a display-only clear without changing the preferred UV originals."""
    for shape in shapes:
        if not cmds.attributeQuery(ORIGINAL_ATTR, node=shape, exists=True):
            continue
        plug = shape + "." + ORIGINAL_COLOR_HIDDEN_ATTR
        if not cmds.objExists(plug):
            cmds.addAttr(shape, longName=ORIGINAL_COLOR_HIDDEN_ATTR, attributeType="bool", hidden=True)
        cmds.setAttr(plug, True)


def set_original_color_visible(enabled: bool) -> bool:
    import uv_straight as uv
    import uv_straight_colors as colors
    with uv._undo('ShellShifter Originals Color'):
        colors.set_display_flag(colors.ORIGINALS_DISPLAY_ATTR, bool(enabled))
        _paint_originals(_original_color_plan())
    return bool(enabled)


def set_originals_from_selection() -> int:
    """Add the selected meshes/UV shells to the preferred originals."""
    global _last_analysis
    _migrate_legacy_originals()
    selected = _shells_from_selection()
    before = _stored_original_keys()
    by_shape = defaultdict(set)
    for shell in selected:
        by_shape[shell.shape].add(shell.face_ids)
    import uv_straight as uv
    with uv._undo('ShellShifter Add Overlap Originals'):
        for shape, face_sets in by_shape.items():
            _write_original_face_sets(shape, _original_face_sets(shape) | face_sets)
            plug = shape + "." + ORIGINAL_COLOR_HIDDEN_ATTR
            if cmds.objExists(plug):
                cmds.deleteAttr(plug)
        _paint_originals(_original_color_plan())
    added = _stored_original_keys() - before
    _last_analysis = None
    return len(added)


def clear_originals_from_selection() -> int:
    """Remove only selected meshes/UV shells from the preferred originals."""
    global _last_analysis
    _migrate_legacy_originals()
    selected = _shells_from_selection()
    before = _stored_original_keys()
    by_shape = defaultdict(set)
    for shell in selected:
        by_shape[shell.shape].add(shell.face_ids)
    import uv_straight as uv
    with uv._undo('ShellShifter Remove Overlap Originals'):
        for shape, face_sets in by_shape.items():
            _write_original_face_sets(shape, _original_face_sets(shape) - face_sets)
            if _original_fill(shape) is None:
                _remove_original_fill(shape)  # A color set left by Separate or Combine.
        _paint_originals(_original_color_plan())
    removed = before - _stored_original_keys()
    _last_analysis = None
    return len(removed)


def clear_originals() -> int:
    """Clear every preferred original (used by scene/tool reset code)."""
    global _preferred_originals, _legacy_originals_migrated, _last_analysis
    _migrate_legacy_originals()
    count = len(_stored_original_keys())
    shapes = _original_shapes()
    if shapes:
        import uv_straight as uv
        with uv._undo('ShellShifter Clear Overlap Originals'):
            for shape in shapes:
                for attr in (ORIGINAL_ATTR, ORIGINAL_COLOR_HIDDEN_ATTR):
                    if cmds.attributeQuery(attr, node=shape, exists=True):
                        cmds.deleteAttr(shape + "." + attr)
            _paint_originals(_original_color_plan())
    _preferred_originals = set()
    _legacy_originals_migrated = True
    _last_analysis = None
    return count


def original_count() -> int:
    return len(_stored_original_keys())


def _signed_area(points: Sequence[Tuple[float, float]]) -> float:
    if len(points) < 3:
        return 0.0
    twice_area = 0.0
    for index, (u_value, v_value) in enumerate(points):
        next_u, next_v = points[(index + 1) % len(points)]
        twice_area += u_value * next_v - next_u * v_value
    return 0.5 * twice_area


def _cross(first, second, third) -> float:
    return (
        (second[0] - first[0]) * (third[1] - first[1])
        - (second[1] - first[1]) * (third[0] - first[0])
    )


def _point_in_triangle(point, first, second, third) -> bool:
    return (
        _cross(first, second, point) >= -GEOMETRY_EPSILON
        and _cross(second, third, point) >= -GEOMETRY_EPSILON
        and _cross(third, first, point) >= -GEOMETRY_EPSILON
    )


def _triangulate_polygon(points):
    """Triangulate a simple UV polygon with an ear-clipping pass."""
    clean = []
    for point in points:
        point = (float(point[0]), float(point[1]))
        if not clean or point != clean[-1]:
            clean.append(point)
    if len(clean) > 1 and clean[0] == clean[-1]:
        clean.pop()
    if len(clean) < 3:
        return []
    if _signed_area(clean) < 0.0:
        clean.reverse()

    indices = list(range(len(clean)))
    triangles = []
    guard = len(indices) * len(indices)
    while len(indices) > 3 and guard:
        guard -= 1
        ear_found = False
        for offset, current in enumerate(indices):
            previous = indices[offset - 1]
            following = indices[(offset + 1) % len(indices)]
            first, second, third = clean[previous], clean[current], clean[following]
            if _cross(first, second, third) <= GEOMETRY_EPSILON:
                continue
            if any(
                _point_in_triangle(clean[index], first, second, third)
                for index in indices
                if index not in (previous, current, following)
            ):
                continue
            triangles.append((first, second, third))
            del indices[offset]
            ear_found = True
            break
        if not ear_found:
            break

    if len(indices) == 3:
        triangle = tuple(clean[index] for index in indices)
        if abs(_signed_area(triangle)) > GEOMETRY_EPSILON:
            triangles.append(triangle)
    elif not triangles:
        # Degenerate/non-simple fallback. Maya production faces are normally
        # triangles or quads, but a filtered fan is safer than dropping the face.
        for index in range(1, len(clean) - 1):
            triangle = (clean[0], clean[index], clean[index + 1])
            if abs(_signed_area(triangle)) > GEOMETRY_EPSILON:
                if _signed_area(triangle) < 0.0:
                    triangle = (triangle[0], triangle[2], triangle[1])
                triangles.append(triangle)
    return triangles


def _line_intersection(start, end, clip_start, clip_end):
    start_side = _cross(clip_start, clip_end, start)
    end_side = _cross(clip_start, clip_end, end)
    denominator = start_side - end_side
    if abs(denominator) <= GEOMETRY_EPSILON:
        return end
    amount = start_side / denominator
    return (
        start[0] + amount * (end[0] - start[0]),
        start[1] + amount * (end[1] - start[1]),
    )


def _triangle_intersection_area(first, second) -> float:
    """Area of two CCW triangles using convex polygon clipping."""
    polygon = list(first)
    for index, clip_start in enumerate(second):
        clip_end = second[(index + 1) % 3]
        if not polygon:
            return 0.0
        output = []
        start = polygon[-1]
        start_inside = _cross(clip_start, clip_end, start) >= -GEOMETRY_EPSILON
        for end in polygon:
            end_inside = _cross(clip_start, clip_end, end) >= -GEOMETRY_EPSILON
            if end_inside:
                if not start_inside:
                    output.append(_line_intersection(start, end, clip_start, clip_end))
                output.append(end)
            elif start_inside:
                output.append(_line_intersection(start, end, clip_start, clip_end))
            start, start_inside = end, end_inside
        polygon = output
    return abs(_signed_area(polygon))


def _triangle_bbox(triangle):
    u_values = [point[0] for point in triangle]
    v_values = [point[1] for point in triangle]
    return min(u_values), min(v_values), max(u_values), max(v_values)


def _boxes_intersect(first, second) -> bool:
    return not (
        first[2] <= second[0] + GEOMETRY_EPSILON
        or second[2] <= first[0] + GEOMETRY_EPSILON
        or first[3] <= second[1] + GEOMETRY_EPSILON
        or second[3] <= first[1] + GEOMETRY_EPSILON
    )


def _triangle_pairs(first, second):
    """Triangles of two shells whose boxes intersect, in the order of a nested loop."""
    if len(first)*len(second) <= 256:
        boxes = [(triangle, _triangle_bbox(triangle)) for triangle in second]
        for triangle in first:
            box = _triangle_bbox(triangle)
            for other, other_box in boxes:
                if _boxes_intersect(box, other_box):
                    yield triangle, other
        return
    import numpy as np
    a, b = np.array(first), np.array(second)
    low, high, other_low, other_high = a.min(1), a.max(1), b.min(1)+GEOMETRY_EPSILON, b.max(1)
    step = max(1, 2000000//len(second))  # Bounds the memory of one comparison.
    for start in range(0, len(first), step):
        hit = ((high[start:start+step, None] > other_low) &
               (other_high > low[start:start+step, None]+GEOMETRY_EPSILON)).all(2)
        for i, j in zip(*(index.tolist() for index in np.nonzero(hit))):
            yield first[start+i], second[j]


def _overlap_ratio(first: Shell, second: Shell, enough: float = 1.0) -> float:
    """Covered part of the smaller shell. Stops counting once it reaches `enough`."""
    smaller_area = min(first.area, second.area)
    if smaller_area <= GEOMETRY_EPSILON or not _boxes_intersect(first.bbox, second.bbox):
        return 0.0
    overlap_area = 0.0
    for first_triangle, second_triangle in _triangle_pairs(first.triangles, second.triangles):
        overlap_area += _triangle_intersection_area(first_triangle, second_triangle)
        if overlap_area >= enough*smaller_area:
            break
    return min(1.0, overlap_area / smaller_area)


def _overlap_groups(shells: Sequence[Shell]) -> List[List[Shell]]:
    """Find connected stacks whose pairwise coverage reaches 50 percent."""
    parents = list(range(len(shells)))

    def find(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(first, second):
        first_root, second_root = find(first), find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    ordered = sorted(range(len(shells)), key=lambda index: shells[index].bbox[0])
    for position, first_index in enumerate(ordered):
        first = shells[first_index]
        for second_index in ordered[position + 1 :]:
            second = shells[second_index]
            if second.bbox[0] >= first.bbox[2] - GEOMETRY_EPSILON:
                break
            if find(first_index) == find(second_index):
                continue  # Already in one stack through another shell.
            if _overlap_ratio(first, second, OVERLAP_THRESHOLD) + GEOMETRY_EPSILON >= OVERLAP_THRESHOLD:
                union(first_index, second_index)

    by_root = defaultdict(list)
    for index, shell in enumerate(shells):
        by_root[find(index)].append(shell)
    groups = [group for group in by_root.values() if len(group) > 1]
    groups.sort(key=lambda group: min(shell.label for shell in group))
    return groups


def _selected_uv_ids_by_shape() -> Dict[str, set]:
    """Convert the current Maya selection to UV ids without changing it."""
    result = defaultdict(set)
    current = cmds.ls(selection=True, long=True) or []
    if not current:
        return result

    converted = cmds.polyListComponentConversion(current, toUV=True) or []
    selection = om.MSelectionList()
    for component_name in converted:
        try:
            selection.add(component_name)
        except RuntimeError:
            continue

    for index in range(selection.length()):
        try:
            dag_path, component = selection.getComponent(index)
        except RuntimeError:
            continue
        if component.isNull() or component.apiType() != om.MFn.kMeshMapComponent:
            continue
        if dag_path.node().hasFn(om.MFn.kTransform):
            dag_path.extendToShape()
        component_fn = om.MFnSingleIndexedComponent(component)
        result[dag_path.fullPathName()].update(int(value) for value in component_fn.getElements())
    # Component conversion does not consistently expand transform groups.
    # Explicit object/group selections include every descendant mesh's UVs.
    objects=[node for node in current if '.' not in node]
    if objects:
        try:shapes=_selected_mesh_shapes(objects)
        except RuntimeError:shapes=[]
        for shape in shapes:
            fn=_mesh_fn(shape)
            result[shape].update(range(fn.numUVs(fn.currentUVSetName())))
    return result


def _shells_with_any_overlap(shells: Sequence[Shell]) -> List[Shell]:
    """Return selected shells participating in any positive-area intersection."""
    matched_indices = set()
    ordered = sorted(range(len(shells)), key=lambda index: shells[index].bbox[0])
    for position, first_index in enumerate(ordered):
        first = shells[first_index]
        for second_index in ordered[position + 1 :]:
            second = shells[second_index]
            if second.bbox[0] >= first.bbox[2] - GEOMETRY_EPSILON:
                break
            if first_index in matched_indices and second_index in matched_indices:
                continue
            if _overlap_ratio(first, second, 2*GEOMETRY_EPSILON) > GEOMETRY_EPSILON:
                matched_indices.update((first_index, second_index))
    return [shell for index, shell in enumerate(shells) if index in matched_indices]


def _uv_ids_for_shells(shells: Sequence[Shell]) -> Dict[str, set]:
    result = defaultdict(set)
    for shell in shells:
        result[shell.shape].update(shell.uv_ids)
    return result


def _select_uv_shells(shells: Sequence[Shell]) -> None:
    uv_ids_by_shape = _uv_ids_for_shells(shells)
    components = [
        "{}.map[{}]".format(shape, uv_id)
        for shape, uv_ids in uv_ids_by_shape.items()
        for uv_id in sorted(uv_ids)
    ]
    import uv_straight as uv
    uv.select_uv_shell_components(components)


def check_overlaps() -> List[Shell]:
    """Select whole UV shells that overlap any other currently selected shell."""
    selected_uvs = _selected_uv_ids_by_shape()
    if not selected_uvs:
        raise RuntimeError("Select UV shells or UV components first.")

    selected_shells = []
    for shape, uv_ids in selected_uvs.items():
        extracted, _ = _extract_shells(shape, (0, 0), False)
        selected_shells.extend(
            shell for shell in extracted if any(uv_id in uv_ids for uv_id in shell.uv_ids)
        )

    overlaps = _shells_with_any_overlap(selected_shells)
    if overlaps:
        _select_uv_shells(overlaps)
        om.MGlobal.displayInfo(
            "Select Overlaps: selected {} of {} UV shells.".format(
                len(overlaps), len(selected_shells)
            )
        )
    else:
        cmds.select(clear=True)
        om.MGlobal.displayInfo(
            "Select Overlaps: no intersections among {} selected UV shells.".format(
                len(selected_shells)
            )
        )
    return overlaps


def _face_geometry_shell_ids(fn_mesh: om.MFnMesh) -> List[int]:
    """Return a welded-geometry component id for every polygon face."""
    face_counts, face_vertices = fn_mesh.getVertices()
    face_count = len(face_counts)
    parents = list(range(face_count))

    def find(face_id: int) -> int:
        while parents[face_id] != face_id:
            parents[face_id] = parents[parents[face_id]]
            face_id = parents[face_id]
        return face_id

    def union(first: int, second: int) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    first_face_by_vertex = {}
    cursor = 0
    for face_id, count in enumerate(face_counts):
        for vertex_id in face_vertices[cursor : cursor + count]:
            vertex_id = int(vertex_id)
            previous_face = first_face_by_vertex.get(vertex_id)
            if previous_face is None:
                first_face_by_vertex[vertex_id] = face_id
            else:
                union(face_id, previous_face)
        cursor += count

    root_to_shell = {}
    result = []
    for face_id in range(face_count):
        root = find(face_id)
        root_to_shell.setdefault(root, len(root_to_shell))
        result.append(root_to_shell[root])
    return result


def _extract_shells(
    shape: str,
    source_tile: Tuple[int, int],
    source_tile_only: bool,
    selected_uv_ids=None,
) -> Tuple[List[Shell], int]:
    fn_mesh = _mesh_fn(shape)
    uv_set = fn_mesh.currentUVSetName()
    u_values, v_values = fn_mesh.getUVs(uv_set)
    if len(u_values) == 0:
        return [], 0

    from uv_straight_groups import uv_shells
    shell_count, shell_ids = uv_shells(fn_mesh, uv_set)
    uv_counts, assigned_uvs = fn_mesh.getAssignedUVs(uv_set)
    transform = (cmds.listRelatives(shape, parent=True, fullPath=True) or [shape])[0]
    geometry_shell_ids = _face_geometry_shell_ids(fn_mesh)

    shell_uvs: Dict[int, List[int]] = defaultdict(list)
    for uv_id, shell_id in enumerate(shell_ids):
        shell_uvs[int(shell_id)].append(uv_id)

    shell_faces: Dict[int, List[Tuple[int, Tuple[int, ...]]]] = defaultdict(list)
    cursor = 0
    for face_id, count in enumerate(uv_counts):
        face_uvs = tuple(int(value) for value in assigned_uvs[cursor : cursor + count])
        cursor += count
        if not face_uvs:
            continue
        face_shells = {int(shell_ids[uv_id]) for uv_id in face_uvs}
        if len(face_shells) == 1:
            shell_faces[face_shells.pop()].append((face_id, face_uvs))

    tile_u, tile_v = source_tile
    minimum_u, maximum_u = float(tile_u), float(tile_u + 1)
    minimum_v, maximum_v = float(tile_v), float(tile_v + 1)
    result: List[Shell] = []
    ignored = 0

    wanted=(range(int(shell_count)) if selected_uv_ids is None else
            sorted({int(shell_ids[i]) for i in selected_uv_ids if 0<=i<len(shell_ids)}))
    for shell_id in wanted:
        uv_ids = tuple(sorted(shell_uvs.get(shell_id, ())))
        faces = shell_faces.get(shell_id, ())
        if not uv_ids or not faces:
            continue

        if source_tile_only:
            inside = all(
                minimum_u - TILE_EPSILON <= u_values[uv_id] <= maximum_u + TILE_EPSILON
                and minimum_v - TILE_EPSILON <= v_values[uv_id] <= maximum_v + TILE_EPSILON
                for uv_id in uv_ids
            )
            if not inside:
                ignored += 1
                continue

        triangles = []
        total_area = 0.0
        face_ids: List[int] = []
        for face_id, face_uvs in faces:
            float_points = [(float(u_values[i]), float(v_values[i])) for i in face_uvs]
            triangles.extend(_triangulate_polygon(float_points))
            total_area += _signed_area(float_points)
            face_ids.append(face_id)

        geometry_ids = tuple(sorted({geometry_shell_ids[face_id] for face_id in face_ids}))
        geometry_label = ",".join(str(value) for value in geometry_ids)
        owner = "{}.meshShell[{}]".format(transform, geometry_label)
        all_points = [point for triangle in triangles for point in triangle]
        if not all_points:
            continue
        bbox = (
            min(point[0] for point in all_points),
            min(point[1] for point in all_points),
            max(point[0] for point in all_points),
            max(point[1] for point in all_points),
        )
        area = sum(abs(_signed_area(triangle)) for triangle in triangles)

        result.append(
            Shell(
                shape=shape,
                transform=transform,
                owner=owner,
                shell_id=shell_id,
                uv_ids=uv_ids,
                face_ids=tuple(sorted(face_ids)),
                triangles=tuple(triangles),
                bbox=bbox,
                area=area,
                signed_area=total_area,
            )
        )
    return result, ignored


def _object_components(groups: Sequence[Sequence[Shell]]) -> List[List[str]]:
    graph: Dict[str, set] = defaultdict(set)
    for group in groups:
        objects = {shell.owner for shell in group}
        for object_name in objects:
            graph[object_name].update(objects - {object_name})

    components: List[List[str]] = []
    unseen = set(graph)
    while unseen:
        first = min(unseen)
        stack = [first]
        component = set()
        while stack:
            current = stack.pop()
            if current in component:
                continue
            component.add(current)
            stack.extend(graph[current] - component)
        unseen -= component
        components.append(sorted(component))
    return components


def _component_groups(groups):
    """Object components with their overlap groups; a group never spans two components."""
    components = _object_components(groups)
    index = {owner: n for n, component in enumerate(components) for owner in component}
    related = [[] for _ in components]
    for group in groups:
        related[index[group[0].owner]].append(group)
    return list(zip(components, related))


def build_plan(
    source_tile: Tuple[int, int] = (0, 0),
    source_tile_only: bool = False,
) -> Plan:
    shells: List[Shell] = []
    ignored = 0
    selected_uvs=_selected_uv_ids_by_shape()
    for shape in _selected_mesh_shapes():
        extracted, skipped = _extract_shells(
            shape, source_tile, source_tile_only,selected_uvs.get(shape,set())
        )
        shells.extend(extracted)
        ignored += skipped

    groups = _overlap_groups(shells)

    # Maya preserves selection order here. It is the most useful final tie-breaker:
    # artists can select the intended original first when copies are otherwise equal.
    object_rank: Dict[str, int] = {}
    for shell in shells:
        object_rank.setdefault(shell.owner, len(object_rank))

    keepers: List[Shell] = []
    movers: List[Shell] = []
    anchors: List[str] = []
    preferred_keepers: List[Shell] = []
    skipped_without_anchor = 0

    preferred_originals = _stored_original_keys()
    automatic_groups = []
    for group in groups:
        preferred = [shell for shell in group
                     if _shell_key(shell) in preferred_originals]
        if preferred:
            preferred_keepers.extend(preferred)
            keepers.extend(preferred)
            movers.extend(shell for shell in group if shell not in preferred)
        else:
            automatic_groups.append(group)

    kept = {id(shell) for shell in keepers}
    pending = _component_groups(automatic_groups)
    while pending:
        component, related = pending.pop(0)
        coverages = Counter(owner for group in related for owner in {shell.owner for shell in group})
        blue = Counter(shell.owner for group in related for shell in group if shell.is_blue)
        red = Counter(shell.owner for group in related for shell in group if not shell.is_blue)
        component_has_blue = bool(blue)

        def anchor_score(object_name: str) -> Tuple[int, int, int, int, str]:
            coverage, blue_shells, red_shells = (
                coverages[object_name], blue[object_name], red[object_name])
            if not component_has_blue:
                # In an all-red family there is no orientation preference. Keep
                # the mesh represented in the greatest number of overlap groups;
                # selection order resolves otherwise identical copies.
                return (
                    -coverage,
                    -red_shells,
                    0,
                    object_rank.get(object_name, len(object_rank)),
                    object_name,
                )
            # Prefer the mesh contributing the most blue overlap shells. This
            # distinguishes a blue original from its red mirrored copies even
            # when a mesh also contains a few red manual overlaps.
            return (
                -blue_shells,
                red_shells,
                -coverage,
                object_rank.get(object_name, len(object_rank)),
                object_name,
            )

        anchor = min(component, key=anchor_score)
        anchors.append(anchor)

        unresolved = []
        for group in related:
            if any(id(shell) in kept for shell in group):
                continue
            local = [shell for shell in group if shell.owner == anchor]
            # A mesh may participate in only part of a connected overlap family.
            # Resolve the remaining stacks in this same analysis, not on the next
            # user click. Already resolved stacks and their keepers stay fixed.
            if not local:
                unresolved.append(group)
                continue
            # An anchor can contain several coincident shells, or only flipped
            # shells in this particular stack even when other stacks are blue.
            # Choose exactly one local original, preferring any unflipped copy
            # before mesh coherence. All-red stacks still retain one shell.
            keeper = min(group,key=lambda shell:(not shell.is_blue,
                         shell.owner != anchor,object_rank[shell.owner],shell.shell_id))
            keepers.append(keeper)
            kept.add(id(keeper))
            movers.extend(shell for shell in group if shell is not keeper)

        # At least one group is consumed per iteration: the anchor comes from
        # related. Repartition only the unresolved groups to preserve coherent
        # choices across all shells that can share an original.
        pending.extend(_component_groups(unresolved))

    return Plan(
        shells=shells,
        groups=groups,
        keepers=keepers,
        movers=movers,
        anchors=anchors,
        preferred_keepers=preferred_keepers,
        ignored_outside_tile=ignored,
        skipped_without_anchor=skipped_without_anchor,
    )


def _summary(plan: Plan) -> str:
    blue_keepers = sum(shell.is_blue for shell in plan.keepers)
    lines = [
        "Meshes analysed: {:,}".format(len({shell.shape for shell in plan.shells})),
        "UV shells analysed: {:,}".format(len(plan.shells)),
        "Overlap stacks: {:,}".format(len(plan.groups)),
        "Original shells kept: {:,} (blue: {:,})".format(len(plan.keepers), blue_keepers),
        "Shells to move: {:,}".format(len(plan.movers)),
    ]
    if plan.preferred_keepers:
        lines.append("User originals kept: {:,}".format(len(plan.preferred_keepers)))
    if plan.anchors:
        lines.append("Automatic originals: {:,}".format(len(plan.anchors)))
    if plan.ignored_outside_tile:
        lines.append("Ignored outside source tile: {:,}".format(plan.ignored_outside_tile))
    if plan.skipped_without_anchor:
        lines.append(
            "Stacks left unchanged (not present on anchor): {:,}".format(
                plan.skipped_without_anchor
            )
        )
    if not plan.groups:
        lines.append("No UV shell overlaps reached 50% coverage.")
    return "\n".join(lines)


_last_analysis = None


def analyse(
    source_tile: Tuple[int, int] = (0, 0),
    source_tile_only: bool = False,
) -> Plan:
    """Find copies among the current selected shells, in any tile by default."""
    global _last_analysis
    # Always use the live selection, including when it equals the previous
    # results. Replaying a wider selection would include unselected originals.
    original_selection = cmds.ls(selection=True, long=True) or []
    plan = build_plan(source_tile, source_tile_only)
    message = _summary(plan)
    print("\n{} {}\n{}".format(TITLE, VERSION, message))
    om.MGlobal.displayInfo("Move Overlaps: {} stacks, {} shells to move.".format(
        len(plan.groups), len(plan.movers)
    ))
    _select_uv_shells(plan.movers)
    _last_analysis = (
        plan,
        source_tile,
        source_tile_only,
        _uv_ids_for_shells(plan.movers),
        original_selection,
    )
    return plan


def select_tile(tile, shapes=None):
    """Select whole visible shells contained in a tile on the scoped meshes."""
    import uv_straight as uv
    from uv_straight_pack import _visible_faces, _uv_face_group_mode
    from uv_straight_groups import face_shells
    from uv_straight_materials import packing_materials, packing_mask
    shapes = _uv_editor_shapes() if shapes is None else shapes
    meshes = []
    selected = _selected_uv_ids_by_shape()
    for shape in shapes:
        if not cmds.objExists(shape):continue
        selection = om.MSelectionList();selection.add(shape)
        path = selection.getDagPath(0)
        if not path.isVisible():continue
        mesh = uv.Mesh(path)
        mesh.selected = selected.get(shape,set())
        meshes.append(mesh)
    materials = packing_materials(meshes)
    face_group = _uv_face_group_mode()
    u,v = tile;components = [];count = 0;cache = {}
    for mesh in meshes:
        visible = _visible_faces(mesh.path,face_group)
        if materials is not None:visible &= packing_mask(mesh.name,materials,cache)[0]
        shown = {owner for owner,faces in face_shells(mesh).items() if faces<=visible}
        for ids in mesh.all_shells():
            if int(mesh.shell_ids[min(ids)]) not in shown:continue
            points = [mesh.points[i] for i in ids]
            if all(u-TILE_EPSILON<=x<=u+1+TILE_EPSILON and
                   v-TILE_EPSILON<=y<=v+1+TILE_EPSILON for x,y in points):
                # A degenerate shell sitting on a boundary belongs to only one
                # tile. Nondegenerate shells touching a boundary stay inside.
                center = (sum(x for x,y in points)/len(points),sum(y for x,y in points)/len(points))
                if (math.floor(center[0]),math.floor(center[1])) != (u,v):continue
                components.extend(mesh.components(ids));count += 1
    # Keep every mesh in the UV Editor, so the next tile finds its shells too.
    uv.select_uv_shell_components(components, [mesh.name for mesh in meshes])
    return count


def move(
    offset: Tuple[float, float] = (1.0, 0.0),
    source_tile: Tuple[int, int] = (0, 0),
    source_tile_only: bool = True,
) -> Plan:
    global _last_analysis
    current_uvs = _selected_uv_ids_by_shape()
    original_selection = None
    if (
        _last_analysis is not None
        and _last_analysis[1] == source_tile
        and _last_analysis[2] == source_tile_only
        and current_uvs == _last_analysis[3]
    ):
        plan = _last_analysis[0]
        original_selection = _last_analysis[4]
    else:
        plan = build_plan(source_tile, source_tile_only)
    _last_analysis = None
    if not plan.movers:
        om.MGlobal.displayWarning("Move Overlaps: no stacked shells to move.")
        if original_selection is not None:
            if original_selection:
                cmds.select(original_selection, replace=True)
            else:
                cmds.select(clear=True)
        return plan

    move_by_shape: Dict[str, set] = defaultdict(set)
    for shell in plan.movers:
        move_by_shape[shell.shape].update(shell.uv_ids)

    cmds.undoInfo(openChunk=True, chunkName=TITLE)
    try:
        for shape, uv_ids in move_by_shape.items():
            components = ["{}.map[{}]".format(shape, uv_id) for uv_id in sorted(uv_ids)]
            cmds.polyEditUV(
                components,
                relative=True,
                uValue=float(offset[0]),
                vValue=float(offset[1]),
            )
    finally:
        cmds.undoInfo(closeChunk=True)

    om.MGlobal.displayInfo(
        "Move Overlaps: moved {} shells by U {}, V {}. Undo is one step.".format(
            len(plan.movers), offset[0], offset[1]
        )
    )
    if original_selection is not None:
        if original_selection:
            cmds.select(original_selection, replace=True)
        else:
            cmds.select(clear=True)
    return plan


def flip(axis):
    """Flip selected UV shells around their individual bounding-box centers."""
    import uv_straight as uv
    axis = str(axis).upper()
    if axis not in ('U', 'V'):
        raise ValueError("Flip axis must be 'U' or 'V'.")
    _, meshes = uv._selection()
    plans, count = [], 0
    coordinate = 0 if axis == 'U' else 1
    for mesh in meshes:
        positions = {}
        for shell in mesh.shells():
            values = [mesh.points[index][coordinate] for index in shell]
            pivot = (min(values)+max(values))*.5
            for index in shell:
                point = list(mesh.points[index])
                point[coordinate] = 2.*pivot-point[coordinate]
                positions[index] = tuple(point)
            count += 1
        plans.append((mesh, positions))
    if not count:
        raise ValueError('Select one or more UV shells to flip.')
    with uv._undo('ShellShifter Flip ' + axis):
        for mesh, positions in plans:
            mesh.write(positions)
    return count


_move_shell_cache=OrderedDict()

ROTATION_OPTION='uvStraightShellRotationAngle'


def rotation_angle():
    return float(cmds.optionVar(query=ROTATION_OPTION)) if cmds.optionVar(exists=ROTATION_OPTION) else 90.


def set_rotation_angle(value):
    value=float(value)
    if not math.isfinite(value) or not 0.<=value<=360.:raise ValueError('Rotation angle must be between 0 and 360 degrees.')
    cmds.optionVar(floatValue=(ROTATION_OPTION,value))


def rotate_selected_shells(degrees):
    """Rotate all touched whole shells about their shared UV vertex centroid."""
    import numpy as np
    import uv_straight as uv
    from uv_straight_pack_commit import commit
    from uv_straight_native import uv_edit
    degrees=float(degrees)
    if not math.isfinite(degrees):raise ValueError('Rotation angle must be finite.')
    angle=math.radians(degrees%360.);c,s=math.cos(angle),math.sin(angle)
    c=0. if abs(c)<1.e-14 else c;s=0. if abs(s)<1.e-14 else s
    matrix=np.array([[c,-s],[s,c]])
    meshes={}
    for shape,ids in _selected_uv_ids_by_shape().items():
        fn=_mesh_fn(shape);uv_set=fn.currentUVSetName();handle=om.MObjectHandle(fn.object())
        key=(handle.hashCode(),uv_set)
        if key not in meshes:meshes[key]=(fn,handle,uv_set,set())
        meshes[key][3].update(ids)
    snapshots=[];shell_count=0;total=np.zeros(2);uv_count=0
    for fn,handle,uv_set,selected in meshes.values():
        labels=_move_shell_labels(fn,handle,uv_set)
        chosen=np.fromiter((i for i in selected if 0<=i<len(labels)),dtype=np.int64)
        if not len(chosen):continue
        wanted=np.unique(labels[chosen]);shell_count+=len(wanted)
        if degrees%360.==0.:continue
        before=np.array(fn.getUVs(uv_set),dtype=float).T
        moved=np.flatnonzero(np.isin(labels,wanted))
        total+=before[moved].sum(axis=0);uv_count+=len(moved)
        snapshots.append((fn,handle,uv_set,before,moved,len(wanted)))
    if not shell_count:raise ValueError('Select one or more UV shells to rotate.')
    if not uv_count:return shell_count
    # One center across meshes and UV tiles. Instances share one UV array and
    # must not contribute twice to its mass or receive a second transform.
    pivot=total/uv_count;entries=[]
    for fn,handle,uv_set,before,moved,count in snapshots:
        after=before.copy();after[moved]=(before[moved]-pivot)@matrix.T+pivot
        if not np.isfinite(after).all() or np.max(np.abs(after))>np.finfo(np.float32).max:
            raise ValueError('Rotation exceeds the UV coordinate range.')
        entry=dict(handle=handle,uv_set=uv_set,before=before.T.tolist(),after=after.T.tolist(),ids=moved.tolist(),shells=count)
        # Guide axes follow the transformed shell, as with Orient Shells.
        if fn.hasAttribute(uv.MARK_ATTR):
            mesh=uv.Mesh(om.MDagPath.getAPathTo(fn.object()));current=uv._marks(mesh);groups=[];moved=set(moved)
            for original in current:
                group=dict(original)
                if group['ids'] and set(group['ids'])<=moved:
                    span=np.ptp(after[group['ids']],axis=0);group['axis']='H' if span[0]>=span[1] else 'V'
                groups.append(group)
            if groups!=current:
                data=uv._mark_data(mesh);data[uv_set]=uv._mark_entry(mesh,groups)
                entry['attributes']={uv.MARK_ATTR:json.dumps(data)}
        entries.append(entry)
    if entries:
        with uv_edit(),uv._undo('ShellShifter Rotate Shells'):
            commit(entries)
    return shell_count


def _move_shell_labels(fn,handle,uv_set):
    """Reuse shell connectivity only while the full UV assignment matches."""
    import numpy as np
    counts,ids=fn.getAssignedUVs(uv_set)
    signature=(fn.numUVs(uv_set),np.asarray(counts,dtype=np.int32).tobytes(),
               np.asarray(ids,dtype=np.int32).tobytes())
    key=(handle.hashCode(),uv_set);entry=_move_shell_cache.get(key)
    if (entry is None or not entry[0].isValid() or not entry[0].isAlive() or
            entry[0].object()!=handle.object() or entry[1]!=signature):
        from uv_straight_groups import uv_shells
        _,labels=uv_shells(fn,uv_set)
        entry=(handle,signature,np.asarray(labels,dtype=np.int32))
        _move_shell_cache[key]=entry
    _move_shell_cache.move_to_end(key)
    # Bounded per-session storage; handles never keep deleted scene nodes alive.
    size=lambda item:len(item[2])+sum(len(data)//4 for data in item[1][1:])
    total=sum(size(item) for item in _move_shell_cache.values())
    while _move_shell_cache and (len(_move_shell_cache)>16 or total>1000000):
        _,removed=_move_shell_cache.popitem(last=False);total-=size(removed)
    return entry[2]


def move_selected_shells(offset=(1.0, 0.0)):
    """Move every UV shell touched by the current selection."""
    import uv_straight as uv
    try:
        u_value, v_value = (float(value) for value in offset)
    except (TypeError, ValueError):
        raise ValueError('Move offset must contain U and V values.')
    if not all(map(math.isfinite, (u_value, v_value))):
        raise ValueError('Move offset must contain finite U and V values.')

    import numpy as np
    from uv_straight_pack_commit import commit
    from uv_straight_native import uv_edit
    selected=_selected_uv_ids_by_shape()
    # Only UV arrays and shell IDs are needed for translation. Avoid Mesh's
    # per-face/edge geometry walk and thousands of flattened component strings.
    meshes={}
    for shape,ids in selected.items():
        fn=_mesh_fn(shape);uv_set=fn.currentUVSetName();handle=om.MObjectHandle(fn.object())
        key=(handle.hashCode(),uv_set)
        if key not in meshes:meshes[key]=(fn,handle,uv_set,set())
        meshes[key][3].update(ids) # DAG instances share the same physical UVs.
    entries=[]
    shell_count = 0
    for fn,handle,uv_set,ids in meshes.values():
        labels=_move_shell_labels(fn,handle,uv_set)
        chosen=np.fromiter((i for i in ids if 0<=i<len(labels)),dtype=np.int64)
        if not len(chosen):continue
        wanted=np.unique(labels[chosen]);uv_ids=np.flatnonzero(np.isin(labels,wanted))
        shell_count+=len(wanted)
        if (u_value,v_value)==(0.,0.):continue
        before=np.array(fn.getUVs(uv_set),dtype=np.float64);after=before.copy()
        after[:,uv_ids]+=np.array([[u_value],[v_value]])
        if not np.isfinite(after[:,uv_ids]).all() or np.max(np.abs(after[:,uv_ids]))>np.finfo(np.float32).max:
            raise ValueError('Move offset exceeds the UV coordinate range.')
        entries.append(dict(handle=handle,uv_set=uv_set,before=before.tolist(),after=after.tolist(),
                            ids=uv_ids.tolist(),shells=len(wanted),offset=(u_value,v_value)))
    if not shell_count:
        raise ValueError('Select one or more UV shells to move.')

    if entries:
        # One native command owns all arrays, pins and history-backed updates.
        # It leaves selection/masks untouched and rolls every mesh back on error.
        with uv_edit(),uv._undo('ShellShifter Move Selected Shells'):
            commit(entries)
    om.MGlobal.displayInfo(
        'ShellShifter: moved {} selected shell{} by U {}, V {}.'.format(
            shell_count, '' if shell_count == 1 else 's', u_value, v_value))
    return shell_count


class _Window:
    def __init__(self) -> None:
        self.output = None
        self.source_u = None
        self.source_v = None
        self.tile_only = None
        self.offset_u = None
        self.offset_v = None

    def values(self):
        return dict(
            source_tile=(
                cmds.intField(self.source_u, query=True, value=True),
                cmds.intField(self.source_v, query=True, value=True),
            ),
            source_tile_only=cmds.checkBox(self.tile_only, query=True, value=True),
        )

    def on_analyse(self, *_):
        try:
            plan = analyse(**self.values())
            cmds.scrollField(self.output, edit=True, text=_summary(plan))
        except Exception as error:
            cmds.scrollField(self.output, edit=True, text="ERROR: {}".format(error))
            om.MGlobal.displayError(str(error))

    def on_move(self, *_):
        try:
            offset = (
                cmds.floatField(self.offset_u, query=True, value=True),
                cmds.floatField(self.offset_v, query=True, value=True),
            )
            plan = move(offset=offset, **self.values())
            cmds.scrollField(self.output, edit=True, text=_summary(plan))
        except Exception as error:
            cmds.scrollField(self.output, edit=True, text="ERROR: {}".format(error))
            om.MGlobal.displayError(str(error))

    def on_check(self, *_):
        try:
            overlaps = check_overlaps()
            cmds.scrollField(
                self.output,
                edit=True,
                text="Check Overlaps\nOverlapping UV shells selected: {}".format(
                    len(overlaps)
                ),
            )
        except Exception as error:
            cmds.scrollField(self.output, edit=True, text="ERROR: {}".format(error))
            om.MGlobal.displayError(str(error))

    def create(self):
        if cmds.window(WINDOW, exists=True):
            cmds.deleteUI(WINDOW)
        cmds.window(WINDOW, title="{}  {}".format(TITLE, VERSION), sizeable=False)
        cmds.columnLayout(adjustableColumn=True, rowSpacing=6, width=440)
        cmds.text(
            label="Select meshes/groups. Welded geometry is one original.",
            align="left",
        )
        cmds.separator(style="in", height=8)

        cmds.rowLayout(numberOfColumns=5, adjustableColumn=5)
        cmds.text(label="Source tile  U")
        self.source_u = cmds.intField(value=0, width=45)
        cmds.text(label="  V")
        self.source_v = cmds.intField(value=0, width=45)
        self.tile_only = cmds.checkBox(label="Only this tile", value=True)
        cmds.setParent("..")

        cmds.rowLayout(numberOfColumns=5, adjustableColumn=5)
        cmds.text(label="Move by       U")
        self.offset_u = cmds.floatField(value=1.0, precision=3, width=65)
        cmds.text(label="  V")
        self.offset_v = cmds.floatField(value=0.0, precision=3, width=65)
        cmds.text(label="  (next tile = U 1, V 0)", align="left")
        cmds.setParent("..")

        cmds.rowLayout(
            numberOfColumns=3,
            adjustableColumn=3,
            columnWidth3=(143, 143, 144),
        )
        cmds.button(label="Analyse", command=self.on_analyse, height=32)
        cmds.button(label="Check Overlaps", command=self.on_check, height=32)
        cmds.button(label="Move overlaps", command=self.on_move, height=32)
        cmds.setParent("..")

        self.output = cmds.scrollField(
            editable=False,
            wordWrap=False,
            height=150,
            text="Ready. Analyse does not modify UVs.",
        )
        cmds.text(
            label="All-red stacks keep one complete welded mesh as original.",
            align="left",
        )
        cmds.showWindow(WINDOW)
        return WINDOW


_window = None


def show():
    global _window
    _window = _Window()
    return _window.create()


if __name__ == "__main__":
    show()
