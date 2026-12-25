"""Scene-owned UV groups. Membership uses polygon IDs, never transient shell IDs."""
from collections import Counter,defaultdict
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


def lowest_linked(a,b,size):
    """The lowest number each of 0..size-1 is linked to through the pairs a[i]-b[i]."""
    from uv_straight_deps import np
    roots=np.arange(size)
    # Whole groups join at once, so the number of rounds does not grow with the width of the mesh.
    while len(a):
        a,b=roots[a],roots[b];apart=a!=b;a,b=a[apart],b[apart]
        np.minimum.at(roots,np.maximum(a,b),np.minimum(a,b))
        while not np.array_equal(roots,roots[roots]):roots=roots[roots]
    return roots


def uv_shells(fn,uv_set):
    """The same count and shell ID per UV as MFnMesh.getUvShellsIds, whose time grows with the square of the shell count.
    Shells are numbered by their lowest UV; a UV without polygons counts as a shell, but its own ID is -1."""
    from uv_straight_deps import np
    counts,ids=(np.array(a,dtype=int) for a in fn.getAssignedUVs(uv_set));counts=counts[counts>0]
    roots=lowest_linked(np.repeat(ids[np.cumsum(counts)-counts],counts),ids,fn.numUVs(uv_set))
    lowest,shells=np.unique(roots,return_inverse=True)
    used=np.zeros(len(roots),dtype=bool);used[ids]=True;shells[~used]=-1
    return len(lowest),shells.tolist()


def shell_centers(fn,uv_set):
    """Shell ID per UV and the bounding-box center of every shell."""
    from uv_straight_deps import np
    u,v=fn.getUVs(uv_set);count,ids=uv_shells(fn,uv_set)
    points=np.array((u,v),dtype=float).T.reshape(-1,2);ids=np.array(ids,dtype=int)
    low=np.full((count,2),np.inf);high=np.full((count,2),-np.inf);used=ids>=0
    np.minimum.at(low,ids[used],points[used]);np.maximum.at(high,ids[used],points[used])
    with np.errstate(invalid='ignore'):return ids,(low+high)/2


def _occupied_slots(groups):
    from uv_straight_qt_native import selected_mesh_shapes
    topologies={}
    meshes={path.fullPathName():path for group in groups for path,member in paths(group,topologies)}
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
        # The place of a group from a reference is never saved, so a taken one is replaced for this session.
        slot=next((s for s in (_saved_slot(group),_pending_slots.get(group['id'])) if s is not None and s not in used),None)
        if slot is None:missing.append(group)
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
    slots=tile_slots(groups);meshes={};result={};topologies={}
    for group in groups:
        if group['id'] not in ids:continue
        for path,member in paths(group,topologies):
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


def strays(group_id,visible=()):
    """Members for shells lying in the group's square that no Texel Group holds: their mesh was
    edited, combined or separated after joining. Looks only at `visible` mesh paths and the group's own meshes."""
    from types import SimpleNamespace
    groups=[g for g in snapshot() if g['kind']=='texel'];slot=tile_slots(groups)[group_id];found={}
    for path in visible:
        if path.isValid():found[path.fullPathName()]=path
    for member in next(g for g in groups if g['id']==group_id)['members']:
        for name in cmds.ls(member['mesh'],long=True,type='mesh') or []:
            selection=om.MSelectionList();selection.add(name);found[name]=selection.getDagPath(0)
    result={}
    for path in found.values():
        fn=om.MFnMesh(path);uv_set=fn.currentUVSetName()
        if not fn.numUVs(uv_set):continue
        shell_ids,centers=shell_centers(fn,uv_set)
        inside=[shell for shell,center in enumerate(centers.tolist()) if slot_at(*center)==slot]
        if not inside:continue
        key=(fn.uuid().asString(),uv_set);topo=topology(fn);held=set()
        for group in groups:
            for member in group['members']:
                now=follow_edit(member,topo,fn.numPolygons) if (member['mesh'],member['uv_set'])==key else None
                if now is not None:held.update(now['faces'])
        shells=face_shells(SimpleNamespace(fn=fn,uv_set=uv_set,shell_ids=shell_ids))
        faces=sorted(face for shell in inside if not shells[shell]&held for face in shells[shell])
        if faces:result[key]=dict(mesh=key[0],uv_set=uv_set,topology=topo,count=fn.numPolygons,faces=faces)
    return list(result.values())


def shell_densities(fn,uv_set,shell_ids):
    """UV size per world size of every UV shell, by polygon fans; 0 or non-finite when a shell has no area."""
    from uv_straight_deps import np
    counts,vertices=(np.array(a,dtype=int) for a in fn.getVertices())
    uv_counts,uv_ids=(np.array(a,dtype=int) for a in fn.getAssignedUVs(uv_set))
    points=np.array(fn.getPoints(om.MSpace.kWorld))[:,:3];u,v=(np.array(a,dtype=float) for a in fn.getUVs(uv_set))
    mapped=np.full(len(vertices),-1);mapped[np.repeat(uv_counts>0,counts)]=uv_ids
    face=np.repeat(np.arange(len(counts)),counts);start=np.cumsum(counts)-counts;first=start[face]
    following=np.arange(1,len(vertices)+1);following[start+counts-1]=start
    valid=mapped[first]>=0;shell=np.where(valid,np.asarray(shell_ids)[np.maximum(mapped[first],0)],-1)
    fan=valid&(np.arange(len(vertices))!=first)&(following!=first)
    world=.5*np.linalg.norm(np.cross(points[vertices]-points[vertices[first]],points[vertices[following]]-points[vertices[first]]),axis=1)
    a,b=mapped,mapped[following];area=.5*(u[a]*v[b]-u[b]*v[a])
    size=int(np.max(shell_ids))+1 if len(shell_ids) else 0
    face_area=np.abs(np.bincount(face[valid],area[valid],len(counts)));face_shell=shell[start];ok=face_shell>=0
    world=np.bincount(shell[fan],world[fan],size);uv_area=np.bincount(face_shell[ok],face_area[ok],size)
    with np.errstate(divide='ignore',invalid='ignore'):return np.sqrt(uv_area/world)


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
    factor as large as the square allows. Their density is made equal first: without that, every drop
    with a larger UV scale shrinks the shells already in the square, down to points after a few drops.
    With `stacks`, overlapping shells move as one unit with one shared factor, as UV Stacks in Packing;
    just-dropped shells (`fresh`, see tile_shells) never stack with the shells already in the square."""
    from uv_straight_deps import np
    from types import SimpleNamespace
    from uv_straight_pack_commit import commit
    from uv_straight_pack_stacks import overlap_groups,matched_groups
    groups=snapshot();slots=tile_slots(groups);group=next(g for g in groups if g['id']==group_id)
    shells=[]
    for path,uv_set,uv_ids in tile_shells(groups,{group_id},fresh).get(group_id,()):
        fn=om.MFnMesh(path);_,shell_ids=uv_shells(fn,uv_set);shell_ids=np.array(shell_ids,dtype=int)
        points=np.array(fn.getUVs(uv_set),dtype=float).T;density=shell_densities(fn,uv_set,shell_ids)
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
            shells.append((mesh,ids,low,high,owner in new,surface,density[owner]));mesh['shells']+=1
    if not shells:return 0
    units=[[i] for i in range(len(shells))]
    if stacks:
        units=[]
        for new in (False,True):
            scope=[i for i,shell in enumerate(shells) if shell[4]==new]
            surfaces=[shells[i][5] for i in scope]
            units+=[[scope[i] for i in found] for found in matched_groups(surfaces,overlap_groups(surfaces))]
    lows=[np.min([shells[i][2] for i in unit],axis=0) for unit in units];highs=[np.max([shells[i][3] for i in unit],axis=0) for unit in units]
    # One factor per stack; a unit without a measurable area takes the typical one.
    units_density=[[shells[i][6] for i in unit if np.isfinite(shells[i][6]) and shells[i][6]>0] for unit in units]
    factors=np.array([1/np.median(found) if found else np.nan for found in units_density])
    known=np.isfinite(factors);factors[~known]=np.median(factors[known]) if known.any() else 1.
    factors/=max(float((high-low).max())*factor for low,high,factor in zip(lows,highs,factors)) or 1.
    sizes=[np.maximum((high-low)*factor,1e-6) for low,high,factor in zip(lows,highs,factors)]
    # The gaps keep every shell readable; the top band stays free for the name strip.
    gap=margin=.005;area=(.5,.45);boxes=[tuple(size.tolist()) for size in sizes]
    scale,placed=rect_layout(boxes,gap,margin,area)
    origin=np.array(tile_cell(slots[group_id]))
    for index,unit in enumerate(units):
        for i in unit:
            mesh,ids=shells[i][:2]
            mesh['after'][ids]=(mesh['after'][ids]-lows[index])*factors[index]*scale+origin+placed[index]
    entries=list({id(shell[0]):shell[0] for shell in shells}.values())
    for entry in entries:entry['after']=entry['after'].T.tolist()
    commit(entries)
    return len(shells)


def move_tiles(ids,step):
    """Move squares by half tiles together with their own shells inside; one Undo step."""
    import uv_straight as uv
    from uv_straight_pack_commit import commit
    groups=read();slots=tile_slots(groups)
    for group in groups:
        if group['id'] in ids:_editable(group)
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
        _save_all(groups)


def _group_nodes():
    """(is referenced, is in a namespace, name, UUID) of every node with groups: this scene's own first, then imported, then referenced."""
    # Polled by timers: a scene-wide cmds.ls is slow and suspected in timer crashes.
    # kAffect is the 'network' type.
    found=[];iterator=om.MItDependencyNodes(om.MFn.kAffect)
    while not iterator.isDone():
        node=om.MFnDependencyNode(iterator.thisNode())
        if node.hasAttribute(ATTR):found.append((node.isFromReferencedFile,':' in node.name(),node.name(),node.uuid().asString()))
        iterator.next()
    return sorted(found)


def _nodes():
    """Nodes whose groups may be changed here; groups from a reference belong to their own scene."""
    return [name for referenced,_,name,_ in _group_nodes() if not referenced]


def _own_node():
    """The node for new groups, or None: they never go into the namespace of an imported scene."""
    return next((name for name in _nodes() if ':' not in name),None)


def _mesh_name(path):
    return path.split('|')[-2].rpartition(':')[2]


def _relink(node,own,data,taken):
    """An import gives every node a new UUID, so its groups lose their meshes: find them again by topology and name,
    but not among the `taken` meshes of other nodes. Only `data` changes; the next edit of any group saves the result."""
    old=defaultdict(list)
    for group in data.get('groups',[]):
        for member in group['members']:old[member['mesh']].append((group['id'],member))
    if not old or data.get('node')==own or cmds.ls(list(old)):return
    space=node.rpartition(':')[0];sizes={m.get('count') for found in old.values() for _,m in found}
    meshes=defaultdict(dict);link={}
    for path in cmds.ls(type='mesh',long=True,noIntermediate=True) or []:
        if space and not path.rpartition('|')[2].startswith(space+':'):continue
        selection=om.MSelectionList();selection.add(path);fn=om.MFnMesh(selection.getDagPath(0))
        if None in sizes or fn.numPolygons in sizes:meshes[topology(fn)][fn.uuid().asString()]=_mesh_name(path)
    for topo,names in meshes.items():
        lost=[mesh for mesh,found in old.items() if any(m['topology']==topo for _,m in found)]
        free=set(names)-taken;found=True
        while found:
            found=False
            for mesh in lost:
                # An import may put a prefix before the name. Two candidates: one may be linked first, else neither is right.
                saved=old[mesh][0][1].get('name');same=[new for new in free if saved and ('_'+names[new]).endswith('_'+saved)]
                if mesh not in link and len(same)==1:link[mesh]=same[0];free.remove(same[0]);found=True
        lost=[mesh for mesh in lost if mesh not in link]
        # Copies of one mesh without saved names are interchangeable only when all of them are in the same groups.
        groups={str(sorted((group,m['uv_set'],m['topology'],m['faces']) for group,m in old[mesh])) for mesh in lost}
        if len(lost)==len(free) and len(groups)==1:link.update(zip(lost,free))
    for mesh,new in link.items():
        for _,member in old[mesh]:member['mesh']=new


def _editable(group):
    if group['_reference']:raise ValueError('This group comes from a referenced scene. Change it there, or add its shells to a group of this scene.')
    return group


def read():
    return copy.deepcopy(list(snapshot()))


def snapshot(state=None):
    """Shared read-only metadata cache; scene edits/Undo are validated by strings."""
    global _snapshot_state,_snapshot_groups
    state=fingerprint() if state is None else state
    if state==_snapshot_state:return _snapshot_groups
    groups=[];seen={};taken=set()
    for node,source,referenced,own in state:
        try:
            data=json.loads(source or '{}')
        except (ValueError,RuntimeError):
            raise ValueError('Cannot read saved UV groups: '+node)
        if data.get('format')!=1:raise ValueError('Unsupported UV group format: '+node)
        _relink(node,own,data,taken);taken.update(m['mesh'] for g in data.get('groups',[]) for m in g['members'])
        for group in data.get('groups',[]):
            first=seen.get(group['id'])
            if first is not None:
                # The same scene imported twice: one group with the shells of both copies.
                held={(m['mesh'],m['uv_set']) for m in first['members']}
                if first['_reference']==referenced:first['members']+=[m for m in group['members'] if (m['mesh'],m['uv_set']) not in held]
                continue
            item=seen[group['id']]=dict(group);item.pop('enabled',None)
            if item['kind']=='texel':
                item.setdefault('density',DEFAULT_DENSITY*item.get('factor',1.))
                item['factor']=item['density']/DEFAULT_DENSITY
            elif item['kind']=='pack':
                item.setdefault('mode','relative')
                item['strength']=1. if item['mode']=='absolute' else .85
            item.setdefault('visible',True);item['_node']=node;item['_reference']=referenced
            if referenced:item['visible']=True  # It could not be shown again from here.
            groups.append(item)
    _add_counts(groups)
    if any(g['_reference'] for g in groups):
        # Shells added to a group of this scene leave the referenced one, which cannot be rewritten.
        place=lambda g,m:(g['kind'],m['mesh'],m['uv_set'],m['topology']);held=defaultdict(set)
        for g in groups:
            for m in g['members']:
                if not g['_reference']:held[place(g,m)].update(m['faces'])
                elif place(g,m) in held:m['faces']=[f for f in m['faces'] if f not in held[place(g,m)]]
            if g['_reference']:g['members']=[m for m in g['members'] if m['faces']]
    # Texel Groups spread evenly over the density gradient by rank, not by value.
    from uv_straight_texel import gradient
    ranked=sorted((g for g in groups if g['kind']=='texel'),key=lambda g:(g['density'],g['name']))
    for index,group in enumerate(ranked):
        if not group.get('custom_color'):
            group['color']=list(gradient(index/(len(ranked)-1) if len(ranked)>1 else .5))
    _snapshot_state=state;_snapshot_groups=tuple(groups)
    return _snapshot_groups


def fingerprint():
    # The UUID tells a scene imported again after File > New from the one read before.
    return tuple((node,cmds.getAttr(node+'.'+ATTR),referenced,own) for referenced,_,node,own in _group_nodes())


def _save(groups,node=None):
    if node is None:
        node=cmds.createNode('network',name=':shellShifterUVGroups#',skipSelect=True)
        cmds.addAttr(node,longName=ATTR,dataType='string')
    clean=[{key:value for key,value in group.items() if not key.startswith('_')}
           for group in groups]
    # For _relink: the node that holds this text and the names of the meshes.
    for member in (m for group in clean for m in group['members']):
        found=cmds.ls(member['mesh'],long=True)
        if found:member['name']=_mesh_name(found[0])
    own=cmds.ls(node,uuid=True)[0]
    cmds.setAttr(node+'.'+ATTR,json.dumps(dict(format=1,node=own,groups=clean),sort_keys=True),type='string')
    return node


def _save_all(groups):
    for node in _nodes():_save([g for g in groups if g['_node']==node],node)


def get(group_id):
    matches=[g for g in read() if g['id']==group_id]
    if len(matches)!=1:raise ValueError('Select an existing UV group.')
    return matches[0]


def topology(fn):
    counts,vertices=fn.getVertices()
    return hashlib.sha256((str(tuple(counts))+str(tuple(vertices))).encode('ascii')).hexdigest()


def follow_edit(member,topo,count):
    """The member on its mesh as it is now, with `count` polygons, or None when it is lost. An edit may
    renumber any polygon, so only a group that held the whole mesh still knows its shells: all of them."""
    if member['topology']==topo:return member
    if member.get('count')!=len(member['faces']):return None
    return dict(member,topology=topo,count=count,faces=list(range(count)))


def _add_counts(groups):
    """Older scenes do not say how many polygons a mesh had. Polygons 0..n-1 in its only group were all of them."""
    owners=Counter((group['kind'],m['mesh'],m['uv_set']) for group in groups for m in group['members'])
    for group in groups:
        for m in group['members']:
            if 'count' not in m and owners[group['kind'],m['mesh'],m['uv_set']]==1 and m['faces'][-1:]==[len(m['faces'])-1]:
                m['count']=len(m['faces'])


def face_shells(mesh):
    counts,assigned=mesh.fn.getAssignedUVs(mesh.uv_set)
    faces=defaultdict(set);offset=0
    for index,count in enumerate(counts):
        ids=assigned[offset:offset+count];offset+=count
        if ids:faces[int(mesh.shell_ids[ids[0]])].add(index)
    return faces


def shell_member(mesh,owners):
    """The polygons of these UV shells as a group member, on the mesh as it is now."""
    faces=sorted({face for owner,values in face_shells(mesh).items() if owner in owners for face in values})
    return dict(mesh=mesh.fn.uuid().asString(),uv_set=mesh.uv_set,topology=topology(mesh.fn),count=mesh.fn.numPolygons,faces=faces)


def selection_members():
    import uv_straight as uv
    _,meshes=uv._selection();members=[];unique={}
    for mesh in meshes:
        key=(mesh.fn.uuid().asString(),mesh.uv_set)
        if key in unique:unique[key].selected.update(mesh.selected)
        else:unique[key]=mesh
    for mesh in unique.values():
        member=shell_member(mesh,{int(mesh.shell_ids[i]) for i in mesh.selected})
        if member['faces']:members.append(member)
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
    groups=read();node=_own_node()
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
    group=_editable(get(group_id))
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
    _editable(get(group_id))
    import uv_straight as uv
    # Every node: a scene imported twice holds the group in both of its nodes.
    with uv._undo('ShellShifter Delete UV Group'):_save_all([g for g in read() if g['id']!=group_id])


def assign(group_id,members=None,remove=False,undo=True):
    from contextlib import nullcontext
    import uv_straight as uv
    group=_editable(get(group_id));members=selection_members() if members is None else members
    incoming={(m['mesh'],m['uv_set']):m for m in members}
    groups=read()
    for item in groups:
        if item['kind']!=group['kind']:continue
        updated=[]
        for member in item['members']:
            addition=incoming.get((member['mesh'],member['uv_set']))
            if addition is not None:
                now=follow_edit(member,addition['topology'],addition.get('count',0))
                if now is None:
                    # Lost after an edit: these shells replace it here; another group waits for its own shells.
                    if item['id']!=group_id:updated.append(member)
                    continue
                member=now
            faces=set(member['faces'])
            if addition is not None:faces-=set(addition['faces'])
            if faces:updated.append(dict(member,faces=sorted(faces)))
        if item['id']==group_id and not remove:
            for member in members:
                existing=next((m for m in updated if (m['mesh'],m['uv_set'])==(member['mesh'],member['uv_set'])),None)
                if existing is None:updated.append(copy.deepcopy(member))
                else:existing.update(member,faces=sorted(set(existing['faces'])|set(member['faces'])))
        # Remove only affects the chosen group; Add transfers membership within this type.
        if not remove or item['id']==group_id:item['members']=updated
    slots=tile_slots(groups)
    for item in groups:
        if item['id'] in slots:item['slot']=slots[item['id']]
    with uv._undo('ShellShifter Assign UV Group') if undo else nullcontext():
        _save_all(groups)


def add_selection(group_id,resolution):
    """Add the selected shells by hand. In a Texel Group they take its density at once, each around its own center."""
    import uv_straight as uv
    from uv_straight_texel import set_density
    group=get(group_id)
    with uv._undo('ShellShifter Assign UV Group'):
        assign(group_id,undo=False)
        if group['kind']=='texel':set_density(group['density'],resolution)


def keep_size(members,minimum):
    """Remember shells enlarged by Fix Small / Thin Shells: Pack UVs keeps them at least `minimum` UV units thick.
    These groups have no menu, but the scene saves them, Undo and mesh edits reach them, as with the other kinds."""
    groups=read();group=next((g for g in groups if g['kind']=='small' and g['minimum']==minimum and not g['_reference']),None)
    if group is None:
        node=_own_node()
        group=dict(id=uuid.uuid4().hex,kind='small',minimum=minimum,members=[])
        _save([g for g in groups if g['_node']==node]+[group],node)
    assign(group['id'],members,undo=False)


def follow_cleanup(fn,destination,kept):
    """Cleanup merges removed UV sets into `destination`: group members move along in whole shells.
    Returns [(plug, text)] for the caller's undoable modifier."""
    from types import SimpleNamespace
    own=fn.uuid().asString();stored=[]
    for name in _nodes():
        selection=om.MSelectionList();selection.add(name+'.'+ATTR);plug=selection.getPlug(0)
        try:data=json.loads(plug.asString() or '{}')
        except ValueError:continue
        if not plug.isLocked:stored.append((plug,data))
    found=[(group['kind'],member) for _,data in stored for group in data.get('groups',[]) for member in group['members'] if member['mesh']==own]
    if all(member['uv_set'] in kept for _,member in found):return []
    _add_counts([group for _,data in stored for group in data.get('groups',[])])
    topo=topology(fn);held=defaultdict(set);result=[]
    shells=face_shells(SimpleNamespace(fn=fn,uv_set=destination,shell_ids=uv_shells(fn,destination)[1])).values()
    for kind,member in found:
        if member['uv_set']==destination:held[kind].update((follow_edit(member,topo,fn.numPolygons) or member)['faces'])
    for plug,data in stored:
        changed=False
        for group in data.get('groups',[]):
            for member in [m for m in group['members'] if m['mesh']==own and m['uv_set'] not in kept]:
                now=follow_edit(member,topo,fn.numPolygons)
                if now is None:continue
                faces=set(now['faces']);taken=held[group['kind']]
                moved={face for shell in shells if shell<=faces and not shell&taken for face in shell}
                if not moved:continue
                taken|=moved;changed=True;group['members'].remove(member)
                target=next((m for m in group['members'] if (m['mesh'],m['uv_set'],m['topology'])==(own,destination,topo)),None)
                if target is None:group['members'].append(dict(now,uv_set=destination,faces=sorted(moved)))
                else:target['faces']=sorted(moved.union(target['faces']))
        if changed:result.append((plug,json.dumps(data,sort_keys=True)))
    return result


def paths(group,topologies=None):
    """Live meshes of the group's members. Share one `topologies` dict between groups read in
    the same pass: hashing a large mesh is slow, and the dict must not outlive that pass."""
    result=[];topologies={} if topologies is None else topologies
    for member in group['members']:
        for name in cmds.ls(member['mesh'],long=True) or []:
            selection=om.MSelectionList();selection.add(name)
            try:
                path=selection.getDagPath(0);fn=om.MFnMesh(path)
                if name not in topologies:topologies[name]=topology(fn)
                now=follow_edit(member,topologies[name],fn.numPolygons)
                if now is not None and member['uv_set'] in fn.getUVSetNames():result.append((path,now))
            except RuntimeError:pass
    return result


def resolve(meshes,strict=True):
    """Resolve full current shells; reject a sewn chart spanning group boundaries.
    'lost' names groups that no longer know their shells on an edited mesh, while some of its shells have no group.
    'small' shells, see keep_size, never stop the caller: without their mark they are packed as usual."""
    groups=snapshot();result={id(mesh):{'texel':{},'pack':{},'small':{},'lost':[]} for mesh in meshes}
    for mesh in meshes:
        key=(mesh.fn.uuid().asString(),mesh.uv_set)
        if not any((m['mesh'],m['uv_set'])==key for g in groups for m in g['members']):continue
        shells=face_shells(mesh);topo=topology(mesh.fn)
        for kind in ('texel','pack','small'):
            lost=[]
            for group in (g for g in groups if g['kind']==kind):
                members=[follow_edit(m,topo,mesh.fn.numPolygons) for m in group['members'] if (m['mesh'],m['uv_set'])==key]
                if not members:continue
                if None in members:lost.append(group.get('name'));continue
                faces={f for m in members for f in m['faces']}
                for owner,current in shells.items():
                    if not current & faces:continue
                    if not current<=faces or owner in result[id(mesh)][kind]:
                        if strict and kind!='small':raise ValueError('A UV shell crosses group boundaries. Reassign the complete shell: '+group['name'])
                        result[id(mesh)][kind].pop(owner,None);continue
                    result[id(mesh)][kind][owner]=group
            if kind!='small' and len(result[id(mesh)][kind])<len(shells):result[id(mesh)]['lost']+=lost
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
            now=follow_edit(member,topo,fn.numPolygons)
            if now is not None:faces.update(now['faces'])
    return frozenset(faces)


def select(group_id,extra=()):
    """`extra`: members to select along with the group, see strays."""
    import uv_straight as uv
    group=get(group_id);group['members']+=extra;components=[]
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
