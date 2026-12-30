"""UVSpeed (formerly ViewFlow), for Maya 2025, 2026 and 2027: UV Shell marquee, GPU UV navigation, input coalescing, UV Toolkit shell counts and selection key, index-preserving nudge.

2.9.14: the same file works in Maya 2025 and 2026.
2.9.13: hover, clicks, boxes and W drags no longer ask every mesh, in all component modes and on real scenes
(several UV sets, instances, hidden meshes, smooth preview). ShellShifter's layers stay visible and move along.
2.9.8: empty-space deselection, UV set menu and Phong lookup on Maya 2027.
2.9.7: GPU W for complete shells selected as UV points, including multi-mesh selections.
2.9.6: every Alt gesture of Maya runs in the GPU view, in all component modes, and the picture has the
colours, UV borders and selection of Maya. A repeated Alt key no longer ends a gesture. Offline build.
2.9.5: GPU navigation, hover and indexed shell selection.
2.1: packed raw-array cache check, zero-copy float32/int32
views, precomputed float64 edge deltas and one batched shell SAT pass for
the UV marquee.
Set optionVar viewFlowDisableMarqueeShellBounds=1 to restore the 2.0 ShellIndex
algorithm without touching the rest of the plugin.

2.2.2: ShellShifter's pins and group squares are drawn in the same frame as the UVs;
faces hidden in the UV editor are neither drawn nor picked by the marquee.
2.2.3: the tile outline of Packing is drawn in that frame too.
2.3.0: new versions are offered from GitHub releases.
2.3.1: the check no longer depends on the GitHub API request limit.
2.4.0: a click in the UV Editor goes straight to Maya and only the marquee rectangle is drawn here;
shell counts are cached for faces too; marquee and GPU data are rebuilt faster after UV edits.
optionVars that restore 2.3.1: viewFlowMarqueeGateAtPress=0, viewFlowDisableMarqueePrecheck=1,
viewFlowDisableShellStatsPolygon=1, viewFlowDisableMarqueeRebind=1, viewFlowDisableGPUArrayPack=1,
viewWNormalizeSelection=0 (the faster first Move of one large shell).
Off by default: viewFlowDiagnostics=1 writes UVSpeed-diagnostics.jsonl to the temporary folder.
2.6.0: UVSpeed menu > GPU Move (W + MMB), viewWGPUDrag=1.
2.8.4: no Q picks from an index that is being rebuilt, the index returns after an error by itself,
an update never replaces a newer version and Maya sessions install one at a time.
2.8.3: the smooth preview cap is gone; scenes keep their own smoothing.
2.8.0: color-managed texture and UV display settings during GPU W.
2.7.0: shared multi-mesh UV snapshot for plain Q clicks and GPU W.
2.6.1: drag the W centre or U/V arrows with LMB in the same preview mode.
2.5.0: exact layout snapshots shared by Move and Toolkit, public Maya API bulk reads.
viewFlowDisableIndexCache=1 restores 2.4 reads and invalidation.
viewFlowDisableStatsReuse=1 disables count reuse across UV edits only.

"""
import copy
import gc
import hashlib
import json
import math
import os
import re
import struct
import sys
import tempfile
import threading
from time import perf_counter, strftime
from types import MethodType, SimpleNamespace

from maya import cmds, utils
from maya.api import OpenMaya as om
from PySide6.QtGui import QCursor, QImage, QMouseEvent, QPainter, QPen, QRegion
from PySide6.QtCore import QLine, QRectF, QPoint, QPointF, QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QWidget, QApplication, QMenu, QMessageBox
import shiboken6

VERSION = '2.9.14'  # UVSpeed 2.9, offline build.


def maya_useNewAPI():
    pass


_instance = None
_exit_callback = None
E = QEvent.Type
B = Qt.MouseButton
K = Qt.KeyboardModifier


def option(name, default=0):
    return cmds.optionVar(q=name) if cmds.optionVar(exists=name) else default


def stock_digest(raw):
    """SHA-256 of a MEL file of Maya without its copyright line, the only difference between Maya 2025 and 2027."""
    return hashlib.sha256(re.sub(rb'// Copyright \d{4} Autodesk[^\r\n]*', b'', raw, count=1)).hexdigest()


def locked_display(path):
    """The object is shown as a template or a reference, by itself or by its layer: Maya does not pick it."""
    info = path.getDrawOverrideInfo()
    return path.isTemplated() or info.overrideEnabled and info.displayType!=info.kDisplayTypeNormal


def int_array(values):
    """MIntArray as a read-only NumPy array. np.asarray converts it element by element, 1.5 times slower."""
    import numpy as np
    return np.frombuffer(struct.pack('<%di' % len(values), *values), np.int32)


def edge_keys(a, b, np):
    """One number for an undirected edge between UVs or vertices a and b."""
    return np.minimum(a, b).astype(np.uint64) << np.uint64(32) | np.maximum(a, b).astype(np.uint64)


def uv_edges(ids, nxt, labels, np):
    """Every undirected UV edge once as a pair of UV ids, sorted by shell, and whether it is a UV border."""
    keys = edge_keys(ids, nxt, np)
    keys.sort()
    keep = np.r_[True, keys[1:] != keys[:-1]][:len(keys)]
    border = np.diff(np.r_[np.flatnonzero(keep), len(keys)]) == 1
    keys = keys[keep]
    pairs = np.column_stack((keys >> np.uint64(32), keys & np.uint64(0xffffffff))).astype(np.int32)
    order = np.argsort(labels[pairs[:,0]], kind='stable')
    return pairs[order], border[order]


def shell_starts(labels, size, np):
    """First row of every shell, and the end, in rows that are sorted by shell."""
    return np.searchsorted(labels, np.arange(size+1))


def split_shells(rows, start, chosen, np):
    """(rows of the chosen shells, all others) as lists of slices: a drag copies, it does not search."""
    cuts = start[np.flatnonzero(np.diff(np.r_[False, chosen, False].astype(np.int8)))].tolist()
    inside = [rows[i:j] for i, j in zip(cuts[::2], cuts[1::2])]
    return inside, [rows[i:j] for i, j in zip([0]+cuts[1::2], cuts[::2]+[len(rows)])]


def uv_points(mesh, np):
    """UV coordinates of the current set as an (n, 2) float array."""
    return np.column_stack([np.frombuffer(struct.pack('<%df' % len(a), *a), '<f4') for a in mesh.getUVs()])


def diagnose(kind, **data):
    """One line per finished action, never per mouse move."""
    if not option('viewFlowDiagnostics'):
        return
    try:
        with open(os.path.join(tempfile.gettempdir(), 'UVSpeed-diagnostics.jsonl'), 'a', encoding='utf-8') as file:
            file.write(json.dumps({'time': strftime('%H:%M:%S'), 'kind': kind, **data}) + '\n')
    except OSError:
        pass


class NudgeGate(om.MPxCommand):
    """Read-only gate. Maya executes the actual edit and owns Undo/Redo."""
    name = 'viewFlowCanNudge'
    last_report = None

    @staticmethod
    def eligible():
        return NudgeGate.reason() is None

    @staticmethod
    def reason():
        """None when the fast path is safe, otherwise why Maya keeps polyEditUV."""
        if not cmds.undoInfo(q=True, state=True):
            return 'Undo is off'
        if not cmds.selectType(q=True, meshUVShell=True):
            return 'not in UV Shell selection mode'
        if cmds.softSelect(q=True, softSelectEnabled=True):
            return 'Soft Selection is on'
        if cmds.symmetricModelling(q=True, symmetry=True):
            return 'symmetry is on'
        sel = om.MGlobal.getActiveSelectionList()
        if sel.length() != 1:
            return 'selection is not one object'
        path, comp = sel.getComponent(0)
        if (comp.apiType() != om.MFn.kMeshMapComponent or path.isInstanced()
                or not path.node().hasFn(om.MFn.kMesh)):
            return 'not UVs of one non-instanced mesh'
        part = om.MFnSingleIndexedComponent(comp)
        if part.isComplete or part.hasWeights:
            return 'whole-mesh or weighted UV selection'
        if part.elementCount < 8000:
            return 'small selection (%d UVs)' % part.elementCount
        fn = om.MFnMesh(path)
        shape = path.fullPathName()
        if fn.isFromReferencedFile or fn.isLocked or fn.isIntermediateObject:
            return 'mesh is referenced, locked or intermediate'
        if len(fn.getUVSetNames()) != 1 or fn.currentUVSetName() != 'map1':
            return 'mesh needs exactly one UV set named map1'
        if (cmds.listConnections(shape + '.inMesh', s=True, d=False)
                or cmds.listConnections(shape + '.uvSet', s=True, d=False)):
            return 'mesh has construction history'
        if cmds.getAttr(shape + '.uvSet[0].uvSetPoints', lock=True):
            return 'UV points are locked'
        # Avoid construction history and other attached graph consumers.
        inputs = cmds.listConnections(shape, source=True, destination=False)
        if inputs:
            return 'shape has input connections (%s)' % ', '.join(sorted(set(inputs))[:3])
        outputs = cmds.listConnections(shape, source=False, destination=True) or []
        other = sorted({node for node in outputs if cmds.nodeType(node) != 'shadingEngine'})
        if other:
            return 'shape feeds non-shading nodes (%s)' % ', '.join(other[:3])
        # Keep the native path on already compact selections.
        indices = part.getElements()
        breaks = 0
        last = -1
        for i in indices:
            if i != last + 1:
                breaks += 1
                if breaks >= 2000:
                    break
            last = i
        if breaks < 2000:
            return 'selection is compact (%d index gaps)' % breaks
        free = cmds.polyPinUV(shape + '.map[*]', q=True, unpinned=True)
        if not (free and len(free) == 1 and free[0].endswith('.map[0:%d]' % (fn.numUVs()-1))):
            return 'mesh has pinned UVs'
        return None

    def doIt(self, args):
        try:
            why = self.reason()
        except Exception as exc:
            why = 'check failed: %s' % exc
        ok = why is None
        # One line per change, so repeated arrow presses do not flood the Script Editor.
        report = 'fast polyMoveUV' if ok else 'native polyEditUV, ' + why
        if report != NudgeGate.last_report:
            NudgeGate.last_report = report
            om.MGlobal.displayInfo('UVSpeed nudge: ' + report)
        self.clearResult()
        self.setResult([int(ok)])


class ToolkitMove:
    """Only replace the final relative translation in the known script of Maya."""
    digest = '5dcbf1746ad9c774955631d1b9fc0c801e8268f076cfe6efbae6e56d458e77bd'
    original = None
    marker = None

    def replaced_by_maya(self):
        # The toolkit can source the original procedure again during startup.
        from maya import mel
        return bool(self.original and mel.eval('whatIs "performPolyNudgeUVs"') != self.marker)

    def install(self):
        import os, hashlib
        from pathlib import Path
        from maya import mel
        path = Path(os.environ['MAYA_LOCATION']) / 'scripts/others/performPolyNudgeUVs.mel'
        source = mel.eval('whatIs "performPolyNudgeUVs"')
        self.original = None
        if not source.replace('\\', '/').lower().endswith(path.as_posix().lower()):
            return
        raw = path.read_bytes()
        if stock_digest(raw) != self.digest:
            return
        script = raw.decode('utf-8').replace('\r\n', '\n')
        script = script[script.index('proc setOptionVars'):]
        old = 'evalEcho ($cmd);'
        if script.count(old) != 1:
            return
        new = """
        if ($snapRelative && `exists "viewFlowCanNudge"`) {
            int $vfAllow[] = `viewFlowCanNudge`;
            if ($vfAllow[0]) {
                $cmd = ("polyMoveUV -ch 0 -tu " + $uValue + " -tv " + $vValue);
            }
        }
        evalEcho ($cmd);
        """
        mel.eval(script.replace(old, new))
        self.marker = mel.eval('whatIs "performPolyNudgeUVs"')
        self.original = path.as_posix()

    def close(self):
        from maya import mel
        if self.original and mel.eval('whatIs "performPolyNudgeUVs"') == self.marker:
            mel.eval('source "' + self.original + '";')
        self.original = None


def split_uvs(rows, pairs, moving, np):
    """UV edges that move, stay, and stretch, and which ends of the last ones stay."""
    ends = moving[pairs]
    a, b = ends.T
    bent = a != b
    return [rows[a & b]], [rows[~(a | b)]], rows[bent], ~ends[bent]


def _scratch(api, n):
    """Initialize in native code. Keep both owners alive for the entire buffer lifetime."""
    try:
        values = api.MDoubleArray(n, 0.0)
        return values, api.MScriptUtil(values)
    except (TypeError, AttributeError):
        buf = api.MScriptUtil()
        buf.createFromList([0.0] * n, n)
        return None, buf


class UVIndexCache:
    """One immutable snapshot for the last large mesh, shared on Maya's UI thread."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.owner = self.snapshot = self.buffer = None
        self.capacity = 0

    @staticmethod
    def _bytes(array, dest, capacity):
        n = array.length()
        if not n:
            return b''
        if n > capacity or not dest:
            raise ValueError('index buffer too small')
        array.get(dest)
        return _ct.string_at(int(dest), 4 * n)

    def read(self, path, mesh):
        """Verify UV assignment AND polygon connectivity, even on a clean node."""
        if (option('viewFlowDisableIndexCache') or path.isInstanced()
                or mesh.numFaceVertices > 4000000 or mesh.numPolygons > 4000000):
            return None
        try:
            from maya import OpenMaya as api
            selection = api.MSelectionList()
            name = path.fullPathName()
            selection.add(name)
            legacy_path = api.MDagPath()
            selection.getDagPath(0, legacy_path)
            if selection.length() != 1 or legacy_path.fullPathName() != name:
                return None
            source = api.MFnMesh(legacy_path)
            uvset = mesh.currentUVSetName()
            if source.currentUVSetName() != uvset:
                return None
            counts, ids = api.MIntArray(), api.MIntArray()
            source.getAssignedUVs(counts, ids)
            size = max(mesh.numFaceVertices, mesh.numPolygons, ids.length(), counts.length())
            if not 0 < size <= 4000000:
                return None
            if size > self.capacity:
                self.buffer, self.capacity = _scratch(api, size), size
            # asIntPtr converts the entire backing array. Request it once per read.
            owner, capacity = self.buffer, self.capacity
            dest = owner[1].asIntPtr()
            indices = self._bytes(ids, dest, capacity)
            faces = self._bytes(counts, dest, capacity)
            source.getVertices(counts, ids)
            layout = (faces, indices, self._bytes(counts, dest, capacity), self._bytes(ids, dest, capacity),
                      uvset, mesh.numUVs(), mesh.numVertices)
            node = path.node()
            if (self.owner is not None and self.owner.isValid()
                    and self.owner.object() == node and layout == self.snapshot):
                return self.snapshot
            self.owner = om.MObjectHandle(node)
            self.snapshot = layout
            return layout
        except Exception:
            self.clear()
            return None


class ShellStats:
    """Memoize UV Toolkit's count for one mesh, with exact component equality."""
    proc = 'uvTkUpdateSelectionCompInfo'
    digest = '2f9b7d3a816387e45d645d5f29747725b1ecd7e973515bc1d29b86ee3784ccae'
    limit = 4000000

    def __init__(self, cache=None):
        self.cache = cache
        self.layout = None
        self.pending = False
        self.entries = []
        self.handle = self.callback = self.original = None
        self.checked = False
        self.hits = self.misses = 0

    def install(self):
        from maya import mel
        import hashlib, os
        from pathlib import Path
        path = Path(os.environ['MAYA_LOCATION']) / 'scripts/others/uvTkBuildSelectionOptions.mel'
        source = mel.eval('whatIs "' + self.proc + '"')
        if self.checked and not (self.original and source.endswith(path.name)):
            return  # Once, and again when Maya has read its file anew.
        if not source.endswith(path.name) and source != getattr(mel, '_viewFlowRestored', None):
            return
        self.checked = True
        self.original = None
        try:
            if source.endswith(path.name) and not source.replace('\\', '/').lower().endswith(path.as_posix().lower()):
                return
            data = path.read_text(encoding='utf-8')
            body = data[data.index('global proc ' + self.proc + '()'):
                        data.index('global proc uvTkUpdateSelectionStyleInfo()')].strip()
            if hashlib.sha256(body.encode()).hexdigest() != self.digest:
                return
            # Keep the native expression for unsupported selections.
            old = '$numSelItems = size(`polyEvaluate -activeUVShells`);'
            new = ('int $vfCounts[] = `viewFlowShellCount`; '
                   '$numSelItems = $vfCounts[0]; if ($numSelItems < 0) ' + old)
            # The first selCount is only tested against zero. Avoid turning
            # a fragmented UV component into thousands of MEL strings.
            query = 'int $selCount = size(`ls -sl`);'
            probe = ('int $vfProbe[] = `viewFlowShellCount "probe"`; '
                     'int $selCount = $vfProbe[0]; '
                     'if ($selCount < 0) $selCount = size(`ls -sl`);')
            if body.count(old) == 1 and body.count(query) == 1:
                mel.eval(body.replace(old, new).replace(query, probe))
                self.original = body
        except (OSError, ValueError, RuntimeError) as exc:
            om.MGlobal.displayWarning('UVSpeed UV Toolkit: ' + str(exc))

    def dirty(self, node, plug, *_):
        if self.entries and plug.partialName(useLongNames=True, useFullAttributePath=True).split('[')[0] in (
                'uvSet', 'currentUVSet', 'inMesh', 'outMesh', 'worldMesh', 'cachedInMesh'):
            if self.layout is not None:
                self.pending = True
            else:
                self.entries.clear()

    def clear(self):
        self.layout = None
        self.pending = False
        self.entries.clear()
        if self.callback is not None:
            try:
                om.MMessage.removeCallback(self.callback)
            except RuntimeError:
                pass
            self.callback = self.handle = None

    def close(self):
        self.clear()
        if self.original:
            from maya import mel
            mel.eval(self.original)
            mel._viewFlowRestored = mel.eval('whatIs "' + self.proc + '"')
            self.original = None

    def count(self, probe=False):
        selection = om.MGlobal.getActiveSelectionList()
        if selection.length() != 1:
            return -1
        path, obj = selection.getComponent(0)
        kind = obj.apiType()  # A shell picked in Maya 2027 is a face component.
        if (kind != om.MFn.kMeshMapComponent and
                (kind != om.MFn.kMeshPolygonComponent or option('viewFlowDisableShellStatsPolygon'))
                or not path.node().hasFn(om.MFn.kMesh) or path.isInstanced()):
            return -1
        comp = om.MFnSingleIndexedComponent(obj)
        size = comp.elementCount
        if comp.isComplete or size < 1 or size > self.limit:
            return -1
        if probe:
            return 1
        node = path.node()
        if self.handle is None or not self.handle.isValid() or self.handle.object() != node:
            self.clear()
            self.callback = om.MNodeMessage.addNodeDirtyPlugCallback(node, self.dirty)
            self.handle = om.MObjectHandle(node)
        mesh = om.MFnMesh(path)
        reuse = (self.cache is not None and size >= 5000 and
                 not option('viewFlowDisableStatsReuse') and not option('viewFlowDisableIndexCache'))
        if self.pending or (reuse and self.layout is None):
            # A coordinate-only edit preserves counts. Discard every cached count
            # when a seam, UV assignment, set or polygon changed, even at equal size.
            layout = self.cache.read(path, mesh) if reuse else None
            if layout is None or layout is not self.layout:
                self.entries.clear()
            self.layout, self.pending = layout, False
        signature = (kind, mesh.currentUVSetName(), mesh.numUVs(), mesh.numPolygons, mesh.numFaceVertices, size)
        for i, (key, saved, total) in enumerate(self.entries):
            if signature == key and comp.isEqual(saved):
                self.entries.insert(0, self.entries.pop(i))
                self.hits += 1
                return total
        self.misses += 1
        clock = perf_counter()
        total = len(cmds.polyEvaluate(activeUVShells=True) or [])
        diagnose('shell count', component=obj.apiTypeStr, items=size, hits=self.hits, misses=self.misses,
                 count_ms=round((perf_counter() - clock) * 1000, 1))
        # Maya may reuse the live component. Keep a private copy for equality checks.
        snapshot = om.MFnSingleIndexedComponent()
        saved = snapshot.create(kind)
        snapshot.addElements(comp.getElements())
        self.entries.insert(0, (signature, saved, total))
        while len(self.entries) > 32 or sum(e[0][-1] for e in self.entries) > self.limit:
            self.entries.pop()
        return total


class TreeSelectionKey:
    """UV Toolkit joins `ls -sl` with a quadratic MEL loop on every selection change
    (27 s for 52k ranges). Build the identical string in Python instead."""
    proc = 'uvTkUVSetResolveActiveObjs'
    digest = 'aa5537c46f7dca3cb1522e1583231c8f5faada654c98b4a1b094c0ff3bd7c453'
    old = '$sel = stringArrayToString(`ls -sl`, " ");'
    new = '$sel = python("\' \'.join(__import__(\'maya.cmds\').cmds.ls(sl=True) or [])");'
    original = marker = None

    def installed(self):
        from maya import mel
        return bool(self.original and mel.eval('whatIs "' + self.proc + '"') == self.marker)

    def install(self):
        import os, hashlib
        from pathlib import Path
        from maya import mel
        if self.installed():
            return
        self.original = None
        path = Path(os.environ['MAYA_LOCATION']) / 'scripts/others/uvTkBuildUVSetsOptions.mel'
        source = mel.eval('whatIs "' + self.proc + '"')
        # Only patch Autodesk's own file, sourced from the running Maya.
        if not source.replace('\\', '/').lower().endswith(path.as_posix().lower()):
            return
        data = path.read_text(encoding='utf-8')
        body = data[data.index('global proc ' + self.proc + '()'):
                    data.index('global proc uvTkResolveAndUpdateTrees()')].strip()
        if hashlib.sha256(body.encode()).hexdigest() != self.digest or body.count(self.old) != 1:
            return
        # Autodesk immediately sorts the deduplicated selection + hilite list.
        # Sort first and collapse adjacent duplicates in a single pass.
        unique = '$gUVTkUVSetActiveObjs = stringArrayRemoveDuplicates( $gUVTkUVSetActiveObjs );'
        order = '$gUVTkUVSetActiveObjs = sort($gUVTkUVSetActiveObjs);'
        if body.count(unique) == body.count(order) == 1:
            faster = """if (size($gUVTkUVSetActiveObjs) >= 100 &&
                    (!`optionVar -exists viewFlowDisableTreeSort` ||
                     !`optionVar -q viewFlowDisableTreeSort`)) {
                string $vfSorted[] = sort($gUVTkUVSetActiveObjs);
                string $vfUniq[];
                int $vfN = 0;
                for ($vfName in $vfSorted) {
                    if (!$vfN || $vfName != $vfUniq[$vfN-1]) {
                        $vfUniq[$vfN] = $vfName;
                        $vfN++;
                    }
                }
                $gUVTkUVSetActiveObjs = $vfUniq;
            } else { """ + unique + order + " }"
            body = body.replace(order, '').replace(unique, faster)
        mel.eval(body.replace(self.old, self.new))
        self.marker = mel.eval('whatIs "' + self.proc + '"')
        self.original = path.as_posix()

    def close(self):
        from maya import mel
        if self.installed():
            # The file only defines procedures, so sourcing it restores them unchanged.
            mel.eval('source "' + self.original + '";')
        self.original = None


class ShellCountCommand(om.MPxCommand):
    command = 'viewFlowShellCount'

    def doIt(self, args):
        try:
            probe = len(args) == 1 and args.asString(0) == 'probe'
            result = _instance.stats.count(probe) if _instance else -1
        except (TypeError, ValueError, RuntimeError, AttributeError):
            result = -1
        self.clearResult()
        self.setResult([int(result)])


# Private Maya interfaces are enabled only for the two verified binaries.
# No patching. Resolve the live port anew when committing a gesture.
import ctypes as _ct
from PySide6.QtGui import QSurfaceFormat, QVector4D
from PySide6.QtOpenGL import (QOpenGLWindow, QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLShaderProgram,
                              QOpenGLShader, QOpenGLTexture)


class UVPort:
    """Camera of the UV Editor. Maya offers no command for it.

    The view object is recognised by its class name, which the compiler stores beside the method
    table. Unlike addresses, it stays the same when an update of Maya rebuilds the libraries.
    """
    NAME = b'.?AV?$TiiView_generic@TTrgbaPoint32@@@@\0'
    PARTS = None, None, 'UV', 'U', 'V'  # How Maya numbers the centre and the arrows of its UV manipulators.
    library = None
    MANIPS = {'moveSuperContext': b'Trans', 'RotateSuperContext': b'Rotate', 'scaleSuperContext': b'Scale'}
    table = part = None
    checked = warned = False

    @classmethod
    def peek(cls, address, layout):
        """Unpack memory of this process, or None if it is not mapped: a wrong guess must not crash Maya."""
        data = _ct.create_string_buffer(struct.calcsize(layout))
        if address and cls.memory(_ct.c_void_p(-1), address, data, len(data), None):
            return struct.unpack(layout, data.raw)

    @classmethod
    def load(cls):
        """Find the functions of the camera and of the UV tools by name."""
        import os
        if os.name != 'nt' or om.MGlobal.apiVersion() // 10000 not in (2025, 2026, 2027):
            return
        library = _ct.WinDLL(os.path.join(os.environ['MAYA_LOCATION'], 'bin', 'ImageUI.dll'))
        cls.read = getattr(library, '?getView@?$TiiView_generic@TTrgbaPoint32@@@@QEAAXAEAVTdblRect@@@Z')
        cls.write = getattr(library, '?view@?$TiiView_generic@TTrgbaPoint32@@@@QEAAXAEBVTdblRect@@@Z')
        for fn in (cls.read, cls.write):
            fn.argtypes = [_ct.c_void_p, _ct.POINTER(_ct.c_double)]
            fn.restype = None
        cls.memory = _ct.WinDLL('kernel32').ReadProcessMemory
        cls.memory.argtypes = [_ct.c_void_p, _ct.c_void_p, _ct.c_void_p, _ct.c_size_t, _ct.c_void_p]
        layer = _ct.WinDLL(os.path.join(os.environ['MAYA_LOCATION'], 'bin', 'ExtensionLayer.dll'))
        cls.activate = getattr(layer, '?activate@TinteractionDirector@@UEAAXXZ')
        cls.activate.argtypes, cls.activate.restype = [_ct.c_void_p], None
        tools = _ct.WinDLL(os.path.join(os.environ['MAYA_LOCATION'], 'bin', 'ModelUISlice.dll'))
        cls.tool = getattr(tools, '?currentTexContext@TtexContext@@SAPEAV1@XZ')
        cls.tool.argtypes, cls.tool.restype = [], _ct.c_void_p
        cls.end_clicks = getattr(tools, '?clearSmartComponents@TtexContext@@IEAAXXZ')
        cls.end_clicks.argtypes, cls.end_clicks.restype = [_ct.c_void_p], None
        # cmp edx,[rcx+offset]; sete al; ret. The active part is stored just before the highlighted one.
        code = getattr(library, '?isHighlightedHandle@Tmanip2D@@IEBA?B_NI@Z')
        code = cls.peek(_ct.cast(code, _ct.c_void_p).value, '<2sI4s')
        cls.part = code[1]-4 if code and code[::2] == (b'\x3b\x91', b'\x0f\x94\xc0\xc3') else None
        cls.library = library

    @classmethod
    def known(cls, table, name, offset=0):
        """Is this the method table of the class with this name, for its part at this offset?"""
        locator = (cls.peek(table - 8, '<Q') or (0,))[0]  # MSVC x64 type information.
        found = cls.peek(locator, '<6I')
        return bool(found) and found[:2] == (1, offset) and cls.peek(
            locator - found[5] + found[3] + 16, '<%ds' % len(name)) == (name,)

    @classmethod
    def find(cls, widget):
        if widget.metaObject().className() != 'QmayaGLWidget':
            return None
        if not cls.checked:
            cls.checked = True
            try:
                cls.load()
            except (AttributeError, OSError):
                pass
            if not cls.library:
                cls.warn()
        if not cls.library:
            return None
        # QmayaGLWidget keeps its view here.
        obj = (cls.peek(shiboken6.getCppPointer(widget)[0] + 0x30, '<Q') or (0,))[0]
        table = (cls.peek(obj, '<Q') or (0,))[0]
        if table and table == cls.table:
            return obj
        if obj and cls.table is None:
            if cls.known(table, cls.NAME):
                cls.table = table
                return obj
            cls.warn()

    @classmethod
    def enter(cls, widget):
        """Maya's tool works in this view from now on, as after a press that Maya gets.

        Otherwise typed numbers, the Tab key and the active part of the manipulator
        stay with the view of the last such press: numbers would move the 3D geometry.
        """
        part = (cls.find(widget) or 0) + 0x638  # TinteractivePort::doPress begins with this call.
        if cls.known((cls.peek(part, '<Q') or (0,))[0], cls.NAME, 0x638):
            cls.activate(part)

    @classmethod
    def forget_clicks(cls):
        """Maya builds a double click on the clicks before it. One on nothing ends that series."""
        tool = cls.tool()
        if tool:
            cls.end_clicks(tool)

    @classmethod
    def grip(cls, tool='moveSuperContext'):
        """The active part of Maya's UV manipulator of this tool, as a variable of Maya, or None. The middle button moves it."""
        # TtexContext::selectManip has it from the same place.
        manip = (cls.peek((cls.tool() or 0) + 0x500, '<Q') or (0,))[0]
        table = (cls.peek(manip, '<Q') or (0,))[0]
        if cls.part and table and cls.known(table, b'.?AVT2d%sUVManip@@\0' % cls.MANIPS[tool]):
            part = _ct.c_uint32.from_address(manip + cls.part)
            return part if tool != 'moveSuperContext' or 2 <= part.value <= 4 else None

    @staticmethod
    def handles(view):
        """Length of the shafts of Maya's UV manipulators in this view, and radius of their centre, in pixels."""
        # T2dTransUVManip::manipDraw2D: both follow the shorter side of the view, only the shafts follow the scale.
        side = min(view.width(), view.height())
        scale = cmds.manipOptions(q=True, scale=True)[0]*cmds.mayaDpiSetting(q=True, realScaleValue=True)
        return side*scale/8, side*.015

    @classmethod
    def warn(cls):
        if not cls.warned:
            cls.warned = True
            om.MGlobal.displayWarning('UVSpeed: this Maya build is not supported yet, UV Editor acceleration is off.')

    @classmethod
    def bounds(cls, widget):
        port = cls.find(widget)
        if port:
            r = (_ct.c_double * 4)()
            cls.read(port, r)
            if 1e-10 < r[2]-r[0] < 1e9 and 1e-10 < r[3]-r[1] < 1e9:
                return tuple(r)


class PinSet:
    """Some of ShellShifter's pins. Its overlay's own code paints them, with this object as self."""
    raster_timer = SimpleNamespace(start=lambda ms: None)

    def __init__(self, overlay, pins):
        self.overlay, self.pins = overlay, pins  # [(colour, line width, dot size, (n, 4) lines, (n, 2) dots)]
        self.pin_count = sum(len(p[3])+len(p[4]) for p in pins)
        self.pin_raster, self.pin_exact = None, False

    def __getattr__(self, name):
        found = getattr(self.overlay, name)
        return MethodType(found.__func__, self) if name in ('_draw_pins', '_paint_pins') else found


def along(box, delta):
    """A (left, right, bottom, top) box moved by a (u, v) offset."""
    return box[0]+delta[0], box[1]+delta[0], box[2]+delta[1], box[3]+delta[1]


class ShellLayer:
    """ShellShifter's pins, colours and group squares, painted into UVSpeed's own frame.

    ShellShifter shows them in a separate window placed by Maya's camera, and that
    camera stands still until UVSpeed commits a gesture. While UVSpeed moves the picture
    it paints them itself with the camera on screen and keeps that window invisible.
    """
    PAINT = ('_draw_tiles', '_draw_distortion', '_draw_pins')
    broken = False

    def __init__(self, view, overlay, tile):
        self.view = view
        self.overlay = overlay  # Pins, squares and distortion, or None.
        self.tile = tile  # Outline of the tile picked for Packing, or None.
        self.image = self.manager = None
        self.taken = []

    @staticmethod
    def find(view):
        for w in QApplication.topLevelWidgets():
            if (w.objectName() == 'uvStraightColorOverlay' and getattr(w, 'viewport', None) == view
                    and not getattr(w, 'closing', True)):
                return w

    @staticmethod
    def find_tile(view):
        for w in QApplication.topLevelWidgets():
            if w.metaObject().className() == 'TileOverlay' and w.parentWidget() == view:
                return w

    @classmethod
    def visible(cls, view):
        """Layer over this view, None without ShellShifter's windows, False when they cannot be drawn here."""
        overlay, tile = cls.find(view), cls.find_tile(view)
        overlay = overlay if overlay is not None and overlay.isVisible() else None
        tile = tile if tile is not None and tile.isVisible() else None
        if overlay is None and tile is None:
            return None
        if (cls.broken or (overlay is not None and not all(callable(getattr(overlay, n, None)) for n in cls.PAINT))
                or (tile is not None and getattr(tile, 'bounds', None) is None)):
            return False
        return cls(view, overlay, tile)

    def squares(self):
        """ShellShifter's group squares, or None. The one under the pointer lights up in a W drag, see GPUMove.drops."""
        tiles = getattr(sys.modules.get('uv_straight_groups_ui'), '_tiles', None)
        if getattr(self.overlay, 'tiles', None) and all(hasattr(tiles, n) for n in ('drops','payload','pointer','uv_point')):
            return tiles

    def follow(self, group):
        """Get ready for a W drag: the pins and distortion colours of its UVs go along. None, or what does not."""
        import numpy as np
        o, self.drag, self.tinted = self.overlay, None, False
        try:
            if o is None:
                return None
            if o.tiles and self.squares() is None:
                return 'unknown ShellShifter squares'
            manager = sys.modules['uv_straight_native']._manager
            if o.distortion and getattr(manager, 'group_uv_payload', None) is None:  # Group colours wait for the release.
                # ShellShifter colours just the selected shells, and anew at every movement that bends one.
                boxes, uvs = o.distortion_rectangles.astype(np.float32), group.xy[group.uvs()]
                if group.moving is not None or not all(np.isin(boxes[:, i::2], uvs[:, i]).all() for i in (0, 1)):
                    return 'ShellShifter updates the distortion'
                self.tinted = bool((o.overview_raster, o.detail_raster, o.raster_bounds))  # give_back() moves them.
            if not manager.payload:
                return None  # Marks of a check stay where they are.
            first, size = group.batch['uv_start'], len(group.xy)
            moves = np.zeros(size+1, bool)
            moves[group.uvs()] = True
            base = {path.fullPathName(): int(first[n]) for path, _, n in group.meshes}
            # The number of every UV in the order of ColorOverlay._build_pins(), size where nothing moves.
            rows, chosen = {}, [np.empty(0, int)]
            def add(color, *ids):
                for found, part in zip(rows.setdefault(tuple(color), ([], [])), ids):
                    found.append(part)
            live = manager.live_payload
            for (mesh, _, _, _, layout, _), picked in zip(live.entries, live.selected_ids):
                at = base.get(mesh.path.fullPathName())
                number = lambda ids: np.full(len(ids), size) if at is None else at+np.array(ids, int)
                for color, lines, dots in layout:
                    add(color, number([i for line in lines for i in line]), number(dots))
                chosen.append(number(picked))
            for color, lines, dots in manager.check_uv_payload:
                add(color, np.full(2*len(lines), size), np.full(len(dots), size))
            found = [[np.concatenate(part) for part in parts] for parts in rows.values()]
            if o.selected_points:
                found += [[chosen[0], np.concatenate(chosen)]]*2
            if o.pins is None:
                o._build_pins()
            if [(2*len(p[3]), len(p[4])) for p in o.pins] != [tuple(map(len, ids)) for ids in found]:
                return 'ShellShifter is still reading its pins'
            drag = []
            for (*style, lines, dots), ids in zip(o.pins, found):
                places = []
                for old, i in zip((lines.reshape(-1, 2).copy(), dots.copy()), ids):
                    old[i<size] = group.xy[i[i<size]]  # ShellShifter may not have read the last edit yet.
                    places += [old, moves[i]]
                drag.append((style, *places))
            if any(row[2].any() or row[4].any() for row in drag):
                self.drag = drag
                pick = lambda want: PinSet(o, [(*style, ends.reshape(-1, 4)[want(go.reshape(-1, 2))], dots[want(at[:, None])])
                                               for style, ends, go, dots, at in drag])
                self.stay, self.go = pick(lambda go: ~go.any(1)), pick(lambda go: go.all(1))
                self.bent = any((row[2].reshape(-1, 2).sum(1) == 1).any() for row in drag)
        except Exception as exc:
            return 'ShellShifter pins: ' + str(exc)

    def moved(self, delta, bent=False):
        """The pins of a W drag after this offset, or only the lines with one moving end."""
        import numpy as np
        shift = np.array(delta)
        found = []
        for style, ends, go, dots, at in self.drag:
            lines = (ends+go[:, None]*shift).reshape(-1, 4)
            if bent:
                lines, dots = lines[go.reshape(-1, 2).sum(1) == 1], dots[:0]
            else:
                dots = dots+at[:, None]*shift
            found.append((*style, lines, dots))
        return found

    def draw_pins(self, painter, bounds, delta):
        self.stay._draw_pins(painter, bounds)
        self.go._draw_pins(painter, along(bounds, (-delta[0], -delta[1])))
        if self.bent:
            PinSet(self.overlay, self.moved(delta, True))._draw_pins(painter, bounds)

    @staticmethod
    def shifted(raster, delta):
        """A finished picture of ShellShifter at another place, until it paints a new one."""
        return raster and (raster[0], along(raster[1], delta), along(raster[2], delta), raster[3])

    def move_tints(self, delta):
        """Move the coloured faces and their picture. ShellShifter reads the new UVs in portions, a little later."""
        o = self.overlay
        for _, shape, box in o.distortion_polygons:
            shape.translate(*delta)
            box.translate(*delta)
        for boxes in (o.distortion_rectangles, *o.group_rectangles.values()):
            boxes += delta*2
        o.overview_raster, o.detail_raster = (self.shifted(x, delta) for x in (o.overview_raster, o.detail_raster))
        if o.raster_bounds:
            o.raster_bounds, o.raster_view_bounds = along(o.raster_bounds, delta), along(o.raster_view_bounds, delta)

    def widgets(self):
        return [w for w in (self.overlay, self.tile)
                if w is not None and shiboken6.isValid(w) and not getattr(w, 'closing', False)]

    def camera(self):
        """Maya's (left, right, bottom, top)."""
        return self.overlay.bounds_provider() if self.overlay is not None else self.tile.bounds

    def draw_tile(self, painter, bounds):
        # The picker follows Maya's camera; name the tile under the pointer on this picture.
        w, view = self.tile, self.view
        point = view.mapFromGlobal(QCursor.pos())
        if not view.rect().contains(point):
            return
        l, r, b, t = bounds
        w.bounds = bounds
        w.tile = (math.floor(l+point.x()*(r-l)/view.width()), math.floor(t-point.y()*(t-b)/view.height()))
        w.render(painter, QPoint(), QRegion(), QWidget.RenderFlag(0))

    def picture(self, rect, delta=None):
        """Transparent image for a (left, bottom, right, top) camera and the offset of a W drag, or None."""
        live = self.widgets()
        if ShellLayer.broken or not live:
            return None
        ratio = self.view.devicePixelRatioF()
        size = self.view.size() * ratio
        if self.image is None or self.image.size() != size:
            self.image = QImage(size, QImage.Format_ARGB32_Premultiplied)
            self.image.setDevicePixelRatio(ratio)
        self.image.fill(Qt.transparent)
        l, b, r, t = rect
        painter = QPainter(self.image)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            if self.overlay in live:
                for name in self.PAINT:
                    painter.setPen(Qt.NoPen)
                    if delta and self.drag and name == '_draw_pins':
                        self.draw_pins(painter, (l, r, b, t), delta)
                    elif delta and self.tinted and name == '_draw_distortion':
                        self.overlay._draw_distortion(painter, along((l, r, b, t), (-delta[0], -delta[1])))
                        self.overlay.raster_timer.stop()  # It would drop the picture that give_back() moves on.
                    else:
                        getattr(self.overlay, name)(painter, (l, r, b, t))
            if self.tile in live:
                self.draw_tile(painter, (l, r, b, t))
        except Exception as exc:
            # Another ShellShifter version: later gestures use Maya's own navigation.
            ShellLayer.broken = True
            om.MGlobal.displayWarning('UVSpeed: cannot draw ShellShifter layers: ' + str(exc))
            return None
        finally:
            painter.end()
        return self.image

    def take(self):
        """Hide ShellShifter's windows once the first combined frame is painted."""
        if not self.taken:
            manager = getattr(sys.modules.get('uv_straight_native'),'_manager',None)
            if getattr(manager,'refreshing',None) is False:
                # It would read all selected UVs up to 60 times a second, and they only change at the release.
                manager.refreshing, self.manager = True,manager
            self.taken = self.widgets()
            for w in self.taken:
                w.setWindowOpacity(0.0)
                w.setUpdatesEnabled(False)

    def give_back(self, delta=None):
        """Show ShellShifter's windows again, after a W drag with the pins and colours where they are now."""
        taken, self.taken = self.taken, []
        if self.manager is not None:
            self.manager.refreshing, self.manager = False,None
        if delta and self.overlay in taken and shiboken6.isValid(self.overlay):
            if self.drag:
                raster = self.go.pin_raster if not self.stay.pin_count and not self.bent else None
                self.overlay.pins, self.overlay.pin_raster = self.moved(delta), self.shifted(raster, delta)
            if self.tinted:
                self.move_tints(delta)
        for w in taken:
            if not shiboken6.isValid(w):
                continue
            w.setUpdatesEnabled(True)
            try:
                if w is self.tile:
                    camera = UVPort.bounds(self.view)
                    if camera:
                        w.bounds = camera[0], camera[2], camera[1], camera[3]
                elif not w.closing:
                    w._sync_projection_after_event()
                    w.moving = False  # Its copy of the viewport would still hold our pins.
            except Exception as exc:
                om.MGlobal.displayWarning('UVSpeed: ShellShifter camera: ' + str(exc))
            if shiboken6.isValid(w):
                w.repaint()
                w.setWindowOpacity(1.0)
        # ShellShifter may have replaced its layer meanwhile.
        overlay = ShellLayer.find(self.view) if shiboken6.isValid(self.view) else None
        if overlay is not None:
            self.view.installEventFilter(overlay)


def isolated(panel, unknown=False):
    """The UV editor shows only the faces of displayFacesWithGroupId."""
    try:
        return (bool(cmds.textureWindow(panel, q=True, useFaceGroup=True))
                if cmds.textureWindow(panel, exists=True) else unknown)
    except RuntimeError:
        return unknown


DRAW_VS = """#version 120
attribute vec2 pos;
attribute float hold;  // 1 for the ends of stretched lines that stay. Drivers start it at 0 or at 1.
uniform vec4 camera;
uniform vec4 shift;  // u, v, and 1 while 'hold' comes from an array.
void main(){gl_Position=vec4((pos+shift.xy*(1.-hold*shift.z)-camera.xy)*camera.zw-1.,0.,1.);}
"""
DRAW_FS = """#version 120
uniform vec4 tint;
void main(){
    if(tint.a<0.99 && (mod(floor(gl_FragCoord.x),2.)>.5 || mod(floor(gl_FragCoord.y),2.)<.5)) discard;
    gl_FragColor=tint;
}
"""
WIDE_GS = """#version 150 compatibility
layout(lines) in;
layout(triangle_strip, max_vertices=4) out;
uniform vec4 size;  // In pixels: half the view, half the width of the line, what it is longer at both ends.
void main(){
    vec2 a=gl_in[0].gl_Position.xy*size.xy, b=gl_in[1].gl_Position.xy*size.xy;
    if(a==b) return;
    vec2 d=normalize(b-a), s=vec2(-d.y,d.x)*size.z;
    d*=size.w;
    gl_Position=vec4((a-d-s)/size.xy,0.,1.); EmitVertex();
    gl_Position=vec4((a-d+s)/size.xy,0.,1.); EmitVertex();
    gl_Position=vec4((b+d-s)/size.xy,0.,1.); EmitVertex();
    gl_Position=vec4((b+d+s)/size.xy,0.,1.); EmitVertex();
    EndPrimitive();
}
"""
PLACE_VS = """#version 120
attribute vec2 pos;
uniform vec4 placement;
varying vec2 t;
void main(){t=pos*.5+.5; gl_Position=vec4(t*placement.zw+placement.xy,0.,1.);}
"""
PLACE_FS = """#version 120
uniform sampler2D tex;
varying vec2 t;
void main(){gl_FragColor=vec4(texture2D(tex,t).rgb,1.);}
"""


class GLWindow(QOpenGLWindow):
    """OpenGL window over the UV view. It frees its textures while their context still exists.

    A QOpenGLTexture that Python collects after the UV Editor has closed crashes Maya.
    """
    def __init__(self):
        super().__init__()
        fmt = QSurfaceFormat()
        fmt.setVersion(2, 1)
        fmt.setStencilBufferSize(8)
        fmt.setSwapInterval(0)
        self.setFormat(fmt)
        self.setFlag(Qt.WindowTransparentForInput)
        self.failed = self.dead = False

    @staticmethod
    def usable(window):
        return window is not None and shiboken6.isValid(window) and not window.dead

    def event(self, event):
        if (event.type() == E.PlatformSurface and
                event.surfaceEventType() == event.SurfaceEventType.SurfaceAboutToBeDestroyed):
            self.release()  # The editor closes, or docking gives it another native window.
        return super().event(event)

    def release(self):
        if self.dead:
            return
        self.dead = True
        if self.context() is None:
            return
        self.makeCurrent()
        for name, value in list(vars(self).items()):
            if isinstance(value, (QOpenGLTexture, QOpenGLBuffer)):
                value.destroy()
            if isinstance(value, (QOpenGLTexture, QOpenGLBuffer, QOpenGLFramebufferObject)):
                setattr(self, name, None)
        self.doneCurrent()

    def drop(self):
        self.hide()
        self.release()
        self.deleteLater()

    def shader(self, vertex, fragment, geometry=None):
        p = QOpenGLShaderProgram(self)
        p.bindAttributeLocation('pos', 0)  # OpenGL draws nothing while the array of attribute 0 is off.
        p.bindAttributeLocation('hold', 1)
        if (not p.addShaderFromSourceCode(QOpenGLShader.Vertex, vertex)
                or geometry and not p.addShaderFromSourceCode(QOpenGLShader.Geometry, geometry)
                or not p.addShaderFromSourceCode(QOpenGLShader.Fragment, fragment) or not p.link()):
            raise RuntimeError(p.log())
        return p

    def pens(self):
        """The programs that draw UVs: lines of one pixel, and wider ones."""
        self.program = self.shader(DRAW_VS, DRAW_FS)
        try:
            self.wide = self.shader(DRAW_VS, DRAW_FS, WIDE_GS)
        except RuntimeError:
            self.wide = None  # The driver has no geometry shaders.
        self.point_size = _ct.WinDLL('opengl32.dll').glPointSize
        self.point_size.argtypes = [_ct.c_float]
        self.point_size.restype = None

    def border(self, gl, draw, width, view, camera, shift, more=.5):
        """Wide lines as Maya has them: rectangles, half a pixel longer at both ends. draw(mode, program) draws them."""
        p = self.wide if width > 1 and self.wide else self.program
        p.bind()
        p.setUniformValue('camera', camera)
        p.setUniformValue('shift', shift)
        if p is self.wide:
            p.setUniformValue('size', QVector4D(view[0]/2, view[1]/2, width/2, more))
            draw(1, p)
            self.program.bind()
        else:
            gl.glLineWidth(float(width))
            draw(1, p)
            gl.glLineWidth(1.)
            self.point_size(float(width))  # Lines shorter than a pixel draw nothing: small shells would vanish.
            draw(0, p)

    @staticmethod
    def fill(gl, cover, paint):
        """Fans of any polygon: the stencil counts how often cover() reaches a pixel, paint() colours those."""
        gl.glEnable(0x0B90)
        gl.glClear(0x0400)
        gl.glColorMask(0, 0, 0, 0)
        gl.glStencilFunc(0x0207, 0, 255)
        gl.glStencilOpSeparate(0x0404, 0x1E00, 0x1E00, 0x8507)  # front: keep, keep, add
        gl.glStencilOpSeparate(0x0405, 0x1E00, 0x1E00, 0x8508)  # back: subtract
        cover()
        gl.glColorMask(1, 1, 1, 1)
        gl.glStencilFunc(0x0205, 0, 255)
        gl.glStencilOp(0x1E00, 0x1E00, 0x1E00)
        paint()
        gl.glDisable(0x0B90)

    @staticmethod
    def buffer():
        b = QOpenGLBuffer()
        if not b.create():
            raise RuntimeError('OpenGL buffer creation failed')
        return b


class UVBuffer(GLWindow):
    """Draws the UVs with the colours, borders and selection of Maya. Only uniforms change on navigation."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.program = self.blit = None
        self.static = self.extra = self.small = self.spot = None
        self.texture = self.image = self.saved_texture = self.saved_image = None
        self.uploads = self.draws = 0
        self.generation = self.marking = self.scenery = None

    def initializeGL(self):
        try:
            self.pens()
            self.blit = self.shader(PLACE_VS, PLACE_FS)
            self.static, self.extra, self.small, self.spot = (self.buffer() for _ in range(4))
        except Exception as exc:
            self.fail(exc)

    def fail(self, exc):
        self.failed = True
        self.owner.error = str(exc)
        om.MGlobal.displayWarning('UVSpeed GPU: ' + str(exc))
        QTimer.singleShot(0, self.owner.cancel)

    def upload(self, buffer, data):
        if not buffer.bind():
            raise RuntimeError('OpenGL bind failed')
        buffer.allocate(data, len(data))
        if buffer.size() != len(data):
            raise RuntimeError('GPU upload failed')
        self.uploads += 1

    def bitmap(self, image):
        texture = QOpenGLTexture(image, QOpenGLTexture.DontGenerateMipMaps)
        texture.setWrapMode(QOpenGLTexture.ClampToEdge)
        return texture

    def place(self, gl, photo):
        """The picture under the UVs: a photo of Maya's view, or the texture in its tile."""
        o = self.owner
        image = photo if photo is not None else o.background
        if photo is not None and o.standby is not None:
            if self.saved_texture:
                self.saved_texture.destroy()
            self.saved_texture, self.saved_image = self.bitmap(o.standby), o.standby
        # Keep the texture for the UV tile when a hover snapshot replaces it.
        if self.image is not image and image is self.saved_image:
            self.texture, self.saved_texture = self.saved_texture, self.texture
            self.image, self.saved_image = self.saved_image, self.image
        if self.image is not image:
            if photo is not None and self.image is not None and self.image is o.background:
                if self.saved_texture:
                    self.saved_texture.destroy()
                self.saved_texture, self.saved_image = self.texture, self.image
                self.texture = None
            if self.texture:
                self.texture.destroy()
            self.texture, self.image = self.bitmap(image), image
        mode = QOpenGLTexture.Nearest if photo is not None or o.nearest else QOpenGLTexture.Linear
        self.texture.setMinMagFilters(mode, mode)
        l,b,r,t = o.rect
        p = self.blit
        if not p.bind() or not self.small.bind():
            raise RuntimeError('OpenGL bind failed')
        p.setUniformValue('placement', QVector4D(-1,-1,2,2) if photo is not None else
                          QVector4D(-1-2*l/(r-l),-1+2*(1-b)/(t-b),2/(r-l),-2/(t-b)))
        p.enableAttributeArray('pos')
        p.setAttributeBuffer('pos', 0x1406, 0, 2, 8)
        p.setUniformValue(p.uniformLocation('tex'), 0)
        self.texture.bind(0)
        gl.glDrawArrays(4, 0, 6)
        self.texture.release()
        p.disableAttributeArray('pos')
        p.release()

    def paintGL(self):
        o = self.owner
        if self.failed or self.dead or not (o.active or o.held):
            return
        try:
            gl, look, rgb = self.context().functions(), o.look, o.look.rgb
            w, h = self.width(), self.height()
            gl.glViewport(0, 0, w, h)
            gl.glDisable(0x0B71)  # depth
            gl.glDisable(0x0BE2)  # blending
            gl.glClearColor(*look.background, 1.)
            gl.glClear(0x4000)
            if self.generation != o.generation:
                self.upload(self.static, o.data)
                self.generation = o.generation
            if self.marking is not o.marks:
                self.upload(self.extra, o.extra)
                self.marking = o.marks
            if self.scenery is not o.scenery:
                self.upload(self.small, o.scenery[0])
                self.scenery = o.scenery
            photo = o.photo
            if photo is not None or o.background is not None:
                self.place(gl, photo)
            p = self.program
            if not p.bind():
                raise RuntimeError(p.log())
            p.enableAttributeArray('pos')
            l,b,r,t = o.rect
            camera = QVector4D(l, b, 2/(r-l), 2/(t-b))
            whole = QVector4D(-1, -1, 1, 1)

            def draw(buffer, ranges, mode, tint=(0,0,0), alpha=1., p=p):
                if ranges:
                    buffer.bind()
                    p.setAttributeBuffer('pos', 0x1406, 0, 2, 8)
                    p.setUniformValue('tint', QVector4D(*tint, alpha))
                    for start, count in ranges:
                        gl.glDrawArrays(mode, start, count)

            def lines(buffer, ranges, tint):
                draw(buffer, ranges, 1, tint)

            def outline(buffer, ranges, tint, width, more=.5):
                self.border(gl, lambda mode, p: draw(buffer, ranges, mode, tint, p=p), width, (w,h), camera, QVector4D(), more)

            def fill(buffer, ranges, tint):
                """Dotted like Maya's."""
                def dots():
                    p.setUniformValue('camera', whole)
                    draw(self.small, [(0, 6)], 4, tint, .5)
                    p.setUniformValue('camera', camera)
                if ranges:
                    self.fill(gl, lambda: draw(buffer, ranges, 4), dots)

            p.setUniformValue('shift', QVector4D(0,0,0,0))
            p.setUniformValue('camera', camera)
            if photo is None:
                for tint, start, count in o.scenery[1]:
                    lines(self.small, [(start, count)], tint)
                lines(self.static, [(0, int(o.line[-1]))], rgb['wire'])
                if look.width:
                    outline(self.static, [(int(o.rim[0]), int(o.rim[-1]-o.rim[0]))], rgb['border'], look.width)
                for name, own, area, edges, borders, points in o.marks:
                    buffer = self.extra if own else self.static
                    fill(buffer, area, rgb[name])
                    lines(buffer, edges, rgb[name])
                    outline(buffer, borders, rgb[name], look.width or 1)
                    self.point_size(4.)
                    draw(buffer, points, 0, rgb[name])
            bold = look.width or 2
            if isinstance(o.highlight, tuple):
                shape, points = o.highlight
                if shape in ('uv', 'vertex'):
                    for spot in points:
                        x, y = (int((v-a)*s) for v, a, s in zip(spot, (l, b), (w/(r-l), h/(t-b))))
                        p.setUniformValue('camera', QVector4D(-(x+.5)*.4, -(y+.5)*.4, 5/w, 5/h))
                        draw(self.small, [(0, 6)], 4, rgb['hover'])  # Maya's square of 5 pixels.
                else:
                    n, sides, area = len(points), list(points), []
                    if shape == 'face':
                        sides = [v for pair in zip(points, points[1:]+points[:1]) for v in pair]
                        area = [v for i in range(1, n-1) for v in (points[0], points[i], points[i+1])]
                    self.upload(self.spot, struct.pack('<%df' % (2*len(sides+area)), *(v for s in sides+area for v in s)))
                    fill(self.spot, [(len(sides), len(area))] if area else [], rgb['dots'])
                    outline(self.spot, [(0, len(sides))], rgb['hover'], bold, bold/2)
            elif o.highlight is not None:
                a, z = o.highlight, o.highlight+1
                part = lambda first: [(int(first[a]), int(first[z]-first[a]))]
                fill(self.static, part(o.area), rgb['dots'])
                outline(self.static, part(o.line), rgb['hover'], bold, bold/2)
            if photo is None and o.scenery[2]:
                (u, v), glyph = o.scenery[2]
                p.setUniformValue('camera', QVector4D(0, 0, 2/w, 2/h))
                p.setUniformValue('shift', QVector4D((u-l)/(r-l)*w, (v-b)/(t-b)*h, 0, 0))
                for mode, tint, start, count in glyph:
                    draw(self.small, [(start, count)], mode, tint)
            p.disableAttributeArray('pos')
            p.release()
            self.small.release()
            painter = QPainter(self)
            try:
                if photo is None:
                    look.write(painter, o.rect, w, h)
                image = o.layer.picture(o.rect) if o.layer else None
                if image is not None:
                    painter.drawImage(0, 0, image)
            finally:
                painter.end()
            if image is not None:
                o.layer.take()
            self.draws += 1
        except Exception as exc:
            self.fail(exc)


def fans(which, counts, starts, ids, xy, np):
    """Corner numbers of triangles that cover these polygons, (n, 3). Every polygon turns the same way."""
    sizes = counts[which]-2
    head = np.repeat(starts[which], sizes)
    k = head+np.arange(len(head))-np.repeat(sizes.cumsum()-sizes, sizes)+1
    tri = np.column_stack((head,k,k+1))
    if len(tri):
        p = xy[ids[tri]].astype(np.float64)
        a, b = p[:,1]-p[:,0], p[:,2]-p[:,0]
        turn = np.add.reduceat(a[:,0]*b[:,1]-a[:,1]*b[:,0], sizes.cumsum()-sizes)
        back = np.repeat(turn < 0, sizes)
        tri[back] = tri[back][:,[0,2,1]]
    return tri


class ShellGPU:
    """UV snapshot for navigation, hover and click picking.

    A camera gesture is drawn here and given to Maya at its end. Maya's own frame walks
    the whole selection: 30 ms for 1000 meshes, 250 ms with all of them selected.
    """
    SETTLE = 250  # Milliseconds without input before Maya draws the view itself again.

    def __init__(self, owner):
        self.owner = owner
        self.view, self.panel = owner.view, owner.panel
        self.window = self.layer = self.scenery = None
        self.held = self.active = self.shared = self.disabled = self.rolling = False
        self.missed = 0
        self.valid = None  # True: marks shows the selection. None: it has changed. False: only Maya can draw it.
        self.generation = self.version = 0
        self.data = self.snapshot = self.pending_upload = self.bins = None
        self.marks, self.extra = [], b''
        self.photo = self.highlight = self.background = self.standby = None
        self.highlight_only = False
        self.error = ''
        self.wheels = self.clicks = 0
        self.zoom_release = self.checked_until = 0.
        self.uncovered = 0.  # When our window was hidden, until Maya has painted the view under it.
        def timer(call, parent=owner):
            t = QTimer(parent)
            t.setSingleShot(True)
            t.timeout.connect(call)
            return t
        self.prep = timer(self.prepare, self.view)
        self.guard = timer(self.check_frame)
        self.warmup = timer(self.prime)
        self.settle = timer(self.rest)
        self.roll = timer(self.finish)
        self.redo = timer(self.repeat)
        self.pointer = self.again = None  # The last hover, and a hover that waits for Maya's picture.
        self.prep.start(400)
        self.selection = om.MEventMessage.addEventCallback('SelectionChanged', self.invalidate)

    @property
    def look(self):
        return self.owner.gpu_move.look

    # ---------- what is drawn ----------
    def supported(self):
        return (cmds.selectMode(q=True,component=True) and not option('uvSpeedDisableR4')
                and not option('viewFlowDisableUVGPU') and not option(UVPreview.DISABLE_OPTION)
                and not option('textureWindowShaderFacesMode') and not isolated(self.panel,True))

    def invalidate(self, *_):
        # Maya may be evaluating the graph. Do not change Qt visibility in that callback.
        if self.held:
            QTimer.singleShot(0, self.drop_invalid)
        self.valid = None
        self.checked_until = 0.
        if shiboken6.isValid(self.prep):
            self.prep.start(0 if self.snapshot is not None else 400)

    def drop_invalid(self):
        if self.held and self.valid is not True:
            self.cancel()

    def matches_motion(self,m,h):
        # Only preview gestures may reuse a full traversal. Click and commit paths
        # validate the entire list. SelectionChanged and dirty nodes break reuse.
        if not m.ready or m.dirty or m.stale or len(m.paths)!=h.length():
            return False
        now = perf_counter()
        if self.valid and self.snapshot is m.batch and m.version==self.version and now<self.checked_until:
            return True
        if not m.matches(h):
            return False
        self.checked_until = now+.12
        return True

    def source(self,motion=False):
        h = om.MGlobal.getHiliteList()
        if h.length()==1:
            hover = self.owner.hover
            if hover.data is not None and not hover.dirty and hover.node.isValid():
                path = h.getDagPath(0)
                if path.node().hasFn(om.MFn.kTransform) and path.numberOfShapesDirectlyBelow()==1:
                    path.extendToShape()
                if path == hover.path and path.isVisible():
                    return hover.data
        elif h.length()>1:
            m = self.owner.multi
            if m.ready and not m.dirty and not m.stale and (self.matches_motion(m,h) if motion else m.matches(h)):
                return m.batch

    def ready(self, source=None):
        source = source if source is not None else self.source()
        if (source is None or self.disabled or self.snapshot is not source
                or self.version != self.owner.multi.version or not self.supported()):
            return False
        if self.valid is None:
            self.mark(source)  # A gesture right after a click does not wait for the timer.
        return bool(self.valid)

    def schedule(self):
        if self.valid and self.shared and not self.ready():
            self.invalidate()
        elif not self.valid and not self.prep.isActive() and not self.disabled:
            self.prep.start(120)

    @staticmethod
    def pack(out, counts, starts, ids, xy, faces):
        # All inputs are private copies or immutable arrays. No Qt or Maya calls.
        import numpy as np
        try:
            size = int(faces.max())+1
            nxt = np.roll(ids,-1)
            nxt[starts+counts-1] = ids[starts]
            labels = np.zeros(len(xy),np.int32)
            labels[ids] = np.repeat(faces,counts)
            pairs,border = uv_edges(ids,nxt,labels,np)
            rims = pairs[border]
            order = np.argsort(faces,kind='stable')
            tri = fans(order,counts,starts,ids,xy,np)
            line = 2*shell_starts(labels[pairs[:,0]],size,np)
            rim = line[-1]+2*shell_starts(labels[rims[:,0]],size,np)
            area = rim[-1]+3*np.r_[0,np.bincount(faces,counts-2,size).astype(np.int64).cumsum()]
            vertices = np.concatenate((xy[pairs.ravel()],xy[rims.ravel()],xy[ids[tri.ravel()]])).astype(np.float32)
            # Group short faces by horizontal extent. Wide faces are tested once
            # per query, so stretched UVs cannot explode index memory.
            bins = None
            u = xy[ids,0].astype(np.float64)
            if len(counts)>=30000 and np.isfinite(u).all() and u.max()>u.min():
                base = float(u.min())
                scale = 256./float(u.max()-base)
                col = np.clip((u-base)*scale,0,255).astype(np.int32)
                first = np.minimum.reduceat(col,starts)
                width = np.maximum.reduceat(col,starts)-first+1
                long = np.flatnonzero(width>8)
                width[long] = 0
                rows = np.repeat(np.arange(len(counts),dtype=np.int32),width)
                keys = first[rows]+np.arange(len(rows))-(width.cumsum()-width)[rows]
                head = np.r_[0,np.bincount(keys,minlength=256).cumsum()]
                bins = base,scale,head,rows[np.argsort(keys,kind='stable')],long
            out.append(dict(data=vertices.tobytes(), line=line, rim=rim, area=area, bins=bins, nxt=nxt,
                            total=np.bincount(faces,minlength=size), rim_keys=np.sort(edge_keys(rims[:,0],rims[:,1],np))))
        except Exception as exc:
            out.append(str(exc))

    def arrays(self, source):
        """counts, starts, ids, xy, faces, and the paths, first face and first UV of the meshes."""
        if isinstance(source,dict):
            multi = self.owner.multi
            return (*(source[k] for k in ('counts','starts','ids','xy','faces')),
                    [e.path for e in multi.items], multi.offsets, source['uv_start'])
        _,counts,starts,ids,xy,faces = source
        return counts, starts, ids, xy, faces, [self.owner.hover.path], (0,len(counts)), (0,len(xy))

    def prepare(self):
        if self.disabled or not self.view.isVisible():
            return
        if self.active or self.owner.gpu_move.active or QApplication.mouseButtons()!=B.NoButton:
            self.prep.start(200)
            return
        try:
            self.shared = self.supported()
            if not self.shared:
                self.valid = None
                return
            import numpy as np
            h = om.MGlobal.getHiliteList()
            if h.length()==1:
                self.owner.hover.single(h.getDagPath(0),np)
            else:
                self.owner.multi.schedule()
            source = self.source()
            if source is None:
                return
            version = self.owner.multi.version
            if self.snapshot is not source or version!=self.version:
                if not self.pending_upload:
                    counts,starts,ids,xy,faces = self.arrays(source)[:5]
                    result = []
                    self.pending_upload = source,version,result
                    threading.Thread(target=self.pack,args=(result,counts,starts,ids,xy.copy(),faces),
                                     daemon=True).start()
                    self.prep.start(15)
                    return
                old,rev,result = self.pending_upload
                if not result:
                    self.prep.start(15)
                    return
                self.pending_upload = None
                if old is not source or rev!=version:
                    self.prep.start(20)
                    return
                if isinstance(result[0],str):
                    raise RuntimeError(result[0])
                for name,value in result[0].items():
                    setattr(self,name,value)
                self.snapshot,self.version,self.valid = source,version,None
                self.generation += 1
            if self.valid is None:
                self.mark(source)
            if self.valid and self.again is not None:
                self.redo.start(0)  # The pointer went on while this was being built.
            self.error = ''
        except Exception as exc:
            self.error = str(exc)
            self.valid = False

    def mark(self, source):
        """Draw lists for the selected faces, edges, UVs and vertices."""
        import numpy as np
        self.valid = False
        counts,starts,ids,xy,faces,paths,first,base = self.arrays(source)
        chosen = np.zeros(len(counts),bool)
        spots = {name:np.zeros(len(xy),bool) for name in ('uv','vertex')}
        edges = []
        number = {p.fullPathName():i for i,p in enumerate(paths)}
        s = om.MGlobal.getActiveSelectionList()
        for j in range(s.length()):
            try:
                path,obj = s.getComponent(j)
            except (TypeError,RuntimeError):
                continue  # A shader or a set: the UV Editor does not draw it.
            if path.node().hasFn(om.MFn.kTransform):
                if path.numberOfShapesDirectlyBelow()!=1:
                    continue
                path.extendToShape()
            i = number.get(path.fullPathName())
            if i is None:
                return
            if obj.isNull():
                continue
            if isinstance(source,dict) and self.owner.multi.items[i].gaps:
                if first[i]==first[i+1]:
                    continue  # Nothing of this mesh is in the UV Editor.
                return
            kind,fn = obj.apiType(),om.MFnSingleIndexedComponent(obj)
            def pick(mask):
                mask[slice(None) if fn.isComplete or fn.elementCount==len(mask) else int_array(fn.getElements())] = True
                return mask
            if kind==om.MFn.kMeshPolygonComponent:
                pick(chosen[first[i]:first[i+1]])
            elif kind==om.MFn.kMeshMapComponent:
                pick(spots['uv'][base[i]:base[i+1]])
            elif kind in (om.MFn.kMeshVertComponent,om.MFn.kMeshEdgeComponent):
                mesh = om.MFnMesh(path)
                sizes,ring = (int_array(a) for a in mesh.getVertices())
                if not np.array_equal(sizes,counts[first[i]:first[i+1]]):
                    return
                corner = int(starts[first[i]])
                if kind==om.MFn.kMeshVertComponent:
                    hit = pick(np.zeros(mesh.numVertices,bool))[ring]
                    spots['vertex'][ids[corner:corner+len(ring)][hit]] = True
                elif fn.isComplete:
                    edges.append(corner+np.arange(len(ring)))
                else:
                    after = np.roll(ring,-1)
                    head = sizes.cumsum()-sizes
                    after[head+sizes-1] = ring[head]
                    want = np.array([mesh.getEdgeVertices(e) for e in fn.getElements()],np.int32).reshape(-1,2)
                    edges.append(corner+np.flatnonzero(np.isin(edge_keys(ring,after,np),edge_keys(want[:,0],want[:,1],np))))
            else:
                return
        marks,pieces,size = [],[],0
        def add(points):
            nonlocal size
            pieces.append(np.ascontiguousarray(points.reshape(-1,2),np.float32))
            size += len(pieces[-1])
            return [(size-len(pieces[-1]),len(pieces[-1]))] if len(pieces[-1]) else []
        def sides(corner):
            a,b = ids[corner],self.nxt[corner]
            rim = np.isin(edge_keys(a,b,np),self.rim_keys)
            pairs = np.column_stack((a,b))
            return add(xy[pairs]),add(xy[pairs[rim]])
        if chosen.any():
            count = np.bincount(faces[chosen],minlength=len(self.total))
            shells = count>0
            cuts = np.flatnonzero(np.diff(np.r_[False,shells,False].astype(np.int8))).reshape(-1,2).tolist()
            if len(cuts)<=64 and np.array_equal(count[shells],self.total[shells]):
                ranges = lambda e: [(int(e[a]),int(e[b]-e[a])) for a,b in cuts]
                marks.append(('face',False,ranges(self.area),ranges(self.line),ranges(self.rim),[]))
            else:
                area = add(xy[ids[fans(np.flatnonzero(chosen),counts,starts,ids,xy,np)]])
                marks.append(('face',True,area,*sides(np.flatnonzero(np.repeat(chosen,counts))),[]))
        if edges:
            marks.append(('edge',True,[],*sides(np.concatenate(edges)),[]))
        for name,mask in spots.items():
            if mask.any():
                marks.append((name,True,[],[],[],add(xy[mask])))
        self.extra = b''.join(p.tobytes() for p in pieces)
        self.marks = marks
        self.valid = True

    def candidates(self,source,boxes,x,y,pad,np):
        lo,hi,bot,top = boxes
        if self.bins is not None and self.snapshot is source and self.version==self.owner.multi.version:
            base,scale,head,rows,wide = self.bins
            i = max(0,min(255,int((x-pad-base)*scale)))
            j = max(0,min(255,int((x+pad-base)*scale)))
            if j-i<16:
                ids = rows[head[i]:head[j+1]]
                if len(wide):
                    ids = np.concatenate((ids,wide))
                ids = ids[(lo[ids]<=x+pad)&(hi[ids]>=x-pad)&(bot[ids]<=y+pad)&(top[ids]>=y-pad)]
                if len(ids)>1 and (i!=j or len(wide)):
                    ids.sort()
                    ids = ids[np.r_[True,ids[1:]!=ids[:-1]]]
                return ids
        return np.flatnonzero((lo<=x+pad)&(hi>=x-pad)&(bot<=y+pad)&(top>=y-pad))

    # ---------- the camera ----------
    def navigation_ready(self):
        source = self.source(motion=True)
        if source is None or not self.ready(source):
            return False
        self.background = None
        look = self.look
        try:
            key = look.source_key()
            if key:
                if (key!=look.key or look.job or look.image is None or not look.stamp
                        or look.stamp[0]!=key):
                    return False
                self.background = look.image
                self.nearest = key[4]
            return True
        except (ValueError,RuntimeError):
            return False

    def begin(self, event, layer=None):
        # Each caller validates the source once before entering begin().
        w = self.view
        if w.devicePixelRatioF()!=1 or (GLWindow.usable(self.window) and self.window.failed):
            return False
        bounds = UVPort.bounds(w)
        if not bounds:
            return False
        if not GLWindow.usable(self.window):
            w.winId()
            if w.windowHandle() is None:
                return False
            self.window = UVBuffer(self)
            self.window.setParent(w.windowHandle())
        self.window.setGeometry(w.rect())
        self.look.colors()
        tool, handle = cmds.currentCtx(), None
        if tool in ShellMove.PARTS and om.MGlobal.getActiveSelectionList().length():
            pivot, part = ShellMove.pivot(tool), UVPort.grip(tool)
            handle = pivot and (*pivot, tool, UVPort.handles(w), part and part.value)
        self.scenery = self.look.scenery(handle, self.background is not None)
        self.settle.stop()
        self.highlight = self.photo = None
        self.highlight_only = self.held = False
        self.rect = self.initial = bounds
        self.layer = layer
        self.active = True
        self.grip(event)
        return True

    def grip(self, event):
        """Go on from the picture on screen. One left or middle button pans, all others zoom, like in Maya."""
        self.base = self.rect
        self.origin = self.last = event.position()
        self.pan = event.buttons() in (B.LeftButton, B.MiddleButton)

    def move(self, event):
        p = event.position()
        if p == self.last:
            return
        self.last = p
        l,b,r,t = self.base
        sx,sy = (r-l)/self.view.width(), (t-b)/self.view.height()
        d = p-self.origin
        if self.pan:
            x,y = -d.x()*sx,d.y()*sy
            self.rect = l+x,b+y,r+x,t+y
        else:
            # Absolute displacement keeps zoom reversible across dropped mouse samples.
            span = math.exp(max(-math.log(16.),min(math.log(16.),-(d.x()+d.y())/self.view.width())))
            x,y = l+self.origin.x()*sx,t-self.origin.y()*sy
            self.rect = tuple(c+(a-c)*span for a,c in zip(self.base,(x,y,x,y)))
        self.present(immediate=True)

    def wheel(self, event):
        """One turn of the wheel is a gesture too: Maya gets the camera when the wheel stops."""
        turn = event.angleDelta()
        factor = 1.-turn.y()/self.view.width()
        if (not turn.y() or turn.x() or event.modifiers()!=K.NoModifier or event.buttons()!=B.NoButton
                or not .1 < factor < 3. or self.owner.marquee.press or option('uvSpeedDisableGPUWheel')):
            return False
        if not self.rolling:
            layer = ShellLayer.visible(self.view)
            if self.active or layer is False or not self.navigation_ready() or not self.begin(event, layer):
                return False
            self.rolling = True
        l,b,r,t = self.rect
        p = event.position()
        x = l+(r-l)*p.x()/self.view.width()
        y = t-(t-b)*(p.y()+1)/self.view.height()
        rect = tuple(c+(v-c)*factor for v,c in zip(self.rect,(x,y,x,y)))
        if 1e-7 < rect[2]-rect[0] < 1e6:
            self.rect = rect
        self.present(immediate=True)
        self.roll.start(120)
        self.wheels += 1
        return True

    def finish(self):
        """Give the camera to Maya and keep the last frame: Maya draws its own when the input rests."""
        self.active = self.rolling = False
        self.roll.stop()
        port = UVPort.find(self.view)
        if port and UVPort.bounds(self.view) == self.initial:
            if self.rect != self.initial:
                UVPort.write(port, (_ct.c_double * 4)(*self.rect))
            self.committed = UVPort.bounds(self.view)
            if (self.valid and self.committed and GLWindow.usable(self.window) and self.window.isVisible()
                    and not option('viewFlowNativeOnRelease')):
                self.held = True
                layered = self.layer is not None
                self.drop_layer()
                if layered:
                    self.window.update()
                self.settle.start(self.SETTLE)
                return
        self.cancel()

    def rest(self):
        """Back to Maya's own picture, with its labels, counters and manipulators."""
        if not self.held or self.highlight_only:
            return
        if QApplication.mouseButtons()!=B.NoButton or QApplication.queryKeyboardModifiers() & K.AltModifier:
            self.settle.start(self.SETTLE)
            return
        again = self.pointer if self.highlight is not None else None
        self.cancel()
        self.again = again

    def painted(self):
        """Maya draws the view in this event."""
        self.uncovered = 0.
        if self.again is not None:
            self.redo.start(0)

    def repeat(self):
        event, self.again = self.again, None
        if event is not None and not self.active and not self.held and QApplication.mouseButtons()==B.NoButton:
            try:
                self.owner.hover.move(event)
            except Exception as exc:
                self.owner.hover.error = str(exc)

    def cancel(self):
        for timer in (self.warmup, self.guard, self.settle, self.roll, self.redo):
            timer.stop()
        self.again = None
        self.highlight = self.photo = None
        self.highlight_only = self.held = self.active = self.rolling = False
        if GLWindow.usable(self.window) and self.window.isVisible():
            self.window.hide()
            self.uncovered = perf_counter()
        self.drop_layer()

    def drop_layer(self):
        layer, self.layer = self.layer, None
        if layer:
            layer.give_back()

    def check_camera(self):
        if self.held and (not self.valid or not self.view.isVisible() or not GLWindow.usable(self.window)
                          or UVPort.bounds(self.view) != self.committed or isolated(self.panel)):
            self.cancel()

    def present(self, immediate=False):
        if not self.guard.isActive():
            self.last_draw = self.window.draws
            self.guard.start(150)
        if not self.window.isVisible():
            self.window.show()
            self.window.setGeometry(self.view.rect())
        if immediate and self.window.isExposed():
            QApplication.sendEvent(self.window,QEvent(E.UpdateRequest))
        else:
            self.window.update()

    def check_frame(self):
        """No frame in 150 ms: the main thread is busy, or after a second this system cannot show the window."""
        if not (self.held or self.active) or not GLWindow.usable(self.window):
            return
        if self.window.draws != self.last_draw:
            self.missed = 0
        elif self.missed < 7:
            self.missed += 1
            self.present(immediate=True)
        else:
            self.missed, self.disabled = 0, True
            self.error = 'the UV window shows no frames'
            if self.active:
                self.finish()
            self.cancel()
            QTimer.singleShot(5000, self.view, self.enable)

    def enable(self):
        self.disabled = False

    # ---------- hover ----------
    def prime(self):
        # Only upload while the cursor is resting on a visible hover preview.
        w = self.window
        if (self.active or not self.held or self.photo is None or not self.valid or
                not GLWindow.usable(w) or not w.isExposed() or not w.draws or QApplication.mouseButtons()!=B.NoButton):
            return
        image = self.look.image
        if image is None or w.saved_image is image or w.image is image:
            return
        self.standby = image
        try:
            self.present(immediate=True)
        finally:
            self.standby = None

    def show(self,event,mark):
        """Highlight a shell of the snapshot by its number, or a shape: see ShellHover.outline."""
        if option('uvSpeedDisableGPUHover') or om.MGlobal.getPreselectionHiliteList().length():
            return False
        self.check_camera()
        self.pointer = event.clone()
        if not self.held:
            if perf_counter()-self.uncovered < 1.:
                self.again = self.pointer
                return True  # A photo taken now would show our last frame.
            w = self.view
            QApplication.sendPostedEvents(w, E.UpdateRequest)
            if not self.begin(event):
                return False
            origin = w.mapTo(w.window(),QPoint())
            image = w.screen().grabWindow(w.window().winId(),origin.x(),origin.y(),w.width(),w.height())
            if image.isNull() or image.size()!=w.size():
                self.cancel()
                return False
            self.photo = image.toImage().mirrored(False,True)
            self.highlight_only = True
            self.active = False
            self.held = True
            self.committed = self.initial
        if self.photo is not None and self.look.image is not None:
            self.warmup.start(110)
        if self.highlight!=mark:
            self.highlight = mark
            self.present(immediate=True)
        return True

    def unhighlight(self):
        if self.highlight is not None:
            self.highlight = None
            if self.held and GLWindow.usable(self.window):
                self.present(immediate=True)

    def close(self):
        self.cancel()
        if shiboken6.isValid(self.prep):
            self.prep.stop()
            self.prep.deleteLater()
        om.MMessage.removeCallback(self.selection)
        self.snapshot = self.pending_upload = None
        if GLWindow.usable(self.window):
            self.window.drop()


class UVPreview(QWidget):
    """Temporary raster preview while Maya owns the actual Alt gesture."""
    DISABLE_OPTION = 'viewFlowDisableUVPreview'

    def __init__(self, view, image, origin, pan, layer=None):
        super().__init__(view)
        self.layer = layer
        self.camera = layer and layer.camera()
        self.image = image
        self.background = image.toImage().pixelColor(2, 2)
        self.span = 1.0
        self.origin = origin
        self.delta = QPointF()
        self.pan = pan
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setGeometry(view.rect())
        self.setFocusPolicy(Qt.NoFocus)

    def advance(self, event):
        delta = event.position() - self.origin
        if not self.pan:
            # Maya changes the visible UV span incrementally about the press point.
            # Compose those changes before converting back to one native drag.
            step = delta - self.delta
            self.span *= 1.0 - (step.x() + step.y()) / self.width()
            self.span = min(16.0, max(0.0625, self.span))
            offset = QPointF(round(self.width() * (1.0 - self.span)) - delta.x() - delta.y(), 0)
            pending = QMouseEvent(event.type(), event.position() + offset,
                                  event.globalPosition() + offset, event.button(),
                                  event.buttons(), event.modifiers())
        else:
            pending = event.clone()
        self.delta = delta
        if not self.isVisible():
            self.show()
        self.update()
        return pending

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), self.background)
            if self.pan:
                painter.translate(self.delta)
            else:
                factor = 1.0 / self.span
                painter.translate(self.origin)
                painter.scale(factor, factor)
                painter.translate(-self.origin)
            painter.drawPixmap(0, 0, self.image)
            if self.layer:
                image = self.layer.picture(self.moved_camera())
                if image is not None:
                    painter.resetTransform()
                    painter.drawImage(0, 0, image)
                    self.layer.take()
        finally:
            painter.end()

    def moved_camera(self):
        l, r, b, t = self.camera
        sx, sy = (r-l)/self.width(), (t-b)/self.height()
        if self.pan:
            x, y = -self.delta.x()*sx, self.delta.y()*sy
            return l+x, b+y, r+x, t+y
        x, y = l+self.origin.x()*sx, t-self.origin.y()*sy
        return tuple(c+(a-c)*self.span for a, c in zip((l, b, r, t), (x, y, x, y)))


class ShellBox(QWidget):
    """Show the marquee over a frozen UV canvas without refreshing VP2 on each move."""
    def __init__(self, view, image, start):
        super().__init__(view)
        self.image = image
        self.start = self.end = start
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(view.rect())

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.drawPixmap(0, 0, self.image)
            rect = QRectF(self.start, self.end).normalized()
            painter.setPen(QPen(Qt.black, 1))
            painter.drawRect(rect)
            painter.setPen(QPen(Qt.white, 1, Qt.DashLine))
            painter.drawRect(rect)
        finally:
            painter.end()


class ShellIndex:
    """One mesh in UV space. Keep only owned arrays, never live DAG references."""
    def __init__(self, mesh, arrays, np, raw=None):
        u, v, counts, ids = arrays
        self.arrays = arrays
        self.raw = raw
        self.size, all_shells = mesh.getUvShellsIds()
        self.all_shells = np.array(all_shells, dtype=np.int32)
        starts = counts.cumsum() - counts
        self.faces = self.all_shells[ids[starts]]
        if not np.array_equal(self.all_shells[ids], np.repeat(self.faces, counts)):
            raise ValueError('Inconsistent UV shell assignment')
        # Wrap each polygon independently. UV seams must never be bridged.
        nxt = np.roll(ids, -1)
        nxt[starts + counts - 1] = ids[starts]
        self.u, self.v, self.counts, self.ids, self.nxt = u, v, counts, ids, nxt
        self.shells = self.all_shells[ids]
        self.starts = starts
        self.node = None
        self._measure()

    def _measure(self):
        """Everything that depends on UV coordinates."""
        face_x, face_y = self.u[self.ids], self.v[self.ids]
        self.bounds = ((float(face_x.min()), float(face_x.max()), float(face_y.min()), float(face_y.max()))
                       if len(self.ids) else (math.inf, -math.inf)*2)
        self._shell_bounds = None
        self._legacy = None
        self._edges = None

    def moved(self, u, v, raw):
        """The same UV layout with other coordinates. A new object, so the old batch is never reused."""
        new = copy.copy(self)
        new.u, new.v = u, v
        new.arrays = u, v, self.counts, self.ids
        new.raw = raw[:2] + self.raw[2:]
        new._measure()
        return new

    def _ensure_shell_bounds(self, np):
        if self._shell_bounds is not None:
            return self._shell_bounds
        # Bounds over unique used UVs, not over every face-vertex occurrence.
        used = np.zeros(len(self.u), bool)
        used[self.ids] = True
        ux, vy = self.u[used], self.v[used]
        us = self.all_shells[used]
        order = np.argsort(us, kind='stable')
        s = us[order]
        present, first = np.unique(s, return_index=True)
        ux, vy = ux[order], vy[order]
        x0 = np.full(self.size, np.inf)
        x1 = np.full(self.size, -np.inf)
        y0 = np.full(self.size, np.inf)
        y1 = np.full(self.size, -np.inf)
        x0[present] = np.minimum.reduceat(ux, first)
        x1[present] = np.maximum.reduceat(ux, first)
        y0[present] = np.minimum.reduceat(vy, first)
        y1[present] = np.maximum.reduceat(vy, first)
        self._shell_bounds = (x0, x1, y0, y1)
        return self._shell_bounds

    def _ensure_legacy(self, np):
        if self._legacy is not None:
            return self._legacy
        u, v = self.u, self.v
        x, y = u[self.ids].astype(float), v[self.ids].astype(float)
        dx, dy = u[self.nxt]-x, v[self.nxt]-y
        ex, ey = np.abs(dx), np.abs(dy)
        mx, my = x + dx*.5, y + dy*.5
        self._legacy = (x, y, dx, dy, ex, ey, mx, my)
        return self._legacy

    def _ensure_edges(self, np):
        if self._edges is not None:
            return self._edges
        u, v = self.u, self.v
        x = u[self.ids].astype(float)
        y = v[self.ids].astype(float)
        dx = u[self.nxt].astype(float) - x
        dy = v[self.nxt].astype(float) - y
        self._edges = (x, y, dx, dy)
        return self._edges

    def _pick_legacy(self, rect, eps, np):
        left, right, bottom, top = rect
        x0, x1, y0, y1 = self.bounds
        if x0 > right+eps or x1 < left-eps or y0 > top+eps or y1 < bottom-eps:
            return []
        if x0 > left+eps and x1 < right-eps and y0 > bottom+eps and y1 < top-eps:
            return list(range(len(self.faces)))
        x, y, dx, dy, ex, ey, mx, my = self._ensure_legacy(np)
        w,h = (right-left)*.5, (top-bottom)*.5
        px,py = mx-(left+w), my-(bottom+h)
        margin = np.minimum(w+.5*ex-np.abs(px), h+.5*ey-np.abs(py))
        normal = w*ey+h*ex-np.abs(px*dy-py*dx)
        tol = eps*(ex+ey)
        hit = np.zeros(self.size, bool)
        hit[self.shells[(margin>eps) & ((normal>tol) | ((ex+ey)==0))]] = True
        pending = ~hit[self.shells]
        if np.any(pending & (margin>=-eps) & (normal>=-tol)):
            return None
        if pending.any():
            cross = ((y>bottom) != (y+dy>bottom)) & pending
            ray = ((left-x)*dy < (bottom-y)*dx) == (dy>0)
            if np.bitwise_xor.reduceat(cross & ray, self.starts).any():
                return None
        return np.flatnonzero(hit[self.faces]).tolist()

    def _pick_shells(self, rect, eps, np):
        left, right, bottom, top = rect
        x0, x1, y0, y1 = self.bounds
        if x0 > right+eps or x1 < left-eps or y0 > top+eps or y1 < bottom-eps:
            return []
        if x0 > left+eps and x1 < right-eps and y0 > bottom+eps and y1 < top-eps:
            return list(range(len(self.faces)))
        sx0, sx1, sy0, sy1 = self._ensure_shell_bounds(np)
        outside = ((sx0 > right+eps) | (sx1 < left-eps) |
                   (sy0 > top+eps) | (sy1 < bottom-eps))
        inside = ((sx0 > left+eps) & (sx1 < right-eps) &
                  (sy0 > bottom+eps) & (sy1 < top-eps))
        boundary = ~(outside | inside)
        if not boundary.any():
            return np.flatnonzero(inside[self.faces]).tolist()
        # Exact segment-vs-box SAT only for shells whose bounds meet the box.
        bmask = boundary[self.shells]
        sf = self.shells[bmask]
        ids_b, nxt_b = self.ids[bmask], self.nxt[bmask]
        u, v = self.u, self.v
        x = u[ids_b].astype(float)
        y = v[ids_b].astype(float)
        dx, dy = u[nxt_b].astype(float)-x, v[nxt_b].astype(float)-y
        ex, ey = np.abs(dx), np.abs(dy)
        w,h = (right-left)*.5, (top-bottom)*.5
        px,py = x+dx*.5-(left+w), y+dy*.5-(bottom+h)
        margin = np.minimum(w+.5*ex-np.abs(px), h+.5*ey-np.abs(py))
        normal = w*ey+h*ex-np.abs(px*dy-py*dx)
        tol = eps*(ex+ey)
        hit = np.zeros(self.size, bool)
        hit[sf[(margin>eps) & ((normal>tol) | ((ex+ey)==0))]] = True
        unresolved = boundary & ~hit
        if not unresolved.any():
            return np.flatnonzero((inside | hit)[self.faces]).tolist()
        umask = unresolved[sf]
        if np.any(umask & (margin>=-eps) & (normal>=-tol)):
            return None
        if umask.any():
            # Keep exact per-polygon grouping for the box-inside-polygon check.
            full_pos = np.flatnonzero(bmask)
            cross = ((y>bottom) != (y+dy>bottom)) & umask
            ray = ((left-x)*dy < (bottom-y)*dx) == (dy>0)
            vals = np.zeros(len(self.ids), bool)
            vals[full_pos] = cross & ray
            if np.bitwise_xor.reduceat(vals, self.starts).any():
                return None
        return np.flatnonzero((inside | hit)[self.faces]).tolist()

    def pick(self, rect, eps, np, shell_bounds=None):
        if shell_bounds is None:
            option = 'viewFlowDisableMarqueeShellBounds'
            try:
                from maya import cmds
                shell_bounds = not (cmds.optionVar(exists=option)
                                    and cmds.optionVar(q=option))
            except Exception:
                shell_bounds = True
        if shell_bounds:
            return self._pick_shells(rect, eps, np)
        return self._pick_legacy(rect, eps, np)


class MultiMeshUV:
    """Idle-built UV snapshot shared by Q picking and the static W background."""
    LIMIT = 4000000  # Face vertices and UVs of all meshes.
    RETRY = 2, 60  # Seconds before the first retry after an error, and at most. The wait doubles.

    def __init__(self, owner):
        self.owner = owner
        self.timer = QTimer(owner)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.step)
        self.callbacks = []
        self.paths = []
        self.items = []
        self.dirty = set()
        self.seen = {}  # Mesh to its last place in the index.
        self.clicks = 0
        self.last_error = ''
        self.ready = False
        self.failed = False
        self.bad = None  # Number of the mesh behind the failure, None if it was not a mesh.
        self.delay = self.retry = 0  # Seconds to wait after a failure, and when that ends.
        self.boxes = self.batch = None  # The meshes of the index joined into one, see combine().
        self.stale = False
        self.version = 0  # Changes with any indexed UV, so a drag can tell its snapshot is still current.

    def clear(self):
        self.timer.stop()
        self.ready = self.failed = False
        for cb in self.callbacks:
            try:
                om.MMessage.removeCallback(cb)
            except RuntimeError:
                pass
        self.callbacks.clear()
        self.paths.clear()
        self.items.clear()
        self.dirty.clear()
        self.seen.clear()
        self.boxes = self.batch = None
        self.stale = False
        self.version += 1

    @staticmethod
    def shown(path):
        """A hidden mesh stays among the edited ones, but Maya neither draws nor picks its UVs."""
        return path.isVisible() and not path.isTemplated()

    def matches(self, h):
        if not self.ready or len(self.paths) != h.length():
            return False
        for i,(path,item) in enumerate(zip(self.paths,self.items)):
            if (h.getDagPath(i) != path or not path.isValid()
                    or path.isInstanced() and path == item.path and not item.twin):  # Maya takes all copies of a shape.
                return False
            if (self.shown(item.path) and not item.twin) != item.shown:
                self.dirty.add(i)
        return not self.dirty

    def refresh(self, h):
        """Read the meshes that have changed. True if these are the meshes of the index."""
        same = self.matches(h)
        if self.ready and (self.dirty or self.stale):
            self.step_now()
            same = self.matches(h)
        return same

    def exact(self, h):
        """These are the meshes of the index, and it has what Maya has now.

        A mesh without history reports every change. With history MFnMesh.setUVs goes unnoticed: compare those.
        """
        if not self.refresh(h):
            return False
        for i,item in enumerate(self.items):
            if item.shown and locked_display(item.path):
                return False
            if item.shown and item.fed and self.raw(om.MFnMesh(item.path)) != item.raw:
                self.dirty.add(i)
        return not self.dirty or self.refresh(h)

    def schedule(self):
        if self.timer.isActive() or self.owner.gpu_move.active:
            return
        try:
            h = om.MGlobal.getHiliteList()
            # Q picks from it for 100 meshes and more, the GPU move needs it for any group of meshes.
            least = 2 if option(GPUMove.OPTION) or not option('uvSpeedDisableR4') else 100
            if (not self.owner.view.isVisible() or not least <= h.length() <= 5000
                    or not cmds.selectMode(q=True, component=True)
                    or option('viewFlowDisableMultiMesh')):
                if self.paths:
                    self.clear()
                return
            delay = self.RETRY[0]
            if len(self.paths) == h.length() and all(
                    h.getDagPath(i) == path for i,path in enumerate(self.paths)):
                if not self.failed:
                    if self.dirty:
                        self.timer.start(1)
                    return
                if perf_counter() < self.retry or QApplication.mouseButtons() != B.NoButton:
                    return
                delay = min(self.delay*2, self.RETRY[1])
                if not self.repaired():
                    self.delay, self.retry = delay, perf_counter()+delay
                    return
            self.clear()
            self.last_error = ""
            self.paths = [h.getDagPath(i) for i in range(h.length())]
            self.cost = 0
            self.delay = delay
            self.timer.start(1)
        except Exception as exc:
            self.last_error = str(exc)
            self.clear()

    def changed(self, node, i):
        self.dirty.add(i)

    @staticmethod
    def raw(mesh):
        return tuple(struct.pack('<%d%s' % (len(arr),fmt), *arr)
                     for arr,fmt in zip((*mesh.getUVs(),*mesh.getAssignedUVs()), 'ffii'))

    def inspect(self, i):
        """(path, mesh, cost) of a mesh that the index supports. Does not read its UVs."""
        path = om.MDagPath(self.paths[i])
        if path.node().hasFn(om.MFn.kTransform):
            if path.numberOfShapesDirectlyBelow() != 1:
                raise ValueError('multiple shapes')
            path.extendToShape()
        mesh = om.MFnMesh(path) if path.node().hasFn(om.MFn.kMesh) else None
        if mesh is None or mesh.isIntermediateObject:
            raise ValueError('unsupported mesh ' + path.partialPathName())
        cost = mesh.numFaceVertices + mesh.numUVs()
        if cost > 1000000:
            raise ValueError('too many UVs for the index at ' + path.partialPathName())
        return path, mesh, cost

    @staticmethod
    def arrays(path, raw, np):
        """u, v, and the corners and UVs of the faces that have UVs. The UV Editor does not show other faces."""
        u,v,c,ids = (np.frombuffer(a, dtype=t) for a,t in zip(raw, ('f4','f4','i4','i4')))
        c = c[c>0]
        if (len(u)!=len(v) or len(ids)!=c.sum() or len(ids) and (c.min()<3 or ids.min()<0 or ids.max()>=len(u))
                or not np.isfinite(u).all() or not np.isfinite(v).all()):
            raise ValueError('invalid UVs on ' + path.partialPathName())
        return u,v,c,ids

    def repaired(self):
        """Look at the mesh behind the failure alone: a full build is useless while it is still bad."""
        i = self.bad
        if i is None:
            return True
        try:
            import numpy as np
            path, mesh, cost = self.inspect(i)
            if self.shown(path):
                self.arrays(path, self.raw(mesh), np)
        except Exception as exc:
            self.last_error = str(exc)
            return False
        # Over the common limit another mesh has to shrink, and its callback tells about that.
        old = self.items[i].cost if i < len(self.items) else 0
        return bool(self.dirty) or self.cost - old + cost <= self.LIMIT

    def read(self, i, np):
        path, mesh, cost = self.inspect(i)
        old = self.items[i] if i < len(self.items) else None
        if old and (not old.path.isValid() or old.path != path):
            raise ValueError('changed shape')
        total = self.cost + cost - (old.cost if old else 0)
        if total > self.LIMIT:
            raise ValueError('too many UVs for the index at ' + path.partialPathName())
        if not old:
            key = om.MObjectHandle(path.node()).hashCode(), path.instanceNumber()
            if key in self.seen:  # An object and its shape are both in the editor. Maya takes the last one.
                self.items[self.seen[key]].twin = True
                self.dirty.add(self.seen[key])
            self.seen[key] = i
        twin = old is not None and old.twin
        shown = self.shown(path) and not twin
        raw = self.raw(mesh) if shown else (b'',)*4
        # With Smooth Mesh Preview on, the UV Editor shows and picks smoothed faces, but these UVs.
        smooth = mesh.findPlug('displaySmoothMesh',False).asInt()!=0
        if old and old.raw == raw:
            old.smooth, old.shown = smooth, shown
            return
        same = (old is not None and raw[2:] == old.raw[2:] and len(raw[0]) == len(old.raw[0])
                and len(raw[1]) == len(old.raw[1]) and old.cost == cost)
        if same:
            u, v = np.frombuffer(raw[0], np.float32), np.frombuffer(raw[1], np.float32)
            if not np.isfinite(u).all() or not np.isfinite(v).all():
                raise ValueError('invalid UVs on ' + path.partialPathName())
            ids = old.ids
            item = old.moved(u,v,raw)
        else:
            arrays = u,v,c,ids = self.arrays(path, raw, np)
            item = ShellIndex(mesh, arrays, np, raw)
            item.path = path
            item.gaps = len(c)!=mesh.numPolygons  # Its faces have other numbers here: only Maya can select them.
            item.labels = np.full(len(u),-1,np.int32)  # Shell of every UV, -1 for UVs no face uses.
            item.labels[ids] = item.shells
            item.pairs, item.rim = uv_edges(ids,item.nxt,item.labels,np)
        item.cost, self.cost = cost, total
        item.smooth, item.shown, item.twin = smooth, shown, twin
        item.fed = mesh.findPlug('inMesh',False).isDestination
        a,b = u[ids],v[ids]
        item.boxes = np.column_stack([fn.reduceat(coords,item.starts) for coords in (a,b)
                                      for fn in (np.minimum,np.maximum)])
        self.version += 1
        if old:
            self.items[i] = item
            if not same:
                self.stale = True
            elif self.ready and not self.stale:
                self.boxes[self.offsets[i]:self.offsets[i+1]] = item.boxes
                b = self.batch
                xy = b['xy'][b['uv_start'][i]:b['uv_start'][i+1]]
                xy[:,0], xy[:,1] = u, v
                b['lines'][b['pair_start'][i]:b['pair_start'][i+1]] = xy[item.pairs].reshape(-1,4)
                b['borders'][b['rim_start'][i]:b['rim_start'][i+1]] = xy[item.pairs[item.rim]].reshape(-1,4)
        else:
            self.callbacks.append(om.MNodeMessage.addNodeDirtyCallback(path.node(), self.changed, i))
            self.items.append(item)

    def combine(self,np):
        """Join the meshes into one with common UV, face and shell numbers. A drag only masks it."""
        items = self.items
        def starts(sizes):
            return np.cumsum([0]+list(sizes))
        def join(name, first):
            arrays = [getattr(e,name) for e in items]
            shift = np.repeat(first[:-1],[len(a) for a in arrays])
            return np.concatenate(arrays)+(shift if arrays[0].ndim==1 else shift[:,None])
        uv_start,shell_start = starts(len(e.u) for e in items),starts(e.size for e in items)
        labels = np.concatenate([e.labels for e in items])
        shift = np.repeat(shell_start[:-1],[len(e.u) for e in items])
        counts = np.concatenate([e.counts for e in items])
        faces = join('faces',shell_start)
        size = int(shell_start[-1])
        labels = np.where(labels<0,size,labels+shift)  # Shell number `size` means unused.
        pairs, rim = join('pairs',uv_start), np.concatenate([e.rim for e in items])
        xy = np.column_stack([np.concatenate([getattr(e,k) for e in items]) for k in 'uv'])
        self.offsets = starts(len(e.boxes) for e in items)
        self.boxes = np.concatenate([e.boxes for e in items])
        self.batch = dict(
            xy=xy, counts=counts, starts=counts.cumsum()-counts, ids=join('ids',uv_start), faces=faces,
            labels=labels, total=np.bincount(faces,minlength=size+1), uv_start=uv_start, face_start=self.offsets,
            lines=xy[pairs].reshape(-1,4), borders=xy[pairs[rim]].reshape(-1,4), pairs=pairs, border_pairs=pairs[rim],
            line_shell=shell_starts(labels[pairs[:,0]],size,np),
            border_shell=shell_starts(labels[pairs[rim,0]],size,np),
            pair_start=starts(len(e.pairs) for e in items), rim_start=starts(np.count_nonzero(e.rim) for e in items))
        self.numbers = {}  # Mesh node to its places in the index.
        for i,e in enumerate(items):
            if not e.twin:
                self.numbers.setdefault(om.MObjectHandle(e.path.node()).hashCode(),[]).append(i)
        self.stale = False

    def step(self):
        i = None
        try:
            import numpy as np
            if self.owner.gpu_move.active or QApplication.mouseButtons() != B.NoButton:
                self.timer.start(100)
                return
            end = perf_counter()+.005
            while len(self.items)<len(self.paths) or self.dirty:
                i = len(self.items) if len(self.items)<len(self.paths) else self.dirty.pop()
                self.read(i, np)
                if perf_counter()>end:
                    self.timer.start(1)
                    return
            i = None
            if not self.ready or self.stale:
                self.combine(np)
                self.ready = True
            self.delay = self.RETRY[0]
            if shiboken6.isValid(self.owner.gpu.prep):
                self.owner.gpu.prep.start(0)
        except Exception as exc:
            self.last_error = str(exc)
            self.ready = False
            self.failed = True  # schedule() tries again later.
            self.bad, self.retry = i, perf_counter()+self.delay

    def step_now(self):
        import numpy as np
        try:
            while self.dirty:
                self.read(self.dirty.pop(),np)
            if self.stale:
                self.combine(np)
        except Exception as exc:
            self.last_error = str(exc)
            self.clear()

    def problem(self):
        """Why the index cannot serve a drag, or None. Edited meshes are read again first."""
        if option('viewFlowDisableMultiMesh'):
            return 'multi mesh index is switched off'
        same = self.refresh(om.MGlobal.getHiliteList())
        if not self.ready:
            reason = 'index: ' + self.last_error if self.last_error else 'index not ready'
            if self.failed:
                self.clear()  # The mesh may have been fixed since. Try again for the next press.
            self.schedule()
            return reason
        if not same:
            self.schedule()
            return 'index not ready'
        return None


class ShellMarquee:
    def __init__(self, owner):
        self.owner = owner
        self.view = owner.view
        self.press = self.move = self.box = None
        self.passed = False  # Maya already has the press. Only the rectangle is drawn here.
        self.fast = self.native = 0
        self.fast_ordered = 0
        self.fast_unordered = 0
        self.native_reason = {}
        self._refusal = None
        self._tso_at_press = None
        self._ordered_at_press = False
        self._mutation_started = False
        self._ordered_failed = False
        self.index = {}
        self.builds = 0
        self.stats = {}
        self._batch_entries = []
        self._batch = None
        self.kind = None  # What a click takes, see ShellHover.kind().

    @classmethod
    def _ordered_enabled(cls):
        option = 'viewFlowOrderedMarquee'
        return not cmds.optionVar(exists=option) or bool(cmds.optionVar(q=option))

    def _refuse(self, reason):
        self._refusal = reason
        return None

    def _note_native(self, reason):
        self.native_reason[reason] = self.native_reason.get(reason, 0) + 1

    # Shift toggles, Ctrl takes away, both together add.
    ADJUST = {K.NoModifier: om.MGlobal.kReplaceList, K.ShiftModifier: om.MGlobal.kXORWithList,
              K.ControlModifier: om.MGlobal.kRemoveFromList, K.ShiftModifier | K.ControlModifier: om.MGlobal.kAddToList}

    def _apply_selection(self, selection, ordered, adjust=om.MGlobal.kReplaceList):
        """Apply once. Once selectCommand starts, never replay the gesture."""
        # Replacing a large selection with exactly the same components
        # triggers an expensive native redraw even though no UV changed.
        if (adjust == om.MGlobal.kReplaceList and selection.length() >= 100
                and not option('uvSpeedDisableSameBox')):
            active = om.MGlobal.getActiveSelectionList()
            try:
                if active.length()==selection.length():
                    for i in range(active.length()):
                        path, obj = active.getComponent(i)
                        newpath, newobj = selection.getComponent(i)
                        if (path != newpath or obj.apiType() != newobj.apiType()
                                or ReleaseDraw.signature(om.MFnSingleIndexedComponent(obj)) !=
                                   ReleaseDraw.signature(om.MFnSingleIndexedComponent(newobj))):
                            break
                    else:
                        self.stats['unchanged'] = True
                        self.clear()
                        return True
            except (TypeError,RuntimeError):
                pass
        self._mutation_started = True
        try:
            om.MGlobal.selectCommand(selection, adjust)
        except Exception as exc:
            self._note_native('ordered_apply_exception' if ordered
                              else 'unordered_apply_exception')
            if ordered:
                self._ordered_failed = True
            try:
                self.clear()
            except Exception:
                self.press = self.move = self.box = None
            self._mutation_started = False
            om.MGlobal.displayWarning('UVSpeed marquee apply: ' +
                                      type(exc).__name__ + ': ' + str(exc))
            return False
        try:
            self.clear()
        except Exception as exc:
            self.press = self.move = self.box = None
            om.MGlobal.displayWarning('UVSpeed marquee clear: ' +
                                      type(exc).__name__ + ': ' + str(exc))
        self._mutation_started = False
        diagnose('marquee', path='UVSpeed', **self.stats)
        return True

    def away_from_manipulator(self, event, tool):
        """Maya cannot grab the manipulator of the W, E or R tool with this press."""
        if (not self.owner.mover
                or option('uvSpeedDisableMoveMarquee')
                or self.owner.mover.context(self.view, self.owner.panel, tool)):
            return False
        if not om.MGlobal.getActiveSelectionList().length():
            return True
        pivot = self.owner.mover.pivot(tool)
        bounds = UVPort.bounds(self.view)
        if not pivot or not bounds:
            return False
        l,b,r,t = bounds
        x = event.position().x()-(pivot[0]-l)/(r-l)*self.view.width()
        y = (t-pivot[1])/(t-b)*self.view.height()-1-event.position().y()
        # ShellMove.handle_at has the exact shape. Maya grabs up to 8 pixels around the centre and the ring
        # of Rotate, or the shafts and tips of the others.
        size, radius = UVPort.handles(self.view)
        near = radius+12
        if tool == 'RotateSuperContext':
            return abs(math.hypot(x,y)-size) > near and math.hypot(x,y) > near
        far = size+2*radius+16
        return not (abs(y)<near and -near<x<far or abs(x)<near and -near<y<far)

    def scaled(self, np):
        """The box as Maya's view sees it, and a function that puts UVs there with Maya's steps in single precision.

        Maya takes a point exactly on the border. The same steps leave no point near the border in doubt."""
        l,b,r,t = UVPort.bounds(self.view)
        w,h = self.view.width(), self.view.height()
        rect = QRectF(self.press.position(),self.move.position()).normalized()  # It may leave the view.
        f = np.float32
        wide = float(f(r-l))
        high = wide/float(f(w/h))
        scale = f(2/wide), f(2/high)
        shift = f(-float(f((l+r)/2))*(2/wide)), f(-float(f((b+t)/2))*(2/high))
        # Maya flips integer Qt coordinates with height - 1 - y.
        sides = (2*rect.left()/w-1, 2*rect.right()/w-1, 2*(h-1-rect.bottom())/h-1, 2*(h-1-rect.top())/h-1)
        return [float(f(x)) for x in sides], lambda x,axis: x.astype(f,copy=False)*scale[axis]+shift[axis]

    def components(self, event):
        """What a box selects, except for shells: UVs and vertices inside it, edges and faces that it touches."""
        import numpy as np
        start = perf_counter()
        multi, kind = self.owner.multi, self.kind
        if (option('uvSpeedDisablePointBox') or ShellHover.kind()!=kind or self.owner.hover.native()
                or self.move.position()!=event.position() or not multi.exact(om.MGlobal.getHiliteList())):
            return None
        (left,right,bottom,top), place = self.scaled(np)
        # One vectorised test for the entire scene.
        batch = multi.batch
        if kind in ('uv','vertex'):
            u,v = (place(batch['xy'][:,i],i) for i in (0,1))
            inside = (u>=left)&(u<=right)&(v>=bottom)&(v<=top)
            hits, first = np.flatnonzero(inside if kind=='uv' else inside[batch['ids']]), batch['uv_start']
            free = batch['labels'][hits]==len(batch['total'])-1 if kind=='uv' else np.zeros(1,bool)
            if free.any():
                # Maya takes UVs that no face uses only where it also finds something else of their mesh.
                mesh = np.searchsorted(first,hits,side='right')-1
                alone = np.setdiff1d(mesh[free],mesh[~free])
                for i in alone.tolist():
                    x0,x1,y0,y1 = map(place,multi.boxes[slice(*batch['face_start'][i:i+2])].T,(0,0,1,1))
                    if ((x1>=left)&(x0<=right)&(y1>=bottom)&(y0<=top)).any():
                        return None
                hits = hits[~np.isin(mesh,alone)]
        else:
            x0,x1,y0,y1 = map(place,multi.boxes.T,(0,0,1,1))
            faces = np.flatnonzero((x1>=left)&(x0<=right)&(y1>=bottom)&(y0<=top))
            hits = self.touched(batch,faces,(left,right,bottom,top),place,np) if len(faces) else faces
            if hits is None:
                return None
            first = batch['face_start']
        if kind in ('edge','vertex'):  # These are found at the corners of the faces.
            first = np.append(batch['starts'],len(batch['ids']))[batch['face_start']]
        cuts = np.searchsorted(hits,first)
        result = om.MSelectionList()
        comp = om.MFnSingleIndexedComponent()
        for i in np.flatnonzero(np.diff(cuts)).tolist():
            item = multi.items[i]
            if item.gaps:
                return None
            if item.smooth:
                x0,x1,y0,y1 = map(place,np.array(item.bounds),(0,0,1,1))
                if not (x0>left and x1<right and y0>bottom and y1<top):
                    return None
            path, mesh = item.path, om.MFnMesh(item.path)
            ids = hits[cuts[i]:cuts[i+1]]-first[i]
            total = {'uv':mesh.numUVs,'face':mesh.numPolygons,'edge':mesh.numEdges,'vertex':mesh.numVertices}[kind]
            total = total() if callable(total) else total
            whole = len(ids)==first[i+1]-first[i]
            if kind=='vertex':
                ids = np.unique(np.array(mesh.getVertices()[1],np.int32)[ids])
                whole = len(ids)==total
            elif kind=='edge' and not whole:
                rim, corners = item.starts, om.MItMeshPolygon(path)
                found = set()
                owner = np.searchsorted(rim,ids,side='right')-1
                last = edges = None
                for f,j in zip(owner.tolist(),(ids-rim[owner]).tolist()):
                    if f!=last:
                        corners.setIndex(f)
                        last, edges = f,corners.getEdges()
                    found.add(edges[j])
                ids = np.array(sorted(found))
            obj = comp.create(ShellHover.TYPES.get(kind,om.MFn.kMeshPolygonComponent))
            if whole:
                comp.setCompleteData(total)
            else:
                comp.addElements(ids.tolist())
            result.add((path,obj),False)
        self.stats = {'points':len(hits),'total_ms':round((perf_counter()-start)*1000,2)}
        return result

    def touched(self, batch, faces, rect, place, np):
        """Faces, or corners of faces where an edge begins, that touch the box. None when only Maya can tell."""
        left,right,bottom,top = rect
        size = batch['counts'][faces]
        end = size.cumsum()
        begin = end-size
        corner = np.arange(end[-1])+np.repeat(batch['starts'][faces]-begin,size)
        p = batch['xy'][batch['ids'][corner]]
        p = np.column_stack([place(p[:,i],i) for i in (0,1)]).astype(np.float64)
        after = np.arange(1,len(p)+1)
        after[end-1] = begin
        d = p[after]-p
        reach = np.array(((right-left)*.5,(top-bottom)*.5))
        middle = p+d*.5-((left+right)*.5,(bottom+top)*.5)
        far = abs(d)
        margin = (reach+.5*far-abs(middle)).min(axis=1)
        normal = reach[0]*far[:,1]+reach[1]*far[:,0]-abs(middle[:,0]*d[:,1]-middle[:,1]*d[:,0])
        length = far.sum(axis=1)
        inside = ((p>=(left,bottom))&(p<=(right,top))).all(axis=1)
        slack = length*(1+length)*2**-21  # Maya rounds here. Up to a tenth of this was measured.
        hit = inside|inside[after]|(margin>=0)&(normal>slack)
        doubt = ~hit&(margin>=0)&(normal>=-slack)
        if self.kind=='edge':
            return None if doubt.any() else np.sort(corner[hit])
        found = np.logical_or.reduceat(hit,begin)
        if (np.logical_or.reduceat(doubt,begin)&~found).any():
            return None
        # The whole box can be inside a face.
        x,y = (p-(left,bottom)).T
        cross = ((y>0)!=(y[after]>0))&((-x*d[:,1]<-y*d[:,0])==(d[:,1]>0))
        return faces[found|np.bitwise_xor.reduceat(cross,begin)]

    def eligible(self, event):
        tool = cmds.currentCtx()
        option = 'viewFlowDisableMarquee'
        if (self.view.devicePixelRatioF() != 1
                or tool not in ShellHover.TOOLS
                or not cmds.selectMode(q=True, component=True)
                or ShellHover.kind() is None
                or cmds.selectPref(q=True, paintSelect=True)
                or cmds.selectPref(q=True, clickDrag=True)
                or (cmds.optionVar(exists=option) and cmds.optionVar(q=option))):
            return False
        if tool != 'selectSuperContext' and not self.away_from_manipulator(event, tool):
            return False
        # Maya is quick enough with a few light meshes.
        return self.heavy(om.MGlobal.getHiliteList())

    @staticmethod
    def heavy(hilite):
        """Maya needs long for a frame with these meshes."""
        if hilite.length() >= 100:
            return True
        total = 0
        for i in range(hilite.length()):
            path = hilite.getDagPath(i)
            if path.node().hasFn(om.MFn.kTransform):
                if path.numberOfShapesDirectlyBelow() != 1:
                    continue
                path.extendToShape()
            if path.node().hasFn(om.MFn.kMesh):
                total += om.MFnMesh(path).numUVs()
                if total >= 8000:
                    return True
        return False

    def _ensure_batch(self, entries, np, multi=None):
        if self._batch is not None and self._batch_entries == entries:
            return self._batch
        n = len(entries)
        if not n:
            self._batch_entries = []
            self._batch = None
            return None
        # enclosed() has checked the joined index. Reduce face bounds by shell and build edges in one pass.
        if multi is not None:
            source = multi.batch
            faces = source['faces']
            size = len(source['total']) - 1
            bounds = {}
            for name, values, op, initial in zip(
                    ('sx0', 'sx1', 'sy0', 'sy1'), multi.boxes.T,
                    (np.minimum, np.maximum)*2, (np.inf, -np.inf)*2):
                axis = bounds[name] = np.full(size, initial)
                op.at(axis, faces, values)
            starts, counts = source['starts'], source['counts']
            xy = source['xy'][source['ids']].astype(np.float64)
            delta = np.roll(xy, -1, axis=0)
            delta[starts + counts - 1] = xy[starts]
            delta -= xy
            self._batch = dict(bounds, n=n, nshells=size, fv_x=xy[:,0], fv_y=xy[:,1],
                               fv_dx=delta[:,0], fv_dy=delta[:,1], fv_shell=np.repeat(faces, counts),
                               face_shell=faces, face_off=source['face_start'], starts=starts)
            self._batch_entries = list(entries)
            return self._batch
        sx0, sx1, sy0, sy1 = [], [], [], []
        fv_x, fv_y, fv_dx, fv_dy, fv_shell = [], [], [], [], []
        face_shell, starts = [], []
        face_off = [0]
        sh = 0
        st = 0
        for entry in entries:
            a0, a1, b0, b1 = entry._ensure_shell_bounds(np)
            sx0.append(a0)
            sx1.append(a1)
            sy0.append(b0)
            sy1.append(b1)
            base = sh
            sh += entry.size
            x, y, dx, dy = entry._ensure_edges(np)
            fv_x.append(x)
            fv_y.append(y)
            fv_dx.append(dx)
            fv_dy.append(dy)
            fv_shell.append(entry.shells + base)
            face_shell.append(entry.faces + base)
            face_off.append(face_off[-1] + len(entry.faces))
            starts.append(entry.starts + st)
            st += len(entry.ids)
        batch = {
            'n': n,
            'nshells': sh,
            'sx0': np.concatenate(sx0),
            'sx1': np.concatenate(sx1),
            'sy0': np.concatenate(sy0),
            'sy1': np.concatenate(sy1),
            'fv_x': np.concatenate(fv_x),
            'fv_y': np.concatenate(fv_y),
            'fv_dx': np.concatenate(fv_dx),
            'fv_dy': np.concatenate(fv_dy),
            'fv_shell': np.concatenate(fv_shell).astype(np.int32),
            'face_shell': np.concatenate(face_shell).astype(np.int32),
            'face_off': np.array(face_off, dtype=np.int64),
            'starts': np.concatenate(starts).astype(np.int64),
        }
        self._batch_entries = list(entries)
        self._batch = batch
        return batch

    def _pick_batch(self, batch, np):
        (left, right, bottom, top), place = self.scaled(np)
        sx0, sx1, sy0, sy1 = (place(batch[k], axis) for k, axis in (('sx0',0), ('sx1',0), ('sy0',1), ('sy1',1)))
        outside = (sx0 > right) | (sx1 < left) | (sy0 > top) | (sy1 < bottom)
        inside = (sx0 >= left) & (sx1 <= right) & (sy0 >= bottom) & (sy1 <= top)
        boundary = ~(outside | inside)
        if not boundary.any():
            chosen = inside
        else:
            fv_shell = batch['fv_shell']
            bfv = boundary[fv_shell]
            bmask = np.flatnonzero(bfv)
            sf = fv_shell[bmask]
            x, y = batch['fv_x'][bmask], batch['fv_y'][bmask]
            dx, dy = place(x+batch['fv_dx'][bmask], 0), place(y+batch['fv_dy'][bmask], 1)
            x, y = place(x, 0).astype(np.float64), place(y, 1).astype(np.float64)
            dx, dy = dx-x, dy-y
            ex, ey = np.abs(dx), np.abs(dy)
            w, h = (right-left)*.5, (top-bottom)*.5
            px = x + dx*.5 - (left+w)
            py = y + dy*.5 - (bottom+h)
            margin = np.minimum(w+.5*ex - np.abs(px), h+.5*ey - np.abs(py))
            normal = w*ey + h*ex - np.abs(px*dy - py*dx)
            tol = (ex+ey)*(1+ex+ey)*2**-21  # See touched().
            hit = np.zeros(batch['nshells'], bool)
            hit[sf[(x >= left) & (x <= right) & (y >= bottom) & (y <= top) | (margin >= 0) & (normal > tol)]] = True
            unresolved = boundary & ~hit
            if unresolved.any():
                umask = unresolved[sf]
                if np.any(umask & (margin >= 0) & (normal >= -tol)):
                    return None
                if umask.any():
                    cross = ((y > bottom) != (y+dy > bottom)) & umask
                    ray = (((left-x)*dy < (bottom-y)*dx) == (dy > 0))
                    vals = np.zeros(len(fv_shell), bool)
                    vals[bmask[cross & ray]] = True
                    # The whole box is inside these faces.
                    hit[batch['face_shell'][np.bitwise_xor.reduceat(vals, batch['starts'])]] = True
            chosen = inside | hit
        fmask = chosen[batch['face_shell']]
        idx = np.flatnonzero(fmask)
        n = batch['n']
        out = [[] for _ in range(n)]
        if idx.size:
            face_off = batch['face_off']
            mids = np.searchsorted(face_off, idx, side='right') - 1
            cnt = np.bincount(mids, minlength=n)
            nz = np.flatnonzero(cnt)
            local = idx - face_off[:-1][mids]
            st = np.empty(n+1, np.int64)
            st[0] = 0
            np.cumsum(cnt, out=st[1:])
            for i in nz:
                out[i] = local[st[i]:st[i+1]].tolist()
        return out

    def native_context(self, count, unknown=False, *, hover=False):
        """Why Maya must pick itself, or None. Checked on press and again on release."""
        # Constraints, modifiers and nonstandard display modes stay native.
        if ((not hover and count < 100)
                # Maya keeps the isolate set in the scene even when the filter is off.
                or isolated(self.owner.panel, unknown)
                or option('textureWindowShaderFacesMode') != 0
                or not hover and ShellHover.kind() != 'shell'):
            return 'unsupported_selection_context'
        mode = cmds.polySelectConstraint(q=True, mode=True)
        if (mode not in (0, [0], (0,))
                or cmds.symmetricModelling(q=True,symmetry=True)):
            return 'constraint_or_symmetry_active'
        return None

    def serves(self, event):
        """Hold a press back only when the release can be served, so Maya never gets it late or twice."""
        if not option('viewFlowMarqueeGateAtPress', 1):
            return True
        hilite, multi = om.MGlobal.getHiliteList(), self.owner.multi
        if multi:
            multi.refresh(hilite)  # Right after a move or Undo. Maya's own box would take seconds.
        if (not option('uvSpeedDisableR4') and not option('uvSpeedDisableFastQ') and self.owner.hover
                and self.owner.gpu.source() is not None
                and self.native_context(0,True,hover=True) is None):
            return True
        return (self.native_context(hilite.length(), True) is None
                and all(hilite.getDagPath(i).isVisible() for i in range(hilite.length())))

    def enclosed(self):
        clock = perf_counter()
        hilite, multi = om.MGlobal.getHiliteList(), self.owner.multi
        shell_bounds = not option('viewFlowDisableMarqueeShellBounds')
        known = shell_bounds and multi and multi.exact(hilite)
        reason = self.native_context(100 if known else hilite.length())  # The index is right for any number of meshes.
        if reason:
            return self._refuse(reason)
        view = self.view
        bounds = UVPort.bounds(view)
        if not bounds:
            return self._refuse('uvport_no_bounds')
        l,b,r,t = bounds
        dx,dy = (r-l)/view.width(), (t-b)/view.height()
        rect = QRectF(self.press.position(), self.move.position()).normalized()  # It may leave the view.
        left,right = l+dx*rect.left(),l+dx*rect.right()
        # Maya flips integer Qt coordinates with height - 1 - y.
        bottom,top = t-dy*(rect.bottom()+1),t-dy*(rect.top()+1)
        try:
            import numpy as np
        except ImportError:
            return self._refuse('numpy_unavailable')
        eps = max(dx,dy)*0.001
        current = {}
        budget = 8000000
        found = om.MSelectionList()
        t_read = t_pick = t_pack = 0.0
        built = moved = picked = 0
        entries = []
        paths = []
        pack = struct.pack
        dtypes = (np.float32, np.float32, np.int32, np.int32)
        precheck = not option('viewFlowDisableMarqueePrecheck')
        rebind = not option('viewFlowDisableMarqueeRebind')
        if known:
            entries, paths = multi.items, [item.path for item in multi.items]
        for i in range(0 if known else hilite.length()):
            path = hilite.getDagPath(i)
            node = path.node()
            if node.hasFn(om.MFn.kTransform):
                if path.numberOfShapesDirectlyBelow() != 1:
                    return self._refuse('unsupported_transform_shapes')
                path.extendToShape()
                node = path.node()
            if not node.hasFn(om.MFn.kMesh):
                return self._refuse('non_mesh_path')
            if path.isInstanced():
                return self._refuse('instanced_path')
            if not path.isVisible():
                return self._refuse('invisible_path')
            mesh = om.MFnMesh(path)
            if mesh.isIntermediateObject:
                return self._refuse('intermediate_path')
            if locked_display(path):
                return self._refuse('templated_path')
            corners = mesh.numFaceVertices
            budget -= mesh.numUVs() + corners
            if budget < 0:
                return self._refuse('mesh_budget_exceeded')
            # Verify exact input on every gesture, including UV edits, Undo, set
            # switches and history evaluation even when no dirty callback fires.
            t0 = perf_counter()
            ua, va = mesh.getUVs()
            ca, ia = mesh.getAssignedUVs()
            if (precheck and
                    (not len(ia) or len(ia) != corners or len(ca) != mesh.numPolygons or len(ua) != len(va))):
                return self._refuse('invalid_mesh_arrays')
            raws = (pack('<%df' % len(ua), *ua),
                    pack('<%df' % len(va), *va),
                    pack('<%di' % len(ca), *ca),
                    pack('<%di' % len(ia), *ia))
            if not len(ia) or len(ia) != corners or len(ca) != mesh.numPolygons:
                return self._refuse('invalid_mesh_arrays')
            key = (path.fullPathName(), mesh.currentUVSetName())
            entry = self.index.get(key)
            if entry is None or raws != entry.raw:
                arrays = tuple(np.frombuffer(a, dtype=dt) for a, dt in zip(raws, dtypes))
                u,v,counts,ids = arrays
                if (counts.min() < 3 or not np.isfinite(u).all() or
                        not np.isfinite(v).all()):
                    return self._refuse('invalid_mesh_arrays')
                if (entry is not None and raws[2:] == entry.raw[2:] and len(raws[0]) == len(entry.raw[0])
                        and entry.node.isValid() and entry.node.object() == node
                        and rebind):
                    entry = entry.moved(u, v, raws)
                    moved += 1
                else:
                    entry = ShellIndex(mesh, arrays, np, raws)
                    self.builds += 1
                    built += 1
                    entry.node = om.MObjectHandle(node)
            t_read += perf_counter() - t0
            current[key] = entry
            entries.append(entry)
            paths.append(path)
        if shell_bounds and all(e.bounds[0] > left+eps and e.bounds[1] < right-eps and
                                e.bounds[2] > bottom+eps and e.bounds[3] < top-eps for e in entries):
            face_lists = [range(len(e.faces)) for e in entries]
        elif shell_bounds:
            t0 = perf_counter()
            batch = self._ensure_batch(entries, np, multi if known else None)
            face_lists = (None if batch is None
                          else self._pick_batch(batch, np))
            t_pick += perf_counter() - t0
            if face_lists is None:
                return self._refuse('geometry_ambiguous')
        else:
            face_lists = []
            for entry in entries:
                t0 = perf_counter()
                faces = entry.pick((left,right,bottom,top), eps, np, False)
                t_pick += perf_counter() - t0
                if faces is None:
                    return self._refuse('geometry_ambiguous')
                face_lists.append(faces)
        t0 = perf_counter()
        comp = om.MFnSingleIndexedComponent()
        for entry, path, faces in zip(entries, paths, face_lists):
            if faces:
                if known and entry.gaps:
                    return self._refuse('faces_without_uvs')
                if known and entry.smooth:
                    # Maya has to find something smoothed in the box: a whole face, or the border, which stays.
                    x0,x1,y0,y1 = entry.boxes.T
                    rim = np.unique(entry.pairs[entry.rim])
                    u,v = entry.u[rim],entry.v[rim]
                    if not (((x0>left+eps)&(x1<right-eps)&(y0>bottom+eps)&(y1<top-eps)&(x1>x0)&(y1>y0)).any()
                            or ((u>left+eps)&(u<right-eps)&(v>bottom+eps)&(v<top-eps)).any()):
                        return self._refuse('smooth_preview')
                picked += len(faces)
                obj = comp.create(om.MFn.kMeshPolygonComponent)
                if isinstance(faces,range):
                    comp.setCompleteData(len(faces))
                else:
                    comp.addElements(faces)
                found.add((path,obj),False)
        t_pack = perf_counter() - t0
        if not known:
            self.index = current
        self.stats = {'total_ms': round((perf_counter()-clock)*1000, 3),
                      'read_ms': round(t_read*1000, 3),
                      'pick_ms': round(t_pick*1000, 3),
                      'pack_ms': round(t_pack*1000, 3),
                      'built': built, 'moved': moved, 'faces': picked,
                      'shell_bounds': shell_bounds,
                      'hit': found.length() > 0}
        self._refusal = None
        return found

    def clear(self):
        if self.box is not None and shiboken6.isValid(self.box):
            self.box.hide()
            self.box.deleteLater()
        self.press = self.move = self.box = None
        self.passed = False
        self._tso_at_press = None
        self._ordered_at_press = False
        self._mutation_started = False

    def replay(self, reason='replayed'):
        passed = self.passed
        events = [None if passed else self.press, self.move]
        if self.move is None and self.owner.hover and not om.MGlobal.getPreselectionHiliteList().length():
            p = self.press  # Our own hover has kept Maya's from it. Without one a click finds less.
            events.insert(0, QMouseEvent(E.MouseMove,p.position(),p.globalPosition(),B.NoButton,B.NoButton,p.modifiers()))
        self.clear()
        self.owner.sending = True
        # ShellShifter's segment picker already saw this gesture. A second press would stay open in it.
        picker = None if passed else getattr(sys.modules.get('uv_straight_pick'), '_session', None)
        if picker is not None:
            picker.replaying_press = True
        try:
            for event in events:
                if event is not None:
                    found = om.MGlobal.getPreselectionHiliteList()
                    QApplication.sendEvent(self.view,event)
                    if event.type()==E.MouseButtonPress:
                        ShellHover.offer_again(found)
        finally:
            self.owner.sending = False
            if picker is not None:
                picker.replaying_press = False
        self.native += 1
        self._note_native(reason)
        diagnose('marquee', path='Maya', reason=reason, press_sent_again=not passed)

    def click(self, event):
        """The release of a click. True: it is done, Maya does not get it."""
        hover, plain = self.owner.hover, event.modifiers()==K.NoModifier
        some = om.MGlobal.getActiveSelectionList().length()
        hit = hover.pick(self.press) if hover else None  # Maya takes what the last hover found, not the release.
        self.move = None
        if hit is not None and hit.length():
            # Maya selects it itself: it knows the modifiers, and a double click needs its record of this one.
            hover.offer(hit)
            self.owner.multi.clicks += 1
        elif hit is not None and not self.passed:
            UVPort.forget_clicks()
            if not plain or not some:
                self.clear()
                return True  # Nothing is in reach and nothing would change.
            tso = bool(cmds.selectPref(q=True, trackSelectionOrder=True))
            if (tso==self._tso_at_press and not option('uvSpeedDisableBlankClick') and (not tso or (
                    self._ordered_at_press and self._ordered_enabled() and not self._ordered_failed))):
                self.stats = {'empty_click': True}
                reuse = self.owner.release_draw.check()
                if self._apply_selection(om.MSelectionList(),tso) and reuse:
                    self.owner.release_draw.arm(0)
                return True
        self.replay('native_uv_pick' if self.kind=='uv' else 'native_pick')
        return False

    def handle(self, event):
        kind = event.type()
        if self.press is None:
            if (kind == E.MouseButtonPress and event.button() == B.LeftButton
                    and event.buttons() == B.LeftButton
                    and event.modifiers() in (K.NoModifier, K.ShiftModifier, K.ControlModifier,
                                              K.ShiftModifier | K.ControlModifier)
                    and self.eligible(event)):
                self.owner.flush()
                self.owner.discard()
                self._tso_at_press = bool(cmds.selectPref(
                    q=True, trackSelectionOrder=True))
                self._ordered_at_press = self._ordered_enabled()
                self.press_tool = cmds.currentCtx()
                self.kind = ShellHover.kind()
                self.passed = not self.serves(event)  # First: if this fails, the press simply stays Maya's.
                if self.passed and self.press_tool != 'selectSuperContext':
                    self.clear()
                    return False
                self.press = event.clone()
                return not self.passed
            return False
        if kind in (E.Hide, E.FocusOut, E.WindowDeactivate, E.UngrabMouse, E.Resize):
            self.clear()
        elif (kind == E.MouseMove and event.buttons() == B.LeftButton
              and event.modifiers() == self.press.modifiers()):
            self.move = event.clone()
            if self.box is None:
                w = self.view
                pt = w.mapTo(w.window(),w.rect().topLeft())
                image = w.screen().grabWindow(w.window().winId(),pt.x(),pt.y(),w.width(),w.height())
                if image.isNull() or image.deviceIndependentSize().toSize() != w.size():
                    self.replay('screenshot_unavailable')
                    return True
                self.box = ShellBox(w,image,self.press.position())
            self.box.end = event.position()
            if not self.box.isVisible():
                self.box.show()
            self.box.update()
            return True
        elif kind == E.MouseButtonRelease and event.button()==B.LeftButton:
            if not self.passed and self.press_tool != cmds.currentCtx():
                self.clear()
                return True
            moved = (event.position()-self.press.position()).toPoint()
            # TtexContext::releaseMarquee: a box without an area is a click.
            if ((not moved.x() or not moved.y()) and self.press.modifiers()==event.modifiers()
                    and self.kind==ShellHover.kind() and not option('viewFlowDisableMultiClick')):
                return self.click(event)
            if self.move and not self.passed and self.press.modifiers() == event.modifiers():
                tso = bool(cmds.selectPref(q=True, trackSelectionOrder=True))
                reason = None
                if tso != self._tso_at_press:
                    reason = 'tso_changed'
                elif tso and (not self._ordered_at_press or not self._ordered_enabled()):
                    reason = 'ordered_option_off'
                elif tso and self._ordered_failed:
                    reason = 'ordered_latched_off'
                else:
                    selection = self.enclosed() if self.kind=='shell' else self.components(event)
                    if (selection is not None and not selection.length()
                            and not om.MGlobal.getActiveSelectionList().length()):
                        self.clear()
                        return True  # Nothing changes. Maya writes no Undo step for this either.
                    if selection is not None:
                        # Keep the hilite traversal order; Maya's selectCommand
                        # retains prior TSO positions for overlapping components.
                        # Never clear the selection before replacing it.
                        cache = self.owner.release_draw
                        adjust = self.ADJUST[event.modifiers()]
                        reuse = adjust == om.MGlobal.kReplaceList and cache.check(selection)
                        if self._apply_selection(selection, tso, adjust):
                            # Without a selection change Maya schedules no scene
                            # refresh. Keep the second expose for the real canvas.
                            unchanged = bool(self.stats.get('unchanged'))
                            cache.arm(1 if unchanged else 2, reuse=reuse, unchanged=unchanged)
                            self.fast += 1
                            if tso:
                                self.fast_ordered += 1
                            else:
                                self.fast_unordered += 1
                        return True
                    reason = 'native_component_box' if self.kind!='shell' else self._refusal or 'enclosed_refused'
                self.replay(reason or 'native_fallback')
                return False
            self.replay('passed_to_maya' if self.passed else 'not_plain_drag')
        elif kind in (E.MouseMove,E.MouseButtonPress,E.KeyPress,E.KeyRelease,E.Wheel,E.MouseButtonDblClick):
            if kind==E.KeyPress and event.key()==Qt.Key_Escape:
                self.clear()
            else:
                self.replay('gesture_changed')
        return False


class MoveGroup:
    """UV shells of one or many meshes, or parts of them, that one drag moves together.

    batch holds the shown meshes joined into one mesh: MultiMeshUV.combine() or ShellMove.joined().
    """
    def __init__(self, batch, xy, lines, borders, meshes, chosen, version, index=None, uv=False, moving=None):
        self.batch = batch
        self.xy = xy
        self.lines, self.borders = lines, borders  # UV edges with coordinates, sorted by shell.
        self.meshes = meshes  # [(path, mesh, number of the mesh in batch)]
        self.uv = uv
        self.chosen = chosen  # Mask over the shells of batch; the last one stands for unused UVs.
        self.moving = moving  # Mask over the UVs of batch, None for whole shells.
        self.version = version
        self.index = index  # MultiMeshUV, or None for the index of one mesh.
        self.found = ()  # The selection at the press, see ShellMove.target().

    def same(self, other):
        import numpy as np
        return (self.uv == other.uv and self.batch is other.batch and self.version == other.version
                and [m[2] for m in self.meshes] == [m[2] for m in other.meshes]
                and np.array_equal(self.chosen, other.chosen)
                and (self.moving is None) == (other.moving is None) and np.array_equal(self.moving, other.moving)
                and (self.xy is other.xy or np.array_equal(self.xy, other.xy)))

    def alive(self):
        return self.index is None or (self.index.ready and self.index.version == self.version)

    def untouched(self, found):
        """The same components are selected as at the press, and none of the meshes has reported a change.
        A mesh with history may change without a word, see MultiMeshUV.exact()."""
        index = self.index
        return (index is not None and self.alive() and not index.dirty and not index.stale
                and not any(index.items[i].fed for _, _, i in self.meshes)
                and len(found) == len(self.found)
                and all(a[0] == b[0] and a[2].isEqual(b[2].object()) for a, b in zip(found, self.found)))

    def uvs(self):
        import numpy as np
        return np.flatnonzero(self.chosen[self.batch['labels']] if self.moving is None else self.moving)

    def whole(self):
        """Some shell moves with all its UVs."""
        import numpy as np
        if self.moving is None:
            return True
        labels = self.batch['labels']
        size = len(self.batch['total'])
        every, moved = (np.bincount(a,minlength=size)[:-1] for a in (labels,labels[self.uvs()]))
        return bool(((moved==every)&(every>0)).any())

    def centre(self):
        xy = self.xy[self.uvs()]
        return tuple(((xy.min(0)+xy.max(0))*.5).tolist())

    def components(self, uvs=None):
        """Exact UV ranges for one command."""
        import numpy as np
        if uvs is None:
            uvs = self.uvs()
        first = self.batch['uv_start']
        mesh = np.searchsorted(first, uvs, side='right')-1
        cut = np.flatnonzero((np.diff(uvs) != 1) | (np.diff(mesh) != 0))
        a, b = np.r_[0, cut+1], np.r_[cut, len(uvs)-1]
        names = {number: path.fullPathName() for path, _, number in self.meshes}
        return ['%s.map[%d:%d]' % (names[m], i, j) for m, i, j in
                zip(mesh[a].tolist(), (uvs[a]-first[mesh[a]]).tolist(), (uvs[b]-first[mesh[a]]).tolist())]

    def restore(self):
        """Put back the coordinates of a command that failed halfway. It has left nothing to undo."""
        import numpy as np
        for _, mesh, number in self.meshes:
            a, b = self.batch['uv_start'][number:number+2]
            if not np.array_equal(self.xy[a:b], uv_points(mesh, np)):
                mesh.setUVs(*(om.MFloatArray(axis) for axis in self.xy[a:b].T.tolist()))


class ShellMove:
    """Hand Maya's Move Tool one whole shell as its UV range, for the length of one drag.

    With faces selected, the first movement looks every face up in a component made of
    thousands of index ranges: 10 s for 160k faces. The same shell as map[a:b] takes 0.1 s.
    Maya still owns the drag and its Undo. Anything unusual keeps the faces: see take().
    """
    OPTION = 'viewWNormalizeSelection'
    MIN_FACES = 5000
    SNAPS = 'grid', 'point', 'curve', 'viewPlane', 'meshCenter', 'pixelCenter'

    def __init__(self, cache=None):
        self.cache = cache
        self.float_buffer = None
        self.float_capacity = 0
        self.worker = None
        self.entry = None  # Index of the last mesh: a drag moves shells of one mesh.
        self.saved = None  # (object handle, original selection, temporary component) of the drag.
        self.counts = {}  # Drags per outcome, for diagnostics.
        self.stats = {}
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.prepare)
        self.guard = QTimer()
        self.guard.setInterval(250)
        self.guard.timeout.connect(self.released)
        self.pivot_watch = None
        self.pivot_timer = QTimer()
        self.pivot_timer.setSingleShot(True)
        self.pivot_timer.timeout.connect(self.sync_history_pivot)
        self.history_callbacks = [om.MEventMessage.addEventCallback(event, self.history_changed)
                                  for event in ('Undo', 'Redo')]
        self.selection = om.MEventMessage.addEventCallback('SelectionChanged', self.changed)
        self.tool_idle = QTimer()
        self.tool_idle.setSingleShot(True)
        self.tool_idle.timeout.connect(self.warm_move)
        self.tool_watch = om.MEventMessage.addEventCallback('ToolChanged', self.tool_changed)

    def tool_changed(self, *_):
        # Read the context after Maya has finished switching tools.
        if self.entry is not None:
            self.tool_idle.start(1)

    def warm_move(self):
        entry = self.entry
        if entry is None or entry['faces'] is None or 'batch' in entry or 'pending' in entry:
            return
        try:
            if (cmds.currentCtx() != 'moveSuperContext' or self.saved is not None
                    or not option(self.OPTION, 1) or not self.alone()
                    or not (cmds.selectType(q=True, meshUVShell=True) or self.uv_mode())
                    or QApplication.mouseButtons() != B.NoButton):
                return
            found = self.target(self.uv_mode())
            if isinstance(found, str) or len(found) != 1:
                return
            path, mesh, _ = found[0]
            if (self.current(path, mesh) and 0 < mesh.numFaceVertices <= 4000000
                    and 0 < mesh.numUVs() <= 4000000):
                self.prewarm()
        except Exception as exc:
            # Optional preparation must never invalidate a usable index.
            om.MGlobal.displayWarning('UVSpeed W prewarm: ' + str(exc))

    def changed(self, *_):
        # Keep the UV probe across deselect + Undo selection + Undo move.
        if self.saved is None and (self.entry is not None or option(self.OPTION, 1)):
            self.timer.start(300)

    def history_changed(self, *_):
        if self.pivot_watch is not None:
            self.pivot_timer.start(0)  # Let Maya finish the command before querying UVs.

    def sync_history_pivot(self):
        if self.pivot_watch is None:
            return
        node, index, old_uv, old_pivot = self.pivot_watch
        if node.isValid():
            self.sync_pivot(node, index, old_pivot, old_uv)
        else:
            self.pivot_watch = None

    def sync_pivot(self, node, index, old_pivot, old_uv=None):
        """polyEditUV moves the UVs but can leave Maya's native Move Tool at its old position."""
        try:
            if cmds.currentCtx() != 'moveSuperContext' or self.saved is not None:
                self.pivot_watch = None
                return
            mesh = om.MFnMesh(node.object())
            if index >= mesh.numUVs():
                self.pivot_watch = None
                return
            uv = tuple(mesh.getUV(index))
            if uv == old_uv:
                return  # Unrelated Undo/Redo.
            if old_pivot is not None and self.pivot() == old_pivot:
                # Re-evaluate the live selection without a select command or extra Undo.
                active = om.MGlobal.getActiveSelectionList(orderedSelectionIfAvailable=True)
                if not any(active.getDagPath(i).node() == node.object() for i in range(active.length())):
                    self.pivot_watch = None
                    return
                part = UVPort.grip()
                number = part and part.value
                if not ReleaseDraw.announce() or self.pivot() == old_pivot:
                    om.MGlobal.setActiveSelectionList(active)
                part = UVPort.grip()  # Maya has built the manipulator again, with the centre active.
                if number and part:
                    part.value = number
            self.pivot_watch = node, index, uv, self.pivot()
        except Exception as exc:
            self.pivot_watch = None
            om.MGlobal.displayWarning('UVSpeed Move pivot: ' + str(exc))

    @staticmethod
    def uv_mode():
        return (cmds.selectType(q=True, polymeshUV=True)
                and not cmds.selectType(q=True, meshUVShell=True))

    @staticmethod
    def target(uv=False):
        """Only a homogeneous selection of faces or UV points is safe for Move."""
        expected = om.MFn.kMeshMapComponent if uv else om.MFn.kMeshPolygonComponent
        selection = om.MGlobal.getActiveSelectionList()
        found = []
        for i in range(selection.length()):
            try:
                path, obj = selection.getComponent(i)
            except (TypeError, RuntimeError):
                return 'mixed or unsupported Move selection'
            if obj.apiType() != expected or not path.node().hasFn(om.MFn.kMesh):
                return 'mixed or unsupported Move selection'
            if path.isInstanced():
                return 'mesh is instanced'
            found.append((path, om.MFnMesh(path), om.MFnSingleIndexedComponent(obj)))
        return found or 'nothing is selected'

    @staticmethod
    def alone():
        """The GPU preview is on and one mesh fills the UV Editor: its own index serves the drag."""
        return bool(option(GPUMove.OPTION)) and om.MGlobal.getHiliteList().length() == 1

    @staticmethod
    def sizes(mesh):
        return mesh.currentUVSetName(), mesh.numUVs(), mesh.numPolygons, mesh.numFaceVertices

    def current(self, path, mesh):
        entry = self.entry
        return (entry is not None and entry['handle'].isValid() and entry['handle'].object() == path.node()
                and entry['sizes'] == self.sizes(mesh))

    @staticmethod
    def assignment(mesh):
        counts, ids = mesh.getAssignedUVs()
        return struct.pack('<%di' % len(counts), *counts), struct.pack('<%di' % len(ids), *ids)

    def prepare(self):
        """Index the selected mesh while Maya is idle. A drag never waits for it."""
        try:
            if not option(self.OPTION, 1):
                self.entry = None
                return
            if self.saved is not None or QApplication.mouseButtons() != B.NoButton:
                self.timer.start(300)
                return
            # Faces picked for modelling never need the index.
            if om.MGlobal.getHiliteList().length() != 1 and om.MGlobal.getActiveSelectionList().length() != 1:
                return
            uv = self.uv_mode() and self.alone()
            found = self.target(uv) if uv or cmds.selectType(q=True, meshUVShell=True) else ''
            if (isinstance(found, str) or len(found) != 1 or not self.alone() and
                    (found[0][2].isComplete or found[0][2].elementCount < self.MIN_FACES)):
                if self.entry is not None and not self.entry['handle'].isValid():
                    self.entry = None
                return
            path, mesh, _ = found[0]
            if not self.current(path, mesh):
                self.entry = None
                self.entry = self.build(path, mesh)
            self.warm_move()
        except Exception as exc:
            self.entry = None
            om.MGlobal.displayWarning('UVSpeed move index: ' + str(exc))

    def build(self, path, mesh, compact=False):
        import numpy as np
        clock = perf_counter()
        layout = self.cache.read(path, mesh) if self.cache and not compact else None
        raw = layout[:2] if layout is not None else self.assignment(mesh)
        counts, ids = (np.frombuffer(a, np.int32) for a in raw)
        entry = {'handle': om.MObjectHandle(path.node()), 'sizes': self.sizes(mesh), 'raw': raw,
                 'layout': layout, 'faces': None}
        size, labels = mesh.getUvShellsIds()
        labels = int_array(labels)
        # A face without UVs, or one that spans shells, leaves nothing to map: keep Maya's path.
        if len(counts) == mesh.numPolygons and len(ids) == mesh.numFaceVertices and counts.min() > 0:
            faces = labels[ids[counts.cumsum() - counts]]
            if np.array_equal(labels[ids], np.repeat(faces, counts)):
                used = np.unique(ids)
                first, last = np.full(size, len(labels)), np.full(size, -1)
                np.minimum.at(first, labels[used], used)
                np.maximum.at(last, labels[used], used)
                shell = np.full(len(labels), size, np.int32)  # Shell number `size` means unused.
                shell[used] = labels[used]
                entry.update(faces=faces, labels=shell, size=size,
                             first=first, last=last, total=np.bincount(faces, minlength=size+1),
                             whole=np.bincount(labels[used], minlength=size) == last - first + 1)
        self.stats['build_ms'] = round((perf_counter() - clock) * 1000, 1)
        return entry

    @staticmethod
    def _batch(entry):
        """Only immutable Python bytes and NumPy arrays. No DAG, Maya API or Qt."""
        import numpy as np
        counts, ids = (np.frombuffer(a, np.int32) for a in entry['raw'])
        starts = counts.cumsum() - counts
        nxt = np.roll(ids, -1)
        nxt[starts + counts - 1] = ids[starts]
        labels, size = entry['labels'], entry['size']
        pairs, rim = uv_edges(ids, nxt, labels, np)
        return dict(counts=counts, starts=starts, ids=ids, faces=entry['faces'],
                    labels=labels, total=entry['total'], pairs=pairs, border_pairs=pairs[rim],
                    line_shell=shell_starts(labels[pairs[:,0]], size, np),
                    border_shell=shell_starts(labels[pairs[rim,0]], size, np),
                    uv_start=np.array([0, len(labels)]), face_start=np.array([0, len(counts)]))

    def prewarm(self):
        """Called from the existing debounced selection timer. Never wait for an edge job."""
        entry = self.entry
        if 'batch' in entry or 'pending' in entry:
            return
        if self.worker is not None and self.worker.is_alive():
            self.timer.start(300)
            return
        from maya import OpenMaya as api
        n = len(entry['labels'])
        if n > self.float_capacity:
            self.float_buffer, self.float_capacity = _scratch(api, n), n
        data = {key: entry[key] for key in ('raw','labels','size','faces','total')}
        result = []
        build = self._batch
        def make():
            try:
                result.append(build(data))
            except Exception:
                result.append(None)  # The regular synchronous path can retry.
        worker = threading.Thread(target=make, name='UVSpeed W edges', daemon=True)
        worker.start()
        self.worker = worker
        entry['pending'] = result

    def joined(self):
        entry = self.entry
        if 'batch' not in entry:
            # Only this entry can consume its own result. A late job cannot overwrite a drag.
            pending = entry.pop('pending', None)
            ready = pending[0] if pending else None
            self.stats['prebuilt'] = ready is not None
            entry['batch'] = ready if ready is not None else self._batch(entry)
        return entry['batch']

    def unchanged(self, path, mesh):
        """The UV layout behind the index of one mesh is still the same."""
        layout = self.entry['layout']
        same = (self.cache.read(path, mesh) is layout if layout is not None
                else self.assignment(mesh) == self.entry['raw'])
        if not same:
            self.entry = None
            self.timer.start(300)
        return same

    @staticmethod
    def choose(batch, picked):
        """Mask of the shells made of exactly these [(number of the mesh, faces)], or None."""
        import numpy as np
        first = batch['face_start']
        ids = np.concatenate([np.arange(first[n], first[n+1]) if faces.isComplete
                              else int_array(faces.getElements()) + first[n] for n, faces in picked])
        count = np.bincount(batch['faces'][ids], minlength=len(batch['total']))
        chosen = count > 0
        return chosen if np.array_equal(count[chosen], batch['total'][chosen]) else None

    def points(self, path, mesh, np):
        """Copy both axes into independent storage. The scratch buffer belongs to this mover."""
        try:
            from maya import OpenMaya as api
            n = mesh.numUVs()
            if not 0 < n <= 4000000 or path.isInstanced():
                raise ValueError('unsupported UV array')
            selection = api.MSelectionList()
            name = path.fullPathName()
            selection.add(name)
            legacy = api.MDagPath()
            selection.getDagPath(0, legacy)
            if selection.length() != 1 or legacy.fullPathName() != name:
                raise ValueError('different shape')
            source = api.MFnMesh(legacy)
            if source.currentUVSetName() != mesh.currentUVSetName():
                raise ValueError('different UV set')
            u, v = api.MFloatArray(), api.MFloatArray()
            source.getUVs(u, v)
            if u.length() != n or v.length() != n:
                raise ValueError('UV count changed')
            if n > self.float_capacity:
                self.float_buffer, self.float_capacity = _scratch(api, n), n
            dest = self.float_buffer[1].asFloatPtr()
            if not dest:
                raise MemoryError('no float scratch space')
            xy = np.empty((n, 2), np.float32)
            for j, axis in enumerate((u, v)):
                axis.get(dest)
                xy[:, j] = np.frombuffer(_ct.string_at(int(dest), n * 4), '<f4')
            self.stats['bulk'] = True
            return xy
        except Exception:
            self.stats['bulk'] = False
            return uv_points(mesh, np)

    @staticmethod
    def choose_uv(batch, picked):
        """(mask of the shells, mask of the UVs or None if the shells are whole), or None."""
        import numpy as np
        labels, first = batch['labels'], batch['uv_start']
        selected = np.zeros(len(labels), bool)
        for n, component in picked:
            local = selected[first[n]:first[n+1]]
            if component.isComplete:
                if component.getCompleteData() != len(local):
                    return None
                local[:] = True
            else:
                ids = int_array(component.getElements())
                if not len(ids) or ids.min() < 0 or ids.max() >= len(local):
                    return None
                local[ids] = True
        if not selected.any():
            return None
        chosen = np.zeros(len(batch['total']), bool)
        chosen[labels[selected]] = True
        chosen[-1] = False  # UVs that no face uses move as single points.
        return chosen, None if np.array_equal(selected, chosen[labels]) else selected

    def gather(self, found, multi, *, draw=True, uv=False):
        """The MoveGroup of target() for the GPU preview, or the reason why Maya has to move it."""
        import numpy as np
        clock = perf_counter()
        hilite = om.MGlobal.getHiliteList()
        if hilite.length() == 1:
            path, mesh, _ = found[0]
            if any(f[0] != path for f in found):
                return 'a selected mesh is not in the UV Editor'
            if mesh.numFaceVertices > 4000000:
                return 'mesh is too large'
            if not self.current(path, mesh):
                if mesh.numFaceVertices > 250000:
                    self.timer.start(300)
                    return 'index not ready'
                self.entry = self.build(path, mesh, compact=True)
            if not self.unchanged(path, mesh):
                return 'UV layout changed'
            if self.entry['faces'] is None:
                return 'some faces have no UVs'
            batch, xy, index, version = self.joined(), self.points(path, mesh, np), None, 0
            if not np.isfinite(xy).all():
                return 'invalid UV coordinates'
            lines = borders = None
            if draw:
                lines, borders = (np.take(xy, batch[k], axis=0).reshape(-1, 4) for k in ('pairs', 'border_pairs'))
            numbers = [0]*len(found)
        else:
            reason = multi.problem()
            if reason:
                return reason
            numbers = []
            for path, mesh, _ in found:
                i = next((i for i in multi.numbers.get(om.MObjectHandle(path.node()).hashCode(), ())
                          if multi.items[i].path == path), None)
                if i is None:
                    return 'a selected mesh is not in the UV Editor'
                if multi.items[i].gaps:
                    return 'some faces have no UVs'
                if multi.items[i].fed and multi.raw(mesh) != multi.items[i].raw:  # See exact().
                    multi.dirty.add(i)
                numbers.append(i)
            if multi.dirty:
                multi.step_now()
                if not multi.ready:
                    return 'index: ' + multi.last_error
            batch, index, version = multi.batch, multi, multi.version
            xy, lines, borders = batch['xy'], batch['lines'], batch['borders']
        self.stats['verify_ms'] = round((perf_counter() - clock) * 1000, 2)
        choose = self.choose_uv if uv else self.choose
        chosen = choose(batch, [(n, f[2]) for n, f in zip(numbers, found)])
        if chosen is None:
            return 'part of a UV shell is selected' if not uv else 'the selection has other UVs than the mesh'
        chosen, moving = chosen if uv else (chosen, None)
        meshes = {n: (f[0], f[1], n) for n, f in zip(numbers, found)}
        group = MoveGroup(batch, xy, lines, borders, [meshes[n] for n in sorted(meshes)], chosen, version, index, uv, moving)
        group.found = found
        return group

    # The part of each tool that works in the UV Editor.
    PARTS = {'moveSuperContext':'texMoveContext', 'RotateSuperContext':'texRotateContext', 'scaleSuperContext':'texScaleContext'}

    @classmethod
    def pivot(cls, tool='moveSuperContext'):
        """Pivot of Maya's UV Move, Rotate or Scale Tool, or None while the tool has no coordinates."""
        part = cls.PARTS[tool]
        try:
            value = getattr(cmds, part)(part, q=True, position=True)
        except RuntimeError:
            return None
        if value and len(value) == 2 and all(math.isfinite(x) for x in value):
            return tuple(value)

    @staticmethod
    def handle_at(view, event, pivot):
        """Part of the W manipulator under the pointer, in the pixels where Maya itself grabs it.
        None beside it, False where only Maya knows which part it takes."""
        bounds = UVPort.bounds(view)
        if not bounds:
            return None
        l, b, r, t = bounds
        u, v = pivot
        x = event.position().x() - (u-l)/(r-l)*view.width()
        # UV Editor Y increases downwards in Qt, and Maya flips it with height - 1 - y.
        y = (t-v)/(t-b)*view.height() - event.position().y() - 1
        # Measured in Maya 2027.3: everything is grabbed 8 px around, but Maya counts in whole pixels.
        # The tips are as wide and long as the ring.
        size = UVPort.handles(view)
        shaft, radius = size
        def parts(near, past, beside):
            """(distance, part), the nearest first. Infinite farther than near from the ring and the shafts,
            past the end of a tip or beside it."""
            def arrow(along, across):
                across, end = abs(across), shaft+2*radius
                tip = across - min(radius, (end+7.5-along)*.5)
                return min(across if 0 < along <= shaft and across <= near else math.inf,
                           max(tip, shaft-along, 0) if shaft-near <= along <= end+past and tip <= beside else math.inf)
            ring = math.hypot(x, y) - radius
            if ring > 0 and math.hypot(max(abs(x)-near, 0), max(abs(y)-near, 0)) > radius:
                ring = math.inf
            return sorted(((ring, 'UV'), (arrow(x, y), 'U'), (arrow(y, x), 'V')))
        (first, axis), (second, _), _ = parts(10, 10, 10)  # What Maya may grab.
        if first == math.inf:
            return None
        # Maya grabs the nearest part. Where two are equally near, and at the very edge, only Maya knows.
        sure = second-first >= 1.5 and parts(7.5, 5, 6.5)[0][0] == first
        return (axis, u, v, size) if sure else False

    def context(self, view, panel, beside=None):
        """Why no W drag, or no press beside the manipulator of this tool, can be taken over in this UV Editor now, or None."""
        if view.devicePixelRatioF() != 1:
            return 'display scale is not 100%'
        if not beside and (not cmds.selectMode(q=True, component=True) or not (
                cmds.selectType(q=True, meshUVShell=True) or self.uv_mode())):
            return 'not in UV Shell or UV selection mode'
        if not cmds.undoInfo(q=True, state=True):
            return 'Undo is off'
        if cmds.softSelect(q=True, softSelectEnabled=True) or cmds.symmetricModelling(q=True, symmetry=True):
            return 'Soft Selection or symmetry is on'
        part = self.PARTS[beside or 'moveSuperContext']
        if (any(cmds.snapMode(q=True, **{name: True}) for name in self.SNAPS)
                or cmds.xformConstraint(q=True, type=True) != 'none'
                or any(getattr(cmds, part)(part, q=True, **{name: True})
                       for name in ('snap', 'tweakMode', 'editPivotMode'))):
            return 'snapping, constraint, tweak or pivot mode is on'
        if isolated(panel, True) or option('textureWindowShaderFacesMode') != 0:
            return 'some faces are hidden'
        return None

    def blocked(self, found):
        """Why one of these meshes needs Maya's own move, or None. All meshes are asked at once."""
        clock = perf_counter()
        names = [path.fullPathName() for path, *_ in found]
        def refuse(reason, i):
            self.stats['mesh'] = names[i]
            return reason
        for i, (path, mesh, *_) in enumerate(found):
            if mesh.isIntermediateObject or mesh.isFromReferencedFile or mesh.isLocked:
                return refuse('mesh is referenced or locked', i)
        def driven(names):
            # A polyTweakUV is no driver: it is the place where Maya itself keeps moved UVs.
            nodes = cmds.listConnections([n + '.uvSet' for n in names], s=True, d=False)
            return nodes and set(nodes) - set(cmds.ls(nodes, type='polyTweakUV'))
        if driven(names):
            return refuse('the UVs of a mesh have a connection', next(i for i, n in enumerate(names) if driven([n])))
        free = cmds.polyPinUV([n + '.map[*]' for n in names], q=True, unpinned=True) or []
        want = ['.map[0:%d]' % (mesh.numUVs()-1) for _, mesh, *_ in found]
        if sorted(want) != sorted(f[f.rfind('.map['):] for f in free):
            self.stats['mesh'] = '%d meshes checked' % len(names)
            return 'mesh has pinned UVs'
        self.stats['meshes_ms'] = round((perf_counter() - clock) * 1000, 2)
        return None

    def swappable(self, found):
        """(path, first, last, faces) of one large shell with consecutive UV ids, or the reason."""
        if len(found) != 1 or found[0][2].isComplete or found[0][2].elementCount < self.MIN_FACES:
            return 'not a large face selection of one mesh'  # Maya looks a complete component up directly.
        path, mesh, faces = found[0]
        if not self.current(path, mesh):
            self.timer.start(300)
            return 'index not ready'
        # ShellShifter tracks the order. Maya joins faces that come back, so only a single pick keeps its order.
        if (cmds.selectPref(q=True, trackSelectionOrder=True)
                and om.MGlobal.getActiveSelectionList(orderedSelectionIfAvailable=True).length() != 1):
            return 'shell was picked in parts and the order is tracked'
        reason = self.blocked(found)
        if reason:
            return reason
        if not self.unchanged(path, mesh):
            return 'UV layout changed'
        entry = self.entry
        chosen = (self.choose(dict(face_start=(0, mesh.numPolygons), faces=entry['faces'], total=entry['total']),
                              [(0, faces)]) if entry['faces'] is not None else None)
        shells = [] if chosen is None else chosen.nonzero()[0]
        if len(shells) != 1 or not entry['whole'][shells[0]]:
            return 'not one whole shell with consecutive UV ids'
        return path, int(entry['first'][shells[0]]), int(entry['last'][shells[0]]), faces.getElements()

    def begin(self, view, panel, event, preview=None):
        """Called for a press that Maya has not seen yet."""
        self.restore()
        if (event.button() not in (B.LeftButton, B.MiddleButton) or event.buttons() != event.button()
                or event.modifiers() != K.NoModifier or not option(self.OPTION, 1)
                or cmds.currentCtx() != 'moveSuperContext'):
            return
        clock = perf_counter()
        self.stats = {}
        try:
            found = self.take(view, panel, event, preview)
        except Exception as exc:
            self.restore()
            found = 'check failed: ' + str(exc)
        self.stats['outcome'] = found
        self.stats['press_ms'] = round((perf_counter() - clock) * 1000, 2)
        self.counts[found] = self.counts.get(found, 0) + 1
        if found == 'gpu':
            return True
        if self.saved is None:
            diagnose('move', **self.stats)

    def take(self, view, panel, event, preview):
        """Start the GPU preview ('gpu') or swap the selection ('used'), or say why Maya moves it alone."""
        # A press beside the manipulator is a selection click: find that out before anything expensive.
        left, pivot = event.button() == B.LeftButton, self.pivot()
        if not UVPort.bounds(view):
            return 'UV Editor camera is not readable in this Maya build'
        handle = pivot and self.handle_at(view, event, pivot)
        if left and pivot and not handle:
            return 'not on the manipulator'
        reason = self.context(view, panel)
        if reason:
            return reason
        uv = self.uv_mode()
        if uv and not (preview and option(preview.OPTION)):
            return 'GPU Move is off'
        found = self.target(uv)
        if isinstance(found, str):
            return found
        reason = None
        if preview and option(preview.OPTION):
            reason = self.blocked(found)
            if reason:
                return reason
            group = self.gather(found, preview.owner.multi, uv=uv)
            if isinstance(group, str):
                reason = group
            else:
                if not pivot:
                    pivot = group.centre()
                    handle = self.handle_at(view, event, pivot)
                if left and not handle:
                    return 'not on the manipulator'
                part = UVPort.grip()
                if not handle:  # The middle button moves the active part from any place.
                    if handle is False or part is None:
                        return 'the active part of the manipulator is not known'
                    handle = UVPort.PARTS[part.value], *pivot, UVPort.handles(view)
                reason = preview.begin(event, group, handle)
                if reason is None:
                    self.stats['axis'] = preview.axis
                    number = UVPort.PARTS.index(preview.axis)
                    if part is not None and part.value != number:
                        part.value = number  # As a press in Maya does: this part is yellow from now on.
                        preview.recolor = True
                    return 'gpu'
        if uv:  # The native swap below takes polygon IDs only.
            return reason
        if left and not handle:
            return reason or 'not on the manipulator'
        swap = self.swappable(found)
        if isinstance(swap, str):
            return reason or swap
        self.swap(*swap)
        if reason:
            self.stats['gpu_refusal'] = reason
        return 'used'

    def report(self):
        """What happened to the drags of this session, for the UVSpeed menu."""
        counts = {k: n for k, n in self.counts.items() if k != 'not on the manipulator'}
        total = sum(counts.values())
        lines = ['UVSpeed W: %d of %d drags used the GPU preview' % (counts.pop('gpu', 0), total)]
        lines += ['  %d x %s' % (n, k) for k, n in sorted(counts.items(), key=lambda kv: -kv[1])]
        lines.append('  last: ' + ', '.join('%s=%s' % kv for kv in self.stats.items()))
        return '\n'.join(lines)

    def swap(self, path, first, last, picked):
        # Maya may reuse the live component, so keep a private copy of the faces.
        copy = om.MFnSingleIndexedComponent()
        obj = copy.create(om.MFn.kMeshPolygonComponent)
        copy.addElements(picked)
        original = om.MSelectionList()
        original.add((path, obj))
        moved = om.MSelectionList()
        moved.add('%s.map[%d:%d]' % (path.fullPathName(), first, last))
        part = om.MFnSingleIndexedComponent(moved.getComponent(0)[1])
        if part.componentType != om.MFn.kMeshMapComponent or part.elementCount != last - first + 1:
            raise RuntimeError('unexpected UV component')
        self.saved = om.MObjectHandle(path.node()), original, moved
        om.MGlobal.setActiveSelectionList(moved)  # Not a command: Undo keeps only the move.
        self.guard.start()

    def released(self):
        if QApplication.mouseButtons() == B.NoButton:
            self.restore()

    def restore(self):
        """Bring the faces back unless something else has been selected meanwhile."""
        self.guard.stop()
        if self.saved is None:
            return
        node, original, moved = self.saved
        clock = perf_counter()
        try:
            active = om.MGlobal.getActiveSelectionList()
            if node.isValid() and active.length() == 1:
                path, obj = active.getComponent(0)
                if (path == moved.getDagPath(0) and obj.apiType() == om.MFn.kMeshMapComponent
                        and om.MFnSingleIndexedComponent(obj).isEqual(moved.getComponent(0)[1])):
                    om.MGlobal.setActiveSelectionList(original)
        except RuntimeError as exc:
            om.MGlobal.displayWarning('UVSpeed move selection: ' + str(exc))
        finally:
            self.saved = None
        self.stats['restore_ms'] = round((perf_counter() - clock) * 1000, 1)
        diagnose('move', **self.stats)

    def close(self):
        self.restore()
        if self.selection is not None:  # Maya's exit releases the views, an unload after it does so again.
            om.MMessage.removeCallback(self.selection)
            self.selection = None
        self.timer.stop()
        self.guard.stop()
        self.tool_idle.stop()
        self.pivot_timer.stop()
        self.pivot_watch = None
        for cb in self.history_callbacks:
            om.MMessage.removeCallback(cb)
        self.history_callbacks.clear()
        if self.tool_watch is not None:
            om.MMessage.removeCallback(self.tool_watch)
            self.tool_watch = None
        self.entry = None
        self.float_buffer, self.float_capacity = None, 0
        if self.worker is not None:
            self.worker.join()
            self.worker = None


BLIT_VS = """#version 120
attribute vec2 pos;
varying vec2 t;
void main() { t = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }
"""
BLIT_FS = """#version 120
uniform sampler2D tex;
varying vec2 t;
void main() { gl_FragColor = vec4(texture2D(tex, t).rgb, 1.0); }
"""


from PySide6.QtWidgets import QMenuBar


def manipulator(tool, size, active, np):
    """Maya's UV manipulator of a tool in pixels around its centre: [(OpenGL mode, number in rgb['handles'], points)]."""
    shaft, radius = size  # UVPort.handles()
    arrow = np.array([(radius,-.5),(shaft,-.5),(radius,.5),(radius,.5),(shaft,-.5),(shaft,.5),
                      (shaft,-radius),(shaft+2*radius,0),(shaft,radius)])
    def circle(r, degrees):
        angles = np.radians(degrees)
        return r*np.column_stack((np.cos(angles),np.sin(angles)))
    def box(u, v):
        return np.array([(-1,-1),(1,-1),(-1,1),(-1,1),(1,-1),(1,1)])*radius+(u,v)
    # Maya's number of the part, then as above.
    # The ring of Rotate consists of two arcs, of 28 and of 10 straight pieces.
    small, ring = np.arange(0,360,7.5), np.r_[np.linspace(0,-270,28,False),-270:-360:-9]
    parts = {'moveSuperContext': [(2,2,3,circle(radius,small)), (3,4,0,arrow), (4,4,1,arrow[:,::-1])],
             'RotateSuperContext': [(2,6,2,circle(radius/1.5,small)), (0x1c0,2,2,circle(shaft,ring))],
             'scaleSuperContext': [(3,4,0,arrow[:6]), (4,4,1,arrow[:6,::-1]), (6,4,0,box(shaft,0)),
                                   (7,4,1,box(0,shaft)), (5,4,3,box(0,0))]}[tool]
    return [(mode, -1 if part == active else tint, points) for part, mode, tint, points in parts]


def view_transform(forward):
    """Rendering space to screen, or back, with Maya's own colour picker. Same numbers as OpenColorIO, for Maya 2025, which has no Python module of it."""
    from maya import OpenMaya as api, OpenMayaRender as render
    tool = render.MColorPickerUtilities
    way = tool.kForward if forward else tool.kInverse
    def convert(c):
        found = tool.applyViewTransform(api.MColor(*c),way)
        return found.r,found.g,found.b
    return convert


class ViewTable:
    """sRGB texture to screen where OpenColorIO is missing: applyRGB() of its processor from a table of 33 steps."""
    SPACES = 'sRGB','sRGB Encoded Rec.709 (sRGB)'
    RENDERING = {'scene-linear Rec.709-sRGB': ((1,0,0),(0,1,0),(0,0,1)),
                 'ACEScg': ((.613097,.070194,.020616),(.339523,.916354,.109570),(.047379,.013452,.869815))}
    made = None

    @classmethod
    def get(cls, space, rendering):
        """None for data, which Maya shows as it is."""
        if space == 'Raw':
            return None
        if space not in cls.SPACES or rendering not in cls.RENDERING:
            raise ValueError('colour space without OpenColorIO')
        key = rendering,cmds.colorManagementPrefs(q=True,viewTransformName=True),cmds.colorManagementPrefs(q=True,configFilePath=True)
        if not cls.made or cls.made.key != key:
            cls.made = cls(key)
        return cls.made

    def __init__(self, key):
        import numpy as np
        self.key,self.full,convert = key,None,view_transform(True)
        x = np.linspace(0,1,33)
        x = np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
        colors = np.stack(np.meshgrid(x,x,x,indexing='ij'),-1).reshape(-1,3)@np.array(self.RENDERING[key[0]])
        self.table = np.array([convert(c) for c in colors.tolist()],np.float32).reshape(33,33,33,3)

    def applyRGB(self, rgb):
        """On the worker thread. 128 steps for each channel, so that a pixel is one lookup."""
        import numpy as np
        if self.full is None:
            at = np.linspace(0,32,128)
            weights = np.maximum(0,1-abs(at[:,None]-np.arange(33))).astype(np.float32)
            full = self.table
            for _ in range(3):  # Each turn widens the first axis and puts it behind the other two.
                full = np.moveaxis(np.tensordot(weights,full,(1,0)),0,2)
            self.full = full
        i = (rgb*127+.5).astype(np.intp)
        rgb[:] = self.full[i[...,0],i[...,1],i[...,2]]


class MoveAppearance:
    """Cache a color-managed 0-1 image without reading the desktop or touching Maya selection."""
    FLAGS = ('toggle','size','spacing','divisions','displayAxes','displayGridLines','displayDivisionLines',
             'displayLabels','gridLinesColor','tileLinesColor','gridNumbersColor','subdivisionLinesColor',
             'displayUVStatisticsHUD','displayUVPositionHUD','wireframeComponentColor','textureBorderColor',
             'textureBorderWidth','displayTextureBorder','cmEnabled','viewTransformName')
    MARKS = dict(face='polyFace',uv='polyUV',edge='polyEdge',vertex='polyVertex')
    def __init__(self, owner):
        self.owner = owner
        self.image = None
        self.key = None
        self.job = None
        self.error = ''
        self.stamp = None
        self.palette = None
        self.version = 0
        self.sheet = self.sheet_key = None
        self.scene = self.scene_key = None

    @staticmethod
    def decode(job, path, processor, limit):
        # No Maya, QWidget, or GL calls on this worker. It owns the result until publication.
        try:
            import numpy as np
            from PySide6.QtGui import QImageReader
            reader = QImageReader(path)
            size = reader.size()
            if not size.isValid() or size.width()*size.height()>67108864:
                raise ValueError('image dimensions')
            im = reader.read()
            if im.isNull():
                raise ValueError(reader.errorString())
            if max(im.width(), im.height()) > limit:
                im = im.scaled(limit,limit,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            im = im.convertToFormat(QImage.Format_RGBA8888)
            pixels = np.frombuffer(im.bits(),np.uint8).reshape(im.height(),im.width(),4)
            if processor is not None:
                for row in range(0,im.height(),128):
                    chunk = pixels[row:row+128,:,:3]
                    rgb = np.ascontiguousarray(chunk,np.float32)/255.
                    processor.applyRGB(rgb)
                    chunk[:] = np.clip(rgb*255.+.5,0,255)
            job.append((im,''))
        except Exception as exc:
            job.append((None,str(exc)))

    def query(self, flag):
        return cmds.textureWindow(self.owner.owner.panel,q=True,**{flag:True})

    def source_key(self):
        q = self.query
        if q('displayDistortion') or q('displaySolidMap') or q('displayCheckered'):
            raise ValueError('native shading mode')
        if not q('imageDisplay'):
            return ()
        # ImageUI can still hold image indices from the previous scene during
        # File New/Open. Never ask it to dereference an absent texture.
        files = cmds.ls(type='file')
        if not files:
            # The default material can report a phantom texture with no file node.
            return ()
        count = q('numberOfTextures')
        if count > len(files):
            raise ValueError('unsupported texture source')
        if not count:
            return ()
        n = q('textureNumber')
        if (not 0 <= n < count or not q('numberOfImages')
                or not om.MGlobal.getHiliteList().length()):
            raise ValueError('texture list not ready')
        names = q('textureNames') or []
        if (not 0<=n<len(names) or q('displayStyle') not in ('color','colorWithMask')
                or q('exposure')!=0 or q('gamma')!=1 or q('imageTileRange')!=[0.,0.,1.,1.]
                or q('imageRatio') or any(q('scale'+c)!=1 for c in ('Red','Green','Blue'))):
            raise ValueError('native image mode')
        return (names[n],n,bool(q('cmEnabled')),q('viewTransformName'),bool(q('imageUnfiltered')))

    def update(self):
        try:
            self.warm()
        except Exception as exc:
            self.error = str(exc)

    def warm(self):
        o = self.owner
        if (o.active or not option(o.OPTION) or not o.owner.view.isVisible()
                or not cmds.selectMode(q=True,component=True)
                or not (cmds.selectType(q=True,meshUVShell=True) or ShellMove.uv_mode())
                or not om.MGlobal.getHiliteList().length()):
            return
        self.refresh_source()
        if (not o.active and option(o.OPTION) and o.owner.view.isVisible()
                and self.key is not None and not self.job and self.sheet is None):
            bounds = UVPort.bounds(o.owner.view)
            if bounds:
                o.bounds,o.size = bounds,o.owner.view.size()
                self.prepare()

    def refresh_source(self):
        o = self.owner
        if o.active or not option(o.OPTION) or not o.owner.view.isVisible():
            return
        try:
            key = self.source_key()
            if self.job:
                stamp, result = self.job
                if not result:
                    return
                self.job = None
                self.image,self.error = result[0]
                self.stamp = stamp
                self.version += 1
                self.sheet = self.sheet_key = None
            if not key:
                self.image = self.stamp = None
                self.key = key
                return
            matches = []
            for node in cmds.ls(type='file') or ():
                path = cmds.getAttr(node+'.fileTextureName')
                if path and os.path.basename(path).casefold()==os.path.basename(key[0]).casefold():
                    matches.append((node,path))
            if len(matches)!=1:
                raise ValueError('unresolved texture')
            node,path = matches[0]
            if not os.path.isabs(path):
                path = cmds.workspace(expandName=path)
            if not os.path.isfile(path) or cmds.getAttr(node+'.useFrameExtension') or cmds.getAttr(node+'.uvTilingMode'):
                raise ValueError('native texture source')
            space = cmds.getAttr(node+'.colorSpace')
            stamp = (key,path,os.stat(path).st_mtime_ns,space,cmds.colorManagementPrefs(q=True,cmEnabled=True))
            self.key = key
            if stamp == self.stamp:
                return
            processor = None
            if key[2] and stamp[-1]:
                try:
                    import PyOpenColorIO as ocio
                except ImportError:
                    if key[3] != cmds.colorManagementPrefs(q=True,viewTransformName=True):
                        raise ValueError('view transform without OpenColorIO')
                    processor = ViewTable.get(space,cmds.colorManagementPrefs(q=True,renderingSpaceName=True))
                else:
                    display = cmds.colorManagementPrefs(q=True,displayName=True)
                    cfg = ocio.GetCurrentConfig()
                    view = next(v for v in cfg.getViews(display) if key[3] in (v,v+' ('+display+')'))
                    processor = cfg.getProcessor(space,display,view,ocio.TRANSFORM_DIR_FORWARD).getDefaultCPUProcessor()
            result = []
            self.error = ''
            threading.Thread(target=MoveAppearance.decode,args=(result,path,processor,4096),
                             name='UVSpeed texture',daemon=True).start()
            self.job = stamp,result
        except Exception as exc:
            self.key = None
            self.error = str(exc)

    def colors(self):
        """Settings of the UV Editor and its colours as they look on screen. Converted when one changes."""
        f = self.flags = {name:self.query(name) for name in self.FLAGS}
        self.background = tuple(cmds.displayRGBColor('background',q=True)[:3])
        self.width = max(1,min(8,f['textureBorderWidth'])) if f['displayTextureBorder'] else 0
        wire,border = (tuple(f[name][:3]) for name in ('wireframeComponentColor','textureBorderColor'))
        index = tuple(cmds.displayColor(name,q=True,active=True) for name in self.MARKS.values())
        prefs = [cmds.colorManagementPrefs(q=True,**{name:True}) for name in ('cmEnabled','displayName','renderingSpaceName')]
        palette = wire,border,index,prefs,self.background,f['cmEnabled'],f['viewTransformName']
        if self.palette == palette:
            return
        managed,display,space = prefs
        marks = [tuple(cmds.colorIndex(i,q=True)) for i in index]
        show = raw = lambda c: c
        if managed:
            try:
                try:
                    import PyOpenColorIO as ocio
                except ImportError:
                    back,forward = view_transform(False),view_transform(True)
                else:
                    cfg = ocio.GetCurrentConfig()
                    view = next((v for v in cfg.getViews(display) if palette[-1] in (v,v+' ('+display+')')),palette[-1])
                    def convert(way):
                        cpu = cfg.getProcessor(space,display,view,way).getDefaultCPUProcessor()
                        return lambda c: tuple(cpu.applyRGB(list(c)))
                    back,forward = convert(ocio.TRANSFORM_DIR_INVERSE),convert(ocio.TRANSFORM_DIR_FORWARD)
                raw,show = back,forward if f['cmEnabled'] else show
            except Exception as exc:  # Another colour config: plain colours are better than no navigation.
                self.error = 'colours: ' + str(exc)
        clamp = lambda c: tuple(min(1.,max(0.,x)) for x in c)
        # Maya keeps selection colours as they look, and turns them back through the view transform.
        self.rgb = {name:clamp(show(raw(c))) for name,c in zip(self.MARKS,marks)}
        keep = clamp if cmds.about(apiVersion=True)>=20270000 else tuple  # Older Maya leaves the colour between the two transforms as it is.
        handles = tuple(clamp(show(keep(raw(c)))) for c in  # U, V, Rotate, centre, active.
                        ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.),(.392,.863,1.),(1.,1.,0.)))
        # The dots of the highlight are half transparent. shortcut: over an image Maya mixes them with its pixels.
        dots = clamp(show(tuple((a+b)*.5 for a,b in zip(raw((1.,0.,0.)),raw(self.background)))))
        self.rgb.update(wire=clamp(show(wire)),border=clamp(show(border)),hover=handles[0],handles=handles,dots=dots,
                        axes=tuple(clamp(show(c)) for c in ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))))
        self.palette = palette

    def labels(self, bounds, w, h):
        """Numbers of the grid lines: (x, y, text) in pixels."""
        f = self.flags
        l,b,r,t = bounds
        sx,sy,step = w/(r-l),h/(t-b),f['spacing']
        if not (f['toggle'] and f['displayGridLines'] and f['displayLabels']) or step<=0 or step*sx<=26:
            return []
        x0,y0,last = -l*sx,t*sy,math.floor(f['size']/step+1e-6)
        found = []
        for i in range(max(-last,math.ceil(l/step)),min(last,math.floor(r/step))+1):
            if i:
                found.append((math.floor(x0+i*step*sx)+1,round(y0)-2,'%g'%(i*step)))
        for i in range(max(-last,math.ceil(b/step)),min(last,math.floor(t/step))+1):
            if i:
                found.append((round(x0)+2,math.floor(y0-i*step*sy)-1,'%g'%(i*step)))
        return found

    def write(self, painter, bounds, w, h):
        from PySide6.QtGui import QColor,QFont
        painter.setFont(QFont('Arial',7))
        painter.setPen(QColor.fromRgbF(*self.flags['gridNumbersColor'][:3]))
        for label in self.labels(bounds,w,h):
            painter.drawText(*label)

    def scenery(self, handle, image):
        """What UVBuffer draws besides the UVs: (vertices, grid lines, manipulator).
        handle: None or (u, v, tool, UVPort.handles(), active part)."""
        import numpy as np
        f = self.flags
        key = handle,image,self.palette,f
        if self.scene_key == key:
            return self.scene
        parts,grid,manip = [],[],None
        def add(points):
            parts.append(np.asarray(points,np.float32).reshape(-1,2))
            return sum(map(len,parts[:-1])),len(parts[-1])
        add(((-1,-1),(1,-1),(-1,1),(1,-1),(1,1),(-1,1)))
        size,count = f['size'],max(1,f['divisions'])
        step = f['spacing']/count
        if f['toggle'] and size>0:
            cross = lambda at: [p for x in at for p in ((x,-size),(x,size),(-size,x),(size,x))]
            if f['displayGridLines'] and step>0 and size/step<1000:
                k = np.arange(math.floor(2*size/step+1e-6)+1)
                at = k*step-size
                if f['displayDivisionLines']:
                    grid.append((f['subdivisionLinesColor'][:3],*add(cross(at[k%count!=0]))))
                grid.append((f['gridLinesColor'][:3],*add(cross(at[k%count==0]))))
            tiles = cross((-size,size))  # Maya draws them also without the grid.
            if cmds.about(apiVersion=True)<20270000 and size<1000:  # Before 2027 with every whole line.
                far = math.ceil(size)
                tiles += [p for x in range(-far,far+1) for p in ((x,-far),(x,far),(-far,x),(far,x))]
            grid.append((f['tileLinesColor'][:3],*add(tiles)))
            if f['displayAxes']:
                u,v,far = self.rgb['axes']
                low = 0. if image else -size  # As Maya does it.
                grid += [(far,*add(((0,low),(0,size),(low,0),(size,0)))),(u,*add(((0,0),(.5,0)))),(v,*add(((0,0),(0,.5))))]
        if handle:
            manip = handle[:2],[(mode,self.rgb['handles'][tint],*add(points))
                                for mode,tint,points in manipulator(*handle[2:],np)]
        self.scene,self.scene_key = (np.concatenate(parts).tobytes(),grid,manip),key
        return self.scene

    def prepare(self):
        from PySide6.QtGui import QColor
        o = self.owner
        try:
            if self.job and self.job[1]:
                self.refresh_source()  # Decoded since the last scan.
            key = self.source_key()
            if key and (key!=self.key or self.job or self.image is None or not self.stamp
                        or self.stamp[0]!=key or self.stamp[-1]!=cmds.colorManagementPrefs(q=True,cmEnabled=True)):
                return False
            self.colors()
            flags,bg = self.flags,self.background
            w,h = o.size.width(),o.size.height()
            l,b,r,t = o.bounds
            self.hud = flags['displayUVStatisticsHUD'] or flags['displayUVPositionHUD']
            cache = (key,self.version,w,h,o.bounds,flags,bg)
            if self.sheet_key == cache:
                return True
            if w*h>16000000:
                return False
            import numpy as np
            image = QImage(w,h,QImage.Format_RGBA8888)
            color = lambda rgb: QColor.fromRgbF(*rgb[:3])
            image.fill(color(bg))
            p = QPainter(image)
            try:
                sx,sy = w/(r-l),h/(t-b)
                x0,y0 = -l*sx,t*sy
                if key:
                    p.setRenderHint(QPainter.SmoothPixmapTransform,not key[4])
                    p.drawImage(QRectF(x0,y0-sy,sx,sy),self.image)
                vertices,grid,_ = self.scenery(None,bool(key))
                spots = np.floor(np.frombuffer(vertices,np.float32).reshape(-1,2)*(sx,-sy)+(x0,y0)).astype(int).reshape(-1,4)
                for tint,start,count in grid:
                    p.setPen(color(tint))
                    p.drawLines([QLine(*line) for line in spots[start//2:(start+count)//2].tolist()])
                self.write(p,o.bounds,w,h)
            finally:
                p.end()
            self.sheet = image.mirrored(False,True)
            self.sheet_key = cache
            self.error = ''
            return True
        except Exception as exc:
            self.error = str(exc)
            return False


class MoveBuffer(GLWindow):
    """One static background per gesture. Redraw only the translated UV shells."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.fbo = self.program = self.blit = self.vbo = None
        self.sheet = self.texture = None
        self.generation = -1
        self.rendered = None

    def event(self, event):
        # Qt can post a second request after the immediate frame. Let expose
        # and resize through even when the pointer has not moved.
        if (event.type() == E.UpdateRequest and self.owner.active
                and self.rendered == (self.owner.generation, self.owner.delta)):
            return True
        return super().event(event)

    def fail(self, error):
        self.failed = True
        om.MGlobal.displayWarning('UVSpeed GPU Move: ' + str(error))
        QTimer.singleShot(0, self.owner.cancel)

    def initializeGL(self):
        try:
            self.pens()
            self.blit = self.shader(BLIT_VS, BLIT_FS)
            self.vbo = self.buffer()
        except Exception as exc:
            self.fail(exc)

    def paintGL(self):
        o = self.owner
        if self.failed or self.dead or not o.active:
            return
        try:
            gl = self.context().functions()
            w, h = o.size.width(), o.size.height()
            gl.glViewport(0, 0, w, h)
            gl.glDisable(0x0B71)  # depth
            gl.glDisable(0x0BE2)  # blending
            if not self.vbo.bind():
                raise RuntimeError('Move VBO bind')
            p = self.program

            def bind(program):
                if not program.bind():
                    raise RuntimeError(program.log())
                program.enableAttributeArray('pos')
                program.setAttributeBuffer('pos', 0x1406, 0, 2, 8)

            def draw(name, mode, tint, alpha=1., p=p):
                start, n = o.ranges[name]
                if n:
                    p.setUniformValue('tint', QVector4D(*tint, alpha))
                    gl.glDrawArrays(mode, start, n)

            def border(name, tint, shift):
                self.border(gl, lambda mode, p: draw(name, mode, tint, p=p), o.look.width, (w,h), o.camera, shift)

            if self.generation != o.generation:
                clock = perf_counter()
                self.vbo.allocate(o.data, len(o.data))
                if self.vbo.size() != len(o.data):
                    raise RuntimeError('Move GPU upload')
                if not self.fbo or self.fbo.width() != w or self.fbo.height() != h:
                    self.fbo = QOpenGLFramebufferObject(w, h)
                if not self.fbo.isValid() or not self.fbo.bind():
                    raise RuntimeError('Move background framebuffer')
                try:
                    look = o.look
                    if self.sheet is not look.sheet:
                        if self.texture:
                            self.texture.destroy()
                        self.texture = QOpenGLTexture(look.sheet,QOpenGLTexture.DontGenerateMipMaps)
                        if not self.texture.isCreated():
                            raise RuntimeError('UV texture upload')
                        self.texture.setMinMagFilters(QOpenGLTexture.Nearest,QOpenGLTexture.Nearest)
                        self.sheet = look.sheet
                    bind(self.blit)
                    self.blit.setUniformValue(self.blit.uniformLocation('tex'),0)
                    self.texture.bind(0)
                    gl.glDrawArrays(4,0,6)
                    self.texture.release()
                    self.blit.disableAttributeArray('pos')
                    self.blit.release()
                    bind(p)
                    p.setUniformValue('camera', o.camera)
                    p.setUniformValue('shift', QVector4D(0,0,0,0))
                    draw('background',1,look.rgb['wire'])
                    if look.width:
                        border('borders', look.rgb['border'], QVector4D())
                    p.disableAttributeArray('pos')
                    p.release()
                finally:
                    self.fbo.release()
                self.generation = o.generation
                o.upload = round((perf_counter()-clock)*1000, 2)
            gl.glViewport(0,self.height()-h,w,h)
            bind(self.blit)
            self.blit.setUniformValue(self.blit.uniformLocation('tex'), 0)
            gl.glActiveTexture(0x84C0)
            gl.glBindTexture(0x0DE1, self.fbo.texture())
            gl.glDrawArrays(4, 0, 6)
            gl.glBindTexture(0x0DE1, 0)
            self.blit.disableAttributeArray('pos')
            self.blit.release()
            bind(p)
            moved, bent = QVector4D(*o.delta, 0, 0), QVector4D(*o.delta, 1, 0)
            p.setUniformValue('shift', moved)
            chosen = o.look.rgb['face']
            def dots():
                p.setUniformValue('camera', QVector4D(-1,-1,1,1))
                p.setUniformValue('shift', QVector4D(0,0,0,0))
                draw('quad',4,chosen,.5)
                p.setUniformValue('camera', o.camera)
                p.setUniformValue('shift', moved)
            if not o.group.uv:
                self.fill(gl, lambda: draw('fill',4,chosen), dots)
            def stretched(name, paint):
                if o.ranges[name][1]:
                    p.setUniformValue('shift', bent)
                    p.enableAttributeArray('hold')
                    p.setAttributeBuffer('hold', 0x1406, o.hold, 1, 4)
                    paint()
                    p.disableAttributeArray('hold')
                    p.setUniformValue('shift', moved)
            draw('lines',1,o.look.rgb['wire'] if o.group.uv else chosen)
            stretched('bent', lambda: draw('bent',1,o.look.rgb['wire']))
            if o.look.width:
                border('outline', o.look.rgb['border'] if o.group.uv else chosen, moved)
                stretched('bent_rim', lambda: border('bent_rim', o.look.rgb['border'], bent))
            if o.group.uv:
                self.point_size(4.)
                draw('points',0,o.look.rgb['uv'])
            for i, (mode, tint) in enumerate(o.glyph):
                draw(i, mode, o.look.rgb['handles'][tint])
            p.disableAttributeArray('pos')
            p.release()
            self.vbo.release()
            sample = (o.generation, o.delta)
            image = o.layer.picture(o.bounds, o.delta) if o.layer else None
            if image is not None:
                painter = QPainter(self)
                painter.drawImage(0, 0, image)
                painter.end()
                o.layer.take()
            if self.rendered != sample:
                o.frames.append(perf_counter())
                self.rendered = sample
        except Exception as exc:
            self.fail(exc)


class GPUMove(QObject):
    """W translation with the part of the manipulator under the pointer, or with the active part via MMB."""
    OPTION = 'viewWGPUDrag'

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.window = self.menu = None
        self.look = MoveAppearance(self)
        self.active = False
        self.generation = 0
        self.watch = None
        self.frames = []
        self.group = self.data = self.squares = self.layer = None
        self.upload = self.moved = None
        self.last = {}

    def attach_menu(self):
        if self.menu and shiboken6.isValid(self.menu):
            return
        view = self.owner.view
        bar = view.window().findChild(QMenuBar, self.owner.panel)
        if not bar or not bar.isVisible():
            return
        self.menu = bar.addMenu('UVSpeed')
        action = self.menu.addAction('GPU Move Preview (W)')
        action.setCheckable(True)
        action.setToolTip('Drag the centre or a U/V arrow with LMB. MMB moves the active one from any place. Esc cancels.')
        action.setChecked(bool(option(self.OPTION)))
        self.menu.aboutToShow.connect(self.sync_menu)
        action.triggered.connect(self.toggle)
        status = self.menu.addAction('Print W Move Status')
        status.setToolTip('How many drags used the GPU preview, why others did not, and the timings of the last one.')
        status.triggered.connect(lambda *_: om.MGlobal.displayInfo(self.owner.mover.report()))

    def sync_menu(self):
        self.menu.actions()[0].setChecked(bool(option(self.OPTION)))

    def toggle(self, enabled):
        cmds.optionVar(iv=(self.OPTION, int(enabled)))
        self.owner.mover.changed()
        self.look.update()
        if not enabled:
            self.look = MoveAppearance(self)
            if self.window and shiboken6.isValid(self.window):
                self.window.drop()
                self.window = None

    def geometry(self, group):
        """Split the joined mesh into a static background and the moving shells. Once per drag."""
        import numpy as np
        batch, xy, chosen = group.batch, group.xy, group.chosen
        l,b,r,t = self.bounds
        bent = bent_rim = hold = hold_rim = np.empty((0,2),np.float32)
        if group.moving is None:
            lines, still = split_shells(group.lines, batch['line_shell'], chosen, np)
            outline, borders = split_shells(group.borders, batch['border_shell'], chosen, np)
        else:
            lines, still, bent, hold = split_uvs(group.lines, batch['pairs'], group.moving, np)
            outline, borders, bent_rim, hold_rim = split_uvs(group.borders, batch['border_pairs'], group.moving, np)
        parts = [('quad', [np.array([[-1,-1],[1,-1],[-1,1],[1,-1],[1,1],[-1,1]],np.float32)]),
                 ('background', still), ('borders', borders), ('outline', outline), ('lines', lines),
                 ('bent', [bent]), ('bent_rim', [bent_rim])]
        if group.uv:
            parts.append(('points', [xy[group.uvs()]]))
        else:
            ids = batch['ids']
            tri = fans(np.flatnonzero(chosen[batch['faces']]),batch['counts'],batch['starts'],ids,xy,np)
            parts.append(('fill',[xy[ids[tri]]]))
        # Attach the glyph to the same UV transform as the shell. No per-frame upload.
        axis, pu, pv, size = self.grip
        unit = np.array([(r-l)/self.size.width(), (t-b)/self.size.height()])
        glyph = manipulator('moveSuperContext', size, UVPort.PARTS.index(axis), np)
        parts += [(i, [(points*unit+(pu,pv)).astype(np.float32)]) for i, (_, _, points) in enumerate(glyph)]
        self.glyph = [part[:2] for part in glyph]
        self.ranges = {}
        start = 0
        for name, pieces in parts:
            count = sum(p.size for p in pieces)//2
            self.ranges[name] = start, count
            start += count
        # The marks of the ends that stay follow the points, one for every end of 'bent' and 'bent_rim'.
        self.hold = start*8-self.ranges['bent'][0]*4
        parts.append(('hold', [np.concatenate((hold,hold_rim)).astype(np.float32)]))
        self.data = b''.join(memoryview(np.ascontiguousarray(p)).cast('B') for _, pieces in parts for p in pieces if p.size)

    def begin(self, event, group, handle):
        """Start the preview of a MoveGroup. None on success, or the reason."""
        if self.active:
            return 'another drag is active'
        self.recolor = False  # Another part of Maya's manipulator is active since this press.
        view = self.owner.view
        try:
            layer = ShellLayer.visible(view)
            reason = 'ShellShifter layers cannot be drawn here' if layer is False else layer and layer.follow(group)
            if reason:
                return reason
            if GLWindow.usable(self.window) and self.window.failed:
                return 'OpenGL preview failed earlier'
            self.bounds = UVPort.bounds(view)
            if not self.bounds:
                return 'UV Editor camera is not readable in this Maya build'
            self.size = view.size()
            self.button = event.button()
            self.grip = handle  # (active part, u, v, UVPort.handles())
            self.axis = handle[0]
            l,b,r,t = self.bounds
            self.camera = QVector4D(l,b,2/(r-l),2/(t-b))
            stats, clock = self.owner.mover.stats, perf_counter()
            if not self.look.prepare():
                return 'UV Editor picture: ' + (self.look.error or 'the texture is still loading')
            stats['look_ms'], clock = round((perf_counter()-clock)*1000,2), perf_counter()
            self.geometry(group)
            stats['geometry_ms'] = round((perf_counter()-clock)*1000,2)
            if not GLWindow.usable(self.window):
                view.winId()
                if not view.windowHandle():
                    raise RuntimeError('Missing viewport handle')
                self.window = MoveBuffer(self)
                self.window.setParent(view.windowHandle())
            # Leave the native statistics strip uncovered when below the UV content.
            rect = view.rect()
            if (self.look.hud and b < -20*(t-b)/rect.height()
                    and group.xy[:,1].min()>=0 and self.grip[2]>=0):
                rect.adjust(0,0,0,-18)
            self.window.setGeometry(rect)
            self.group = group
            self.origin = QPointF(event.position())
            self.delta = (0.,0.)
            self.generation += 1
            self.frames = []
            self.upload = self.moved = None
            self.started = perf_counter()
            self.watch = om.MEventMessage.addEventCallback('SelectionChanged',self.cancel)
            self.active = True
            self.layer, self.lit = layer if layer and (layer.drag or layer.tinted) else None, {}
            self.squares = layer.squares() if layer else None
            if self.squares is not None:
                self.whole = group.whole()
                self.squares.drops = self.drops
            QApplication.instance().installEventFilter(self)
            stats.update(shells=int(group.chosen.sum()), meshes=len(group.meshes))
            return None
        except Exception as exc:
            self.cancel()
            om.MGlobal.displayWarning('UVSpeed GPU Move unavailable: '+str(exc))
            return 'preview failed: ' + str(exc)

    def drops(self, members=False):
        """Stands in for GroupTiles.drops() of ShellShifter during a drag. That one reads the UVs, which move at the
        release, to light the square under the pointer."""
        tiles, groups = self.squares, sys.modules['uv_straight_groups']
        if members:
            return type(tiles).drops(tiles, True)
        if not (self.whole and any(self.delta) and tiles.pointer):
            return {}
        place, shown = groups.slot_at(*tiles.uv_point(*tiles.pointer)), {tile[0] for tile in tiles.payload}
        found = {i: True for i, slot in groups.tile_slots(groups.snapshot()).items() if slot == place and i in shown}
        if self.layer is not None and found != self.lit:
            self.lit = found
            self.window.rendered = None  # The squares are in our picture now: paint it again.
            self.window.update()
        return found

    def offset(self, event):
        pos = event.position() - self.origin
        l,b,r,t = self.bounds
        du = 0. if self.axis == 'V' else pos.x() * (r-l)/self.size.width()
        dv = 0. if self.axis == 'U' else -pos.y() * (t-b)/self.size.height()
        return du, dv

    def valid(self):
        view = self.owner.view
        return (self.active and GLWindow.usable(self.window)
                and not self.window.failed and view.isVisible() and view.size() == self.size
                and UVPort.bounds(view) == self.bounds and self.group.alive())

    def present(self):
        self.window.update()
        if self.window.isExposed():
            QApplication.sendEvent(self.window, QEvent(E.UpdateRequest))

    def finish(self, event):
        clock = perf_counter()
        du, dv = self.offset(event)
        if not (du or dv):
            return self.cancel('no movement')
        if not self.valid():
            return self.cancel('the view changed')
        if self.delta != (du, dv) and self.window.isExposed():
            self.delta = du, dv
            self.present()
        # Check the original meshes again before the only write. A callback, script,
        # Undo or panel change during preview must never redirect the operation.
        mover, group = self.owner.mover, self.group
        press = dict(mover.stats)
        reason = mover.context(self.owner.view, self.owner.panel)
        if not reason and cmds.currentCtx() != 'moveSuperContext':
            reason = 'the tool changed'
        if not reason:
            if mover.uv_mode() != group.uv:
                return self.cancel('selection mode changed')
            found = mover.target(group.uv)
            reason = found if isinstance(found, str) else None
        if not reason and not group.untouched(found):
            reason = mover.blocked(found)
            if not reason:
                again = mover.gather(found, self.owner.multi, draw=False, uv=group.uv)
                reason = again if isinstance(again, str) else None if again.same(group) else 'the shells changed'
        mover.stats = press  # The checks above have timed themselves again.
        if reason or not self.valid():
            return self.cancel(reason or 'the view changed')
        uvs = group.uvs()
        # The UVs that are selected now, as just checked. Reading many ranges by name takes ten times longer.
        comp = () if group.uv else (group.components(uvs),)
        old_pivot = mover.pivot()
        path, _, number = group.meshes[0]
        node = om.MObjectHandle(path.node())
        uv_id = int(uvs[0]) - int(group.batch['uv_start'][number])
        reuse = self.owner.release_draw.check(moving=found)
        checked = perf_counter()
        layer = self.layer
        self.stop((du, dv))
        try:
            cmds.polyEditUV(*comp, relative=True, u=du, v=dv)  # One command, one Undo for all meshes.
        except Exception:
            group.restore()
            if layer and layer.overlay:  # ShellShifter paints its pins and colours where the UVs still are.
                layer.overlay.pins = None
                if layer.tinted:
                    layer.move_tints((-du, -dv))
                layer.overlay.update()
            raise
        done = perf_counter()
        mover.sync_pivot(node, uv_id, old_pivot)
        self.owner.release_draw.arm(1, reuse=reuse)
        self.last['pivot_ms'] = round((perf_counter()-done)*1000,2)
        self.last.update(committed=True, delta=(du,dv), uvs=len(uvs),
                         recheck_ms=round((checked-clock)*1000,2), commit_ms=round((done-checked)*1000,2))
        mover.stats.update(self.last)
        diagnose('gpu_move', **mover.stats)
        self.owner.multi.schedule()  # Read the moved meshes again now, not at the next press.

    def eventFilter(self, target, event):
        # Maya routes shortcuts to the editor window before the GL widget.
        if self.active:
            kind = event.type()
            if kind in (E.ShortcutOverride, E.KeyPress) and event.key() == Qt.Key_Escape:
                event.accept()
                if kind == E.KeyPress:
                    self.cancel('Esc')
                return True
            if kind in (E.KeyPress, E.ApplicationDeactivate):
                self.cancel()
        return False

    def handle(self, event):
        kind = event.type()
        try:
            if kind == E.MouseMove:
                if event.buttons() != self.button or event.modifiers() or not self.valid():
                    self.cancel()
                else:
                    delta = self.offset(event)
                    if delta == self.delta:
                        return True
                    self.delta = delta
                    if self.moved is None and any(self.delta):
                        self.moved = perf_counter()
                    if not self.window.isVisible() and any(self.delta):
                        self.window.show()
                    self.present()
                return True
            if kind == E.MouseButtonRelease:
                if event.button() == self.button and not event.modifiers():
                    self.finish(event)
                else:
                    self.cancel()
                return True
            if kind in (E.MouseButtonPress, E.MouseButtonDblClick, E.Wheel, E.KeyPress,
                        E.Hide, E.FocusOut, E.Resize, E.WindowDeactivate, E.UngrabMouse, E.ContextMenu):
                self.cancel()
                return kind == E.MouseButtonPress or (kind == E.KeyPress and event.key() == Qt.Key_Escape)
        except Exception as exc:
            self.cancel()
            om.MGlobal.displayWarning('UVSpeed GPU Move: '+str(exc))
            return True
        return False

    def stop(self, delta=None):
        """Take the preview down. Nothing has been written to Maya yet."""
        layer, self.layer = self.layer, None
        if layer is not None:
            layer.give_back(delta)
        if self.active:
            QApplication.instance().removeEventFilter(self)
            self.last = dict(committed=False, frames=len(self.frames),
                             elapsed_ms=round((perf_counter()-self.started)*1000,2))
            if self.frames and self.moved is not None:
                gaps = sorted(b-a for a,b in zip(self.frames,self.frames[1:]))
                self.last.update(upload_ms=self.upload, first_frame_ms=round((self.frames[0]-self.moved)*1000,2))
                if gaps:
                    self.last.update(frame_median_ms=round(gaps[len(gaps)//2]*1000,2),
                                     frame_p95_ms=round(gaps[math.ceil(len(gaps)*.95)-1]*1000,2))
        self.active = False
        if self.squares is not None:
            vars(self.squares).pop('drops', None)
            self.squares = None
        if self.watch is not None:
            om.MMessage.removeCallback(self.watch)
            self.watch = None
        if self.window and shiboken6.isValid(self.window):
            self.window.hide()
        self.group = self.data = None

    def cancel(self, reason=''):
        active = self.active
        self.stop()
        if active:
            if self.recolor:
                self.owner.view.update()
            self.last['cancelled'] = reason if isinstance(reason, str) and reason else 'interrupted'
            self.owner.mover.stats.update(self.last)
            diagnose('gpu_move', **self.owner.mover.stats)

    def close(self):
        self.cancel()
        if GLWindow.usable(self.window):
            self.window.drop()
        if self.menu and shiboken6.isValid(self.menu):
            self.menu.deleteLater()
        self.window = self.menu = None


class ShellHover:
    """Maya's pick under the pointer, answered from the UV index: the highlight and a click.

    Maya asks OGS for every mesh in the UV Editor in turn: half a second for 1000 of them, for each mouse move.
    A click then takes what the hover has found (TtexContext::firstPassSelection), so both have one answer here.
    """
    FIRM, REACH = 15.9, 16.7  # Maya picks in a square of 16 pixels around the pointer. Between these two only it knows.
    TIGHT = .97, 1.04  # Single faces: a square of 1 pixel.
    KINDS = {'meshUVShell':'shell', 'polymeshUV':'uv', 'polymeshFace':'face', 'polymeshEdge':'edge', 'polymeshVertex':'vertex'}
    TOOLS = 'selectSuperContext','moveSuperContext','RotateSuperContext','scaleSuperContext'
    TYPES = {'uv':om.MFn.kMeshMapComponent, 'edge':om.MFn.kMeshEdgeComponent, 'vertex':om.MFn.kMeshVertComponent}
    gaps = smooth = fed = False  # Of the one mesh in the editor, as in the items of MultiMeshUV.

    def __init__(self, owner):
        self.owner = owner
        self.node = self.path = self.data = self.callback = None
        self.layout = None
        self.generation = 0
        self.dirty = False
        self.shown = self.component = None
        self.handed = None
        self.hits = 0
        self.error = ''

    @classmethod
    def kind(cls):
        """What a click takes: a shell, uv, face, edge or vertex. None for a mixture."""
        on = [name for flag,name in cls.KINDS.items() if cmds.selectType(q=True,**{flag:True})]
        return on[0] if len(on)==1 else None

    def invalidate(self, *_):
        self.dirty = True

    def owns(self):
        active = om.MGlobal.getPreselectionHiliteList()
        if active.length()!=1 or self.component is None:
            return False
        path, obj = active.getComponent(0)
        own, component = self.component
        return (path==own and obj.apiType()==component.apiType()
                and om.MFnSingleIndexedComponent(obj).isEqual(component))

    def reset(self):
        if self.callback is not None:
            try:
                om.MMessage.removeCallback(self.callback)
            except RuntimeError:
                pass
        self.node = self.path = self.data = self.callback = None
        self.layout = None
        self.dirty = False

    def clear(self):
        if self.shown is None:
            return
        try:
            self.owner.gpu.unhighlight()
            if self.owns():
                om.MGlobal.setPreselectionHiliteList(om.MSelectionList())
                if shiboken6.isValid(self.owner.view):
                    self.owner.view.update()
        except (RuntimeError, TypeError):
            pass
        self.shown = self.component = None

    def single(self, path, np):
        if path.node().hasFn(om.MFn.kTransform):
            if path.numberOfShapesDirectlyBelow() != 1:
                return
            path.extendToShape()
        if (not path.node().hasFn(om.MFn.kMesh) or path.isInstanced() or
                path.isTemplated() or not path.isVisible()):
            return
        same = self.node is not None and self.node.isValid() and self.path == path
        if self.dirty or not same:
            previous = self.data if same else None
            old_layout = self.layout
            self.reset()
            mesh = om.MFnMesh(path)
            if mesh.isIntermediateObject or mesh.numPolygons < 5000 or mesh.numFaceVertices > 4000000:
                return
            mover = self.owner.mover
            layout = mover.cache.read(path, mesh)
            if layout is None:
                return
            counts, ids = (np.frombuffer(a, np.int32) for a in layout[:2])
            if (len(counts)!=mesh.numPolygons or counts.min()<3 or len(ids)!=mesh.numFaceVertices
                    or ids.min()<0 or ids.max()>=mesh.numUVs()):
                return
            starts = counts.cumsum()-counts
            if previous is not None and old_layout == layout:
                faces = previous[-1]  # A UV translation does not change shell membership.
            elif mover.current(path, mesh) and mover.entry['layout'] is layout:
                faces = mover.entry['faces']
                if faces is None:
                    return
            else:
                entry = mover.build(path,mesh)
                faces = entry['faces']
                if faces is not None and (mover.entry is None or mover.alone()):
                    mover.entry = entry
                if faces is None:
                    return
            stats = mover.stats
            try:
                mover.stats = {}
                xy = mover.points(path, mesh, np)
            finally:
                mover.stats = stats
            if not np.isfinite(xy).all():
                return
            coords = xy[ids]
            boxes = np.concatenate([op.reduceat(coords, starts, axis=0)
                                    for op in (np.minimum,np.maximum)],axis=1)[:,[0,2,1,3]].T.copy()
            self.callback = om.MNodeMessage.addNodeDirtyCallback(path.node(),self.invalidate)
            self.node, self.path = om.MObjectHandle(path.node()), path
            self.smooth = mesh.findPlug('displaySmoothMesh',False).asInt()!=0
            self.fed = mesh.findPlug('inMesh',False).isDestination
            self.layout = layout
            self.generation += 1
            self.data = boxes, counts, starts, ids, xy, faces
        return self.data

    def native(self):
        """Settings under which only Maya knows what is picked."""
        return (self.owner.view.devicePixelRatioF()!=1
                or cmds.currentCtx() not in self.TOOLS
                or not cmds.selectMode(q=True,component=True) or self.kind() is None
                or cmds.selectPref(q=True,paintSelect=True) or cmds.softSelect(q=True,softSelectEnabled=True)
                or self.owner.marquee.native_context(0,True,hover=True) is not None)

    def source(self, h, np, click):
        """(arrays, face boxes) of the index, or None while it does not match the meshes in the editor."""
        multi = self.owner.multi
        if h.length()==1:
            data = self.single(h.getDagPath(0),np)
            return None if data is None else (data,data[0])
        if h.length()>1 and (multi.refresh(h) if click else self.owner.gpu.matches_motion(multi,h)):
            return multi.batch,multi.boxes.T

    def nearest(self, event, source, boxes, kind, np):
        """(face, number of the UV, edge or vertex, faces in reach, whether this is certain). No face: nothing is in reach.

        The formula of TiiViewContext_generic::getClosestItem in ImageUI.dll: the nearest UV or edge, or the
        nearest face centre as sum / (n + 0.001), with float squares. The first in order wins at the same place.
        A click does not see UVs that no face uses, only a box takes them.
        """
        firm, limit = self.TIGHT if kind=='face' else (self.FIRM,self.REACH)
        view, gpu = self.owner.view, self.owner.gpu
        counts,starts,ids,xy = gpu.arrays(source)[:4]
        l,b,r,t = UVPort.bounds(view)
        w,h = view.width(),view.height()
        x,y = l+event.position().x()/w*(r-l),t-(event.position().y()+1)/h*(t-b)
        near = gpu.candidates(source,boxes,x,y,limit*max((r-l)/w,(t-b)/h),np)
        if not len(near) or len(near)>20000:
            return None,None,near,not len(near)
        size = counts[near]
        end = size.cumsum()
        first = end-size
        corner = ids[np.arange(end[-1])+np.repeat(starts[near]-first,size)]
        p = xy[corner].astype(np.float64)
        # Pixels from the pointer.
        a,c = (p[:,0]-x)*w/(r-l),(p[:,1]-y)*h/(t-b)
        nxt = np.arange(1,len(a)+1)
        nxt[end-1] = first
        vx,vy = a[nxt]-a,c[nxt]-c
        # Half the side of the square that reaches an edge: at an end, or where the edge crosses a diagonal.
        at = np.zeros((4,len(a)))
        at[1] = 1
        np.divide(c-a,vx-vy,out=at[2],where=vx!=vy)
        np.divide(-(a+c),vx+vy,out=at[3],where=vx!=-vy)
        at = at.clip(0,1)
        sides = np.maximum(abs(a+at*vx),abs(c+at*vy)).min(axis=0)
        reach = np.minimum.reduceat(sides,first)
        cross = ((c>0)!=(c[nxt]>0)) & ((-a*vy < -c*vx)==(vy>0))
        reach[np.bitwise_xor.reduceat(cross,first)] = 0
        hit = reach<=limit
        if not hit.any():
            return None,None,near[:0],True
        if kind not in ('shell','face'):
            spots = sides if kind=='edge' else np.maximum(abs(a),abs(c))
            if spots.min()>limit:
                spots = np.repeat(reach,size)  # Without one in the square the faces there offer theirs.
            at = lambda i: near[np.searchsorted(end,i,side='right')]
            if kind=='edge':
                f = np.float32
                q = p.astype(f)
                d, to = q[nxt]-q, np.array((x,y),f)-q
                span = (d*d).sum(axis=1)
                along = np.divide((to*d).sum(axis=1),span,out=np.zeros(len(q),f),where=span>f(1e-7)).clip(0,1)
                far = np.where(spots<=limit,((to-d*along[:,None])**2).sum(axis=1),np.inf)
                least = (math.sqrt(far.min())+4e-7*max(1.,abs(x),abs(y)))**2
                same, spot = np.flatnonzero(far<=least), corner*len(xy)+corner[nxt]
            else:
                far = np.where(spots<=limit,np.float32(x-p[:,0])**2+np.float32(y-p[:,1])**2,np.inf)
                same, spot = np.flatnonzero(far==far.min()), corner
            if kind=='uv':
                found = int(corner[same].min())
                same = np.flatnonzero(corner==found)
            else:
                # The same place in several meshes or shells: the lowest number wins.
                rivals = same[np.unique(spot[same],return_index=True)[1]]
                if len(rivals)>200:
                    return int(at(rivals[0])),None,near[hit],False
                ranks = []
                for i in rivals.tolist():
                    face = int(at(i))
                    j = i-int(first[np.searchsorted(end,i,side='right')])
                    mesh,number,ahead = self.element(source,face,j,kind)
                    away = 0. if kind=='vertex' else float(self.edge_distance(
                        x,y,*((p[i],p[nxt[i]]) if ahead else (p[nxt[i]],p[i])),np))
                    ranks.append((away,mesh,number,i))
                _,mesh,found,i = min(ranks)
                same = np.array([k for _,m,n,k in ranks if (m,n)==(mesh,found)])
                same = np.flatnonzero(np.isin(spot,spot[same]))
            i = same[spots[same].argmin()]
            return int(at(i)),found,near[hit],bool(spots[i]<=firm)
        u,v = (np.add.reduceat(k,first)*(1/(size+.001)) for k in p.T)
        far = np.where(hit,np.float32(x-u)**2+np.float32(y-v)**2,np.inf)
        i = int(far.argmin())
        return int(near[i]),None,near[hit],bool(reach[i]<=firm)

    @staticmethod
    def edge_distance(x, y, p, q, np):
        """Square of the distance to a UV edge, with the roundings of Maya."""
        f = np.float32
        x,y,u,v = f(x),f(y),f(p[0]),f(p[1])
        du,dv = f(q[0])-u,f(q[1])-v
        span = dv*dv+du*du
        at = f(0) if span<=f(1e-7) else min(max(((y-v)*dv+(x-u)*du)/span,f(0)),f(1))
        du,dv = x-u-du*at,y-v-dv*at
        return dv*dv+du*du

    def element(self, source, face, corner, kind):
        """(number of the mesh, vertex or edge at a corner of a face, whether this edge begins there)."""
        import numpy as np
        paths,first = self.owner.gpu.arrays(source)[5:7]
        i = int(np.searchsorted(first,face,side='right')-1)
        faces = om.MItMeshPolygon(paths[i])
        faces.setIndex(int(face-first[i]))
        vertex = faces.vertexIndex(corner)
        if kind=='vertex':
            return i,vertex,True
        edge = faces.getEdges()[corner]
        return i,edge,om.MFnMesh(paths[i]).getEdgeVertices(edge)[0]==vertex

    def outline(self, source, face, spot, kind):
        """What the GPU highlights: the number of a shell, or a shape with its UV points."""
        import numpy as np
        counts,starts,ids,xy,faces,paths,first = self.owner.gpu.arrays(source)[:7]
        if kind=='shell':
            return int(faces[face])
        def ring(face):
            return ids[starts[face]:starts[face]+counts[face]]
        if kind=='uv':
            found = [spot]
        elif kind=='face':
            found = ring(face)
        else:
            i = int(np.searchsorted(first,face,side='right')-1)
            around = (om.MItMeshVertex if kind=='vertex' else om.MItMeshEdge)(paths[i])
            around.setIndex(spot)
            corners = om.MItMeshPolygon(paths[i])
            found = []
            for f in around.getConnectedFaces():  # A UV border shows the element in every shell.
                corners.setIndex(f)
                uvs = ring(f+int(first[i]))
                j = list(corners.getVertices() if kind=='vertex' else corners.getEdges()).index(spot)
                found += [uvs[j]] if kind=='vertex' else [uvs[j],uvs[(j+1)%len(uvs)]]
        return kind,tuple(map(tuple,xy[np.array(found)].tolist()))

    def place(self, h, source, face, spot, kind):
        """(path, component) that a click selects here, or None when the mesh cannot be picked."""
        import numpy as np
        faces,paths,first,base = self.owner.gpu.arrays(source)[4:]
        i = int(np.searchsorted(first,face,side='right')-1)
        path = paths[i]
        if (not path.isValid() or locked_display(path) or not path.isVisible()
                or h.length()>1 and h.getDagPath(i)!=self.owner.multi.paths[i]):
            return
        comp = om.MFnSingleIndexedComponent()
        obj = comp.create(self.TYPES.get(kind,om.MFn.kMeshPolygonComponent))
        if kind=='shell':
            comp.addElements(np.flatnonzero(faces[first[i]:first[i+1]]==faces[face]).tolist())
        else:
            comp.addElement(face-int(first[i]) if kind=='face' else spot-int(base[i]) if kind=='uv' else spot)
        return path,obj

    def pick(self, event):
        """What a click here takes in Maya, an empty list for nothing, or None when only Maya can tell."""
        import numpy as np
        o = self.owner
        if option('uvSpeedDisableR4') or option('uvSpeedDisableFastQ') or self.native() or not UVPort.bounds(o.view):
            return
        h, kind, multi = om.MGlobal.getHiliteList(), self.kind(), o.multi
        found = self.source(h,np,True)
        if found is None:
            return
        source, boxes = found
        face, spot, near, sure = self.nearest(event,source,boxes,kind,np)
        if not sure:
            return
        result = om.MSelectionList()
        if h.length()>1:
            meshes = np.unique(np.searchsorted(multi.offsets,near,side='right')-1).tolist()
            if len(meshes)>256:
                return
            for i in meshes:
                item = multi.items[i]
                if item.gaps or item.smooth and kind=='face':
                    return
                if not item.path.isValid() or multi.raw(om.MFnMesh(item.path))!=item.raw:
                    multi.dirty.add(i)
                    return
        elif self.smooth and kind=='face':
            return
        elif self.fed and not np.array_equal(o.mover.points(self.path,om.MFnMesh(self.path),np),source[4]):
            self.dirty = True  # See MultiMeshUV.exact().
            return
        if face is not None:
            target = self.place(h,source,face,spot,kind)
            if target is None:
                return
            result.add(target)
        return result

    def offer(self, found):
        """Maya's click takes what is highlighted. Let it find our answer there instead of asking every mesh."""
        om.MGlobal.setPreselectionHiliteList(found)
        self.drop_soon()

    @staticmethod
    def offer_again(found):
        """The first press after a change of the tool empties the list. Its release would ask every mesh and find less."""
        if not om.MGlobal.getPreselectionHiliteList().length():
            om.MGlobal.setPreselectionHiliteList(found)

    def drop_soon(self):
        """After Maya has handled this event, before the next frame."""
        QApplication.postEvent(self.owner,QEvent(E.User),Qt.HighEventPriority.value)

    def withdraw(self):
        om.MGlobal.setPreselectionHiliteList(om.MSelectionList())

    def hand_over(self, event):
        """Maya gets this press at once. Our highlight has kept it from its own, without which it picks slowly and less."""
        if (event.button()!=B.LeftButton or event.modifiers() & K.AltModifier or option('uvSpeedDisableShellHover')
                or om.MGlobal.getPreselectionHiliteList().length()):
            return
        found = self.pick(event)
        if found is not None and found.length():
            om.MGlobal.setPreselectionHiliteList(found)
            self.handed = found  # Until the release.

    def wait(self, event):
        """Maya's own pick freezes the pointer. The highlight comes when the index has caught up with the scene."""
        gpu = self.owner.gpu
        if not gpu.shared or gpu.disabled or gpu.valid is False or option('uvSpeedDisableGPUHover'):
            return False
        if not gpu.prep.isActive():
            gpu.prep.start(15)
        self.clear()
        gpu.again = event.clone()
        return True

    def move(self, event):
        """Highlight what Maya would. False: Maya has to do it itself."""
        import numpy as np
        o = self.owner
        if (option('uvSpeedDisableShellHover') or self.native() or not cmds.selectPref(q=True,preSelectHilite=True)
                or not UVPort.bounds(o.view)):
            return False
        h, kind, multi = om.MGlobal.getHiliteList(), self.kind(), o.multi
        found = self.source(h,np,False)
        if found is None:
            if h.length()==1:
                return False
            multi.schedule()
            return bool(multi.paths) and not multi.failed and self.wait(event)
        source, boxes = found
        face, spot, near, _ = self.nearest(event,source,boxes,kind,np)
        if face is None:
            if len(near):
                return False
            self.clear()
            return not om.MGlobal.getPreselectionHiliteList().length()
        item = multi.items[int(np.searchsorted(multi.offsets,face,side='right')-1)] if h.length()>1 else self
        if item.gaps or item.smooth and kind=='face':
            return False
        mark = self.outline(source,face,spot,kind)
        self.hits += 1
        key = kind,mark,h.length(),self.generation if h.length()==1 else multi.version
        if self.component is not None and self.shown!=key and self.owns():
            self.clear()
        if not o.gpu.ready(source):
            if self.wait(event):
                return True
        elif o.gpu.show(event,mark):
            self.shown,self.component = key,None
            return True
        if o.gpu.held:
            o.gpu.cancel()
        if self.shown==key and self.owns():
            return True
        target = self.place(h,source,face,spot,kind)
        if target is None:
            return False
        found = om.MSelectionList()
        found.add(target)
        om.MGlobal.setPreselectionHiliteList(found)
        self.shown,self.component = key,target
        o.view.update()
        return True


class ReleaseDraw:
    """Cheaper redraws of the UV view by Maya itself, on the verified builds of Maya.

    TiiView calls its redraw listeners in reverse registration order. Ours is the newest one, so
    it runs right before the editor draws, and saves what the picture does not need:
    - The editor looks up every hilited object in the active list, only to choose a colour that
      Viewport 2.0 ignores. The draw bit of its own face filters selects a pass without the search.
    - After any selection change it lists all materials again and checks their files. While the
      images are hidden this waits for the menus and the toolbar that show the list.
    After a release it also drops the paints Maya asks for too early. Never change code or a DLL on disk.
    """
    # ImageUI.dll of Maya 2025.3, 2026.3 and 2027.3: where its view keeps the first listener. Their number is 0x18 further.
    builds = {'c912764496610fd3069bd034dd3133e901280ac8c02a8a216ac9250e102ed9a8': 0xab8,
              '4a34e9c908035c61744e6a33003fd2672242c14255ad2244d3c7b79e3735f9a7': 0xaa8,
              '6b1a1e24afdf746e1d114480c42be7307a8f8047f302290db9b1212418964bb0': 0xaa8}
    MANY = 50  # Objects. With fewer of them Maya's own way takes a few milliseconds.
    checked = False
    supported = False

    @classmethod
    def init(cls):
        if cls.checked:
            return
        cls.checked = True
        lib = UVPort.library
        if not lib or _ct.sizeof(_ct.c_void_p)!=8:
            return
        with open(lib._name,'rb') as f:
            cls.first = cls.builds.get(hashlib.sha256(f.read()).hexdigest())
        if cls.first is None:
            return
        ptr = _ct.c_void_p
        cls.add = lib['?addRedraw@?$TiiView_generic@TTrgbaPoint32@@@@QEAAXPEAVTiiViewCallback@@W4TplaneType@TiiView_base@@@Z']
        cls.remove = lib['?removeRedraw@?$TiiView_generic@TTrgbaPoint32@@@@QEAAHPEAVTiiViewCallback@@@Z']
        cls.add.argtypes,cls.add.restype = [ptr,ptr,_ct.c_int],None
        cls.remove.argtypes,cls.remove.restype = [ptr,ptr],_ct.c_int
        cls.dirty = _ct.c_bool.in_dll(lib,'?fsMaterialsRequireCompute@TtexWindowEditor@@2_NA')
        # PyDLL: these are read in every frame and must not hand the interpreter to another thread.
        folder = os.path.dirname(lib._name)
        near = _ct.PyDLL(lib._name)
        data = _ct.PyDLL(os.path.join(folder,'DataModel.dll'))
        port = _ct.PyDLL(os.path.join(folder,'3dGraphics.dll'))
        cls.editor = near['?getTexWindowEditorFromView@TtexWindowEditor@@SAPEAV1@PEBVTinteractiveView@@@Z']
        cls.editor.argtypes,cls.editor.restype = [ptr],ptr
        cls.model = data['?activeModel@TmodelList@@SAPEAVTmodel@@XZ']
        cls.model.argtypes,cls.model.restype = [],ptr
        cls.active = data['?activeList@Tmodel@@QEAAAEBVTmultiSelectionList@@XZ']
        cls.hilite = data['?hiliteList@Tmodel@@QEAAAEBVTselectionList@@XZ']
        for fn in (cls.active,cls.hilite):
            fn.argtypes,fn.restype = [ptr],ptr
        cls.notify = _ct.CDLL(data._name)['?notifyActiveListModified@Tmodel@@QEAAXI@Z']
        cls.notify.argtypes,cls.notify.restype = [ptr,_ct.c_uint],None
        cls.modern = port['?isOGSViewport@T3dPort@@QEBA_NXZ']
        cls.modern.argtypes,cls.modern.restype = [ptr],_ct.c_bool
        cls.supported = True

    @classmethod
    def announce(cls):
        """Tools read the selection again. 0 says that the list itself is the same, as when Maya's
        selection modifiers change, so nobody looks up its thousands of faces."""
        model = cls.supported and cls.model()
        if model:
            cls.notify(model,0)
        return bool(model)

    def __init__(self,owner):
        self.owner = owner
        self.home = None  # The view that calls frame().
        self.ticket = 0
        self.fast = self.lazy = False  # What frame() may do, see watch().
        self.stale = False  # The editor's list of materials is older than the selection.
        self.lost = False  # A node was deleted. The list may still point to it.
        self.wanted = False  # Somebody reads the list, the next frame has to make it.
        self.fast_draws = self.hits = self.waits = 0
        self.armed = False  # A release was just served, see arm().
        self.skip = self.missed = self.reuse = False
        self.expected = self.components = ()
        self.generation = 0
        self.error = ''
        self.callbacks = []
        self.deleted = None
        self.reader = ListReader(self)
        self.bit = QTimer()
        self.bit.setSingleShot(True)
        self.bit.timeout.connect(self.restore)

    def watch(self):
        """Called by the scan of the views: keep the listener in place, ask Maya what frame() must not ask."""
        port = UVPort.find(self.owner.view)  # Loads the library that init() reads.
        self.init()
        if not port or not self.supported:
            return self.leave()
        if port!=self.home or not self.newest(port):
            self.leave()
            if UVPort.peek(port+self.first+0x18,'<H')!=(1,):  # Only the editor itself listens.
                return
            ptr = _ct.c_void_p
            self.ticket += 1
            ticket = self.ticket
            # Non-owning TiiViewCallback. The view only calls doDraw (slot 3) and never deletes it.
            @_ct.CFUNCTYPE(_ct.c_int,ptr,ptr)
            def draw(obj,painter):
                if ticket==self.ticket and self.home:
                    try:
                        self.frame()
                    except Exception as exc:  # Then Maya draws all by itself.
                        self.error, self.dirty.value = str(exc), True
                return 1
            table = (ptr*4)(None,None,None,_ct.cast(draw,ptr))
            self.obj = (ptr*4)(_ct.addressof(table))
            self.refs = (draw,table,self.obj)
            self.deleted = om.MDGMessage.addNodeRemovedCallback(self.gone,'dependNode')
            self.add(port,_ct.byref(self.obj),0)
            self.home = port
        self.fast = not option('uvSpeedDisableFastDraw')
        # All editors share one flag for the list, and loading textures by UV set reads it at any time.
        self.lazy = (not option('uvSpeedDisableReleaseCache') and not option('textureEditorAutoLoadTexturesState')
                     and len(cmds.getPanel(sty='polyTexturePlacementPanel') or [])==1)
        self.reader.attach(self.owner)

    def newest(self, port):
        """Our listener is still the last one of this view."""
        count = (UVPort.peek(port+self.first+0x18,'<H') or (0,))[0]
        first = (UVPort.peek(port+self.first,'<Q') or (0,))[0]
        return bool(count) and UVPort.peek(first+8*(count-1),'<Q')==(_ct.addressof(self.obj),)

    def leave(self):
        """Take the listener out of its view."""
        if not self.home:
            return
        self.close()
        self.catch_up()
        self.restore()
        self.bit.stop()
        om.MMessage.removeCallback(self.deleted)
        port,self.home = self.home,None
        w = self.owner.view
        try:
            if w is not None and shiboken6.isValid(w) and UVPort.find(w)==port:
                self.remove(port,_ct.byref(self.obj))
                self.refs = None
                return
        except Exception:
            pass
        # A reparented or retired view must never retain a dangling callback.
        utils.__dict__.setdefault('_uvspeed_retired_draws',[]).append(self.refs)

    def gone(self, *_):
        self.lost = True

    def field(self, offset=0x248):
        """A number of the editor. 0x288: size of its list of materials. 0x248: draw bits, 1 and 2 face
        filters, 4 only faces with the current material, 8 derived from 1 and 2, 0x20 images hidden."""
        editor = self.editor(self.home)
        return _ct.c_uint32.from_address(editor+offset) if editor else None

    def frame(self):
        """Maya is about to draw the view. No commands and no scene queries here, only its own counters."""
        self.skip = self.missed = False
        mode,model = self.field(),self.model()
        if mode is None or not model:
            return
        active,hilite = (_ct.c_uint32.from_address(fn(model)+0x10).value for fn in (self.active,self.hilite))
        if self.fast and active>=self.MANY and not mode.value & 0xB and self.modern(self.home):
            mode.value |= 8
            self.bit.start(0)
            self.fast_draws += 1
        needed = (mode.value & 0x24 != 0x20 or not self.lazy or self.lost or self.wanted
                  or not self.field(0x288).value)  # An empty list would leave the toolbar field empty.
        if self.stale and needed:
            self.dirty.value = True
        elif self.dirty.value and not needed and (active or hilite)>=self.MANY:
            self.stale,self.dirty.value = True,False
            self.waits += 1
        elif self.dirty.value and self.reuse and perf_counter()<self.expiry:
            self.reuse = self.dirty.value = False
            self.hits += 1
        if self.dirty.value:
            self.stale = False  # The editor makes the list in this frame.
        self.lost = self.wanted = False

    def restore(self):
        """The bit is set for one frame. The editor derives it from bits 1 and 2."""
        w = self.owner.view
        if self.home and w is not None and shiboken6.isValid(w) and UVPort.find(w)==self.home:
            mode = self.field()
            if mode is not None and not mode.value & 3:
                mode.value &= ~8

    def catch_up(self):
        """Make the list of materials now: a menu or the toolbar is about to show it."""
        if not self.stale:
            return
        from maya import mel
        self.wanted = True
        cmds.textureWindow(self.owner.panel,e=True,refresh=True)
        mel.eval('if (`exists uvTbUpdateTextureItems`) uvTbUpdateTextureItems "%s";' % self.owner.panel)

    @staticmethod
    def signature(fn):
        # Maya may change the internal range representation while keeping
        # exactly the same IDs. Keep a value snapshot across the command.
        ids = tuple(fn.getElements())
        return fn.object().apiType(), ids

    def eligible(self, replacement=None, moving=None):
        """The objects stay the same, so the list of materials does too. Only matters while images are shown."""
        o = self.owner
        if (option('uvSpeedDisableReleaseCache') or not o.multi or not o.multi.ready
                or len(o.multi.items)<100 or len(cmds.getPanel(sty='polyTexturePlacementPanel') or [])!=1):
            return False
        if not self.home or UVPort.find(o.view)!=self.home or self.dirty.value or self.stale:
            return False
        # Move never replaces components. target, blocked and gather have
        # already checked paths, set counts, the hilite list and UV snapshots.
        # A partial selection is safe only if the exact components survive.
        if moving is not None:
            if not moving or not cmds.textureWindow(o.panel,q=True,numberOfImages=True):
                return False
            self.expected = tuple(path for path,_,_ in moving)
            self.components = tuple(self.signature(fn) for _,_,fn in moving)
            return True
        sel = om.MGlobal.getActiveSelectionList()
        if replacement is not None:
            if sel.length():
                return False
            sel = replacement
        if (sel.length()!=len(o.multi.items) or not o.multi.matches(om.MGlobal.getHiliteList())
                or not cmds.textureWindow(o.panel,q=True,numberOfImages=True)):
            return False
        for i,item in enumerate(o.multi.items):
            path,comp = sel.getComponent(i)
            if (path!=item.path or comp.apiType() not in (om.MFn.kMeshPolygonComponent,om.MFn.kMeshMapComponent)
                    or path.isInstanced()):
                return False
            mesh = om.MFnMesh(path)
            fn = om.MFnSingleIndexedComponent(comp)
            total = mesh.numUVs() if comp.apiType()==om.MFn.kMeshMapComponent else mesh.numPolygons
            if not (fn.isComplete or fn.elementCount==total):
                return False
        self.expected = tuple(item.path for item in o.multi.items)
        return True

    def check(self, replacement=None, moving=None):
        try:
            self.close()
            return self.eligible(replacement, moving)
        except Exception:
            return False

    def arm(self,paints,reuse=True,unchanged=False):
        """Drop the first paints after a release: Maya asks for them before it has updated the scene."""
        try:
            if not self.home or self.armed:
                return
            if not reuse:
                if (option('uvSpeedDisableReleaseCache') or option('uvSpeedKeepFirstPaint')
                        or om.MGlobal.getHiliteList().length()<100):
                    return
            else:
                active = om.MGlobal.getActiveSelectionList()
                if paints:
                    # Active components use shapes, the hilite list uses transforms.
                    reuse = (active.length()==len(self.expected) and
                             all(active.getDagPath(i)==path for i,path in enumerate(self.expected)))
                    if reuse and self.components:
                        reuse = all(sig == self.signature(om.MFnSingleIndexedComponent(active.getComponent(i)[1]))
                                    for i,sig in enumerate(self.components))
                elif active.length() or not self.owner.multi.matches(om.MGlobal.getHiliteList()):
                    return
            self.armed = True
            self.reuse = reuse
            self.missed = False
            self.expiry = perf_counter()+1.2
            self.generation += 1
            ticket = self.generation
            def invalidate(*args):
                if ticket==self.generation:
                    self.reuse = self.skip = False
            self.callbacks.append(om.MEventMessage.addEventCallback('SelectionChanged',invalidate))
            self.callbacks.append(om.MDGMessage.addConnectionCallback(invalidate))
            self.skip = 0 if option('uvSpeedKeepFirstPaint') else paints
            def done():
                if self.armed and self.generation==ticket:
                    self.close()
            # On a no-op Maya can drain idle commands before Qt exposes
            # the canvas again. Wait for that expose.
            if unchanged:
                QTimer.singleShot(90,done)
            else:
                cmds.evalDeferred(done,lowestPriority=True)
            QTimer.singleShot(1400,done)
        except Exception:
            self.close()

    def close(self):
        """The time after a release is over. The listener stays."""
        self.expected = self.components = ()
        self.skip = self.reuse = False
        while self.callbacks:
            om.MMessage.removeCallback(self.callbacks.pop())
        if self.armed:
            self.armed = False
            w = self.owner.view
            if self.missed and w is not None and shiboken6.isValid(w):
                w.update()


class ListReader(QObject):
    """Tells ReleaseDraw when the user turns to the menus or the toolbar field that show the textures."""
    def __init__(self, draw):
        super().__init__()
        self.draw = draw

    def attach(self, owner):
        from maya import OpenMayaUI as omui
        targets = [owner.view.window().findChild(QMenuBar,owner.panel)]
        for name in ('uvTbTextureField','uvTbTextureFieldBtn'):
            found = omui.MQtUtil.findControl(name)
            targets.append(shiboken6.wrapInstance(int(found),QWidget) if found else None)
        for target in targets:
            if target is not None:
                target.installEventFilter(self)  # Once per widget, Qt ignores the repetition.

    def eventFilter(self, target, event):
        kind = event.type()
        if self.draw.stale and (kind in (E.MouseButtonPress,E.KeyPress,E.Shortcut)
                                or kind==E.Enter and not isinstance(target,QMenuBar)):
            self.draw.catch_up()
        return False


class ViewInput(QObject):
    def __init__(self, view, uv, panel='', mover=None):
        super().__init__()
        self.view = view
        self.panel = panel
        # PySide invalidates child wrappers if their parent wrappers are collected.
        self.parents = []
        parent = view.parentWidget()
        while parent is not None:
            self.parents.append(parent)
            parent = parent.parentWidget()
        self.uv = uv
        self.marquee = ShellMarquee(self) if uv else None
        self.gpu = ShellGPU(self) if uv else None
        self.mover = mover if uv else None
        self.gpu_move = GPUMove(self) if self.mover else None
        self.multi = MultiMeshUV(self) if self.mover else None
        self.release_draw = ReleaseDraw(self) if self.mover else None
        self.hover = ShellHover(self) if self.mover else None
        self.preview = None
        self.drag = B.NoButton
        self.pending = None
        self.sending = False
        self.next_frame = 0.0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.flush)
        view.installEventFilter(self)
        self.yield_input()

    def yield_input(self):
        """Dragging a group square starts before the marquee, so ShellShifter's filter runs first."""
        widget = ShellLayer.find(self.view) if self.uv else None
        if widget is not None:
            self.view.installEventFilter(widget)

    def clear_preview(self):
        overlay, self.preview = self.preview, None
        if overlay is None:
            return
        if shiboken6.isValid(overlay):
            overlay.hide()
            overlay.deleteLater()
        if overlay.layer:
            overlay.layer.give_back()

    @staticmethod
    def navigates(event):
        """A press of one of Maya's camera gestures. Ctrl without the right button is box zoom,
        and Shift with it opens the ShellShifter menu."""
        mods, right = event.modifiers(), bool(event.buttons() & B.RightButton)
        return (bool(mods & K.AltModifier) and event.button() in (B.LeftButton, B.MiddleButton, B.RightButton)
                and not mods & (K.ShiftModifier if right else K.ControlModifier))

    def start_preview(self, event):
        view = self.view
        if not view.isVisible() or view.width() < 100 or view.height() < 100:
            return
        try:
            layer = ShellLayer.visible(view)
            if layer is False:
                return
            try:
                if self.gpu.navigation_ready() and self.gpu.begin(event, layer):
                    if layer:  # ShellShifter must not follow a camera that has not moved yet.
                        view.installEventFilter(self)
                    return
            except Exception as exc:
                om.MGlobal.displayWarning('UVSpeed GPU: ' + str(exc))
                self.gpu.cancel()
            found = om.MGlobal.getHiliteList()
            if (self.gpu.held or option(UVPreview.DISABLE_OPTION)
                    or not self.marquee.heavy(found if found.length() else om.MGlobal.getActiveSelectionList())):
                return
            window = view.window()
            point = view.mapTo(window, view.rect().topLeft())
            image = view.screen().grabWindow(window.winId(), point.x(), point.y(),
                                             view.width(), view.height())
            if (image.isNull() or image.devicePixelRatio() != view.devicePixelRatioF()
                    or image.deviceIndependentSize().toSize() != view.size()):
                return
            self.preview = UVPreview(view, image, event.position(), event.button() != B.RightButton, layer)
            view.installEventFilter(self)
        except RuntimeError:
            self.clear_preview()

    def steer(self, event, kind):
        """An event during a camera gesture. None: the gesture is over, handle the event as usual."""
        gpu = self.gpu
        if gpu.rolling:
            if kind in (E.MouseButtonPress, E.MouseButtonDblClick, E.KeyPress, E.Hide, E.Resize, E.WindowDeactivate):
                gpu.finish()
                return None
            return None if kind == E.Wheel else kind == E.MouseMove
        if kind == E.MouseMove:
            if event.buttons() == B.NoButton:
                gpu.finish()  # Another window got the release.
                return None
            gpu.move(event)
            return True
        if kind in (E.MouseButtonPress, E.MouseButtonDblClick, E.MouseButtonRelease):
            gpu.move(event)
            if event.button() == B.RightButton:
                gpu.zoom_release = perf_counter()
            if event.buttons() != B.NoButton:
                gpu.grip(event)
            else:
                gpu.finish()
            return True
        if kind in (E.Hide, E.Resize, E.WindowDeactivate, E.UngrabMouse):
            gpu.finish()
            return None
        # Keys do not end a gesture: the keyboard repeats Alt while it is held down.
        return kind in (E.Wheel, E.ContextMenu)

    def close(self):
        if self.hover:
            self.hover.clear()
            self.hover.reset()
        if self.gpu_move:
            self.release_draw.leave()
            self.multi.clear()
            self.gpu_move.close()
        self.discard()
        if self.marquee:
            self.marquee.clear()
            self.marquee.index.clear()
        if self.gpu:
            self.gpu.close()
        # Collecting these Maya widget wrappers in one cycle crashes Qt6Widgets.
        self.parents.clear()
        self.view = None

    def discard(self):
        if self.gpu and self.gpu.active:
            self.gpu.cancel()
        self.clear_preview()
        self.timer.stop()
        self.pending = None
        self.drag = B.NoButton
        self.next_frame = 0.0

    def customEvent(self, event):
        self.hover.withdraw()

    def flush(self):
        self.timer.stop()
        event, self.pending = self.pending, None
        if event is None or not shiboken6.isValid(self.view) or not self.view.isVisible():
            return
        self.next_frame = perf_counter() + 0.008
        self.sending = True
        try:
            QApplication.sendEvent(self.view, event)
        finally:
            self.sending = False

    def eventFilter(self, view, event):
        if self.sending:
            return False
        kind = event.type()
        if self.release_draw and self.release_draw.armed:
            if kind==E.Paint and self.release_draw.skip:
                self.release_draw.missed = True
                self.release_draw.skip -= 1
                return True
            if kind in (E.MouseButtonPress,E.KeyPress,E.Wheel,E.Hide,E.Resize,E.Close):
                self.release_draw.close()
        if self.gpu_move and self.gpu_move.active:
            return self.gpu_move.handle(event)
        if self.gpu and kind == E.Paint:
            self.gpu.painted()
        if self.gpu and self.gpu.active:
            try:
                answer = self.steer(event, kind)
            except Exception as exc:
                self.gpu.error, answer = str(exc), True
                self.gpu.cancel()
            if answer is not None:
                return answer
        if self.uv and (kind == E.Wheel or kind in (E.MouseButtonPress, E.MouseButtonDblClick)
                        and (event.button() != B.RightButton or self.navigates(event))):
            UVPort.enter(view)
        if self.hover:
            if self.hover.handed and (kind==E.MouseButtonRelease or kind==E.MouseMove and event.buttons()==B.NoButton):
                if kind==E.MouseButtonRelease:
                    self.hover.offer_again(self.hover.handed)
                self.hover.handed = None
                self.hover.drop_soon()
            # Showing our transparent GL child can generate Leave inside the UV view.
            if (kind==E.Leave and self.gpu.highlight_only and self.gpu.held
                    and view.isVisible() and QApplication.activePopupWidget() is None
                    and view.rect().contains(view.mapFromGlobal(QCursor.pos()))):
                return False
            if (kind==E.MouseMove and event.buttons()==B.NoButton
                    and not event.modifiers() & (K.AltModifier | K.MetaModifier)
                    and not self.gpu.active and self.marquee.press is None and self.drag==B.NoButton):
                try:
                    if self.hover.move(event):
                        self.timer.stop()
                        self.pending=None
                        return True
                except Exception as exc:
                    self.hover.error=str(exc)
                    self.gpu.cancel()
                self.hover.clear()
                if self.gpu.highlight_only:
                    self.gpu.cancel()
                # Qt can send a final hover just before a press. On large UV
                # selections Maya repaints all materials on that move alone.
                # Keep actual button events and manipulator picking intact.
                if (self.multi and self.multi.ready and len(self.multi.items)>=100
                        and ShellMove.uv_mode() and cmds.selectMode(q=True,component=True)
                        and cmds.currentCtx() in ('moveSuperContext','selectSuperContext')
                        and not option('uvSpeedNativeUVHover')
                        and om.MGlobal.getActiveSelectionList().length()>=100
                        and not cmds.selectPref(q=True,paintSelect=True)):
                    self.timer.stop()
                    self.pending = None
                    return True
            elif kind in (E.MouseMove,E.Leave,E.Hide,E.FocusOut,E.WindowDeactivate,E.KeyPress,
                          E.MouseButtonPress,E.MouseButtonDblClick,E.Wheel):
                self.hover.clear()
                self.gpu.again = None
                if self.gpu.highlight_only and kind==E.Leave:
                    self.gpu.cancel()
        if self.gpu and kind==E.Wheel and self.drag==B.NoButton:
            try:
                if self.gpu.wheel(event):
                    return True
            except Exception as exc:
                self.gpu.error=str(exc)
                self.gpu.cancel()
        # Qt on Windows follows Alt+RMB release with a mouse context menu.
        if (self.gpu and kind==E.ContextMenu and event.reason()==event.Reason.Mouse
                and perf_counter()-self.gpu.zoom_release < .5):
            self.gpu.zoom_release = 0.
            return True
        if self.gpu and self.gpu.held:
            if kind in (E.Paint, E.MouseMove, E.MouseButtonPress):
                self.gpu.check_camera()
            if self.gpu.held:
                if kind == E.MouseMove and event.buttons() == B.NoButton:
                    # Hover picking is not visible through the retained UV layer.
                    return True
                if (kind in (E.Resize, E.Hide, E.FocusOut, E.WindowDeactivate, E.Wheel, E.ContextMenu)
                        or (kind == E.KeyPress and event.key() not in (Qt.Key_Alt, Qt.Key_Shift, Qt.Key_Control))
                        or (kind in (E.MouseButtonPress, E.MouseButtonDblClick) and not self.navigates(event))):
                    self.gpu.cancel()
        if self.marquee and not self.gpu.active:
            try:
                if self.marquee.handle(event):
                    return True
            except Exception as exc:
                if self.marquee._mutation_started:
                    self.marquee._ordered_failed = True
                    self.marquee._note_native('post_select_exception')
                    try:
                        self.marquee.clear()
                    except Exception:
                        self.marquee.press = self.marquee.move = self.marquee.box = None
                        self.marquee._mutation_started = False
                    om.MGlobal.displayWarning(
                        'UVSpeed marquee after selection: ' + str(exc))
                    return True
                if self.marquee.press is not None:
                    self.marquee.replay('handler_exception')
                om.MGlobal.displayWarning('UVSpeed marquee: ' + str(exc))
        if kind in (E.KeyPress, E.KeyRelease, E.FocusOut) and self.drag != B.NoButton:
            if self.preview is not None and kind == E.KeyPress and event.key() == Qt.Key_Escape:
                self.discard()
            return False  # Maya goes on with its gesture too.
        if kind == E.MouseMove:
            buttons, mods = event.buttons(), event.modifiers()
            navigating = self.drag != B.NoButton and buttons == self.drag
            hover = self.uv and buttons == B.NoButton and mods == K.NoModifier
            if not (navigating or hover):
                self.discard()
                return False
            if self.preview is not None and navigating:
                self.pending = self.preview.advance(event)
                return True
            now = perf_counter()
            # First movement is immediate. Deliver the latest sample of a burst before release.
            if not self.timer.isActive() and now >= self.next_frame:
                self.next_frame = now + 0.008
                self.timer.start(8)
                return False
            self.pending = event.clone()
            if not self.timer.isActive():
                self.timer.start(max(0, round((self.next_frame-now)*1000)))
            return True
        if kind in (E.MouseButtonPress, E.MouseButtonRelease, E.MouseButtonDblClick,
                    E.KeyPress, E.KeyRelease, E.Wheel):
            self.flush()  # Maya draws the new camera behind the preview.
            self.discard()
            if self.mover:
                if kind == E.MouseButtonPress:
                    if self.mover.begin(view, self.panel, event, self.gpu_move):
                        return True
                    self.hover.hand_over(event)
                elif kind == E.MouseButtonRelease and self.mover.saved:
                    QTimer.singleShot(0, self.mover.released)  # After Maya has finished the move.
            if kind in (E.MouseButtonPress, E.MouseButtonDblClick) and self.navigates(event):
                self.drag = event.buttons()
                if self.uv and event.buttons() == event.button():  # Maya has not begun a gesture yet.
                    self.start_preview(event)
                    if self.gpu.active:
                        self.drag = B.NoButton
                        return True
                    if self.gpu.held:
                        self.gpu.cancel()
        elif kind in (E.Hide, E.FocusOut, E.WindowDeactivate, E.UngrabMouse) or (
                kind == E.Resize and self.preview is not None):
            self.flush()
            self.discard()
        elif kind == E.Leave and self.drag == B.NoButton:
            self.discard()
        return False


class PopupMeshes(om.MPxCommand):
    """Return true only when both lists are unambiguously plain polygon meshes."""
    command = 'viewFlowPopupMeshes'

    @staticmethod
    def mesh_only():
        import ufe
        # UFE path strings returned by ls -ufe may also be regular Maya items.
        # Any foreign or composite path requires the original classifier.
        for item in ufe.GlobalSelection.get():
            if item.path().nbSegments() != 1 or item.nodeType() not in ('mesh', 'transform'):
                return False
        seen = False
        for items in (om.MGlobal.getActiveSelectionList(), om.MGlobal.getHiliteList()):
            for i in range(items.length()):
                path = items.getDagPath(i)
                node = path.node()
                if node.hasFn(om.MFn.kTransform):
                    if path.childCount() != 1 or path.numberOfShapesDirectlyBelow() != 1:
                        return False
                    path.extendToShape()
                if path.isInstanced() or not path.node().hasFn(om.MFn.kMesh):
                    return False
                seen = True
        return seen

    def doIt(self, args):
        ok = False
        try:
            flag = 'viewFlowRmbFastPopup'
            if not cmds.optionVar(exists=flag) or cmds.optionVar(q=flag):
                ok = self.mesh_only()
        except Exception:
            pass
        self.setResult([int(ok)])


class UVPopup:
    """Narrow in-memory edit of the stock UV popup's type query only."""
    name = 'textureWindowUpdatePopup'
    digest = 'c958b7050c5d4440001cf027388b2787b5ea9c353ef6b888d07a9c0018f66190'

    def __init__(self):
        self.original = None
        self.checked = False

    def install(self):
        from maya import mel
        from pathlib import Path
        import os, hashlib
        path = Path(os.environ['MAYA_LOCATION']) / 'scripts/others/texturePanelMenus.mel'
        source = mel.eval('whatIs "' + self.name + '"')
        stock = source.replace(chr(92), '/').lower().endswith(path.as_posix().lower())
        if source == 'Unknown' or self.checked and not (self.original and stock):
            return  # Once, and again when Maya has read its file anew.
        self.checked = True
        self.original = None
        if not (stock or source == getattr(mel, '_vfPopupRestored', None)):
            return
        if stock_digest(path.read_bytes()) != self.digest:
            return
        body = path.read_text(encoding='utf8').split('global proc toggleUVToolkit()',1)[0]
        body = body[body.index('global proc '+self.name+'('):].strip()
        call = 'txtWndSelectedTypes( $selectedTypes );'
        if body.count(call) != 1:
            return
        replacement = ('int $vfMesh[] = {0}; '
                       'if ($editorCmd == "textureWindow" && $popupMenu == ($editor+"popupMenus")'
                       ' && `exists "viewFlowPopupMeshes"`) $vfMesh = `viewFlowPopupMeshes`; '
                       'if ($vfMesh[0])'
                       ' { $selectedTypes[0]=1; $selectedTypes[1]=0; $selectedTypes[2]=0; }'
                       ' else { ' + call + ' }')
        mel.eval(body.replace(call, replacement))
        self.original = body
        self.marker = mel.eval('whatIs "' + self.name + '"')

    def close(self):
        from maya import mel
        if self.original and mel.eval('whatIs "' + self.name + '"') == self.marker:
            mel.eval(self.original)
            mel._vfPopupRestored = mel.eval('whatIs "' + self.name + '"')
        self.original = None



class Updates:
    """Offers new GitHub releases; an installed one takes effect at the next Maya start."""
    repo = 'skazochnik3d/UVSpeed'
    period = 4 * 60 * 60 * 1000

    def __init__(self):
        self.closed = False
        self.release = None
        self.box = None
        self.seen = self.key(VERSION)
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        # Offline build. Do not check or install releases.

    @staticmethod
    def key(version):
        match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', version)
        if not match:
            raise ValueError('unexpected version ' + repr(version))
        return tuple(map(int, match.groups()))

    @staticmethod
    def read(url, limit=2 * 1024 * 1024):
        from urllib.request import Request, urlopen
        with urlopen(Request(url, headers={'User-Agent': 'UVSpeed-updater'}), timeout=15) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('the download is too large')
        return data

    def fetch(self):
        # Not api.github.com: it allows 60 anonymous requests an hour per address, shared by a whole office.
        info = json.loads(self.read('https://github.com/%s/releases/latest/download/update.json' % self.repo))
        self.key(info['version'])
        if not re.fullmatch('[0-9a-f]{64}', info['sha256']):
            raise ValueError('the release has no SHA-256')
        return {'version': info['version'], 'sha256': info['sha256'], 'notes': info['notes'][:1500],
                'url': 'https://github.com/%s/releases/download/v%s/UVSpeed.py' % (self.repo, info['version'])}

    def download(self, release):
        data = self.read(release['url'])
        if hashlib.sha256(data).hexdigest() != release['sha256']:
            raise ValueError('SHA-256 does not match')
        if ("\nVERSION = '%s'" % release['version']).encode() not in data:
            raise ValueError('the file is not version ' + release['version'])
        compile(data, 'UVSpeed.py', 'exec')
        return data

    def run(self, work, done, failed):
        def body():
            try:
                call, value = done, work()
            except Exception as exc:
                call, value = failed, str(exc) or type(exc).__name__
            if not self.closed:
                utils.executeDeferred(lambda: self.closed or call(value))
        threading.Thread(target=body, name='UVSpeed updates', daemon=True).start()

    def tick(self):
        self.timer.start(self.period)
        if self.box is not None:
            return
        if self.release is not None:
            self.offer(self.release)
        else:
            self.run(self.fetch, self.offer,
                     lambda text: om.MGlobal.displayInfo('UVSpeed update check: ' + text))

    def offer(self, release):
        self.release = None
        if self.key(release['version']) <= self.seen:
            return
        if (QApplication.mouseButtons() != B.NoButton or QApplication.activeModalWidget() is not None or
                QApplication.activePopupWidget() is not None):
            self.release = release  # Never interrupt a drag or a dialog.
            self.timer.start(3000)
            return
        install = self.show('Доступна версия %s (установлена %s).\n\n%s' % (
            release['version'], VERSION, release['notes']), 'Скачать и установить', 'Позже')

        def answered(*_):
            accepted = self.box.clickedButton() is install
            self.dismiss()
            if accepted:
                self.run(lambda: self.download(release), lambda data: self.install(release, data), self.failed)
            else:
                self.seen = self.key(release['version'])
        self.box.finished.connect(answered)

    def replace(self, path, version, data):
        """Install data unless the file is as new already. Returns the version it had."""
        import msvcrt
        # Every Maya session updates the same file. Closing the lock file, or a crash, frees the lock.
        with open(path + '.lock', 'ab') as lock:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except PermissionError:
                raise RuntimeError('UVSpeed сейчас обновляет другой сеанс Maya. '
                                   'Обновление будет предложено снова.') from None
            with open(path, 'rb') as stream:
                old = stream.read()
            found = re.search(rb"^VERSION = '(\d+\.\d+\.\d+)'", old, re.MULTILINE)
            if not found:
                raise ValueError('не удалось определить версию файла ' + path)
            installed = found[1].decode()
            if self.key(installed) >= self.key(version):
                return installed
            made = []
            try:
                for content, target in ((old, path + '.bak'), (data, path)):
                    handle, name = tempfile.mkstemp('.new', os.path.basename(path) + '.', os.path.dirname(path))
                    made.append((name, target))
                    with os.fdopen(handle, 'wb') as stream:
                        stream.write(content)
                for name, target in made:
                    os.replace(name, target)
            finally:
                for name, _ in made:
                    if os.path.exists(name):
                        os.remove(name)
            return installed

    def install(self, release, data):
        version = release['version']
        try:
            old = self.replace(cmds.pluginInfo('UVSpeed', q=True, path=True), version, data)
        except Exception as exc:
            self.failed(str(exc))
            return
        if self.key(old) < self.key(version):
            text = 'Версия %s установлена.' % version
        else:
            version, text = old, 'На диске уже есть версия %s.' % old
        self.seen = self.key(version)
        self.show(text + ' Она заработает после перезапуска Maya.', 'OK')
        self.box.finished.connect(self.dismiss)

    def failed(self, text):
        om.MGlobal.displayWarning('UVSpeed update: ' + text)
        self.show('Обновление не установлено:\n' + text, 'OK')
        self.box.finished.connect(self.dismiss)

    def show(self, text, *buttons):
        """Modeless: the scene stays usable. Returns the first button."""
        self.dismiss()
        main = next((w for w in QApplication.topLevelWidgets() if w.objectName() == 'MayaWindow'), None)
        self.box = QMessageBox(main)
        self.box.setWindowTitle('UVSpeed')
        self.box.setWindowModality(Qt.WindowModality.NonModal)
        self.box.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.box.setTextFormat(Qt.TextFormat.PlainText)
        self.box.setText(text)
        added = [self.box.addButton(b, QMessageBox.ButtonRole.AcceptRole if i == 0 else
                                    QMessageBox.ButtonRole.RejectRole) for i, b in enumerate(buttons)]
        self.box.show()
        return added[0]

    def dismiss(self, *_):
        box, self.box = self.box, None
        if box is not None and shiboken6.isValid(box):
            box.hide()
            box.deleteLater()

    def close(self):
        self.closed = True
        self.timer.stop()
        self.dismiss()


class Views:
    def __init__(self):
        self.filters = {}
        self.popup = UVPopup()
        self.index_cache = UVIndexCache()
        self.stats = ShellStats(self.index_cache)
        self.moves = ToolkitMove()
        self.tree_key = TreeSelectionKey()
        self.set_menu = UVSetMenu()
        self.updates = Updates()
        self.mover = ShellMove(self.index_cache)
        self.move_checked = False
        self.scan = QTimer()
        self.scan.timeout.connect(self.attach)
        # Maya can recreate the UV panel without a Qt focus change.
        self.scan.start(750)
        self.attach()

    def attach(self):
        if QApplication.closingDown() or QApplication.activeModalWidget() is not None:
            return
        # This timer also installs menus and refreshes stats. Never do that
        # in the middle of an Alt drag, including the first one in a new panel.
        if any(f.uv and shiboken6.isValid(w) and (f.gpu.active or f.gpu_move.active or f.marquee.press is not None) for w,f in self.filters.items()):
            return
        for w in list(self.filters):
            if not shiboken6.isValid(w):
                self.filters.pop(w).close()
            elif self.filters[w].gpu:
                self.filters[w].gpu.check_camera()
                if self.filters[w].gpu_move:
                    self.filters[w].gpu_move.attach_menu()
                    self.filters[w].gpu_move.look.update()
                    self.filters[w].release_draw.watch()
                    self.filters[w].multi.schedule()
                    self.filters[w].gpu.schedule()
        visible = set(cmds.getPanel(visiblePanels=True) or ())
        uvs = visible.intersection(cmds.getPanel(sty='polyTexturePlacementPanel') or ())
        models = visible.intersection(cmds.getPanel(type='modelPanel') or ())
        if uvs:
            try:
                self.popup.install()
            except Exception as exc:
                self.popup.checked = True
                om.MGlobal.displayWarning('UVSpeed popup: ' + str(exc))
            self.stats.install()
            if not self.move_checked or self.moves.replaced_by_maya():
                self.move_checked = True
                try:
                    self.moves.install()
                except Exception as exc:
                    om.MGlobal.displayWarning('UVSpeed nudge: ' + str(exc))
            try:
                self.tree_key.install()
                self.set_menu.install()
            except Exception as exc:
                om.MGlobal.displayWarning('UVSpeed UV Toolkit selection: ' + str(exc))
        elif self.stats.handle is not None:
            self.stats.clear()
        active = {w.parentWidget().objectName() for w in self.filters
                  if w.isVisible() and w.parentWidget() is not None}
        needed = (models | uvs) - active
        if not needed:
            return
        # Closing and reopening can leave two controls with the same Maya name.
        for window in QApplication.topLevelWidgets():
            if not window.isVisible():
                continue
            for panel in needed:
                # By name: ShellShifter may hold the panel's stack as a plain QWidget wrapper,
                # and findChildren(QStackedWidget) skips it then.
                for stack in window.findChildren(QWidget, panel):
                    for w in stack.children():
                        if (w.isWidgetType() and w.isVisible() and w not in self.filters and
                                w.metaObject().className() in ('QmayaGLWidget','QmayaDXWidget')):
                            self.filters[w] = ViewInput(w, panel in uvs, panel, self.mover)

    def close(self):
        self.release()
        self.popup.close()
        self.stats.close()
        self.moves.close()
        self.tree_key.close()
        self.set_menu.close()

    def release(self):
        self.updates.close()
        self.mover.close()
        self.index_cache.clear()
        self.scan.stop()
        for w, f in self.filters.items():
            f.close()
            if shiboken6.isValid(w):
                w.removeEventFilter(f)
        self.filters.clear()


def _exiting(*_):
    """Maya 2027 crashes in shiboken6 at exit while wrappers of its windows are alive."""
    # Only the Qt part of close(): the rest ends with the process.
    if _instance is not None:
        _instance.release()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        gc.collect()


class SetsMenuIdle(om.MPxCommand):
    """Can the rebuild of the UV Sets menu wait? Maya rebuilds it after every selection change,
    up to 100 submenus and 6000 Qt events, and once more from scratch when the menu opens."""
    command = 'viewFlowSetsMenuIdle'

    @staticmethod
    def idle(menu, prefix):
        from maya import OpenMayaUI as omui
        items = cmds.menu(menu,q=True,itemArray=True)
        if items and not items[-1].startswith(prefix+'UVSet'):
            return False  # The menu is opening: its fixed items are in place, the UV sets come last.
        widget = shiboken6.wrapInstance(int(omui.MQtUtil.findControl(menu)),QMenu)
        return not widget.isVisible() and not widget.isTearOffMenuVisible()

    def doIt(self, args):
        idle = False
        try:
            idle = self.idle(args.asString(0),args.asString(1))
        except Exception:
            pass
        self.setResult([int(idle)])


class UVSetMenu(TreeSelectionKey):
    """Preserve first occurrences, 100 menu entries and the overflow marker. Leave a closed menu alone."""
    proc = 'textureWindowUpdateUVSets'
    digest = '54ae47388b38ca32d95d4c859d4a7a23fdf66111e9be5d248d5c17638ceddce5'
    old = '$selectObj = stringArrayRemoveDuplicates( $selectObj );'
    new = """if (size($selectObj) > 101) {
        string $uvsLimited[];
        for ($uvsName in $selectObj) {
            if (!stringArrayContains($uvsName, $uvsLimited)) {
                $uvsLimited[size($uvsLimited)] = $uvsName;
                if (size($uvsLimited) > 100) break;
            }
        }
        $selectObj = $uvsLimited;
    } else { """ + old + " }"
    place = 'setParent -menu $parent;'
    idle = """if ($menuBar == 1 && `exists "viewFlowSetsMenuIdle"` && !textureWindowToggleAutoLoadTextures(0)) {
        int $vfIdle[] = `viewFlowSetsMenuIdle $parent $prefix`;
        if ($vfIdle[0]) return;
    }
    """

    def install(self):
        from pathlib import Path
        from maya import mel
        if self.installed() or option('uvSpeedDisableSetMenu'):
            return
        self.original = None
        path = Path(os.environ['MAYA_LOCATION']) / 'scripts/others/texturePanelMenus.mel'
        source = mel.eval('whatIs "' + self.proc + '"')
        if (not source.replace(chr(92), '/').lower().endswith(path.as_posix().lower())
                and source != getattr(mel, '_uvspeed_restored_sets', None)):
            return
        data = path.read_text(encoding='utf-8')
        start = data.find('global proc textureWindowUpdateUVSets(')
        end = data.find('global proc textureWindowBuildUVSetsMenu(')
        body = data[start:end].strip()
        if (hashlib.sha256(body.encode()).hexdigest() != self.digest or body.count(self.old) != 1
                or body.count(self.place) != 1):
            return
        mel.eval(body.replace(self.old, self.new).replace(self.place, self.idle + self.place))
        self.marker = mel.eval('whatIs "' + self.proc + '"')
        self.original = body

    def close(self):
        from maya import mel
        if self.installed():
            mel.eval(self.original)
            mel._uvspeed_restored_sets = mel.eval('whatIs "' + self.proc + '"')
        self.original = None


class NativeTextureLookup(om.MPxCommand):
    """Avoid one unsuccessful MEL script path scan per Phong assignment.
    An empty result tells Maya to use its built-in texture traversal. Maya 2025 does not look for scripts.
    """
    registered = False
    name = 'UVphongGetTextures'

    @classmethod
    def install(cls, plugin):
        from maya import mel
        if (cmds.about(majorVersion=True) in ('2026', '2027') and not option('uvSpeedDisableTextureLookup')
                and not mel.eval('exists ' + cls.name + ';')):
            plugin.registerCommand(cls.name, cls)
            cls.registered = True

    def doIt(self, args):
        self.clearResult()

def initializePlugin(obj):
    global _instance, _exit_callback
    plugin = om.MFnPlugin(obj, 'Maya Upgrade', VERSION, 'Any')
    if not cmds.about(batch=True):
        plugin.registerCommand(ShellCountCommand.command, ShellCountCommand)
        plugin.registerCommand(NudgeGate.name, NudgeGate)
        plugin.registerCommand(PopupMeshes.command, PopupMeshes)
        plugin.registerCommand(SetsMenuIdle.command, SetsMenuIdle)
        try:
            NativeTextureLookup.install(plugin)
        except Exception as exc:
            om.MGlobal.displayWarning('UVSpeed texture lookup: ' + str(exc))
        _instance = Views()
        _exit_callback = om.MSceneMessage.addCallback(om.MSceneMessage.kMayaExiting, _exiting)


def uninitializePlugin(obj):
    global _instance
    if _instance is not None:
        om.MMessage.removeCallback(_exit_callback)
        _instance.close()
        _instance = None
        if NativeTextureLookup.registered:
            om.MFnPlugin(obj).deregisterCommand(NativeTextureLookup.name)
            NativeTextureLookup.registered = False
        om.MFnPlugin(obj).deregisterCommand(SetsMenuIdle.command)
        om.MFnPlugin(obj).deregisterCommand(PopupMeshes.command)
        om.MFnPlugin(obj).deregisterCommand(NudgeGate.name)
        om.MFnPlugin(obj).deregisterCommand(ShellCountCommand.command)
