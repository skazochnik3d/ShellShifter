"""Runtime-only VP2 provider; never evaluates or edits the source meshes."""
import maya.api.OpenMaya as om
import maya.api.OpenMayaUI as omui
import maya.api.OpenMayaRender as omr
import uv_straight_live_draw_state as state

TYPE_NAME = state.TYPE_NAME
TYPE_ID = om.MTypeId(0x0007A5D2)
DRAW_CLASSIFICATION = 'drawdb/geometry/' + TYPE_NAME
DRAW_REGISTRANT = 'ShellShifterLivePreviewDraw'


def maya_useNewAPI():
    pass


class LivePreviewShape(omui.MPxLocatorNode):
    def excludeAsLocator(self):
        return False

    def postConstructor(self):
        om.MFnDependencyNode(self.thisMObject()).setDoNotWrite(True)

    def isBounded(self):
        return False


class ViewportData(om.MUserData):
    def __init__(self):
        super().__init__(False)
        self.source = None
        self.meshes = []


class ViewportDrawOverride(omr.MPxDrawOverride):
    def __init__(self, obj):
        super().__init__(obj, None, True)

    @staticmethod
    def creator(obj):
        return ViewportDrawOverride(obj)

    def supportedDrawAPIs(self):
        return omr.MRenderer.kAllDevices

    def isBounded(self, obj_path, camera_path):
        return False

    def hasUIDrawables(self):
        return True

    def prepareForDraw(self, obj_path, camera_path, frame_context, old_data):
        state.VIEWPORT_PREPARE_COUNT += 1
        data = old_data if isinstance(old_data, ViewportData) else ViewportData()
        source = state.VIEWPORT_PAYLOAD
        if source is not None:
            kind, panel = frame_context.renderingDestination()
            source = source.by_panel.get(panel, source) if kind == omr.MFrameContext.k3dViewport else None
        if data.source is source:
            return data
        data.source = source
        data.meshes = [] if source is None else list(source.meshes)
        return data

    def addUIDrawables(self, obj_path, draw_manager, frame_context, data):
        state.VIEWPORT_CALLBACK_COUNT += 1
        if not isinstance(data, ViewportData) or not data.meshes:
            return
        try:
            draw_manager.beginDrawable(omr.MUIDrawManager.kNonSelectable)
            try:
                # The layer lies on the shaded mesh; far from the camera the depth buffer cannot
                # separate them and the mesh shows through in stripes. 80 removed them in
                # changes/20261218-texel-live (1 to 40 did not); it also covers the wireframe.
                draw_manager.setDepthPriority(80)
                # Lit like the shaded mesh, so the form stays readable under the colors.
                draw_manager.setPaintStyle(omr.MUIDrawManager.kShaded)
                for mesh in data.meshes:
                    for part in mesh.parts:
                        if part.colors is None:
                            draw_manager.setColor(om.MColor(part.rgba))
                            draw_manager.mesh(omr.MUIDrawManager.kTriangles, part.points, normal=part.normals,
                                              index=part.index)
                        else:
                            draw_manager.mesh(omr.MUIDrawManager.kTriangles, part.points, normal=part.normals,
                                              color=part.colors, index=part.index)
                if getattr(state, 'VIEWPORT_WIREFRAME', False):
                    # Maya's wireframe lies under this layer: draw the colored faces' edges on top.
                    draw_manager.setDepthPriority(85)
                    draw_manager.setPaintStyle(omr.MUIDrawManager.kFlat)
                    draw_manager.setColor(om.MColor((0., 0., 0., .45)))
                    draw_manager.setLineWidth(1.)
                    for mesh in data.meshes:
                        if getattr(mesh, 'edges', None) is not None:
                            draw_manager.mesh(omr.MUIDrawManager.kLines, mesh.edges)
                state.VIEWPORT_DRAW_COUNT += 1
                state.VIEWPORT_DRAW_ERROR = ''
            finally:
                draw_manager.endDrawable()
        except Exception as error:
            state.VIEWPORT_DRAW_ERROR = '{}: {}'.format(type(error).__name__, error)


def initializePlugin(obj):
    plugin = om.MFnPlugin(obj, 'ShellShifter', '1.4.265.2', 'Any')
    plugin.registerNode(TYPE_NAME, TYPE_ID, LivePreviewShape, lambda: None,
                        om.MPxNode.kLocatorNode, DRAW_CLASSIFICATION)
    omr.MDrawRegistry.registerDrawOverrideCreator(DRAW_CLASSIFICATION, DRAW_REGISTRANT,
                                                 ViewportDrawOverride.creator)
    state.PLUGIN_LOADED = True


def uninitializePlugin(obj):
    omr.MDrawRegistry.deregisterDrawOverrideCreator(DRAW_CLASSIFICATION, DRAW_REGISTRANT)
    om.MFnPlugin(obj).deregisterNode(TYPE_ID)
    state.VIEWPORT_PAYLOAD = None
    state.PLUGIN_LOADED = False
