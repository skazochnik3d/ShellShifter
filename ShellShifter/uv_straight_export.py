"""Keep the display colors, the checker and the Done marks out of FBX files.

The display is taken off when an FBX export begins and returns when Maya is idle again.
Nothing is recorded for Undo, and no node that older Undo steps know is deleted.
"""
import maya.cmds as cmds
import maya.api.OpenMaya as om

# FBXExport, used by Game Exporter and scripts, has no scene event. The FBX plug-in runs this command
# before it reads the scene, both for FBXExport and for File > Export.
EXPORT_BEGINS = 'file "-constructionHistory" 1'
PREFIX = 'uvStraight'
_callbacks = globals().get('_callbacks', [])
_restore = globals().get('_restore', [])  # Steps that return the display, in the order they were taken.


def start():
    if _callbacks:
        return
    _callbacks.append(om.MCommandMessage.addCommandCallback(_command))
    for event in (om.MSceneMessage.kBeforeSave, om.MSceneMessage.kBeforeNew, om.MSceneMessage.kBeforeOpen):
        _callbacks.append(om.MSceneMessage.addCallback(event, show))


def stop():
    show()
    while _callbacks:
        om.MMessage.removeCallback(_callbacks.pop())


def _command(text, *unused):
    if not _restore and text.startswith(EXPORT_BEGINS):
        hide()
        _later()


def _later():
    cmds.evalDeferred(show, lowestPriority=True)


def hide():
    from uv_straight_native import _no_undo
    if _restore:
        return
    with _no_undo():
        for take in (_take_checkers, _take_marks, _take_colors):
            try:
                take()
            except Exception as error:  # Maya drops errors raised inside a callback.
                cmds.warning('ShellShifter: the display may get into the FBX file: ' + str(error))


def show(*unused):
    from uv_straight_native import _no_undo
    if not _restore:
        return
    with _no_undo():
        while _restore:
            function, arguments = _restore.pop()
            try:
                function(*arguments)
            except Exception as error:  # Maya drops errors raised inside a callback.
                cmds.warning('ShellShifter: cannot return the display after the FBX export: ' + str(error))


def _take_checkers():
    """Checker and texture preview groups show the original material.

    Only connections change: an attribute added to a group without Undo makes Maya 2027 crash on a later Redo.
    """
    from uv_straight_checker import ORIGINAL
    for group in cmds.ls(type='shadingEngine') or []:
        if not cmds.attributeQuery(ORIGINAL, node=group, exists=True):
            continue
        original = cmds.listConnections(group + '.' + ORIGINAL, source=True, destination=False) or []
        for slot in ('surfaceShader', 'volumeShader', 'displacementShader') if original else ():
            target = group + '.' + slot
            shown = cmds.connectionInfo(target, sourceFromDestination=True)
            source = cmds.connectionInfo(original[0] + '.' + slot, sourceFromDestination=True)
            if source != shown:
                _restore.append((_connect, (shown, target)))
                _connect(source, target)


def _connect(source, target):
    current = cmds.connectionInfo(target, sourceFromDestination=True)
    if source and source != current:
        cmds.connectAttr(source, target, force=True)
    elif current and not source:
        cmds.disconnectAttr(current, target)


def _take_marks():
    """The FBX plug-in writes the storable attributes of transforms as user properties."""
    for node in cmds.ls('*.uvStraightDoneDisplayBackup', objectsOnly=True, long=True, recursive=True) or []:
        selection = om.MSelectionList()
        selection.add(node)
        attribute = om.MFnAttribute(om.MFnDependencyNode(selection.getDependNode(0)).attribute('uvStraightDoneDisplayBackup'))
        attribute.storable = False
        _restore.append((setattr, (attribute, 'storable', True)))


def _take_colors():
    nodes = om.MItDependencyNodes(om.MFn.kMesh)
    while not nodes.isDone():
        path = om.MDagPath.getAPathTo(nodes.thisNode())
        nodes.next()
        mesh = om.MFnMesh(path)
        names = [name for name in mesh.getColorSetNames() if name.startswith(PREFIX)] if mesh.numColorSets else []
        if not names:
            continue
        inlet = path.fullPathName() + '.inMesh'
        source = cmds.connectionInfo(inlet, sourceFromDestination=True)
        if source:
            _bypass(inlet, source, names)
        else:
            colors = [(name, mesh.isColorClamped(name), mesh.getColorRepresentation(name), mesh.getFaceVertexColors(name))
                      for name in names]
            _restore.append((_paint, (path, mesh.currentColorSetName(), colors)))
            for name in names:
                mesh.deleteColorSet(name)


def _bypass(inlet, source, names):
    """A mesh with history gets the sets removed by nodes of our own between the history and the shape."""
    removers = []
    _restore.append((_reconnect, (source, inlet, removers)))
    plug = source
    for name in names:
        remover = cmds.createNode('deleteColorSet', skipSelect=True)
        removers.append(remover)
        cmds.setAttr(remover + '.colorSetName', name, type='string')
        cmds.connectAttr(plug, remover + '.inputGeometry')
        plug = remover + '.outputGeometry'
    cmds.connectAttr(plug, inlet, force=True)


def _reconnect(source, inlet, removers):
    _connect(source, inlet)
    cmds.delete(removers)


def _paint(path, current, colors):
    mesh = om.MFnMesh(path)
    counts, corners = mesh.getVertices()
    faces = [face for face, count in enumerate(counts) for _ in range(count)]
    for name, clamped, representation, values in colors:
        mesh.createColorSet(name, clamped, representation)
        mesh.setCurrentColorSetName(name)
        painted = [i for i, color in enumerate(values) if color.a >= 0]  # The other corners have no color.
        if painted:
            mesh.setFaceVertexColors([values[i] for i in painted], [faces[i] for i in painted],
                                     [corners[i] for i in painted])
    mesh.setCurrentColorSetName(current)
