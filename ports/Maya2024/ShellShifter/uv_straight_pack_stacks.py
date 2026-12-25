"""Identify existing UV overlaps and coincident outlines; no Maya or Qt access."""
from collections import Counter, defaultdict
from itertools import product
import math
from uv_straight_deps import np


def overlap_groups(surfaces, progress=None):
    """Connected components of positive-area overlaps, in absolute UV space.

    Broad phases use shell bounds and lazy triangle trees. The final separating
    axis test uses actual triangles, so touching borders and holes stay separate.
    There is no pixel grid, tile restriction, or topology/outline requirement.
    """
    triangles=[];bounds=[];trees={};parents=list(range(len(surfaces)))
    signatures={};representatives=[];overlap_cache={}
    for surface_index, surface in enumerate(surfaces):
        if progress: progress('Reading UV stacks...', surface_index, len(surfaces))
        points=np.asarray(surface,dtype=np.float64).reshape(-1,3,2)
        if not np.isfinite(points).all():raise ValueError('Invalid UV overlap coordinates.')
        if len(points):
            a,b=points[:,1]-points[:,0],points[:,2]-points[:,0]
            points=points[np.abs(a[:,0]*b[:,1]-a[:,1]*b[:,0])>0.]
        triangles.append(points)
        signature=(points.shape,points.tobytes())
        representatives.append(signatures.setdefault(signature,surface_index))
        bounds.append((points.min(axis=(0,1)),points.max(axis=(0,1))) if len(points) else None)

    def root(i):
        while parents[i]!=i:
            parents[i]=parents[parents[i]];i=parents[i]
        return i

    def tree(points):
        low=points.min(axis=(0,1));high=points.max(axis=(0,1))
        if len(points)<=8:return low,high,points,None
        axis=int(np.argmax(high-low));order=np.argsort(points[:,:,axis].mean(axis=1),kind='stable')
        middle=len(order)//2
        return low,high,tree(points[order[:middle]]),tree(points[order[middle:]])

    def bounds_overlap(a,b):
        # Tiny two-coordinate arrays cost more to dispatch than these scalar tests.
        return (min(a[1][0],b[1][0])>max(a[0][0],b[0][0]) and
                min(a[1][1],b[1][1])>max(a[0][1],b[0][1]))

    def intersects(a,b):
        # At most 64 triangle pairs per leaf. Work near their common origin to
        # retain precision for UVs in distant UDIMs, without rounding vertices.
        origin=np.minimum(a.min(axis=(0,1)),b.min(axis=(0,1)))
        a=a-origin;b=b-origin
        first=np.repeat(a,len(b),axis=0);second=np.tile(b,(len(a),1,1))
        edges=np.concatenate((np.roll(first,-1,axis=1)-first,np.roll(second,-1,axis=1)-second),axis=1)
        axes=np.stack((-edges[:,:,1],edges[:,:,0]),axis=-1)
        pa=np.einsum('pvc,pac->pav',first,axes);pb=np.einsum('pvc,pac->pav',second,axes)
        overlap=np.minimum(pa.max(axis=2),pb.max(axis=2))-np.maximum(pa.min(axis=2),pb.min(axis=2))
        tolerance=np.finfo(np.float64).eps*32*np.maximum(np.abs(pa).max(axis=2),np.abs(pb).max(axis=2))
        return bool(np.any(np.all(overlap>tolerance,axis=1)))

    def calculate_overlap(i,j):
        for index in (i,j):
            if index not in trees:trees[index]=tree(triangles[index])
        pending=[(trees[i],trees[j])]
        steps=0
        while pending:
            steps+=1
            if progress and steps % 64 == 0: progress('Checking UV stacks...')
            a,b=pending.pop()
            if not bounds_overlap(a,b):continue
            if a[3] is None and b[3] is None:
                if intersects(a[2],b[2]):return True
            elif b[3] is None or (a[3] is not None and np.prod(a[1]-a[0])>=np.prod(b[1]-b[0])):
                pending.extend(((a[2],b),(a[3],b)))
            else:pending.extend(((a,b[2]),(a,b[3])))
        return False

    def surfaces_overlap(i,j):
        # Exactly equal arrays share the same BVH and the same SAT result.
        # No coordinate rounding or approximate shape matching is involved.
        i,j=representatives[i],representatives[j]
        key=(min(i,j),max(i,j))
        if key not in overlap_cache:
            result=calculate_overlap(i,j)
            if len(overlap_cache)>=65536:overlap_cache.clear()
            overlap_cache[key]=result
        return overlap_cache[key]

    active=[]
    low=np.asarray([b[0] if b is not None else (0.,0.) for b in bounds],dtype=np.float64).reshape(-1,2)
    high=np.asarray([b[1] if b is not None else (0.,0.) for b in bounds],dtype=np.float64).reshape(-1,2)
    for position, i in enumerate(sorted((i for i,b in enumerate(bounds) if b is not None),key=lambda i:(low[i,0],i))):
        if progress: progress('Checking UV stacks...', position, len(surfaces))
        if active:
            ids=np.asarray(active,dtype=np.intp)
            ids=ids[high[ids,0]>low[i,0]]
            active=ids.tolist()
            # Preserve sweep order and strict boundary comparisons. Only the
            # broad phase is batched; all candidates retain the same triangle SAT.
            candidates=ids[(high[ids,1]>low[i,1]) & (low[ids,1]<high[i,1])]
            for candidate,j in enumerate(candidates.tolist()):
                if progress and candidate % 64 == 0: progress('Checking UV stacks...', position, len(surfaces))
                if root(i)!=root(j) and surfaces_overlap(i,j):
                    parents[root(i)]=root(j)
        active.append(i)
    result=defaultdict(list)
    for i in range(len(surfaces)):result[root(i)].append(i)
    return sorted(result.values(),key=lambda group:group[0])


def matched_groups(surfaces, groups, ratio=.8, grid=512):
    """Split overlap groups: two shells stack when their common area is at least
    `ratio` of the larger shell. Areas use the same scanline union as Packing."""
    from uv_straight_pack_metrics import union_area
    result=[]
    for group in groups:
        if len(group)<2:result.append(list(group));continue
        points=[np.asarray(surfaces[i],dtype=np.float64).reshape(-1,3,2) for i in group]
        low=np.min([p.min(axis=(0,1)) for p in points if len(p)],axis=0)
        high=np.max([p.max(axis=(0,1)) for p in points if len(p)],axis=0)
        # One local frame per group keeps all three areas on the same scanlines.
        extent=max(float((high-low).max()),1e-12)
        local=[(p-low)/extent for p in points];size=tuple(float(v) for v in (high-low)/extent)
        area=lambda p:union_area(p,grid,size) if len(p) else 0.
        areas=[area(p) for p in local];boxes=[(p.min(axis=(0,1)),p.max(axis=(0,1))) if len(p) else None for p in local]
        parents=list(range(len(group)))
        def root(i):
            while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
            return i
        for i in range(len(group)):
            for j in range(i+1,len(group)):
                if root(i)==root(j) or boxes[i] is None or boxes[j] is None:continue
                need=ratio*max(areas[i],areas[j])
                # The common area is at most the smaller shell and the common box.
                common=np.minimum(boxes[i][1],boxes[j][1])-np.maximum(boxes[i][0],boxes[j][0])
                common=np.prod(np.maximum(common,0.))
                if min(areas[i],areas[j])<need or common<need:continue
                # Shells thinner than a scanline measure zero: compare their boxes instead.
                if need==0. and common<ratio*max(np.prod(high-low) for low,high in (boxes[i],boxes[j])):continue
                same=local[i].shape==local[j].shape and np.array_equal(local[i],local[j])
                if same or areas[i]+areas[j]-area(np.concatenate((local[i],local[j])))>=need:
                    parents[root(i)]=root(j)
        split={}
        for i,index in enumerate(group):split.setdefault(root(i),[]).append(index)
        result.extend(split.values())
    return sorted((sorted(g) for g in result),key=lambda g:g[0])


def _outline_edges(edges, points):
    adjacent=defaultdict(list)
    for a,b in edges:adjacent[a].append(b);adjacent[b].append(a)
    if any(len(neighbors)!=2 for neighbors in adjacent.values()):
        return [tuple(sorted((points[a],points[b]))) for a,b in edges]
    remaining=set(edges);result=[]
    while remaining:
        a,b=min(remaining);remaining.remove((a,b))
        loop=[a];previous,current=a,b
        while current!=a:
            loop.append(current)
            following=next(i for i in adjacent[current] if i!=previous)
            remaining.discard(tuple(sorted((current,following))))
            previous,current=current,following
        polygon=[points[i] for i in loop]
        # Different mesh tessellations may split the same straight UV outline.
        changed=True
        while changed and len(polygon)>3:
            changed=False
            for i,b in enumerate(polygon):
                a,c=polygon[i-1],polygon[(i+1)%len(polygon)]
                dx,dy=c[0]-a[0],c[1]-a[1];length=math.hypot(dx,dy)
                cross=abs((b[0]-a[0])*dy-(b[1]-a[1])*dx)
                between=(b[0]-a[0])*(b[0]-c[0])+(b[1]-a[1])*(b[1]-c[1])
                if length>0 and cross<=length*1e-7 and between<=1e-14:
                    polygon.pop(i);changed=True;break
        result.extend(tuple(sorted((a,b))) for a,b in zip(polygon,polygon[1:]+polygon[:1]))
    return result


def signatures(faces, shell_ids, points):
    edges=Counter(tuple(sorted((a,b))) for face in faces
                  for a,b in zip(face,face[1:]+face[:1]))
    outlines=defaultdict(list)
    for (a,b),count in edges.items():
        if count != 1: continue
        # Absolute coordinates prevent stacking identical shapes at different
        # atlas positions. Imported copies can differ by a few float ULPs.
        outlines[shell_ids[a]].append((a,b))
    return {owner:dict(raw=tuple(sorted(tuple(sorted((points[a],points[b]))) for a,b in outline)),
                       outline=tuple(sorted(_outline_edges(outline,points))))
            for owner,outline in outlines.items()}


def _segments_cover(source, target, tolerance):
    """Prove every source edge lies in the union of target-edge corridors.

    Project nearby target segments onto each source line. Their intervals are
    expanded only by the remaining Euclidean distance budget, then unioned.
    This handles different subdivisions without sampling long edges or
    merging different holes or crossing-edge topologies.
    """
    a,b=target[:,0,:],target[:,1,:]
    for start,end in source:
        delta=end-start;length=float(np.linalg.norm(delta))
        if length<=1e-15:
            v=b-a;offset=start-a
            t=np.clip((offset*v).sum(axis=1)/np.maximum((v*v).sum(axis=1),1e-30),0.,1.)
            if np.min(np.linalg.norm(offset-t[:,None]*v,axis=1))>tolerance:return False
            continue
        direction=delta/length
        offset_a,offset_b=a-start,b-start
        perpendicular=np.maximum(np.abs(offset_a[:,0]*direction[1]-offset_a[:,1]*direction[0]),
                                 np.abs(offset_b[:,0]*direction[1]-offset_b[:,1]*direction[0]))
        valid=perpendicular<=tolerance
        if not valid.any():return False
        first,last=offset_a[valid]@direction,offset_b[valid]@direction
        extra=np.sqrt(np.maximum(0.,tolerance*tolerance-perpendicular[valid]**2))
        left,right=np.minimum(first,last)-extra,np.maximum(first,last)+extra
        covered=0.
        for i in np.argsort(left):
            if left[i]>covered+1e-14:break
            covered=max(covered,float(right[i]))
            if covered>=length-1e-14:break
        if covered<length-1e-14:return False
    return True


def _same_outline(a,b,tolerance):
    return bool(len(a) and len(b) and _segments_cover(a,b,tolerance) and _segments_cover(b,a,tolerance))


def groups(keys, tolerance=1e-5):
    buckets=defaultdict(list); result=[]; shapes=[]
    cell_size=max(.001,tolerance*4)
    for index,key in enumerate(keys):
        if not key:
            result.append([index]);shapes.append(None);continue
        variants=([np.asarray(key[name],dtype=float) for name in ('raw','outline')]
                  if isinstance(key,dict) else [np.asarray(key,dtype=float)])
        edges=variants[0]
        points=edges.reshape(-1,2)
        box=np.concatenate((points.min(axis=0),points.max(axis=0)))
        cell=tuple(math.floor(v/cell_size) for v in box)
        found=None
        candidates=set()
        for length in {len(edge) for edge in variants} | {-1}:
            for delta in product((-1,0,1),repeat=4):
                bucket=(length,)+tuple(a+b for a,b in zip(cell,delta))
                candidates.update(buckets.get(bucket,()))
        for candidate in sorted(candidates):
            others,other_box=shapes[candidate]
            if np.max(np.abs(box-other_box))>tolerance:continue
            if tolerance>1e-5:
                overlap=np.minimum(box[2:],other_box[2:])-np.maximum(box[:2],other_box[:2])
                extent=np.maximum(box[2:]-box[:2],other_box[2:]-other_box[:2])
                if np.any(overlap<extent*.9):continue
            for edges,other in ((a,b) for a in variants for b in others if len(a)==len(b)):
                direct=np.max(np.abs(edges-other),axis=(1,2))
                reverse=np.max(np.abs(edges-other[:,::-1,:]),axis=(1,2))
                if np.all(np.minimum(direct,reverse)<=tolerance):
                    found=candidate;break
                # Sorting can change at nearly vertical/horizontal edges.
                # Compare unordered segments with bounded temporary arrays.
                compatible=True;covered=np.zeros(len(other),dtype=bool)
                for start in range(0,len(edges),32):
                    part=edges[start:start+32,None,:,:]
                    d=np.max(np.abs(part-other[None,:,:,:]),axis=(2,3))
                    r=np.max(np.abs(part-other[None,:,::-1,:]),axis=(2,3))
                    matches=np.minimum(d,r)<=tolerance
                    if not np.all(matches.any(axis=1)):compatible=False;break
                    covered|=matches.any(axis=0)
                if compatible and covered.all():found=candidate;break
            if found is None and _same_outline(variants[-1],others[-1],tolerance):found=candidate
            if found is not None:break
        if found is None:
            found=len(result);result.append([]);shapes.append((variants,box))
            for length in {len(edge) for edge in variants} | {-1}:buckets[(length,)+cell].append(found)
        result[found].append(index)
    return result
