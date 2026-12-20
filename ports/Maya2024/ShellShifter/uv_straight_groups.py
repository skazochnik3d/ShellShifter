"""Scene-owned UV groups. Membership uses polygon IDs, never transient shell IDs."""
from collections import defaultdict
import copy
import hashlib
import json
import math
import uuid
import maya.cmds as cmds
import maya.api.OpenMaya as om

ATTR = 'shellShifterUVGroups'
PALETTE = ((.25,.72,.93),(.95,.55,.23),(.43,.81,.48),(.76,.49,.91),(.95,.78,.27),(.91,.39,.57))
DEFAULT_DENSITY=500.
_snapshot_state=None
_snapshot_groups=()
_pending_slots={}


def tile_cell(slot):
    """Lower-left UV corner of a group's quarter; a slot is that corner in half tiles."""
    return slot[0]/2,slot[1]/2


def slot_at(u,v):
    if not (math.isfinite(u) and math.isfinite(v)):return None
    return math.floor(u*2),math.floor(v*2)


def _default_slot(index):
    """Four quarters per tile, from the tile under 1001 to the right, nine tiles per row, then down."""
    tile,quarter=divmod(index,4)
    return tile%9*2+quarter%2,-2-tile//9*2+(quarter<2)


def _saved_slot(group):
    slot=group.get('slot',_pending_slots.get(group['id']))
    if isinstance(slot,int):
        # Scenes saved on 2026-12-17 number the quarters from 1002 to the right and up.
        tile,quarter=divmod(slot,4)
        return 2+tile%9*2+quarter%2,tile//9*2+(quarter<2)
    return None if slot is None else tuple(slot)


def shell_centers(fn,uv_set):
    """Shell ID per UV and the bounding-box center of every shell."""
    from uv_straight_deps import np
    u,v=fn.getUVs(uv_set);count,ids=fn.getUvShellsIds(uv_set)
    points=np.array((u,v),dtype=float).T.reshape(-1,2);ids=np.array(ids,dtype=int)
    low=np.full((count,2),np.inf);high=np.full((count,2),-np.inf);used=ids>=0
    np.minimum.at(low,ids[used],points[used]);np.maximum.at(high,ids[used],points[used])
    with np.errstate(invalid='ignore'):return ids,(low+high)/2


def _occupied_slots(groups):
    from uv_straight_qt_native import selected_mesh_shapes
    meshes={path.fullPathName():path for group in groups for path,member in paths(group)}
    meshes.update((path.fullPathName(),path) for path,visible in selected_mesh_shapes(with_paths=True)[1] if visible)
    result=set()
    for path in meshes.values():
        fn=om.MFnMesh(path)
        if fn.numUVs(fn.currentUVSetName()):
            result.update(slot_at(*center) for center in shell_centers(fn,fn.currentUVSetName())[1].tolist())
    return result-{None}


def tile_slots(groups):
    """Tile quarter of every Texel Group. Only the user moves it; new groups take the first free one."""
    result={};missing=[];used=set()
    for group in sorted((g for g in groups if g['kind']=='texel'),key=lambda g:'slot' not in g):
        slot=_saved_slot(group)
        if slot is None or slot in used:missing.append(group)
        else:result[group['id']]=slot;used.add(slot)
    if missing:
        tile=lambda slot:(slot[0]//2,slot[1]//2)
        shells=_occupied_slots(groups);shell_tiles=set(map(tile,shells))
        for group in missing:
            index=0
            while True:
                slot=_default_slot(index);index+=1
                # A tile without groups must be fully empty, so tiles in use by shells are skipped.
                if slot not in used and not (slot in shells if tile(slot) in set(map(tile,used)) else tile(slot) in shell_tiles):break
            result[group['id']]=_pending_slots[group['id']]=slot;used.add(slot)
    return result


def tile_conflict(slots,ids,step):
    """'1001' or the ID of the group standing where `ids` would land; '' when the place is free."""
    others={slot:group_id for group_id,slot in slots.items() if group_id not in ids}
    for group_id in ids:
        target=slots[group_id][0]+step[0],slots[group_id][1]+step[1]
        if target[0] in (0,1) and target[1] in (0,1):return '1001'
        if target in others:return others[target]
    return ''


def tile_shells(groups,ids,fresh=None):
    """Shells lying in their own group's square: (path, UV set, UV IDs) by group.
    `fresh` {(mesh UUID, UV set): faces} adds just-dropped shells wherever they lie."""
    from uv_straight_deps import np
    from types import SimpleNamespace
    slots=tile_slots(groups);meshes={};result={}
    for group in groups:
        if group['id'] not in ids:continue
        for path,member in paths(group):
            fn=om.MFnMesh(path);uv_set=member['uv_set']
            if fn.currentUVSetName()!=uv_set:continue
            key=om.MObjectHandle(path.node()).hashCode()
            if key not in meshes:
                shell_ids,centers=shell_centers(fn,uv_set)
                meshes[key]=shell_ids,centers,face_shells(SimpleNamespace(fn=fn,uv_set=uv_set,shell_ids=shell_ids))
            shell_ids,centers,shells=meshes[key];faces=set(member['faces'])
            extra=(fresh or {}).get((fn.uuid().asString(),uv_set),set())
            owners=[shell for shell,owned in shells.items() if owned<=faces and (owned<=extra or slot_at(*centers[shell].tolist())==slots[group['id']])]
            if owners:result.setdefault(group['id'],{})[key]=(path,uv_set,np.flatnonzero(np.isin(shell_ids,owners)).tolist())
    return {group_id:list(found.values()) for group_id,found in result.items()}


def _free_rects(boxes,scale,extent,gap):
    """MaxRects, best short side fit, no rotation: each box padded by `gap` takes the free
    rectangle it fits most tightly, so small shells fill the space beside large ones.
    Returns {index: (x, y)} or None when a box does not fit."""
    free=[(0.,0.)+tuple(extent)];placed={}
    for i in sorted(range(len(boxes)),key=lambda i:(-max(boxes[i]),-boxes[i][0]*boxes[i][1],i)):
        w,h=boxes[i][0]*scale+gap,boxes[i][1]*scale+gap;best=None
        for x,y,fw,fh in free:
            if w<=fw+1e-12 and h<=fh+1e-12:
                key=(min(fw-w,fh-h),max(fw-w,fh-h),y,x)
                if best is None or key<best[0]:best=(key,x,y)
        if best is None:return None
        _,x,y=best;placed[i]=(x,y);split=[];kept=[]
        for fx,fy,fw,fh in free:
            if x>=fx+fw or x+w<=fx or y>=fy+fh or y+h<=fy:kept.append((fx,fy,fw,fh));continue
            if x>fx:split.append((fx,fy,x-fx,fh))
            if x+w<fx+fw:split.append((x+w,fy,fx+fw-x-w,fh))
            if y>fy:split.append((fx,fy,fw,y-fy))
            if y+h<fy+fh:split.append((fx,y+h,fw,fy+fh-y-h))
        # Untouched rectangles were already maximal. Only new fragments can be contained.
        free=kept
        for k,a in enumerate(split):
            ax,ay,aw,ah=a
            if any(bx<=ax and by<=ay and bx+bw>=ax+aw and by+bh>=ay+ah
                   for bx,by,bw,bh in kept):
                continue
            if any(j!=k and (a!=b or j<k) and b[0]<=ax and b[1]<=ay
                   and b[0]+b[2]>=ax+aw and b[1]+b[3]>=ay+ah for j,b in enumerate(split)):
                continue
            free.append(a)
    return placed


def rect_layout(boxes,gap,margin,area):
    """Fit without rotation. Keep mouse release fast on large groups."""
    from uv_straight_pack import layout_boxes
    from uv_straight_pack_area import scale_limit
    rows=layout_boxes(boxes,gap,margin,target_size=area)
    if not boxes:return rows
    if len(boxes)>64:
        # Try columns too. Swapping both axes back leaves every shell unrotated.
        scale,columns=layout_boxes([(h,w) for w,h in boxes],gap,margin,target_size=area[::-1])
        if scale>rows[0]:return scale,{i:(y,x) for i,(x,y) in columns.items()}
        return rows
    extent=tuple(v-2*margin+gap for v in area)
    low,high,placed=0.,scale_limit(boxes,area,margin),None
    best=_free_rects(boxes,high,extent,gap)
    if best is not None:low,placed=high,best
    else:
        for _ in range(18):
            middle=(low+high)/2;found=_free_rects(boxes,middle,extent,gap)
            if found is None:high=middle
            else:low,placed=middle,found
    if placed is None or rows[0]>low:return rows
    return low,{i:(x+margin,y+margin) for i,(x,y) in placed.items()}


def pack_tile(group_id,resolution,fresh=None,stacks=True):
    """The group's shells in its square: packed tightly by free rectangles with small gaps, no rotation, all scaled by one
    factor preserving relative UV sizes, independent of group density and map resolution.
    With `stacks`, overlapping shells move as one unit with one shared factor, as UV Stacks in Packing;
    just-dropped shells (`fresh`, see tile_shells) never stack with the shells already in the square."""
    from uv_straight_deps import np
    from types import SimpleNamespace
    from uv_straight_pack_commit import commit
    from uv_straight_pack_stacks import overlap_groups,matched_groups
    groups=snapshot();slots=tile_slots(groups);group=next(g for g in groups if g['id']==group_id)
    shells=[]
    for path,uv_set,uv_ids in tile_shells(groups,{group_id},fresh).get(group_id,()):
        fn=om.MFnMesh(path);_,shell_ids=fn.getUvShellsIds(uv_set);shell_ids=np.array(shell_ids,dtype=int)
        points=np.array(fn.getUVs(uv_set),dtype=float).T
        mesh=dict(handle=om.MObjectHandle(fn.object()),uv_set=uv_set,before=points.T.tolist(),after=points.copy(),ids=list(uv_ids),shells=0)
        extra=(fresh or {}).get((fn.uuid().asString(),uv_set),set())
        new={shell for shell,faces in face_shells(SimpleNamespace(fn=fn,uv_set=uv_set,shell_ids=shell_ids)).items() if faces<=extra}
        if stacks:
            counts,assigned=(np.array(a,dtype=int) for a in fn.getAssignedUVs(uv_set))
            counts=counts[counts>0];end=np.repeat(np.cumsum(counts),counts);start=end-np.repeat(counts,counts)
            index=np.arange(len(assigned));fan=(index>start)&(index+1<end)
            triangles=np.stack((assigned[start[fan]],assigned[index[fan]],assigned[index[fan]+1]),axis=1)
        for owner in np.unique(shell_ids[uv_ids]).tolist():
            ids=np.flatnonzero(shell_ids==owner);low,high=points[ids].min(axis=0),points[ids].max(axis=0)
            surface=points[triangles[shell_ids[triangles[:,0]]==owner]] if stacks else None
            shells.append((mesh,ids,low,high,owner in new,surface));mesh['shells']+=1
    if not shells:return 0
    units=[[i] for i in range(len(shells))]
    if stacks:
        units=[]
        for new in (False,True):
            scope=[i for i,shell in enumerate(shells) if shell[4]==new]
            surfaces=[shells[i][5] for i in scope]
            units+=[[scope[i] for i in found] for found in matched_groups(surfaces,overlap_groups(surfaces))]
    lows=[np.min([shells[i][2] for i in unit],axis=0) for unit in units];highs=[np.max([shells[i][3] for i in unit],axis=0) for unit in units]
    sizes=[np.maximum(high-low,1e-6) for low,high in zip(lows,highs)]
    # The gaps keep every shell readable; the top band stays free for the name strip.
    gap=margin=.005;area=(.5,.45);boxes=[tuple(size.tolist()) for size in sizes]
    scale,placed=rect_layout(boxes,gap,margin,area)
    origin=np.array(tile_cell(slots[group_id]))
    for index,unit in enumerate(units):
        for i in unit:
            mesh,ids=shells[i][:2]
            mesh['after'][ids]=(mesh['after'][ids]-lows[index])*scale+origin+placed[index]
    entries=list({id(shell[0]):shell[0] for shell in shells}.values())
    for entry in entries:entry['after']=entry['after'].T.tolist()
    commit(entries)
    return len(shells)


def move_tiles(ids,step):
    """Move squares by half tiles together with their own shells inside; one Undo step."""
    import uv_straight as uv
    from uv_straight_pack_commit import commit
    groups=read();slots=tile_slots(groups)
    if tile_conflict(slots,ids,step):raise ValueError('This place is already taken.')
    offset=step[0]/2,step[1]/2;entries={}
    for found in tile_shells(groups,ids).values():
        for path,uv_set,uv_ids in found:
            fn=om.MFnMesh(path);key=om.MObjectHandle(path.node()).hashCode()
            if key not in entries:
                before=[list(axis) for axis in fn.getUVs(uv_set)]
                entries[key]=dict(handle=om.MObjectHandle(fn.object()),uv_set=uv_set,before=before,
                                  after=[list(axis) for axis in before],ids=[],shells=1,offset=offset)
            entry=entries[key];entry['ids'].extend(uv_ids)
            for axis in (0,1):
                for index in uv_ids:entry['after'][axis][index]+=offset[axis]
    for item in groups:
        if item['id'] in slots:
            a,b=slots[item['id']];item['slot']=[a+step[0],b+step[1]] if item['id'] in ids else [a,b]
    with uv._undo('ShellShifter Move Group Tiles'):
        if entries:commit(list(entries.values()))
        for node in dict.fromkeys(g['_node'] for g in groups):
            _save([g for g in groups if g['_node']==node],node)


def _nodes():
    # Polled by timers: a scene-wide cmds.ls is slow and suspected in timer crashes.
    # kAffect is the 'network' type; namespaced groups stay excluded, as with '*.'.
    names=[];iterator=om.MItDependencyNodes(om.MFn.kAffect)
    while not iterator.isDone():
        node=om.MFnDependencyNode(iterator.thisNode())
        if node.hasAttribute(ATTR) and ':' not in node.name():names.append(node.name())
        iterator.next()
    return sorted(names)


def read():
    return copy.deepcopy(list(snapshot()))


def snapshot(state=None):
    """Shared read-only metadata cache; scene edits/Undo are validated by strings."""
    global _snapshot_state,_snapshot_groups
    state=fingerprint() if state is None else state
    if state==_snapshot_state:return _snapshot_groups
    groups=[]
    for node,source in state:
        try:
            data=json.loads(source or '{}')
        except (ValueError,RuntimeError):
            raise ValueError('Cannot read saved UV groups: '+node)
        if data.get('format')!=1:raise ValueError('Unsupported UV group format: '+node)
        for group in data.get('groups',[]):
            item=dict(group);item.pop('enabled',None)
            if item['kind']=='texel':
                item.setdefault('density',DEFAULT_DENSITY*item.get('factor',1.))
                item['factor']=item['density']/DEFAULT_DENSITY
            else:
                item.setdefault('mode','relative')
                item['strength']=1. if item['mode']=='absolute' else .85
            item.setdefault('visible',True);item['_node']=node;groups.append(item)
    # Texel Groups spread evenly over the density gradient by rank, not by value.
    from uv_straight_texel import gradient
    ranked=sorted((g for g in groups if g['kind']=='texel'),key=lambda g:(g['density'],g['name']))
    for index,group in enumerate(ranked):
        if not group.get('custom_color'):
            group['color']=list(gradient(index/(len(ranked)-1) if len(ranked)>1 else .5))
    _snapshot_state=state;_snapshot_groups=tuple(groups)
    return _snapshot_groups


def fingerprint():
    return tuple((node,cmds.getAttr(node+'.'+ATTR)) for node in _nodes())


def _save(groups,node=None):
    if node is None:
        node=cmds.createNode('network',name='shellShifterUVGroups#',skipSelect=True)
        cmds.addAttr(node,longName=ATTR,dataType='string')
    clean=[{key:value for key,value in group.items() if not key.startswith('_')}
           for group in groups]
    cmds.setAttr(node+'.'+ATTR,json.dumps(dict(format=1,groups=clean),sort_keys=True),type='string')
    return node


def get(group_id):
    matches=[g for g in read() if g['id']==group_id]
    if len(matches)!=1:raise ValueError('Select an existing UV group.')
    return matches[0]


def topology(fn):
    counts,vertices=fn.getVertices()
    return hashlib.sha256((str(tuple(counts))+str(tuple(vertices))).encode('ascii')).hexdigest()


def face_shells(mesh):
    counts,assigned=mesh.fn.getAssignedUVs(mesh.uv_set)
    faces=defaultdict(set);offset=0
    for index,count in enumerate(counts):
        ids=assigned[offset:offset+count];offset+=count
        if ids:faces[int(mesh.shell_ids[ids[0]])].add(index)
    return faces


def selection_members():
    import uv_straight as uv
    _,meshes=uv._selection();members=[];unique={}
    for mesh in meshes:
        key=(mesh.fn.uuid().asString(),mesh.uv_set)
        if key in unique:unique[key].selected.update(mesh.selected)
        else:unique[key]=mesh
    for key,mesh in unique.items():
        owners={int(mesh.shell_ids[i]) for i in mesh.selected}
        faces=sorted({face for owner,values in face_shells(mesh).items() if owner in owners for face in values})
        if faces:members.append(dict(mesh=key[0],uv_set=key[1],topology=topology(mesh.fn),faces=faces))
    if not members:raise ValueError('Select UV shells to add to the group.')
    return members


def next_name(kind):
    prefix='G' if kind=='pack' else 'T'
    names={g['name'].casefold() for g in read() if g['kind']==kind}
    index=1
    while (prefix+format(index,'02d')).casefold() in names:index+=1
    return prefix+format(index,'02d')


def create(kind,name=None,members=None,density=DEFAULT_DENSITY,mode='relative'):
    if kind not in ('texel','pack'):raise ValueError('Unknown UV group type.')
    if name is None:name=next_name(kind)
    if not name.strip():raise ValueError('Enter a group name.')
    members=selection_members() if members is None else members
    groups=read();node=_nodes()[0] if _nodes() else None
    group=dict(id=uuid.uuid4().hex,kind=kind,name=name.strip(),color=list(PALETTE[len(groups)%len(PALETTE)]),
               visible=True,density=float(density),factor=float(density)/DEFAULT_DENSITY,
               mode=mode,strength=1. if mode=='absolute' else .85,members=[])
    if not math.isfinite(density) or not .0001<=density<=1e9:raise ValueError('Texel density must be from 0.0001 to 1000000000 px/unit.')
    if mode not in ('absolute','relative'):raise ValueError('Unknown Shell Group mode.')
    import uv_straight as uv
    with uv._undo('ShellShifter Create UV Group'):
        node=_save([g for g in groups if g['_node']==node]+[group],node)
        assign(group['id'],members=members,undo=False)
    return group['id']


def update(group_id,**changes):
    group=get(group_id)
    allowed={'name','color','visible','density','mode','factor','strength'}
    if set(changes)-allowed:raise ValueError('Unknown group setting.')
    if 'name' in changes:
        changes['name']=changes['name'].strip()
        if not changes['name']:raise ValueError('Enter a group name.')
    if 'factor' in changes and (not math.isfinite(changes['factor']) or not .01<=changes['factor']<=100):
        raise ValueError('Texel multiplier must be from 0.01 to 100.')
    if 'factor' in changes:changes['density']=changes['factor']*DEFAULT_DENSITY
    if 'density' in changes:
        if not math.isfinite(changes['density']) or not .0001<=changes['density']<=1e9:
            raise ValueError('Texel density must be from 0.0001 to 1000000000 px/unit.')
        changes['factor']=changes['density']/DEFAULT_DENSITY
    if 'strength' in changes and (not math.isfinite(changes['strength']) or not 0<=changes['strength']<=1):
        raise ValueError('Group strength must be from 0 to 100%.')
    if 'strength' in changes:changes['mode']='relative'
    if 'mode' in changes:
        if changes['mode'] not in ('absolute','relative'):raise ValueError('Unknown Shell Group mode.')
        changes['strength']=1. if changes['mode']=='absolute' else .85
    if 'visible' in changes:changes['visible']=bool(changes['visible'])
    if 'color' in changes and (len(changes['color'])!=3 or any(not math.isfinite(c) or not 0<=c<=1 for c in changes['color'])):
        raise ValueError('Invalid group color.')
    if 'color' in changes:changes['custom_color']=True  # A picked color stops automatic coloring.
    changes={key:value for key,value in changes.items() if group.get(key)!=value}
    if not changes:return
    groups=[g for g in read() if g['_node']==group['_node']]
    for item in groups:
        if item['id']==group_id:item.update(changes)
    import uv_straight as uv
    with uv._undo('ShellShifter Edit UV Group'):_save(groups,group['_node'])


def delete(group_id):
    group=get(group_id)
    import uv_straight as uv
    with uv._undo('ShellShifter Delete UV Group'):
        _save([g for g in read() if g['_node']==group['_node'] and g['id']!=group_id],group['_node'])


def assign(group_id,members=None,remove=False,undo=True):
    from contextlib import nullcontext
    import uv_straight as uv
    group=get(group_id);members=selection_members() if members is None else members
    incoming={(m['mesh'],m['uv_set']):m for m in members}
    groups=read()
    for item in groups:
        if item['kind']!=group['kind']:continue
        updated=[]
        for member in item['members']:
            addition=incoming.get((member['mesh'],member['uv_set']))
            faces=set(member['faces'])
            if addition is not None:faces-=set(addition['faces'])
            if faces:updated.append(dict(member,faces=sorted(faces)))
        if item['id']==group_id and not remove:
            for member in members:
                existing=next((m for m in updated if (m['mesh'],m['uv_set'])==(member['mesh'],member['uv_set'])),None)
                if existing is None:updated.append(copy.deepcopy(member))
                else:
                    if existing['topology']!=member['topology']:
                        raise ValueError('Topology changed. Remove stale group members before adding shells.')
                    existing['faces']=sorted(set(existing['faces'])|set(member['faces']))
        # Remove only affects the chosen group; Add transfers membership within this type.
        if not remove or item['id']==group_id:item['members']=updated
    slots=tile_slots(groups)
    for item in groups:
        if item['id'] in slots:item['slot']=slots[item['id']]
    with uv._undo('ShellShifter Assign UV Group') if undo else nullcontext():
        for node in dict.fromkeys(g['_node'] for g in groups):
            _save([g for g in groups if g['_node']==node],node)


def paths(group):
    result=[]
    for member in group['members']:
        for name in cmds.ls(member['mesh'],long=True) or []:
            selection=om.MSelectionList();selection.add(name)
            try:
                path=selection.getDagPath(0);fn=om.MFnMesh(path)
                if member['uv_set'] in fn.getUVSetNames() and topology(fn)==member['topology']:
                    result.append((path,member))
            except RuntimeError:pass
    return result


def resolve(meshes,strict=True):
    """Resolve full current shells; reject a sewn chart spanning group boundaries."""
    groups=snapshot();result={id(mesh):{'texel':{},'pack':{}} for mesh in meshes}
    for mesh in meshes:
        key=(mesh.fn.uuid().asString(),mesh.uv_set);shells=face_shells(mesh);topo=topology(mesh.fn)
        for kind in ('texel','pack'):
            for group in (g for g in groups if g['kind']==kind):
                members=[m for m in group['members'] if (m['mesh'],m['uv_set'])==key]
                if not members:continue
                if any(m['topology']!=topo for m in members):
                    if strict:raise ValueError('Topology changed for group "'+group['name']+'". Reassign its shells.')
                    continue
                faces={f for m in members for f in m['faces']}
                for owner,current in shells.items():
                    if not current & faces:continue
                    if not current<=faces or owner in result[id(mesh)][kind]:
                        if strict:raise ValueError('A UV shell crosses group boundaries. Reassign the complete shell: '+group['name'])
                        result[id(mesh)][kind].pop(owner,None);continue
                    result[id(mesh)][kind][owner]=group
    return result


def hidden_faces(path,groups=None):
    """UV-only exclusions; native 3D face/transform visibility stays unchanged."""
    hidden=[g for g in (snapshot() if groups is None else groups) if not g.get('visible',True)]
    if not hidden:return frozenset()
    fn=om.MFnMesh(path);key=(fn.uuid().asString(),fn.currentUVSetName());topo=None;faces=set()
    for group in hidden:
        for member in group['members']:
            if (member['mesh'],member['uv_set'])!=key:continue
            if topo is None:topo=topology(fn)
            if member['topology']==topo:faces.update(member['faces'])
    return frozenset(faces)


def select(group_id):
    import uv_straight as uv
    group=get(group_id);components=[]
    for path,member in paths(group):
        mesh=uv.Mesh(path)
        if mesh.uv_set!=member['uv_set']:continue
        wanted=set(member['faces']);owners={o for o,f in face_shells(mesh).items() if f<=wanted}
        components.extend(mesh.components(i for i,o in enumerate(mesh.shell_ids) if o in owners))
    if not components:raise ValueError('No group shells in the current UV sets. Check topology and UV set.')
    uv.select_uv_shell_components(components)
    return len(components)


def apply_texel(group_id,resolution=4096,base_density=None):
    """Explicit group density edit, independent of the transient Maya selection."""
    import uv_straight as uv
    from uv_straight_texel import _measure
    from uv_straight_pack_commit import commit
    from uv_straight_deps import np
    group=get(group_id);meshes=[]
    for path,member in paths(group):
        mesh=uv.Mesh(path)
        if mesh.uv_set==member['uv_set']:meshes.append(mesh)
    resolved=resolve(meshes);entries=[];count=0
    for mesh in meshes:
        before=np.asarray(list(mesh.points.values()));after=before.copy();ids=[];shell_count=0
        for shell in _measure([mesh],resolution):
            assignment=resolved[id(mesh)]['texel'].get(shell.shell_id)
            if assignment is None or assignment['id']!=group_id:continue
            values=before[list(shell.uv_ids)];center=values.mean(axis=0)
            after[list(shell.uv_ids)]=(values-center)*(group['density']/shell.density)+center
            ids.extend(shell.uv_ids);shell_count+=1
        if ids:
            entries.append(dict(handle=om.MObjectHandle(mesh.fn.object()),uv_set=mesh.uv_set,
                                before=before.T.tolist(),after=after.T.tolist(),ids=ids,shells=shell_count))
            count+=shell_count
    if not entries:raise ValueError('No measurable group shells in the current UV sets.')
    with uv._undo('ShellShifter Apply Texel Group'):commit(entries)
    return count
