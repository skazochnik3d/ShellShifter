"""Shared surface colors for completion, checker and distortion composition."""
DONE_COLOR = (.18, .85, .3, 1.)
DONE_TINT_WEIGHT = .28
DISTORTION_NEUTRAL = (.5, .5, .5, 1.)
FINISHED_DISPLAY_NODE = ':shellShifterUnwrapDisplay'
FINISHED_DISPLAY_ATTR = 'finishedVisible'
FINISHED_DISPLAY_PLUG = FINISHED_DISPLAY_NODE + '.' + FINISHED_DISPLAY_ATTR
ORIGINALS_DISPLAY_ATTR = 'originalsVisible'
ORIGINALS_DISPLAY_PLUG = FINISHED_DISPLAY_NODE + '.' + ORIGINALS_DISPLAY_ATTR
CHECKER_DISPLAY_ATTR = 'checkerVisible'
CHECKER_DISPLAY_PLUG = FINISHED_DISPLAY_NODE + '.' + CHECKER_DISPLAY_ATTR


def finished_visible():
    """Older scenes display their saved completion marks by default."""
    import maya.cmds as cmds
    return not cmds.objExists(FINISHED_DISPLAY_PLUG) or bool(cmds.getAttr(FINISHED_DISPLAY_PLUG))


def originals_visible():
    import maya.cmds as cmds
    return not cmds.objExists(ORIGINALS_DISPLAY_PLUG) or bool(cmds.getAttr(ORIGINALS_DISPLAY_PLUG))


def set_display_flag(attr, value):
    """Store a display switch in the scene, so that Undo returns it together with the colors."""
    import maya.cmds as cmds
    node, attrs = FINISHED_DISPLAY_NODE, (FINISHED_DISPLAY_ATTR, ORIGINALS_DISPLAY_ATTR, CHECKER_DISPLAY_ATTR)
    if not cmds.objExists(node):
        cmds.createNode('network', name=node, skipSelect=True)
    elif not any(cmds.attributeQuery(name, node=node, exists=True) for name in attrs):
        raise ValueError('The ShellShifter display settings name is already in use.')
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, attributeType='bool', defaultValue=True, hidden=True)
    cmds.setAttr(node + '.' + attr, value)


def completion_tint(rgba):
    """Blend a green completion wash without losing red/blue distortion contrast."""
    return tuple(value*(1.-DONE_TINT_WEIGHT) + green*DONE_TINT_WEIGHT
                 for value, green in zip(rgba[:3], DONE_COLOR[:3])) + (rgba[3],)


def done_surface(checker):
    # Modulate2X multiplies the checker by twice the CPV color. Start from
    # neutral .5 so the green wash preserves its dark/light square contrast.
    # Plain fills use the same muted wash; pure DONE_COLOR read as too loud.
    return completion_tint(DISTORTION_NEUTRAL)
