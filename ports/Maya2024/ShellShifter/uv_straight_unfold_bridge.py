"""Run Maya's unchanged harmonic Relax on bounded, disposable island batches.

untangleUV spends time on the containing mesh even for a small UV selection.
Copy only complete selected UV islands, keeping geometry, UV topology, pins
and world transform. Read all results before committing once to the source.
Scratch work has no undo entries; the source commit remains fully undoable.
"""
from collections import defaultdict
from types import SimpleNamespace
import time
import uuid
import maya.cmds as cmds
import maya.api.OpenMaya as om


def batches(mesh,ids,limit=384):
    islands=defaultdict(set)
    for uv in sorted(ids):islands[mesh.shell_ids[uv]].add(uv)
    batch=set()
    for island in islands.values():
        if batch and len(batch)+len(island)>limit:yield batch;batch=set()
        batch.update(island)
    if batch:yield batch


def _on_copies(mesh,ids,coordinates,solve,pins=None):
    """Run solve(scratch) on copies of complete islands and return their UVs."""
    pins=pins or {}
    points=mesh.fn.getPoints();faces=defaultdict(list)
    for uvs,vertices in zip(mesh.faces,mesh.face_vertices):
        if uvs and uvs[0] in ids:
            if not set(uvs)<=ids:raise ValueError('Unfold bridge requires complete UV islands.')
            faces[mesh.shell_ids[uvs[0]]].append((uvs,vertices))
    result={};count=0
    recording=cmds.undoInfo(query=True,state=True)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        for batch in batches(mesh,ids):
            selected=[face for owner in sorted({mesh.shell_ids[i] for i in batch}) for face in faces[owner]]
            if not selected:continue
            uv_ids=sorted({i for uvs,_ in selected for i in uvs});uv_index={i:n for n,i in enumerate(uv_ids)}
            vertices=sorted({i for _,face in selected for i in face});vertex_index={i:n for n,i in enumerate(vertices)}
            counts=[len(uvs) for uvs,_ in selected]
            parent=None
            try:
                parent=cmds.createNode('transform',name='SS_UnfoldScratch_'+uuid.uuid4().hex[:12],skipSelect=True)
                cmds.setAttr(parent+'.visibility',False)
                cmds.xform(parent,worldSpace=True,matrix=list(mesh.path.inclusiveMatrix()))
                selection=om.MSelectionList();selection.add(parent);parent_object=selection.getDependNode(0)
                fn=om.MFnMesh();fn.create([points[i] for i in vertices],counts,
                    [vertex_index[i] for _,face in selected for i in face],parent=parent_object)
                uv_set=fn.currentUVSetName()
                # The scratch set's name is independent of the source's set.
                fn.setUVs([coordinates[i][0] for i in uv_ids],[coordinates[i][1] for i in uv_ids],uv_set)
                fn.assignUVs(counts,[uv_index[i] for uvs,_ in selected for i in uvs],uv_set)
                name=fn.fullPathName()
                components=lambda values:['{}.map[{}]'.format(name,i) for i in sorted(values)]
                by_weight=defaultdict(list)
                for i in uv_ids:
                    if i in pins:by_weight[pins[i]].append(uv_index[i])
                for weight,pinned in by_weight.items():cmds.polyPinUV(components(pinned),operation=0,value=weight,uvSetName=uv_set)
                scratch=SimpleNamespace(name=name,path=fn.getPath(),fn=fn,uv_set=uv_set,components=components)
                scratch.index=uv_index
                solve(scratch)
                u,v=fn.getUVs(uv_set)
                result.update({i:(u[n],v[n]) for n,i in enumerate(uv_ids)})
                count+=1
            finally:
                if parent is not None and cmds.objExists(parent):cmds.delete(parent)
    finally:cmds.undoInfo(stateWithoutFlush=recording)
    return result,count


def separate(mesh,start,loose=None):
    """Resolve self-overlaps of valid UV disks, or folds among their loose UVs, with Maya's Unfold3D on scratch copies."""
    import uv_straight as uv
    uv._ensure_unfold3d()
    def solve(scratch):
        cmds.u3dUnfold(scratch.components(n for i,n in scratch.index.items() if loose is None or i in loose),
                       ite=5,p=0,bi=1,tf=1,ms=1024,rs=0)
    return _on_copies(mesh,set(start),start,solve)[0]


def relax(mesh,ids,iterations,fixed=None):
    import uv_straight as uv
    from uv_straight_solver import write_batch
    ids=set(ids);started=time.perf_counter()
    fixed={} if fixed is None else {i:tuple(p) for i,p in fixed.items() if i in ids}
    u,v=mesh.fn.getUVs(mesh.uv_set)
    coordinates={i:fixed.get(i,(u[i],v[i])) for i in ids}
    weights=cmds.polyPinUV(mesh.components(ids),query=True,value=True) or []
    pins={i:w for i,w in zip(sorted(ids),weights) if w>0}
    # Temporary pins live on scratch copies only; source pin weights stay intact.
    pins.update({i:1. for i in fixed})
    def solve(scratch):
        held={n for i,n in scratch.index.items() if i in fixed}
        free=set(scratch.index.values())-held
        if held:uv._maya_relax_bridge(scratch,free,{},iterations,pin_unselected=True)
        else:uv._maya_relax_bridge(scratch,free,{},iterations)
    result,count=_on_copies(mesh,ids,coordinates,solve,pins)
    result.update(fixed)
    # If a batch failed, no coordinates from previous batches reached the mesh.
    write_batch([(mesh,result)])
    return dict(batches=count,uvs=len(result),seconds=time.perf_counter()-started)
