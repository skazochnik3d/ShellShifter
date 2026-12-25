"""Collapsible UV group editors and a shared transient color display."""
from html import escape
from PySide2 import QtCore,QtGui,QtWidgets
from uv_straight_qt5 import signals_blocked
import maya.cmds as cmds
import uv_straight_groups as model
import uv_straight_language as language

_display=globals().get('_display')
_tiles=globals().get('_tiles')
KEEP_TEXEL_OPTION = 'shellShifterKeepTexelGroups'
LIST_HEIGHT_OPTION='shellShifterGroupListHeight_'


def keep_texel_enabled():
    return bool(cmds.optionVar(query=KEEP_TEXEL_OPTION)) if cmds.optionVar(exists=KEEP_TEXEL_OPTION) else False


class GroupDisplay(QtCore.QObject):
    changed=QtCore.Signal(str)

    def __init__(self):
        super().__init__(QtWidgets.QApplication.instance())
        self.kind='';self.signature=None
        self.changes=None;self.callbacks=[];self.state=None;self.context=None
        self.face_payload=[];self.uv_payload=[];self.rebuilds=0;self.publishing=False
        self.timer=QtCore.QTimer(self);self.timer.setInterval(600);self.timer.timeout.connect(self.refresh)

    def show(self,kind):
        if kind==self.kind:self.clear();return
        from uv_straight_texel_ui import display
        display().clear()
        from uv_straight_changes import ChangeTracker
        self.remove_callbacks()
        if self.changes is not None:self.changes.stop()
        self.changes=ChangeTracker()
        self.state=self.context=None
        self.kind=kind;self.signature=None;self.refresh();self.timer.start();self.changed.emit(kind)

    def clear(self):
        import uv_straight_native as native
        self.kind='';self.signature=None;self.timer.stop()
        if self.changes is not None:self.changes.stop();self.changes=None
        self.remove_callbacks()
        self.state=self.context=None;self.face_payload=[];self.uv_payload=[]
        native.clear_group_colors();self.changed.emit('')

    def remove_callbacks(self):
        import maya.api.OpenMaya as om
        for callback in self.callbacks:
            try:om.MMessage.removeCallback(callback)
            except RuntimeError:pass
        self.callbacks=[]

    def watch_visibility(self,meshes):
        import maya.api.OpenMaya as om
        self.remove_callbacks();seen=set()
        def changed(message,plug,other,unused=None):
            if self.publishing or self.changes is None:return
            if plug.partialName(useLongNames=True).startswith(('visibility','lodVisibility','override',
                    'displayFacesWithGroupId','instObjGroups','invisibleFaces','intermediateObject')):
                self.changes.invalidate()
        def renamed(*unused):
            if self.changes is not None:self.changes.invalidate()
        for mesh in meshes:
            path=om.MDagPath(mesh.path)
            while path.length():
                node=path.node();key=om.MObjectHandle(node).hashCode()
                if key not in seen:
                    seen.add(key)
                    self.callbacks.append(om.MNodeMessage.addAttributeChangedCallback(node,changed))
                    self.callbacks.append(om.MNodeMessage.addNameChangedCallback(node,renamed))
                path.pop()

    def publish(self):
        import uv_straight_native as native
        self.publishing=True
        if self.changes is not None:self.changes.previewing=True
        try:native.set_group_colors(self.face_payload,self.uv_payload)
        finally:
            if self.changes is not None:self.changes.previewing=False
            self.publishing=False

    def refresh(self):
        if not self.kind:return
        if QtWidgets.QApplication.mouseButtons()!=QtCore.Qt.NoButton:return
        import uv_straight_native as native
        if cmds.about(batch=True):return
        if native.uv_edit_busy():return
        manager=native._manager
        if manager is not None and manager.viewport_override_owner not in (None,'uv_groups'):
            self.clear();return
        try:
            from uv_straight_pack import _uv_face_group_mode
            context=_uv_face_group_mode();state=model.fingerprint()
            if self.changes is not None and self.changes.history_settling():return
            dirty=(self.changes is None or self.changes.dirty or
                   any(not handle.isValid() or not handle.isAlive() for handle,callbacks in self.changes.nodes.values()))
            if not dirty and state==self.state and context==self.context:
                # Camera motion uses the cached UV polygons. No topology/UV reads while idle.
                if manager is not None and manager.viewport_override_owner is None:self.publish()
                return
            saved=model.snapshot(state);meshes=[];seen=set();watched={};topologies={}
            from types import SimpleNamespace
            from uv_straight_texel_ui import DensityMesh
            for group in saved:
                if group['kind']!=self.kind:continue
                for path,member in model.paths(group,topologies):
                    watched[path.fullPathName()]=SimpleNamespace(name=path.fullPathName(),path=path)
                    if not path.isVisible():continue
                    mesh=DensityMesh(path);key=(mesh.fn.uuid().asString(),mesh.uv_set)
                    if mesh.uv_set!=member['uv_set'] or key in seen:continue
                    meshes.append(mesh);seen.add(key)
            resolved=model.resolve(meshes,strict=False)
            from uv_straight_qt_native import selected_mesh_shapes
            from uv_straight_pack import _visible_faces,_uv_face_group_mode
            face_group=_uv_face_group_mode()
            selected=set(selected_mesh_shapes());face_colors=[];uv_colors=[]
            signature=[self.kind,state]
            for mesh in meshes:
                visible=_visible_faces(mesh.path,False,include_groups=False)
                uv_visible=_visible_faces(mesh.path,face_group) if mesh.name in selected else set()
                counts,assigned=mesh.fn.getAssignedUVs(mesh.uv_set);offset=0
                signature.append((mesh.name,mesh.uv_set,tuple(mesh.points.items()),tuple(counts),tuple(assigned),
                                  tuple(sorted(visible)),tuple(sorted(uv_visible))))
                for face,count in enumerate(counts):
                    ids=assigned[offset:offset+count];offset+=count
                    if not ids or face not in visible:continue
                    group=resolved[id(mesh)][self.kind].get(int(mesh.shell_ids[ids[0]]))
                    if group is None:continue
                    rgb=tuple(group['color']);face_colors.append((mesh.name,face,rgb+(1.,)))
                    if face in uv_visible:
                        uv_colors.append((rgb+(.48,),tuple(mesh.points[i] for i in ids)))
            self.rebuilds+=1
            if self.changes is not None:self.changes.watch(list(watched.values()))
            self.watch_visibility(list(watched.values()))
            if signature!=self.signature or (manager is not None and manager.viewport_override_owner is None):
                self.face_payload=face_colors;self.uv_payload=uv_colors;self.publish()
                self.signature=signature
            self.state=state;self.context=context
            if self.changes is not None:self.changes.clean()
        except (ValueError,RuntimeError):
            # Scene replacement may invalidate DAG paths between timer turns.
            self.clear()


def display():
    global _display
    if _display is None:_display=GroupDisplay()
    return _display


def stop_display():
    global _display,_tiles
    if _tiles is not None:
        _tiles.set_on(False);_tiles.deleteLater();_tiles=None
    if _display is not None:
        _display.clear();_display.deleteLater();_display=None


class GroupTiles(QtCore.QObject):
    """Texel Group squares. A shell dragged into a square joins that group; the name strip moves the square."""
    changed=QtCore.Signal(bool)

    def __init__(self):
        super().__init__(QtWidgets.QApplication.instance())
        self.on=False;self.state=None;self.payload=[];self.changes=None;self.gesture=None;self.carry=None;self.error='';self.pointer=None;self.picked=False
        self.timer=QtCore.QTimer(self);self.timer.setInterval(600);self.timer.timeout.connect(self.refresh)
        self.drag=QtCore.QTimer(self);self.drag.setInterval(33);self.drag.timeout.connect(self.track)

    def set_on(self,on):
        import uv_straight_native as native
        if on==self.on:return
        if self.gesture is not None:self.finish()
        self.carry=None;self.show_carry(None)
        self.on=on
        if on:
            from uv_straight_changes import ChangeTracker
            self.changes=ChangeTracker();self.state=None
            if not cmds.about(batch=True) and not native._find_editors():
                import maya.mel as mel
                mel.eval('texturePanelShow()')
            self.timer.start();self.refresh()
        else:
            self.timer.stop();self.changes.stop();self.changes=None;self.payload=[]
            native.set_group_tiles([])
        self.changed.emit(on)

    def refresh(self):
        import uv_straight_native as native
        if not self.on or self.gesture is not None or self.carry is not None or native.uv_edit_busy():return
        settling=self.changes.history_settling();self.timer.setInterval(100 if settling else 600)
        if settling:
            # Undo may have moved a square: hide the old places until they are read again.
            if native._manager is not None:native._manager.group_tiles=[]
            return
        if QtWidgets.QApplication.mouseButtons()!=QtCore.Qt.NoButton:return
        try:
            state=model.fingerprint()
            if (state!=self.state or self.changes.dirty or
                    any(not handle.isValid() or not handle.isAlive() for handle,callbacks in self.changes.nodes.values())):
                self.payload=self.build(model.snapshot(state));self.state=state;self.changes.clean()
            if not cmds.about(batch=True):native.set_group_tiles(self.payload,self.input)
            self.error=''
        except (ValueError,RuntimeError) as error:
            # Scene replacement may invalidate DAG paths between timer turns; the next turn retries.
            self.state=None
            if str(error)!=self.error:self.error=str(error);cmds.warning('ShellShifter Group Tiles: '+self.error)

    def build(self,groups):
        from uv_straight_texel_ui import DensityMesh
        slots=model.tile_slots(groups);meshes={};shells={};result=[];topologies={}
        for group in groups:
            if group['kind']!='texel':continue
            count=0
            for path,member in model.paths(group,topologies):
                name=path.fullPathName()
                if name not in meshes:
                    meshes[name]=DensityMesh(path);shells[name]=list(model.face_shells(meshes[name]).values())
                if meshes[name].uv_set==member['uv_set']:
                    faces=set(member['faces']);count+=sum(shell<=faces for shell in shells[name])
            if group.get('visible',True):
                density='{:,.4f}'.format(group['density']).rstrip('0').rstrip('.')
                result.append((group['id'],model.tile_cell(slots[group['id']]),tuple(group['color']),group['name'],density,count))
        self.changes.watch(list(meshes.values()))
        return result

    def input(self,layer,event):
        """UV Editor mouse events; True keeps the event from the Maya tool."""
        kind=event.type();E=QtCore.QEvent
        if kind in (E.MouseMove,E.MouseButtonPress,E.MouseButtonRelease):self.pointer=(layer,event.pos())
        if kind in (E.MouseButtonPress,E.MouseButtonDblClick):self.picked=False
        elif kind==E.MouseButtonRelease and self.picked:
            # Maya never saw this double-click, so it must not see its release.
            self.picked=False;return True
        if self.carry is not None:
            if kind==E.MouseMove:self.carry_to(event.pos())
            elif kind==E.MouseButtonRelease and event.button()==QtCore.Qt.LeftButton:self.drop()
            return kind in (E.MouseMove,E.MouseButtonPress,E.MouseButtonDblClick,E.MouseButtonRelease)
        if kind==E.Leave:layer.set_hover_tile(None)
        elif kind==E.MouseMove and event.buttons()==QtCore.Qt.NoButton:layer.set_hover_tile(layer.tile_strip(event.pos()))
        elif kind in (E.MouseButtonPress,E.MouseButtonDblClick) and self.ready():
            shift=event.modifiers()==QtCore.Qt.ShiftModifier
            if event.button()==QtCore.Qt.LeftButton and (shift or event.modifiers()==QtCore.Qt.NoModifier):
                group_id=layer.tile_strip(event.pos())
                if group_id is not None:
                    try:
                        if kind==E.MouseButtonDblClick and not shift:self.picked=True;self.pick(group_id)
                        else:self.lift(layer,group_id,event.pos(),shift)
                    except (ValueError,RuntimeError) as error:cmds.warning('ShellShifter Group Tiles: '+str(error))
                    return True
            self.press(event)
        return False

    def ready(self):
        import uv_straight_native as native
        if not self.on or self.gesture is not None or native.uv_edit_busy():return False
        tool=(cmds.currentCtx() or '').lower()
        # H/V segment picking stays compatible: its filter passes empty-space and shell presses
        # and replays a press that turns into a drag, so squares and drops still see them.
        return not ('shellshifter' in tool or 'uvstraight' in tool)

    @staticmethod
    def pick(group_id):
        """Select the group's shells, with the ones in its square that only the next drop will add."""
        from uv_straight_qt_native import selected_mesh_shapes
        visible=[path for path,shown in selected_mesh_shapes(with_paths=True)[1] if shown]
        model.select(group_id,model.strays(group_id,visible))

    def lift(self,layer,group_id,point,everything):
        from uv_straight_deps import np
        import maya.api.OpenMaya as om
        groups=model.snapshot();slots=model.tile_slots(groups)
        if group_id not in slots:return
        ids={group['id'] for group in groups if group['id'] in slots and not group['_reference']} if everything else {group_id};outlines=[]
        colors={group['id']:tuple(group['color']) for group in groups}
        for owner,found in model.tile_shells(groups,ids).items():
            for path,uv_set,uv_ids in found:
                fn=om.MFnMesh(path);counts,assigned=(np.array(a,dtype=int) for a in fn.getAssignedUVs(uv_set))
                counts=counts[counts>0];ends=np.cumsum(counts);following=np.arange(1,len(assigned)+1);following[ends-1]=ends-counts
                edges=np.sort(np.stack((assigned,assigned[following]),axis=1),axis=1)
                edges,uses=np.unique(edges[np.isin(edges[:,0],uv_ids)],axis=0,return_counts=True)
                outlines.append((colors[owner],np.array(fn.getUVs(uv_set),dtype=float).T[edges[uses==1]]))
        self.carry=dict(layer=layer,ids=ids,slots=slots,start=self.uv_point(layer,point),step=(0,0),conflict='',outlines=outlines)
        self.drag.start()

    @staticmethod
    def uv_point(layer,point):
        left,right,bottom,top=layer.uv_bounds
        return left+point.x()*(right-left)/layer.width(),top-point.y()*(top-bottom)/layer.height()

    def carry_to(self,point):
        carry=self.carry;now=self.uv_point(carry['layer'],point)
        offset=now[0]-carry['start'][0],now[1]-carry['start'][1]
        carry['step']=step=round(offset[0]*2),round(offset[1]*2)
        carry['conflict']=model.tile_conflict(carry['slots'],carry['ids'],step)
        self.show_carry((carry['ids'],offset,(step[0]/2,step[1]/2),bool(carry['conflict']),carry['outlines']))

    def show_carry(self,carried):
        import uv_straight_native as native
        if native._manager is not None:
            for layer in native._manager.editors.values():layer.set_carried_tiles(carried)

    def drop(self):
        import uv_straight_native as native
        carry=self.carry;self.carry=None;self.drag.stop()
        try:
            if carry['conflict']=='1001':cmds.warning('ShellShifter Group Tiles: tile 1001 is kept for the layout.')
            elif carry['conflict']:cmds.warning('ShellShifter Group Tiles: this place is taken by '+model.get(carry['conflict'])['name']+'.')
            elif carry['step']!=(0,0):
                with native.uv_edit():model.move_tiles(carry['ids'],carry['step'])
        except (ValueError,RuntimeError) as error:cmds.warning('ShellShifter Group Tiles: '+str(error))
        self.show_carry(None);self.refresh()

    def press(self,event):
        if event.button() not in (QtCore.Qt.LeftButton,QtCore.Qt.MiddleButton) or event.modifiers()&QtCore.Qt.AltModifier:return
        from uv_straight_qt_native import selected_mesh_shapes
        import maya.api.OpenMaya as om
        meshes=[]
        for path,visible in selected_mesh_shapes(with_paths=True)[1]:
            if visible:
                fn=om.MFnMesh(path);uv_set=fn.currentUVSetName();meshes.append((path,uv_set,fn.getUVs(uv_set)))
        if not meshes:return
        # Maya commits the drag inside this chunk, so one Undo restores position and group.
        chunk=cmds.undoInfo(query=True,state=True)
        if chunk:cmds.undoInfo(openChunk=True,chunkName='ShellShifter Group Tiles')
        self.gesture=(meshes,chunk);self.drag.start()

    def drops(self,members=False):
        """Whole shells moved by this drag, all for the square under the pointer, however far they reach.
        Without a pointer (no UV Editor event yet) each shell goes by its own center."""
        from uv_straight_deps import np
        import maya.api.OpenMaya as om
        targets={slot:group_id for group_id,slot in model.tile_slots(model.snapshot()).items()}
        visible={tile[0] for tile in self.payload};result={}
        pointer=targets.get(model.slot_at(*self.uv_point(*self.pointer))) if self.pointer else None
        if self.pointer and pointer not in visible:return result
        for path,uv_set,before in self.gesture[0]:
            if not path.isValid():continue
            fn=om.MFnMesh(path)
            if fn.currentUVSetName()!=uv_set or fn.numUVs(uv_set)!=len(before[0]):continue
            old=np.array(before,dtype=float);new=np.array(fn.getUVs(uv_set),dtype=float)
            still=(np.abs(new-old)<=1e-6).all(axis=0)
            if still.all():continue
            ids,centers=model.shell_centers(fn,uv_set);fixed=set(ids[still].tolist());hits={}
            for shell in set(ids.tolist())-fixed-{-1}:
                group_id=pointer if self.pointer else targets.get(model.slot_at(*centers[shell].tolist()))
                if group_id in visible:hits.setdefault(group_id,set()).add(shell)
            if not hits:continue
            if not members:
                for group_id in hits:result[group_id]=True
                continue
            from types import SimpleNamespace
            faces=model.face_shells(SimpleNamespace(fn=fn,uv_set=uv_set,shell_ids=ids))
            for group_id,shells in hits.items():
                owned=sorted(face for shell in shells for face in faces.get(shell,()))
                if owned:result.setdefault(group_id,[]).append(dict(mesh=fn.uuid().asString(),uv_set=uv_set,topology=model.topology(fn),count=fn.numPolygons,faces=owned))
        return result

    def highlight(self,ids):
        import uv_straight_native as native
        if native._manager is not None:
            for layer in native._manager.editors.values():layer.set_hot_tiles(frozenset(ids))

    def track(self):
        if self.carry is not None:
            # A lost release (another window took the mouse) puts the square back.
            if QtWidgets.QApplication.mouseButtons()==QtCore.Qt.NoButton:self.carry=None;self.drag.stop();self.show_carry(None)
            return
        if QtWidgets.QApplication.mouseButtons()==QtCore.Qt.NoButton:self.finish();return
        clock=QtCore.QElapsedTimer();clock.start()
        try:self.highlight(self.drops())
        except (ValueError,RuntimeError):pass
        # Dense meshes get fewer highlight updates instead of a slow drag.
        self.drag.setInterval(max(33,clock.elapsed()*4))

    def finish(self):
        import uv_straight_native as native
        self.drag.stop();self.drag.setInterval(33)
        try:
            for group_id,members in self.drops(members=True).items():
                held={(m['mesh'],m['uv_set'],m['topology']):set(m['faces']) for m in model.get(group_id)['members']}
                if any(not set(m['faces'])<=held.get((m['mesh'],m['uv_set'],m['topology']),set()) for m in members):
                    model.assign(group_id,members=members,undo=False)
                strays=model.strays(group_id,[path for path,uv_set,before in self.gesture[0]])
                if strays:model.assign(group_id,members=strays,undo=False)
                from uv_straight_pack_ui import PREFIX
                option=lambda key,default:cmds.optionVar(query=PREFIX+key) if cmds.optionVar(exists=PREFIX+key) else default
                fresh={}
                for m in members:fresh.setdefault((m['mesh'],m['uv_set']),set()).update(m['faces'])
                with native.uv_edit():model.pack_tile(group_id,option('Resolution',4096),fresh,bool(option('Keep_Stacks',1)))
        except (ValueError,RuntimeError) as error:cmds.warning('ShellShifter Group Tiles: '+str(error))
        finally:
            chunk=self.gesture[1];self.gesture=None
            if chunk:cmds.undoInfo(closeChunk=True)
            self.highlight(())
        self.refresh()


def tiles():
    global _tiles
    if _tiles is None:_tiles=GroupTiles()
    return _tiles


class TexelDensityField(QtWidgets.QDoubleSpinBox):
    def __init__(self,panel,group_id):
        super().__init__();self.panel=panel;self.group_id=group_id
        self.lineEdit().installEventFilter(self)
    def textFromValue(self,value):
        text=self.locale().toString(value,'f',self.decimals())
        return text.rstrip('0').rstrip(self.locale().decimalPoint()) if self.decimals() else text
    def eventFilter(self,watched,event):
        if watched is self.lineEdit() and event.type()==QtCore.QEvent.ToolTip:
            text=self.panel.density_tooltip(self.group_id);self.setToolTip(text);watched.setToolTip(text)
        return super().eventFilter(watched,event)
    def event(self,event):
        if event.type()==QtCore.QEvent.ToolTip:
            self.setToolTip(self.panel.density_tooltip(self.group_id))
        return super().event(event)


class GroupRow(QtWidgets.QWidget):
    def __init__(self,panel,group):
        super().__init__(panel.list)
        self.panel=panel;self.group_id=group['id'];self.loading=False
        self.setObjectName(panel.kind+'GroupRow')
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos:panel.context_menu(self.group_id,self.mapToGlobal(pos)))
        row=QtWidgets.QHBoxLayout(self);row.setContentsMargins(3,0,3,0);row.setSpacing(4)
        self.eye=QtWidgets.QToolButton();self.eye.setCheckable(True);self.eye.setFixedSize(21,24)
        self.eye.setAutoRaise(True);self.eye.setIconSize(QtCore.QSize(18,18))
        self.eye.setObjectName('groupVisibility')
        self.eye.setStyleSheet('QToolButton { border: 0; padding: 0; background: transparent; }')
        self.eye.setToolTip("Show or hide this group's shells only in the UV Editor. The 3D model remains visible.")
        self.eye.clicked.connect(self.visibility);row.addWidget(self.eye)
        self.label=QtWidgets.QLabel();self.label.setMinimumWidth(0)
        self.label.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Preferred)
        row.addWidget(self.label,1)
        self.add=bar_button(plus_icon(),'Add Selected Shells','Add the selected shells to this group and give them its texel density at the Packing Map Size.' if panel.kind=='texel' else 'Add the selected shells to this group.')
        self.add.setFixedSize(22,24);self.add.setObjectName('groupAdd');row.addWidget(self.add)
        self.add.clicked.connect(lambda *unused:(panel.select_row(self.group_id),panel.edit_members(False)))
        self.swatch=QtWidgets.QPushButton();self.swatch.setFixedSize(18,18)
        self.swatch.setObjectName('groupColor');self.swatch.setToolTip('Change the group color.')
        self.swatch.clicked.connect(lambda:panel.color(self.group_id));row.addWidget(self.swatch)
        if panel.kind=='texel':
            self.editor=TexelDensityField(panel,self.group_id);self.editor.setDecimals(4);self.editor.setRange(.0001,1e9)
            self.editor.setSingleStep(10.)
            self.editor.setObjectName('texelGroupDensity')
            self.editor.setToolTip('Target density in px/unit for both Density modes. Packing fits the layout with a shared scale. Hover to see current density.')
            self.editor.valueChanged.connect(lambda value:self.setting(density=value))
            self.editor.setKeyboardTracking(False)
        else:
            self.editor=QtWidgets.QWidget();modes=QtWidgets.QHBoxLayout(self.editor);modes.setContentsMargins(0,0,0,0);modes.setSpacing(3)
            self.mode_buttons={};self.mode_group=QtWidgets.QButtonGroup(self);self.mode_group.setExclusive(True)
            for mode,title,hint in (
                    ('absolute','A',"Absolute: pack the group's selected visible shells as one unit. Relative positions, rotations and scale remain fixed. The entire group may scale and rotate together."),
                    ('relative','R','Relative: keep shells close together, similar to Cohesion 85%. Shells may move and rotate independently for tighter packing.')):
                button=QtWidgets.QToolButton();button.setText(title);button.setCheckable(True);button.setToolTip(hint)
                button.setObjectName('shellGroup'+title);button.setSizePolicy(QtWidgets.QSizePolicy.Expanding,QtWidgets.QSizePolicy.Expanding)
                button.setStyleSheet('QToolButton {background:#505050;border:0;border-radius:7px;color:#dedede;} QToolButton:checked {background:#ff963b;color:#172027;font-weight:bold;}')
                # Maya 2025 can dispatch clicked() without a checked argument.
                button.clicked.connect(lambda *unused,mode=mode:self.setting(mode=mode))
                self.mode_group.addButton(button);modes.addWidget(button);self.mode_buttons[mode]=button
        self.editor.setFixedSize(76,24);row.addWidget(self.editor)
        self.sync(group)

    def setting(self,**changes):
        if not self.loading:self.panel.update_group(self.group_id,**changes)

    def visibility(self,visible):
        self.panel.update_group(self.group_id,visible=visible)
        from uv_straight_group_visibility import service
        self.panel.run(service().start)

    def sync(self,group):
        self.loading=True
        try:
            from uv_straight_icons import icon
            self.eye.setChecked(group.get('visible',True))
            self.eye.setIcon(icon('eye' if group.get('visible',True) else 'eye_closed'))
            empty=not group['members']
            self.label.setTextFormat(QtCore.Qt.RichText if empty else QtCore.Qt.PlainText)
            self.label.setText(escape(group['name'])+'&nbsp; <span style="color:#a4a4a4">{}</span>'.format(language.message('empty')) if empty else group['name'])
            self.label.setToolTip(group['name']+'\nDouble-click: select the shells. Right-click: group actions.')
            if group['_reference']:self.label.setToolTip('From a referenced scene: read-only here. Double-click: select the shells.')
            for control in (self.eye,self.add,self.swatch,self.editor):control.setEnabled(not group['_reference'])
            self.label.setStyleSheet('color: '+('#e3e3e3' if group.get('visible',True) else '#929292')+';')
            rgb=','.join(str(round(c*255)) for c in group['color'])
            self.swatch.setStyleSheet('QPushButton { background: rgb('+rgb+'); border: 1px solid #b0b0b0; border-radius: 9px; padding: 0; }')
            if self.panel.kind=='texel':self.editor.setValue(group['density'])
            else:
                for mode,button in self.mode_buttons.items():button.setChecked(group.get('mode','relative')==mode)
        finally:self.loading=False

    def mousePressEvent(self,event):
        self.panel.select_row(self.group_id);super().mousePressEvent(event)

    def mouseDoubleClickEvent(self,event):
        if event.button()==QtCore.Qt.LeftButton:
            self.panel.run(lambda:model.select(self.group_id));event.accept();return
        super().mouseDoubleClickEvent(event)


def has_uv_selection():
    selected=cmds.ls(selection=True)
    return bool(selected and cmds.polyListComponentConversion(selected,toUV=True))


def painted_icon(paint):
    pixmap=QtGui.QPixmap(36,36);pixmap.setDevicePixelRatio(2.);pixmap.fill(QtCore.Qt.transparent)
    painter=QtGui.QPainter(pixmap);painter.setRenderHint(QtGui.QPainter.Antialiasing);paint(painter);painter.end()
    return QtGui.QIcon(pixmap)


def plus_icon():
    def paint(painter):
        painter.setPen(QtGui.QPen(QtGui.QColor('#f2f2f2'),1.8,QtCore.Qt.SolidLine,QtCore.Qt.RoundCap))
        painter.drawLine(QtCore.QPointF(9,3.5),QtCore.QPointF(9,14.5));painter.drawLine(QtCore.QPointF(3.5,9),QtCore.QPointF(14.5,9))
    return painted_icon(paint)


def colors_icon():
    def paint(painter):
        painter.setPen(QtCore.Qt.NoPen)
        for rgb,x,y in zip(model.PALETTE,(9,5.6,12.4),(6,11.8,11.8)):
            painter.setBrush(QtGui.QColor.fromRgbF(*rgb));painter.drawEllipse(QtCore.QPointF(x,y),4,4)
    return painted_icon(paint)


def bar_button(icon,name,hint):
    button=QtWidgets.QToolButton();button.setIcon(icon);button.setIconSize(QtCore.QSize(18,18));button.setFixedSize(28,24)
    button.setFocusPolicy(QtCore.Qt.StrongFocus)
    button.setAccessibleName(name);button.setToolTip(hint)
    button.setStyleSheet('QToolButton { background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 0; }'
                         'QToolButton:hover { background: rgba(255,255,255,31); }'
                         'QToolButton:pressed { background: rgba(255,255,255,23); }'
                         'QToolButton:checked { background: #354d70; border-color: #5072a1; }'
                         'QToolButton:focus { border-color: #73a6eb; }')
    return button


class ListGrip(QtWidgets.QWidget):
    """Drag to change the height of the group list above."""
    def __init__(self,panel):
        super().__init__();self.panel=panel;self.start=None
        self.setCursor(QtCore.Qt.SizeVerCursor);self.setAttribute(QtCore.Qt.WA_Hover)
        policy=QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Expanding,QtWidgets.QSizePolicy.Expanding)
        policy.setRetainSizeWhenHidden(True);self.setSizePolicy(policy)
        self.setToolTip('Drag to change the height of the list.')

    def paintEvent(self,event):
        painter=QtGui.QPainter(self);painter.setRenderHint(QtGui.QPainter.Antialiasing);painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor('#d0d0d0' if self.start is not None or self.underMouse() else '#808080'))
        pill=QtCore.QRectF(0,0,32,4);pill.moveCenter(QtCore.QRectF(self.rect()).center());painter.drawRoundedRect(pill,2,2);painter.end()

    def mousePressEvent(self,event):
        if event.button()==QtCore.Qt.LeftButton:self.start=QtGui.QCursor.pos().y()-self.panel.list.height()

    def mouseMoveEvent(self,event):
        if self.start is not None:self.panel.set_list_height(QtGui.QCursor.pos().y()-self.start)

    def mouseReleaseEvent(self,event):
        if event.button()!=QtCore.Qt.LeftButton or self.start is None:return
        self.start=None;self.update()
        cmds.optionVar(intValue=(LIST_HEIGHT_OPTION+self.panel.kind,self.panel.list.height()))


class GroupPanel(QtWidgets.QWidget):
    def __init__(self,kind,window):
        super().__init__(window)
        self.kind=kind;self.window=window;self.state=None;self.row_controls={}
        self.setObjectName(kind+'GroupsPanel')
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,6,0,4);layout.setSpacing(4)
        self.list=QtWidgets.QListWidget();self.list.setObjectName(kind+'GroupsList')
        self.list.setMinimumWidth(0);height=LIST_HEIGHT_OPTION+kind
        self.set_list_height(cmds.optionVar(query=height) if cmds.optionVar(exists=height) else 100)
        self.list.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.list_context_menu)
        # The list and its + | colors bar share one frame (approved 2026-12-17).
        box=QtWidgets.QFrame();box.setObjectName('groupsBox')
        box.setStyleSheet('QFrame#groupsBox { background: #292929; border: 1px solid #505050; border-radius: 7px; }')
        self.list.setStyleSheet('QListWidget { background: transparent; color: #dedede; border: 0; border-bottom: 1px solid #3c3c3c; border-radius: 0; outline: 0; }'
                                'QListWidget::item { padding: 0; }'
                                'QListWidget::item:selected { background: #465b70; }'
                                'QScrollBar:vertical { background: #1d1d1d; width: 10px; }'
                                'QScrollBar::handle:vertical { background: #a0a0a0; border-radius: 4px; margin: 1px; }'
                                'QScrollBar::handle:vertical:hover { background: #d0d0d0; }')
        self.list.setToolTip('Double-click: select the shells. Right-click: group actions.')
        column=QtWidgets.QVBoxLayout(box);column.setContentsMargins(1,1,1,1);column.setSpacing(0)
        column.addWidget(self.list)
        bar=QtWidgets.QHBoxLayout();bar.setContentsMargins(3,2,3,2);bar.setSpacing(6);column.addLayout(bar)
        self.new_button=bar_button(plus_icon(),'New group','New group from the selected shells. With nothing selected, creates an empty group.')
        self.new_button.setObjectName(kind+'GroupNew');self.new_button.clicked.connect(lambda *unused:self.create())
        self.empty_hint=language.MessageLabel('No groups yet');self.empty_hint.setProperty('displayFieldLabel',True)
        self.colors=bar_button(colors_icon(),'Show group colors','Toggle shell colors by group. This is independent of shell visibility (the eye in each row).')
        self.colors.setObjectName(kind+'GroupColors');self.colors.setCheckable(True)
        bar.addWidget(self.new_button);bar.addWidget(self.empty_hint);self.grip=ListGrip(self);bar.addWidget(self.grip,1);bar.addWidget(self.colors)
        layout.addWidget(box)
        self.colors.clicked.connect(lambda:self.run(lambda:display().show(kind)))
        display().changed.connect(self.color_state);self.colors.setChecked(display().kind==kind)
        if kind == 'texel':
            from uv_straight_preview import DisplaySwitch
            self.group_tiles = DisplaySwitch('Group Tiles', chip=True)
            self.group_tiles.setObjectName('groupTiles')
            self.group_tiles.setToolTip('Show a colored square for every Texel Group in the neighboring UV tiles, up to four per tile. Drop shells with the pointer over a square to add them to the group; the shells in the square are packed tightly and scaled together to fill it, UV Stacks kept as in Packing. Drag a square by its name to another tile; hold Shift to move all squares. Double-click the name to select the group\'s shells.')
            self.group_tiles.setChecked(tiles().on)
            self.group_tiles.toggled.connect(lambda checked: self.run(lambda: tiles().set_on(checked)))
            tiles().changed.connect(self.group_tiles.setChecked)
            layout.addWidget(self.group_tiles)
            self.keep_texel = DisplaySwitch('Keep Texel Groups', chip=True)
            self.keep_texel.setObjectName('keepTexelGroups')
            self.keep_texel.setToolTip('Pack at the exact Texel Group densities. Shells in a UV stack or fixed Shell Group share one scale, so the density applies to them as a whole. If the shells do not fit, all shells are reduced evenly, as little as possible. If they fit, the search continues for a more compact layout until the time or iteration limit or Stop.')
            self.keep_texel.setChecked(keep_texel_enabled())
            self.keep_texel.toggled.connect(
                lambda checked: cmds.optionVar(intValue=(KEEP_TEXEL_OPTION, int(checked))))
            layout.addWidget(self.keep_texel)
        self.status=language.MessageLabel();self.status.setWordWrap(True);self.status.hide();layout.addWidget(self.status)
        self.timer=QtCore.QTimer(self);self.timer.setInterval(600);self.timer.timeout.connect(self.refresh)
        self.refresh(force=True)

    def set_list_height(self,height):
        self.list.setFixedHeight(max(57,min(height,561)))  # From 2 to 20 rows.
        if self.isVisible():
            self.window.reflow_palette(self.list)
            # After the layout has moved the grip: a palette as tall as the screen scrolls along with it.
            QtCore.QTimer.singleShot(0,lambda:self.window.palette_height.scroll.ensureWidgetVisible(self.grip,0,0))

    @QtCore.Slot(str)
    def color_state(self,active):self.colors.setChecked(active==self.kind)

    def showEvent(self,event):
        super().showEvent(event);self.refresh(force=True);self.timer.start()

    def hideEvent(self,event):self.timer.stop();super().hideEvent(event)

    def current_id(self):
        item=self.list.currentItem()
        if item is None:raise ValueError('Select a group in the list.')
        return item.data(QtCore.Qt.UserRole)

    def select_row(self,group_id):
        for i in range(self.list.count()):
            if self.list.item(i).data(QtCore.Qt.UserRole)==group_id:self.list.setCurrentRow(i);break

    def run(self,callback):
        try:
            result=callback();self.status.hide();self.refresh(force=True)
            import uv_straight_group_visibility as visibility
            if visibility._service is not None:visibility._service.poll()
            if display().kind:display().signature=None;display().refresh()
            tiles().refresh()
            return result
        except (ValueError,RuntimeError) as error:
            self.status.setText(str(error));self.status.show()

    def create(self):
        density=self.window.texel_density_value.value() if hasattr(self.window,'texel_density_value') else model.DEFAULT_DENSITY
        def make():
            return model.create(self.kind,members=None if has_uv_selection() else [],density=density)
        group_id=self.run(make)
        if group_id:self.select_row(group_id)

    def map_size(self):
        return self.window.packing_controls['resolution'].value() if hasattr(self.window,'packing_controls') else 4096

    def density_tooltip(self,group_id):
        group=model.get(group_id)
        resolution=self.map_size()
        text='Target: {:g} px/unit. Map Size: {}.\n'.format(group['density'],resolution)
        try:
            from uv_straight_texel_ui import DensityMesh
            from uv_straight_texel import _measure
            values=[]
            for path,member in model.paths(group):
                mesh=DensityMesh(path)
                if mesh.uv_set!=member['uv_set']:continue
                faces=set(member['faces'])
                values.extend(shell.density for shell in _measure([mesh],resolution) if set(shell.face_ids)<=faces)
            if values:
                average=sum(values)/len(values)
                text+='Current density: {:.2f} px/unit'.format(average)
                if max(values)-min(values)>.01:text+=' (range {:.2f}–{:.2f})'.format(min(values),max(values))
                text+='; {} shells.\n'.format(len(values))
            else:text+='Current density is unavailable in the active UV set.\n'
        except (ValueError,RuntimeError) as error:text+='Current density is unavailable: '+str(error)+'\n'
        return text+'Group targets apply with Density on or off. Packing adjusts the overall scale to the available space.'

    def edit_members(self,remove):
        self.run(lambda:model.assign(self.current_id(),remove=True) if remove else model.add_selection(self.current_id(),self.map_size()))
    def delete(self):self.run(lambda:model.delete(self.current_id()))

    def update_group(self,group_id,**changes):
        self.select_row(group_id)
        self.run(lambda:model.update(group_id,**changes))

    def rename(self,group_id):
        def choose():
            group=model.get(group_id)
            name,ok=QtWidgets.QInputDialog.getText(self,'Rename Group','Name',text=group['name'])
            if ok:model.update(group_id,name=name)
        self.run(choose)

    def make_context_menu(self,group_id):
        menu=QtWidgets.QMenu(self)
        menu.setStyleSheet('QMenu::item:disabled { color: #888888; }')
        group=model.get(group_id);members=bool(group['members']);own=not group['_reference'];selected=has_uv_selection()
        for title,callback,enabled in (
                ('Select Shells',lambda:self.run(lambda:model.select(group_id)),members),
                ('Add Selected Shells',lambda:self.edit_members(False),own and selected),
                ('Remove Selected Shells',lambda:self.edit_members(True),own and members and selected),
                (None,None,None),
                ('Rename…',lambda:self.rename(group_id),own),
                ('Delete',self.delete,own)):
            if title is None:menu.addSeparator();continue
            action=menu.addAction(title);action.setEnabled(enabled)
            action.triggered.connect(lambda *unused,callback=callback:callback())
        return menu

    def context_menu(self,group_id,position):
        self.select_row(group_id);menu=self.make_context_menu(group_id)
        menu.exec_(position);menu.deleteLater()

    def list_context_menu(self,position):
        item=self.list.itemAt(position)
        if item:self.context_menu(item.data(QtCore.Qt.UserRole),self.list.viewport().mapToGlobal(position))

    def color(self,group_id):
        def choose():
            group=model.get(group_id)
            color=QtWidgets.QColorDialog.getColor(QtGui.QColor.fromRgbF(*group['color']),self,'Group Color')
            if color.isValid():model.update(group_id,color=[color.redF(),color.greenF(),color.blueF()])
        self.select_row(group_id);self.run(choose)

    def refresh(self,force=False):
        if self.kind == 'texel':
            self.keep_texel.setChecked(keep_texel_enabled())
        try:
            state=model.fingerprint()
            if not force and state==self.state:return
            groups=[group for group in model.read() if group['kind']==self.kind]
            if self.kind=='texel':groups.sort(key=lambda g:(g['density'],g['name']))  # Same order as the colors.
            resized=self.list.isHidden()==bool(groups)
            self.list.setVisible(bool(groups));self.grip.setVisible(bool(groups))
            self.empty_hint.setVisible(not groups)
            if resized and self.isVisible():
                QtCore.QTimer.singleShot(0,lambda:self.window.reflow_palette(self))
            current=self.list.currentItem();selected=current.data(QtCore.Qt.UserRole) if current else None
            ids=[self.list.item(i).data(QtCore.Qt.UserRole) for i in range(self.list.count())]
            # Keep inline editors alive while values, colors and eye states change.
            if ids==[group['id'] for group in groups]:
                for group in groups:self.row_controls[group['id']].sync(group)
            else:
                with signals_blocked(self.list):
                    self.list.clear();self.row_controls={}
                    for group in groups:
                        item=QtWidgets.QListWidgetItem();item.setData(QtCore.Qt.UserRole,group['id'])
                        item.setSizeHint(QtCore.QSize(0,28));self.list.addItem(item)
                        widget=GroupRow(self,group);self.list.setItemWidget(item,widget)
                        self.row_controls[group['id']]=widget
                        if group['id']==selected:self.list.setCurrentItem(item)
                    if self.list.currentRow()<0 and self.list.count():self.list.setCurrentRow(0)
            self.state=state
        except (ValueError,RuntimeError) as error:
            self.status.setText(str(error));self.status.show()


def build(window,layout):
    from uv_straight_preview import PaletteDisclosure
    row=QtWidgets.QHBoxLayout();row.setSpacing(4);layout.addLayout(row)
    window.uv_group_panels={};window.uv_group_buttons={}
    for kind,title in (('texel','Texel Groups'),('pack','Shell Groups')):
        panel=GroupPanel(kind,window);panel.hide();layout.addWidget(panel)
        reveal = PaletteDisclosure(panel, window)
        button=QtWidgets.QPushButton(title);button.setCheckable(True);button.setMinimumWidth(0)
        button.setObjectName(kind+'GroupsToggle')
        button.setStyleSheet('QPushButton:checked { background: #4a6374; }')
        button.setToolTip('Expand '+('texel density groups.' if kind=='texel' else 'packing groups.'))
        def toggle(checked,kind=kind,reveal=reveal):
            if checked:
                for other,control in window.uv_group_buttons.items():
                    if other!=kind:control.setChecked(False)
            elif display().kind==kind:
                display().clear()
            reveal.set_open(checked)
            if hasattr(window,'adjust_popup_size'):QtCore.QTimer.singleShot(0,window.adjust_popup_size)
        button.toggled.connect(toggle)
        row.addWidget(button);window.uv_group_panels[kind]=panel;window.uv_group_buttons[kind]=button
    from uv_straight_group_visibility import service
    service().start()
