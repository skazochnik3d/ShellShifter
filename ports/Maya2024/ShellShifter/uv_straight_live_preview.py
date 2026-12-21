"""Read-only viewport colors. Maya reads happen before VP2 draw callbacks.

Face colors are drawn by the live VP2 layer instead of mesh color sets: color
sets on a mesh with history add nodes that Maya's Undo does not know about.
"""
from operator import itemgetter
from types import SimpleNamespace
from uv_straight_deps import np
import maya.api.OpenMaya as om
import maya.api.OpenMayaUI as omui
import maya.cmds as cmds
import uv_straight_live_draw_state as state
from uv_straight_colors import DISTORTION_NEUTRAL


def distortion_layer(items):
    """Neutral-centred distortion CPV values -> alpha-blended layer colors."""
    result = []
    for face, rgba in items:
        if rgba == DISTORTION_NEUTRAL:
            continue
        strength = 2.*max(abs(value-.5) for value in rgba[:3])
        if strength <= 0.:
            continue
        result.append((face, tuple(.5+(value-.5)/strength for value in rgba[:3]) + (.65*strength,)))
    return result


BUCKETS = 64  # Up to this many colors, every color is its own mesh.


def build_mesh(path, items, edges=True):
    """items: (face list, rgba list)."""
    """One indexed triangle mesh; a vertex is split only where its normal or face color differs."""
    fn = om.MFnMesh(path)
    counts, vertices = fn.getTriangles()
    counts = np.array(counts, dtype=np.int64)
    polygon_sizes, polygon_vertices = fn.getVertices()
    _, normal_ids = fn.getNormalIds()
    faces = np.fromiter(items[0], dtype=np.int64, count=len(items[0]))
    colors = np.array(items[1], dtype=np.float64).reshape(-1, 4)
    keep = (faces >= 0) & (faces < len(counts))
    if not keep.any():
        return None
    palette, inverse = np.unique(colors[keep], axis=0, return_inverse=True)
    face_color = np.full(len(counts), -1, dtype=np.int64)
    face_color[faces[keep]] = inverse.reshape(-1)
    corner_face = np.repeat(np.repeat(np.arange(len(counts)), counts), 3)
    corner_color = face_color[corner_face]
    corners = np.array(vertices, dtype=np.int64)
    shown = corner_color >= 0
    if not shown.any():
        return None
    points = np.array(fn.getPoints(om.MSpace.kWorld))[:, :3]
    # Triangle corner -> face-vertex -> Maya's own normal, so hard edges stay hard.
    vertex_count = len(points)
    face_vertex = (np.repeat(np.arange(len(counts)), np.array(polygon_sizes, dtype=np.int64))*vertex_count +
                   np.array(polygon_vertices, dtype=np.int64))
    order = np.argsort(face_vertex, kind='stable')
    corner_key = corner_face[shown]*vertex_count + corners[shown]
    corner_normal = np.array(normal_ids, dtype=np.int64)[
        order[np.searchsorted(face_vertex[order], corner_key)]]
    normals = np.array(fn.getNormals(om.MSpace.kWorld), dtype=np.float64).reshape(-1, 3)
    # The depth priority in the draw plugin keeps the layer over the shaded mesh;
    # this offset only helps where that priority is not enough.
    extent = float(np.ptp(points, axis=0).max()) if len(points) else 1.
    def part(key, count):
        unique, index = np.unique(key, return_inverse=True)
        used = unique // count
        used_vertices, used_normals = used // len(normals), used % len(normals)
        lifted = points[used_vertices] + normals[used_normals]*(max(extent, 1.)*2e-6)
        return unique % count, SimpleNamespace(
            points=om.MPointArray(lifted.tolist()), normals=om.MVectorArray(normals[used_normals].tolist()),
            colors=None, color=None, index=om.MUintArray(index.reshape(-1).astype(np.uint32).tolist()))
    shown_corners, shown_colors = corners[shown], corner_color[shown]
    if len(palette) > BUCKETS:
        # Many colors (distortion): one mesh with per-vertex colors.
        values, single = part((shown_corners*len(normals) + corner_normal)*len(palette) + shown_colors, len(palette))
        single.colors = om.MColorArray(palette[values].tolist())
        parts = [single]
    else:
        # Few colors (texel density, groups): one mesh per color, so new colors
        # for the same faces only swap the draw color (recolor()).
        parts = []
        for color in range(len(palette)):
            mask = shown_colors == color
            if mask.any():
                parts.append(part(shown_corners[mask]*len(normals) + corner_normal[mask], 1)[1])
                parts[-1].color = color
                parts[-1].rgba = tuple(palette[color])
    return SimpleNamespace(parts=parts, faces=faces, face_list=faces.tolist(), keep=keep, inverse=inverse.reshape(-1),
                           palette=palette if len(palette) <= BUCKETS else None,
                           edges=polygon_edges(fn, polygon_sizes, polygon_vertices, face_color >= 0, points, extent)
                           if edges else None)


def polygon_edges(fn, polygon_sizes, polygon_vertices, colored, points, extent):
    """Line pairs for the polygon edges of colored faces: the layer hides Maya's own wireframe."""
    sizes = np.array(polygon_sizes, dtype=np.int64)
    starts = np.cumsum(sizes) - sizes
    following = np.arange(len(polygon_vertices)) + 1
    following[starts + sizes - 1] = starts
    shown = np.repeat(colored, sizes)
    vertices = np.array(polygon_vertices, dtype=np.int64)
    a, b = vertices[shown], vertices[following][shown]
    pairs = np.unique(np.sort(np.stack((a, b), axis=1), axis=1), axis=0)
    if not len(pairs):
        return None
    # Slightly above the colored layer, so the lines win the depth test.
    normals = np.array(fn.getVertexNormals(False, om.MSpace.kWorld), dtype=np.float64).reshape(-1, 3)
    lifted = points + normals*(max(extent, 1.)*4e-6)
    return om.MPointArray(lifted[pairs.reshape(-1)].tolist())


def recolor(drawn, items):
    """The same faces in the same color groups with other colors: reuse the geometry. None otherwise."""
    if drawn is None or drawn.palette is None or len(items[0]) != len(drawn.faces):
        return None
    if items[0] != drawn.face_list:
        return None
    # Payloads share one color tuple per shell: group by object identity (fast),
    # then compare the few distinct values per old color.
    colors = items[1]
    ids = np.fromiter(map(id, colors), dtype=np.int64, count=len(colors))
    _, first, which = np.unique(ids, return_index=True, return_inverse=True)
    pairs = np.unique(drawn.inverse*len(first) + which.reshape(-1)[drawn.keep])
    palette = np.zeros_like(drawn.palette)
    seen = set()
    for pair in pairs.tolist():
        index, rgba = pair // len(first), tuple(map(float, colors[first[pair % len(first)]]))
        if index in seen and tuple(palette[index]) != rgba:
            return None  # Faces of one old color now differ: the groups changed.
        palette[index] = rgba
        seen.add(index)
    parts = [SimpleNamespace(**{**vars(part), 'rgba': tuple(palette[part.color])}) for part in drawn.parts]
    return SimpleNamespace(**{**vars(drawn), 'parts': parts, 'palette': palette})


class LiveViewportPreview:
    def __init__(self):
        self.groups = {}       # shape -> ((face list, rgba list), drawn mesh or None)
        self.face_paths = {}   # shape -> MDagPath
        self.watches = {}      # shape -> callback ids
        self.dirty = set()
        self.panel_shapes = {}
        self.source = None
        self.face_payload = None
        self.distortion_cache = {}
        self.wire = True       # mesh lines over the colors; Distortion shows none

    def _wire(self, wire):
        if wire != self.wire:
            self.wire = wire
            self.dirty.update(self.groups)  # rebuild with or without the lines

    def _dirty_face_geometry(self, node, plug, shape):
        if plug.partialName(useLongNames=True).startswith(('outMesh', 'inMesh', 'pnts', 'visibility')):
            self.dirty.add(shape)

    def _dirty_matrix(self, path, flags, shape):
        self.dirty.add(shape)

    def set_faces(self, payload):
        """Draw (shape, face, rgba) colors without changing any scene attribute."""
        self._wire(True)
        if payload is self.face_payload and not self.dirty:
            return self.show(None)
        self.face_payload = payload
        # Two flat lists per shape and no per-face loop: this runs on every contrast slider step.
        shapes = dict.fromkeys(map(itemgetter(0), payload))
        if len(shapes) == 1:
            by_shape = {next(iter(shapes)): (list(map(itemgetter(1), payload)), list(map(itemgetter(2), payload)))}
        else:
            by_shape = {shape: ([], []) for shape in shapes}
            for shape, face, rgba in payload:
                lists = by_shape[shape]
                lists[0].append(face)
                lists[1].append(rgba)
        self.show(by_shape)

    def set_distortion(self, colors_by_shape, shapes):
        """Distortion CPV payload per shape; conversions are cached per source list."""
        self._wire(False)
        by_shape = {}
        for shape in shapes:
            source = colors_by_shape.get(shape)
            if not source:
                continue
            cached = self.distortion_cache.get(shape)
            if cached is None or cached[0] is not source:
                layer = distortion_layer((face, rgba) for _, face, rgba in source)
                cached = (source, ([face for face, _ in layer], [rgba for _, rgba in layer]))
                self.distortion_cache[shape] = cached
            if cached[1][0]:
                by_shape[shape] = cached[1]
        for shape in set(self.distortion_cache) - set(by_shape):
            del self.distortion_cache[shape]
        self.face_payload = None
        self.show(by_shape)

    def show(self, by_shape):
        """by_shape None keeps the current colors and only redraws dirty shapes."""
        changed = False
        if by_shape is not None:
            for shape in set(self.groups) - set(by_shape):
                self._forget(shape)
                changed = True
        wanted = by_shape if by_shape is not None else {shape: group[0] for shape, group in self.groups.items()}
        for shape, items in wanted.items():
            path = self.face_paths.get(shape)
            if path is None:
                selection = om.MSelectionList()
                try:
                    selection.add(shape)
                    path = selection.getDagPath(0)
                except RuntimeError:
                    continue
                self.face_paths[shape] = path
                self.watches[shape] = [
                    om.MNodeMessage.addNodeDirtyPlugCallback(path.node(), self._dirty_face_geometry, shape),
                    om.MDagMessage.addWorldMatrixModifiedCallback(path, self._dirty_matrix, shape)]
                self.dirty.add(shape)
            visible = path.isValid() and path.isVisible()
            previous = self.groups.get(shape)
            if (previous is not None and shape not in self.dirty and previous[0] == items and
                    (previous[1] is not None) == visible):
                continue
            if previous is not None and shape not in self.dirty and visible:
                drawn = recolor(previous[1], items)
                if drawn is not None:
                    self.groups[shape] = (items, drawn)
                    changed = True
                    continue
            self.dirty.discard(shape)
            try:
                drawn = build_mesh(path, items, self.wire) if visible and items[0] else None
            except RuntimeError:
                drawn = None
            self.groups[shape] = (items, drawn)
            changed = True
        if changed:
            self._publish()

    def _forget(self, shape):
        for callback in self.watches.pop(shape, ()):
            try:
                om.MMessage.removeCallback(callback)
            except RuntimeError:
                pass
        self.face_paths.pop(shape, None)
        self.groups.pop(shape, None)
        self.dirty.discard(shape)

    def set_panel_shapes(self, panels):
        if panels == self.panel_shapes:
            return
        self.panel_shapes = panels
        if self.source is not None:
            self._publish()

    def _publish(self):
        def pack(shapes):
            return SimpleNamespace(meshes=[self.groups[shape][1] for shape in shapes
                                           if self.groups[shape][1] is not None])
        self.source = pack(list(self.groups))
        self.source.by_panel = {panel: pack([shape for shape in self.groups if shape in allowed])
                                for panel, allowed in self.panel_shapes.items()}
        state.VIEWPORT_WIREFRAME = cmds.displayPref(query=True, wireframeOnShadedActive=True) != 'none'
        state.VIEWPORT_PAYLOAD = self.source
        omui.M3dView.scheduleRefreshAllViews()

    def clear(self):
        active = self.source is not None
        for shape in list(self.watches):
            self._forget(shape)
        self.groups.clear()
        self.face_paths.clear()
        self.dirty.clear()
        self.face_payload = None
        self.distortion_cache.clear()
        self.source = None
        state.VIEWPORT_PAYLOAD = None
        if active:
            omui.M3dView.scheduleRefreshAllViews()
