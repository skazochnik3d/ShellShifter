"""Vectorized metric warmup and per-mesh transactions for Unfold/Relax."""
from collections import defaultdict
from copy import copy
import heapq
import os
import time
from uv_straight_deps import np
last_run={}
GUIDED_STEPS=60


def warmup(positions, neighbors, locked, stiff_edges, anchors, anchor_weight,
           orientation, iterations, adaptive=False, diagnostics=None):
    """The original Jacobi update, with the same sequential inversion repair."""
    if not iterations:return positions
    ids=sorted(positions);index={uv:n for n,uv in enumerate(ids)};count=len(ids)
    links=[(index[i],index[j],length,100. if tuple(sorted((i,j))) in stiff_edges else 1.)
           for i in ids for j,length in neighbors[i].items()]
    if not links:return positions
    a=np.array([e[0] for e in links]);b=np.array([e[1] for e in links])
    rest=np.array([e[2] for e in links]);weights=np.array([e[3] for e in links])
    p=np.array([positions[i] for i in ids],dtype=float)
    target=np.array([anchors[i] for i in ids]);free=np.array([[d not in locked[i] for d in (0,1)] for i in ids])
    aw=np.array([anchor_weight*(3. if locked[i] else 1.) for i in ids])
    triangles=np.array([[index[i] for i in tri] for tri in orientation],dtype=int).reshape(-1,3)
    signs=np.array([v[0] for v in orientation.values()]);minimum=np.array([v[1] for v in orientation.values()])
    span=max(float(np.ptp(p,axis=0).max()),1e-12);stable=0;completed=0
    incident = None;best = None;since = 0
    corners_of, sign_of, floor_of, free_of = triangles.tolist(), signs.tolist(), minimum.tolist(), free.tolist()
    for iteration in range(iterations):
        check=adaptive and iteration>=19 and iteration%5==4
        previous=p.copy() if check else None
        delta=p[a]-p[b];distance=np.hypot(delta[:,0],delta[:,1]);valid=distance>=1e-10
        w=weights*valid;total=np.bincount(a,weights=w,minlength=count)
        wanted=p[b]+delta*(rest/np.maximum(distance,1e-30))[:,None]
        sums=np.column_stack([np.bincount(a,weights=w*wanted[:,d],minlength=count) for d in (0,1)])
        proposed=(sums+aw[:,None]*target)/np.maximum(total+aw,1e-30)[:,None]
        p+=np.where(free&(total>0)[:,None],.5*(proposed-p),0.)
        ab=p[triangles[:,1]]-p[triangles[:,0]];ac=p[triangles[:,2]]-p[triangles[:,0]]
        completed=iteration+1
        bad = signs*(ab[:,0]*ac[:,1]-ab[:,1]*ac[:,0]) < minimum
        if not bad.any():
            if check:
                stable=stable+1 if float(np.max(np.abs(p-previous)))<=span*1e-7 else 0
                if stable>=3:break
            continue
        stable=0
        if adaptive:
            # Folds that repairs cannot remove used to run every iteration for nothing.
            count_bad=int(bad.sum())
            if best is None or count_bad<best:best=count_bad;since=iteration
            elif iteration-since>=40:break
        # Repairs may affect the following triangle. Preserve the original
        # Gauss-Seidel order rather than correcting all bad faces in parallel.
        if incident is None:
            incident = [[] for _ in ids]
            for row, corners in enumerate(corners_of):
                for v in corners:
                    incident[v].append(row)
        pending = np.flatnonzero(bad).tolist()
        # Plain floats: NumPy calls on single triangles dominated folded shells.
        bad = bad.tolist();q = p.tolist()
        while pending:
            row = heapq.heappop(pending)
            tri,sign,floor = corners_of[row],sign_of[row],floor_of[row]
            (ax,ay),(bx,by),(cx,cy) = (q[i] for i in tri)
            area=sign*((bx-ax)*(cy-ay)-(by-ay)*(cx-ax))
            if area>=floor:continue
            gradient=[(gx*free_of[i][0],gy*free_of[i][1]) for i,(gx,gy) in
                      zip(tri,((by-cy,cx-bx),(cy-ay,ax-cx),(ay-by,bx-ax)))]
            denom=0.
            for gx,gy in gradient:denom+=gx*gx;denom+=gy*gy
            if denom<1e-16:continue
            amount=.35*min((floor-area)/denom,.25)*sign
            for i,(gx,gy) in zip(tri,gradient):
                q[i][0]+=amount*gx;q[i][1]+=amount*gy
                for other in incident[i]:
                    if other>row and not bad[other]:
                        bad[other] = True
                        heapq.heappush(pending,other)
        p = np.array(q)
    if diagnostics is not None:diagnostics['warmup_iterations']=completed
    return {i:list(p[index[i]]) for i in ids}


def inverse_factor(matrix):
    """Inverse of the Cholesky factor of a symmetric positive definite matrix.

    LAPACK's threaded inv is 10-20 times slower on the 80-1000 rows used here, and
    inverting halves of the matrix itself loses the long strips to rounding.
    """
    def invert(lower):
        count = len(lower)
        if count <= 32:
            return np.linalg.inv(lower)
        half = count//2
        result = np.zeros_like(lower)
        first = result[:half, :half] = invert(lower[:half, :half])
        second = result[half:, half:] = invert(lower[half:, half:])
        result[half:, :half] = -second @ (lower[half:, :half] @ first)
        return result
    return invert(np.linalg.cholesky(matrix))


def direct_system(labels,mask,degree,a,b,weights):
    """Reuse one SPD inverse across local/global iterations; large maps use CG."""
    count=len(mask);free=np.flatnonzero(mask)
    # shortcut: dense inverse up to 1024 variables (8 MB), a sparse factorization beyond that.
    if count>1024 or not len(free):return None
    matrix=np.diag(degree)
    cross=labels[a]!=labels[b]
    np.add.at(matrix,(labels[a[cross]],labels[b[cross]]),-weights[cross])
    np.add.at(matrix,(labels[b[cross]],labels[a[cross]]),-weights[cross])
    try:
        inverse=inverse_factor(matrix[np.ix_(free,free)]);inverse=inverse.T@inverse
        if not np.isfinite(inverse).all():return None
        return free,inverse
    except np.linalg.LinAlgError:return None


def block_solver(elements, free):
    """Exact solver for sparse SPD systems assembled from small dense element blocks.

    Breadth-first levels only touch their neighbours, so the matrix is block
    tridiagonal: long strips give tiny blocks, square charts about sqrt(n).
    Returns factor(blocks) -> solve(rhs); one ordering serves many factorizations.
    """
    count, width = len(free), elements.shape[1]
    flat = elements.ravel()
    starts = np.concatenate(([0], np.cumsum(np.bincount(flat, minlength=count))))
    owner = np.argsort(flat, kind='stable') // width

    def levels(start):
        level = np.where(free, -1, -2)
        front = np.array([start]); level[start] = 0; depth = scanned = 0
        while True:
            size = starts[front+1] - starts[front]
            offset = np.repeat(starts[front] - np.cumsum(size) + size, size)
            reach = elements[owner[offset + np.arange(size.sum())]].ravel()
            following = np.unique(reach[level[reach] == -1])
            if not len(following):
                left = np.flatnonzero(level[scanned:] == -1)
                if not len(left):
                    return level, front
                scanned += left[0]; following = np.array([scanned])
            depth += 1; level[following] = depth; front = following

    # Thin levels are merged: many tiny NumPy calls cost more than small dense blocks.
    group = np.zeros(1, dtype=int); level = np.zeros(count, dtype=int)
    if free.sum() > 48:
        level, last = levels(np.flatnonzero(free)[0])
        level, _ = levels(last[0])
        group = np.empty(level.max()+1, dtype=int); block = total = 0
        for k, size in enumerate(np.bincount(level[free])):
            if total and total + size > 48:
                block += 1; total = 0
            group[k] = block; total += size
    block = np.where(free, group[level], -1)
    sizes = np.bincount(block[free], minlength=1); last = len(sizes)-1
    if (sizes.astype(float)**2).sum() > 2.5e7:
        # shortcut: past about 30 000 UVs in one shell the blocks outgrow memory, so iterate there.
        return lambda blocks: _conjugate_gradients(elements, blocks, free)
    order = np.argsort(np.where(free, block, last+1), kind='stable')[:sizes.sum()]
    begin = np.concatenate(([0], np.cumsum(sizes)))
    local = np.zeros(count, dtype=int); local[order] = np.arange(len(order)) - begin[block[order]]
    row, col = np.repeat(elements, width, axis=1).ravel(), np.tile(elements, width).ravel()
    keep = np.flatnonzero(free[row] & free[col] & (block[row] >= block[col]))
    row, col = row[keep], col[keep]
    kind = 2*block[row] + (block[row] > block[col])
    split = np.argsort(kind, kind='stable')
    cuts = np.searchsorted(kind[split], np.arange(2*last+3))
    keep, row, col = keep[split], local[row[split]], local[col[split]]

    def factor(blocks):
        values = blocks.reshape(-1)[keep]
        def dense(k, a, b):
            part = slice(cuts[k], cuts[k+1])
            return np.bincount(row[part]*b + col[part], weights=values[part], minlength=a*b).reshape(a, b)
        inverse, coupling = [], []
        try:
            for k, size in enumerate(sizes):
                diagonal = dense(2*k, size, size)
                if k:
                    coupling.append(dense(2*k+1, size, sizes[k-1]) @ inverse[-1].T)
                    diagonal -= coupling[-1] @ coupling[-1].T
                inverse.append(inverse_factor(diagonal))
        except np.linalg.LinAlgError:
            return None
        def solve(rhs):
            parts = [rhs[order[begin[k]:begin[k+1]]] for k in range(last+1)]
            for k in range(last+1):
                parts[k] = inverse[k] @ (parts[k] - coupling[k-1] @ parts[k-1] if k else parts[k])
            for k in range(last, -1, -1):
                parts[k] = inverse[k].T @ (parts[k] - coupling[k].T @ parts[k+1] if k < last else parts[k])
            result = np.zeros(count); result[order] = np.concatenate(parts)
            return result
        return solve
    return factor


def _conjugate_gradients(elements, blocks, free):
    """Matrix-free fallback of block_solver for shells whose blocks would not fit in memory."""
    def gather(values):
        return np.bincount(elements.ravel(), weights=values.ravel(), minlength=len(free))*free
    scale = free/np.maximum(gather(np.diagonal(blocks, axis1=1, axis2=2)), 1e-30)
    def solve(rhs):
        result = np.zeros(len(free)); residual = rhs*free
        direction = scale*residual; rz = residual @ direction; limit = rz*1e-20
        for _ in range(300):
            if rz <= limit:
                break
            product = gather(np.einsum('tij,tj->ti', blocks, direction[elements]))
            denom = direction @ product
            if denom <= 0.:
                break
            result += rz/denom*direction; residual -= rz/denom*product
            z = scale*residual; next_rz = residual @ z
            direction = z + next_rz/rz*direction; rz = next_rz
        return result
    return solve


def metric_lengths(mesh,shell):
    points=getattr(mesh,'solver_geometry',None)
    if points is None:points=mesh.fn.getPoints()
    lengths={}
    for edge,pairs in mesh.edge_uvs.items():
        a,b=mesh.fn.getEdgeVertices(edge);length=points[a].distanceTo(points[b])
        if length>1e-10:
            for pair in pairs:
                if set(pair)<=shell:lengths[tuple(sorted(pair))]=length
    for face,vertices in zip(mesh.faces,mesh.face_vertices):
        if len(face)!=4 or not set(face)<=shell:continue
        for a,b in ((0,2),(1,3)):
            length=points[vertices[a]].distanceTo(points[vertices[b]])
            if length>1e-10:lengths[tuple(sorted((face[a],face[b])))]=length
    return lengths


def needs_native_bridge(view,job,positions):
    """Only skip Maya's extra relaxation for demonstrably near-isometric disks."""
    _,shell,groups,pins,_,_=job[:6]
    if set(pins)==shell:return False
    if groups or not view.faces or any(len(face) not in (3,4) for face in view.faces):return True
    basis=np.array(tuple(view.path.inclusiveMatrix()),dtype=float).reshape(4,4)[:3,:3]
    gram=basis@basis.T;scale=float(np.trace(gram)/3)
    # The custom metric is object-space. A nonuniform parent scale or shear
    # must not qualify as a proven isometry for Maya's native solver.
    if scale<=1e-30 or not np.allclose(gram,np.eye(3)*scale,rtol=1e-6,atol=scale*1e-8):return True
    edges=defaultdict(int);triangles=[];vertices=[]
    for face,points in zip(view.faces,view.face_vertices):
        for a,b in zip(face,face[1:]+face[:1]):edges[tuple(sorted((a,b)))]+=1
        for j in range(1,len(face)-1):
            triangles.append((face[0],face[j],face[j+1]));vertices.append((points[0],points[j],points[j+1]))
    degree=defaultdict(int)
    for (a,b),count in edges.items():
        if count==1:degree[a]+=1;degree[b]+=1
        elif count!=2:return True
    if len(shell)-len(edges)+len(view.faces)!=1 or not degree or any(n!=2 for n in degree.values()):return True
    if not simple_boundary([pair for pair,n in edges.items() if n==1],positions):return True
    # Use the selected shell's cached geometry, avoiding a second whole-mesh
    # triangulation/read when a tiny island belongs to a large production mesh.
    xyz=np.array([[(view.solver_geometry[i].x,view.solver_geometry[i].y,view.solver_geometry[i].z) for i in tri] for tri in vertices])
    ab=xyz[:,1]-xyz[:,0];ac=xyz[:,2]-xyz[:,0];length=np.linalg.norm(ab,axis=1)
    height=np.linalg.norm(np.cross(ab,ac),axis=1)/np.maximum(length,1e-30)
    if np.any(length<=1e-12) or np.any(height<=length*1e-10):return True
    points=np.array([[positions[i] for i in tri] for tri in triangles])
    u=points[:,1]-points[:,0];v=points[:,2]-points[:,0]
    area=u[:,0]*v[:,1]-u[:,1]*v[:,0]
    span=max(float(np.ptp(points.reshape(-1,2),axis=0).max()),1e-12)
    if not (np.all(area>span*span*1e-12) or np.all(area<-span*span*1e-12)):return True
    p=u/length[:,None];tx=np.sum(ab*ac,axis=1)/length
    q=(v-p*tx[:,None])/height[:,None]
    singular=np.linalg.svd(np.stack((p,q),axis=2),compute_uv=False)
    weight=length*height;weight/=weight.sum()
    ratio=singular[:,0]/np.maximum(singular[:,1],1e-30)
    energy=2*np.sqrt(np.dot(weight,np.sum(singular**2,axis=1))*np.dot(weight,np.sum(1/np.maximum(singular**2,1e-30),axis=1)))
    return not (np.isfinite(energy) and np.dot(weight,ratio)<=1.01 and float(ratio.max())<=1.05 and energy<=4.005)


def native_can_help(view,job,positions):
    """untangleUV costs O(n^3), yet adds nothing to collapsed or unfolded islands."""
    shell=job[1]
    points=np.array([positions[i] for i in shell])
    if not np.ptp(points,axis=0).any():return False
    # Large folded islands reach the same result in the final solve; at 1000 UVs untangleUV takes 10 s.
    if len(shell)>512:return False
    corners=np.array([[positions[i] for i in (face[0],face[j],face[j+1])]
                      for face in view.faces for j in range(1,len(face)-1)]).reshape(-1,3,2)
    a,b=corners[:,1]-corners[:,0],corners[:,2]-corners[:,0]
    area=a[:,0]*b[:,1]-a[:,1]*b[:,0]
    return not (np.all(area>0) or np.all(area<0))


def simple_boundary(pairs,positions):
    """Reject crossing/touching non-adjacent border edges before skipping native."""
    if len(pairs)>4096:return False  # Keep the quality gate's cost bounded.
    ids=np.array(pairs,dtype=int)
    points=positions[ids] if isinstance(positions,np.ndarray) else np.array([[positions[a],positions[b]] for a,b in pairs])
    span=max(float(np.ptp(points.reshape(-1,2),axis=0).max()),1e-12)
    points=(points-points[0,0])/span;lo=points.min(axis=1);hi=points.max(axis=1)
    # Reject disjoint boxes before allocating pairs of edge indices.
    x = hi[:, 0, None] >= lo[None, :, 0] - 1e-10
    y = hi[:, 1, None] >= lo[None, :, 1] - 1e-10
    first,second = np.nonzero(np.triu(x & x.T & y & y.T, 1))
    independent=np.all(ids[second]!=ids[first,0,None],axis=1)&np.all(ids[second]!=ids[first,1,None],axis=1)
    first,second=first[independent],second[independent]
    a,b=points[first,0],points[first,1]
    c,d=points[second,0],points[second,1]
    ab,cd=b-a,d-c
    cross=lambda u,v:u[...,0]*v[...,1]-u[...,1]*v[...,0]
    x,y=cross(ab,c-a),cross(ab,d-a)
    u,v=cross(cd,a-c),cross(cd,b-c)
    return not np.any((x*y<=1e-20)&(u*v<=1e-20))


def preserve_orientation(positions,reference,faces,diagnostics=None, *, guided=(), pins=(), axis=None):
    """Guard triangle winding while retaining exact constraints for guided solves."""
    if not guided and any(len(face) not in (3,4) for face in faces):return positions
    ids=sorted(positions);index={i:n for n,i in enumerate(ids)};triangles=[]
    for face in faces:
        triangles.extend((face[0],face[j],face[j+1]) for j in range(1,len(face)-1))
        if len(face)==4:triangles.extend(((face[0],face[1],face[3]),(face[1],face[2],face[3])))
    if not triangles:return positions
    tri=np.array([[index[i] for i in t] for t in triangles]);base=np.array([reference[i] for i in ids])
    result=np.array([positions[i] for i in ids],dtype=float);span=max(float(np.ptp(base,axis=0).max()),1e-12)
    def area(p):
        ab=p[tri[:,1]]-p[tri[:,0]];ac=p[tri[:,2]]-p[tri[:,0]]
        return ab[:,0]*ac[:,1]-ab[:,1]*ac[:,0]
    if guided:
        # Check the float32 coordinates stored by Maya. Interpolating with the
        # input would break H/V alignment if the guide was initially tilted.
        before = area(base)
        after = area(result.astype(np.float32).astype(float))
        valid = np.abs(before) > span * span * 1e-14
        if np.isfinite(after).all() and np.all(after[valid] * np.sign(before[valid]) >=
                                                 np.abs(before[valid]) * 1e-4):
            return positions
        # Project inverted corners in the same shared H/V coordinates as the solve.
        free = np.ones_like(result, dtype=bool)
        for i in pins:
            free[index[i]] = False
        if axis is not None:
            free[:, 1 if axis=='H' else 0] = False
        shared = []
        for group in guided:
            dim = 1 if group['axis']=='H' else 0
            members = {index[i] for i in group['ids']}
            for other,indices in shared[:]:
                if other==dim and members.intersection(indices):
                    members.update(indices)
                    shared.remove((other,indices))
            shared.append((dim,sorted(members)))
        sign = np.sign(before)
        floor = np.abs(before) * .15
        for _ in range(64):
            bad = valid & (after * sign < floor)
            if not bad.any() or not np.isfinite(after).all():
                break
            corners = tri[bad]
            a,b,c = result[corners].transpose(1,0,2)
            grad = np.stack((b-c,c-a,a-b),axis=1)[:,:,::-1] * (1.,-1.)
            grad *= free[corners]
            norm = np.sum(grad**2,axis=(1,2))
            step = (sign[bad]*floor[bad]-after[bad])/np.maximum(norm,span**2*1e-24)
            delta = np.zeros_like(result)
            np.add.at(delta,corners,grad*np.clip(step,-.25,.25)[:,None,None])
            for dim,members in shared:
                delta[members,dim] = delta[members,dim].mean() if free[members,dim].all() else 0.
            result += delta
            after = area(result.astype(np.float32).astype(float))
            if np.isfinite(after).all() and np.all(after[valid]*sign[valid] >= floor[valid]*.5):
                if diagnostics is not None:
                    diagnostics['guided_orientation_repaired'] = True
                return {i:tuple(result[n]) for n,i in enumerate(ids)}
        if diagnostics is not None:
            diagnostics['guided_orientation_rejected'] = True
        return reference
    before=area(base);sign=1. if float(np.sum(before))>=0 else -1.
    floor=np.minimum(before*sign,span*span*1e-12)
    if np.all(area(result)*sign>=floor-span*span*1e-14):return positions
    for n in range(1,25):
        candidate=base+(result-base)*(.5**n)
        if np.all(area(candidate)*sign>=floor-span*span*1e-14):
            if diagnostics is not None:diagnostics['orientation_backtracks']=n
            return {i:tuple(candidate[index[i]]) for i in ids}
    if diagnostics is not None:diagnostics['orientation_backtracks']=25
    return {i:tuple(base[index[i]]) for i in ids}


def _border_edges(faces):
    counts = defaultdict(int)
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            counts[tuple(sorted((a, b)))] += 1
    return [edge for edge, count in counts.items() if count == 1]


def safe_boundary_step(positions, reference, faces):
    """Limit motion that introduces a crossing on a small, simple UV shell."""
    # All interpolation steps are tested as one array: this guard runs twice per island.
    if not faces or any(len(face) not in (3,4) for face in faces):return positions
    border=_border_edges(faces)
    if not 4<=len(border)<=(384 if len(positions)<=384 else 64):return positions
    ids=sorted(positions);index={i:n for n,i in enumerate(ids)}
    base=np.array([reference[i] for i in ids],dtype=float);last=np.array([positions[i] for i in ids],dtype=float)
    P=np.stack([base]+[base+f*(last-base) for f in (.25,.5,.75)]+[last])
    fan=[];extra=[]
    for face in faces:
        q=[index[i] for i in face]
        fan.extend((q[0],q[j],q[j+1]) for j in range(1,len(q)-1))
        if len(q)==4:extra.extend(((q[0],q[1],q[3]),(q[1],q[2],q[3])))
    tri=np.array(fan+extra)
    a=P[:,tri[:,1]]-P[:,tri[:,0]];b=P[:,tri[:,2]]-P[:,tri[:,0]]
    area=a[...,0]*b[...,1]-a[...,1]*b[...,0]
    # Existing folds may need to move through an invalid state to unfold.
    before=area[0];signed=before[:len(fan)]
    if not (np.all(signed>0) or np.all(signed<0)):return positions
    e=np.array([(index[i],index[j]) for i,j in border])
    Q=P[:,e];flat=Q.reshape(5,-1,2)
    span=np.maximum((flat.max(axis=1)-flat.min(axis=1)).max(axis=1),1e-12)
    Q=(Q-Q[:,:1,:1])/span[:,None,None,None];lo=Q.min(axis=2);hi=Q.max(axis=2)
    # One pair list for all steps: boxes that meet in at least one of them.
    near=np.ones((5,len(e),len(e)),bool)
    for d in (0,1):
        m=hi[:,:,None,d]>=lo[:,None,:,d]-1e-10
        near&=m&m.transpose(0,2,1)
    first,second=np.nonzero(np.triu(near.any(axis=0),1))
    k=(e[second]!=e[first,0,None]).all(axis=1)&(e[second]!=e[first,1,None]).all(axis=1)
    first,second=first[k],second[k]
    A,B,C,D=Q[:,first,0],Q[:,first,1],Q[:,second,0],Q[:,second,1]
    cross=lambda u,v:u[...,0]*v[...,1]-u[...,1]*v[...,0]
    ab,cd=B-A,D-C
    hit=(cross(ab,C-A)*cross(ab,D-A)<=1e-20)&(cross(cd,A-C)*cross(cd,B-C)<=1e-20)&near[:,first,second]
    simple=~hit.any(axis=1)
    if not simple[0]:return positions
    size=max(float(np.ptp(base,axis=0).max()),1e-12)
    sign=1. if float(np.sum(before))>=0 else -1.
    floor=np.minimum(before*sign,size*size*1e-12)
    good=simple&(area*sign>=floor-size*size*1e-14).all(axis=1)
    n=1
    while n<5 and good[n]:n+=1
    if n==5:return positions
    return reference if n==1 else {i:tuple(P[n-1][index[i]]) for i in ids}

def _sparse_surface(tri, inverse, weights, count):
    """Jacobi-preconditioned CG on the chart, with no dense UV matrix."""
    gradient = np.concatenate((-inverse.sum(axis=1, keepdims=True), inverse), axis=1)
    weighted = gradient * weights[:, None, None]
    blocks = weighted @ gradient.transpose(0, 2, 1)
    indices = tri.ravel()
    diagonal = np.bincount(indices, np.diagonal(blocks, axis1=1, axis2=2).ravel(), minlength=count)
    inv_diag = 1. / np.maximum(diagonal, 1e-30)
    def solve(delta):
        correction = np.zeros((count, 2))
        rhs = weighted @ delta
        for axis in (0, 1):
            residual = np.bincount(indices, rhs[:, :, axis].ravel(), minlength=count)
            # Translation is a null mode. Centering after the solve fixes the gauge.
            residual -= residual.mean()
            direction = inv_diag * residual
            rz = residual @ direction
            threshold = max(rz * 1e-12, 1e-24)
            for _ in range(96):
                if rz <= threshold:
                    break
                values = np.einsum('tij,tj->ti', blocks, direction[tri])
                product = np.bincount(indices, values.ravel(), minlength=count)
                denom = direction @ product
                if denom <= 0.:
                    break
                step = rz / denom
                correction[:, axis] += step * direction
                residual -= step * product
                z = inv_diag * residual
                next_rz = residual @ z
                direction = z + (next_rz / rz) * direction
                rz = next_rz
        return correction
    return solve


def _shared_axes(ids, groups, pins):
    """Per axis: one label for the UVs of each guide, and which labels may move."""
    index = {uv: n for n, uv in enumerate(ids)}
    fixed = [index[i] for i in pins]
    result = []
    for dim in (0, 1):
        labels = np.arange(len(ids))
        for group in groups:
            if dim == (1 if group['axis'] == 'H' else 0):
                members = labels[[index[i] for i in group['ids']]]
                labels[np.isin(labels, members)] = members.min()
        free = np.ones(len(ids), dtype=bool)
        free[labels[fixed]] = False
        result.append((labels, free))
    return result


def _refine_chart(surface, shell, positions, steps, groups=(), pins=(), overlap=False, part=None, density=None):
    """Newton refinement of a valid chart directly on Maya's world-space triangulation.

    Guides in positions must already be straight; they and the pins stay exact.
    The border must not cross itself unless overlap is set. part limits the fit to some
    triangles, at a signed UV area per 3D area (density), with every other UV pinned.
    """
    ids = sorted(shell)
    rows = surface.by_shell[surface.mesh.shell_ids[ids[0]]]
    border = np.array(_border_edges(np.searchsorted(ids, surface.triangles[rows]).tolist()))
    if part is not None:
        rows = part
    if not len(rows) or not surface.valid[rows].all():
        return None
    tri = np.searchsorted(ids, surface.triangles[rows])
    uv = np.array([positions[i] for i in ids], dtype=float)
    if not len(border) or not (overlap or simple_boundary(border, uv)):
        return None
    area = surface.area[rows]
    weights = area / area.sum()

    def edges(p):
        return (p[tri[:, 1:]] - p[tri[:, :1]]).transpose(0, 2, 1)

    def determinant(m):
        return m[:, 0, 0]*m[:, 1, 1] - m[:, 0, 1]*m[:, 1, 0]

    total = determinant(edges(uv)).sum() if density is None else density*2*area.sum()
    if not np.isfinite(total) or abs(total) < 1e-30:
        return None
    inv = np.zeros((len(rows), 2, 2))
    inv[:, 0, 0] = 1. / surface.length[rows]
    inv[:, 1, 1] = np.sign(total) / surface.height[rows]
    inv[:, 0, 1] = -surface.x[rows] * inv[:, 0, 0] * inv[:, 1, 1]
    inv /= np.sqrt(abs(total) / (2 * area.sum()))

    def evaluate(p):
        jac = edges(p) @ inv
        det = determinant(jac)
        if not np.all(det > 1e-8):
            return np.inf, None, None
        norm = np.sum(jac * jac, axis=(1, 2))
        # The shear terms protect narrow triangles; heavier ones cost more stretch than Maya's Unfold.
        shear = norm / det - 2.
        return weights @ (norm * (1. + det**-2) + shear + shear**2), jac, det

    value, jac, det = evaluate(uv)
    if not np.isfinite(value):
        return None
    if value <= 4.000001:
        return positions
    axes = _shared_axes(ids, groups, pins)
    count = len(ids)
    dofs = np.concatenate([2*labels[tri]+d for d, (labels, _) in enumerate(axes)], axis=1)
    free = np.zeros(2*count, dtype=bool)
    for d, (labels, moves) in enumerate(axes):
        free[2*labels+d] = moves[labels]
        if not len(pins):
            free[2*labels[0]+d] = False  # Only translation is free: hold one UV, recentre later.
    factor = block_solver(dofs, free)
    corners = np.concatenate((-inv.sum(axis=1, keepdims=True), inv), axis=1).transpose(0, 2, 1)
    chain = np.zeros((len(tri), 4, 6))
    chain[:, :2, :3] = chain[:, 2:, 3:] = corners
    turn = np.fliplr(np.diag((1., -1., -1., 1.)))
    center, start = uv.mean(axis=0), uv
    for _ in range(steps):
        # Second derivatives in norm and det; negative curvature is clamped per triangle.
        j = jac.reshape(-1, 4); c = j @ turn
        n = np.sum(j*j, axis=1); g = 1. + 2.*(n/det - 2.)
        by_norm = 1. + det**-2 + g/det
        by_det = -2.*n/det**3 - g*n/det**2
        both = -2./det**3 - 2.*n/det**3 - g/det**2
        twice = 6.*n/det**4 + 2.*(n/det**2)**2 + 2.*g*n/det**3
        grad = 2.*by_norm[:, None]*j + by_det[:, None]*c
        jj, cc = j[:, :, None]*j[:, None, :], c[:, :, None]*c[:, None, :]
        jc = j[:, :, None]*c[:, None, :]
        bend = lambda value: value[:, None, None]
        hessian = (bend(2.*by_norm)*np.eye(4) + bend(by_det)*turn + bend(8./det**2)*jj
                   + bend(2.*both)*(jc + jc.transpose(0, 2, 1)) + bend(twice)*cc)
        curvature, vectors = np.linalg.eigh(hessian)
        root = (vectors*np.sqrt(np.maximum(curvature, 1e-8)*weights[:, None])[:, None]).transpose(0, 2, 1) @ chain
        solve = factor(root.transpose(0, 2, 1) @ root)
        if solve is None:
            break
        rhs = -np.bincount(dofs.ravel(), weights=((grad[:, None] @ chain)[:, 0]*weights[:, None]).ravel(),
                           minlength=2*count)*free
        step = solve(rhs)
        slope = -(rhs @ step)
        if not np.isfinite(slope) or slope >= 0.:
            break
        delta = np.stack([step[2*labels+d] for d, (labels, _) in enumerate(axes)], axis=1)
        # Stay short of the first inversion: smallest positive root of every signed area.
        old, new = edges(uv)*np.sign(total), edges(delta)
        a, b0 = determinant(new)*np.sign(total), determinant(old)
        b = determinant(np.stack((old[:, 0], new[:, 1]), axis=1)) + determinant(np.stack((new[:, 0], old[:, 1]), axis=1))
        with np.errstate(all='ignore'):
            q = -.5*(b + np.where(b >= 0., 1., -1.)*np.sqrt(b*b - 4.*a*b0))
            roots = np.concatenate((q/a, b0/q))
        roots = roots[np.isfinite(roots) & (roots > 0.)]
        size = min(1., .9*float(roots.min())) if len(roots) else 1.
        for _ in range(24):
            # Certify the coordinates that Maya will actually store.
            candidate = (uv + size*delta).astype(np.float32).astype(float)
            energy, next_jac, next_det = evaluate(candidate)
            if energy <= value + 1e-4*size*slope and (overlap or simple_boundary(border, candidate)):
                break
            size *= .5
        else:
            break
        gain = value - energy
        uv, jac, det, value = candidate, next_jac, next_det, energy
        if gain <= 1e-7*value:
            break
    if uv is start:
        return positions if value <= 5. or part is not None else None
    if not len(pins):
        # Newton settles on the 3D scale; keep the shell's own UV area and centre.
        scaled = (uv - uv.mean(axis=0))*np.sqrt(total/determinant(edges(uv)).sum()) + center
        scaled = scaled.astype(np.float32).astype(float)
        if np.isfinite(evaluate(scaled)[0]) and (overlap or simple_boundary(border, scaled)):
            uv = scaled
    return dict(zip(ids, map(tuple, uv)))


def optimize_surface(view, positions, pins, reference=None):
    """Local/global similarity-rotation refinement on UV charts."""
    ids = sorted(positions)
    if len(ids) < 4 or (pins and len(ids)>1536) or any(len(face) not in (3, 4) for face in view.faces):
        return positions
    sparse = len(ids) > 384 and not pins
    if sparse:
        border = _border_edges(view.faces)
        if not border or not simple_boundary(border, positions):
            return positions
    index = {uv: i for i, uv in enumerate(ids)}
    points = np.asarray([positions[uv] for uv in ids], dtype=float)
    triangles, bases, weights = [], [], []
    for face, vertices in zip(view.faces, view.face_vertices):
        for j in range(1, len(face) - 1):
            corners = (0, j, j + 1)
            a, b, c = (view.solver_geometry[vertices[k]] for k in corners)
            ab, ac = b - a, c - a
            length = ab.length()
            height = (ab ^ ac).length() / length if length > 1e-12 else 0.
            if height <= max(1e-12, length * 1e-10):
                return positions
            triangles.append([index[face[k]] for k in corners])
            bases.append(((length, (ab * ac) / length), (0., height)))
            weights.append(length * height)
    if not triangles:
        return positions
    tri = np.asarray(triangles)
    rest_area = sum(weights)
    weights = np.asarray(weights) / rest_area

    def edges(coords):
        return (coords[tri[:, 1:]] - coords[tri[:, :1]]).transpose(0, 2, 1)

    original_area = np.linalg.det(edges(points))
    winding = 1. if original_area.sum() >= 0. else -1.
    area = original_area.sum() * winding
    if area <= 0. or np.any(original_area * winding <= area * 1e-10):
        return positions
    basis = np.asarray(bases) * np.sqrt(area / rest_area)
    basis[:, 1, 1] *= winding
    inverse = np.linalg.inv(basis)
    def evaluate(coords):
        jac = edges(coords) @ inverse
        determinant = np.linalg.det(jac)
        if not np.all(determinant > 1e-8):
            return float('inf'), jac
        norm = np.sum(jac * jac, axis=(1, 2))
        return float(weights @ (norm * (1. + determinant ** -2))), jac

    initial_energy, jac = evaluate(points)
    if reference is not None and not pins:
        # Compare shapes at equal area so shrinkage cannot win the seed choice.
        source = np.asarray([reference[i] for i in ids], dtype=float)
        source_area = np.linalg.det(edges(source)).sum() * winding
        if source_area > 0.:
            scale = np.sqrt(area / source_area)
            value, source_jac = evaluate((source - source.mean(axis=0)) * scale)
            if (np.isfinite(value) and value <= initial_energy and
                    (not sparse or simple_boundary(border, reference))):
                positions, points, area = reference, source, source_area
                initial_energy, jac = value, source_jac
                inverse *= scale
    if not np.isfinite(initial_energy) or initial_energy <= 4.000001:
        return positions
    # The weighted gradient normal matrix has the cotangent Laplacian form.
    if sparse:
        solve = _sparse_surface(tri, inverse, weights, len(ids))
    else:
        operator = np.zeros((len(tri), 2, len(ids)))
        rows = np.arange(len(tri))
        operator[rows, :, tri[:, 0]] = -inverse.sum(axis=1)
        operator[rows, :, tri[:, 1]] = inverse[:, 0, :]
        operator[rows, :, tri[:, 2]] = inverse[:, 1, :]
        operator = operator.reshape(-1, len(ids))
        weight = np.repeat(np.sqrt(weights), 2)
        operator *= weight[:, None]
        fixed = sorted(index[uv] for uv in pins) or [0]
        free = [i for i in range(len(ids)) if i not in fixed]
        if not free:
            return positions
        free_operator = operator[:, free]
        fixed_rhs = operator[:, fixed] @ points[fixed]
        try:
            projection = np.linalg.solve(free_operator.T @ free_operator, free_operator.T)
        except np.linalg.LinAlgError:
            return positions

    energy = initial_energy
    current = points.copy()
    for _ in range(8):
        t = (jac[:, 0, 0] + jac[:, 1, 1]) * .5
        r = (jac[:, 1, 0] - jac[:, 0, 1]) * .5
        length = np.hypot(t, r)
        blend = .5 + .5 / np.maximum(length, 1e-12)
        local = np.stack((t, r, -r, t), axis=1).reshape(-1, 2) * np.repeat(blend, 2)[:, None]
        if sparse:
            target = current + solve(local.reshape(-1, 2, 2) - jac.transpose(0, 2, 1))
        else:
            target = current.copy()
            target[free] = projection @ (local * weight[:, None] - fixed_rhs)
        for fraction in (1., .5, .25, .125):
            candidate = current + fraction * (target - current)
            if not pins:
                candidate_area = np.linalg.det(edges(candidate)).sum() * winding
                if candidate_area <= 0.:
                    continue
                candidate -= candidate.mean(axis=0)
                candidate *= np.sqrt(area / candidate_area)
                candidate += points.mean(axis=0)
            value, next_jac = evaluate(candidate)
            if value < energy - 1e-8:
                current, energy, jac = candidate, value, next_jac
                break
        else:
            break
    if energy >= initial_energy:
        return positions
    result = {uv: tuple(current[i]) for i, uv in enumerate(ids)}
    if sparse and not simple_boundary(border, result):
        return positions
    # Keep the original candidate if geometric feasibility limits the polish.
    return result if safe_boundary_step(result, positions, view.faces) is result else positions

def shell_views(mesh,jobs):
    """Index topology once, not by scanning the whole mesh for every island."""
    wanted={mesh.shell_ids[min(job[1])] for job in jobs}
    faces=defaultdict(list);edges=defaultdict(lambda:defaultdict(set))
    for face,vertices in zip(mesh.faces,mesh.face_vertices):
        owner=mesh.shell_ids[face[0]]
        if owner in wanted:faces[owner].append((face,vertices))
    for edge,pairs in mesh.edge_uvs.items():
        for pair in pairs:
            owner=mesh.shell_ids[pair[0]]
            if owner in wanted:edges[owner][edge].add(pair)
    for job in jobs:
        shell=job[1];owner=mesh.shell_ids[min(shell)];view=copy(mesh)
        view.points={i:mesh.points[i] for i in shell}
        view.faces=[pair[0] for pair in faces[owner]]
        view.face_vertices=[pair[1] for pair in faces[owner]]
        view.edge_uvs=edges[owner]
        yield job,view


def _ring_seed(faces, lengths):
    """Open a collapsed single row of quads into an annulus without cutting a seam."""
    from uv_straight import _auto_paths
    counts = defaultdict(int)
    for face in faces:
        if len(set(face)) != 4 or len(face) != 4:
            return None
        for a,b in zip(face, face[1:]+face[:1]):
            counts[tuple(sorted((a,b)))] += 1
    try:
        paths = _auto_paths({pair for pair,n in counts.items() if n==1})
    except ValueError:
        return None
    if len(paths)!=2 or not all(closed and len(path)==len(faces)+1 for path,closed in paths):
        return None
    across = {}
    for (a,b), count in counts.items():
        if count == 1:
            continue
        if count != 2 or a in across or b in across:
            return None
        across[a], across[b] = b, a
    def length(a,b):
        return lengths.get(tuple(sorted((a,b))), 0.)
    # Place the shorter contour inside, regardless of the UV numbering.
    loop, outer = sorted((path[:-1] for path,_ in paths),
                         key=lambda ids: sum(length(a,b) for a,b in zip(ids,ids[1:]+ids[:1])))
    other = [across.get(i) for i in loop]
    if set(other)!=set(outer) or len(across)!=2*len(loop):
        return None
    widths = [length(a,b) for a,b in zip(loop,other)]
    steps = [length(a,b) for a,b in zip(loop,loop[1:]+loop[:1])]
    if min(widths+steps)<=0:
        return None
    angles = np.cumsum([0.]+steps[:-1])*(2*np.pi/sum(steps))
    unit = np.column_stack((np.cos(angles),np.sin(angles)))
    inner = sum(steps)/(sum(steps)+2*np.pi*np.mean(widths))
    return dict(zip(loop+other, np.vstack((unit*inner,unit))*.5))


def fit_free_shells(mesh, jobs, iterations, unfold):
    """Refine whole shells without guides or pins; Unfold may also restart them.

    Relax only restarts folded shells and leaves small valid ones to the length solver.
    """
    from uv_straight_unwrap import Surface, fit_shells
    jobs = [job for job in jobs if not job[2] and not job[3]]
    if not jobs:
        return {}
    surface = Surface(mesh, shell_ids={mesh.shell_ids[min(job[1])] for job in jobs})
    if not unfold:
        jobs = [job for job in jobs if len(job[1]) > 96 or surface.quality(job[1], job[5])[0]]
    return fit_shells(mesh, surface, [job[1] for job in jobs], mesh.points,
                      30 if unfold else min(max(1, int(iterations)), 12), reseed=unfold, keep_place=True)


def fit_selections(mesh, jobs):
    """Fit the selected part of each shell between its other UVs, which stay in place."""
    import uv_straight as uv
    from uv_straight_unwrap import Surface, fit_selection
    if not jobs:
        return {}
    surface = Surface(mesh, shell_ids={mesh.shell_ids[min(job[1])] for job in jobs})
    fitted = {}
    for job, view in shell_views(mesh, jobs):
        _, shell, groups, pins, _, start = job[:6]
        if groups:
            start = uv._guided_start(view, shell, groups, uv._constraint_positions(view, groups, pins), pins)
        result = fit_selection(mesh, surface, shell, {i: start[i] for i in shell}, set(pins), groups)
        if result is not None:
            fitted[min(shell)] = result
    return fitted


def write_batch(plans):
    """One native Undo command, including history-backed meshes and UV pins."""
    import maya.api.OpenMaya as om
    from uv_straight_pack_commit import commit
    entries=[]
    for mesh,positions in plans:
        before=[list(values) for values in mesh.fn.getUVs(mesh.uv_set)]
        ids=[i for i,p in positions.items() if (before[0][i],before[1][i])!=tuple(p)]
        if not ids:continue
        after=[values[:] for values in before]
        for i in ids:after[0][i],after[1][i]=positions[i]
        entries.append(dict(handle=om.MObjectHandle(mesh.fn.object()),uv_set=mesh.uv_set,
                            before=before,after=after,ids=ids,shells=1))
    if entries:commit(entries)


def solve_tasks(tasks,iterations,anchor_weight,relax_bridge,snapshots=None,axis=None):
    import uv_straight as uv
    global last_run
    last_run=dict(stages=[],native_called=0,native_skipped=0,native_batches=0,gpu_shells=0,gpu_seconds=0.)
    if axis is not None:last_run['axis']=axis
    tasks=list(tasks)
    initial_meshes={}
    for job in tasks:
        name=job[0].fullPathName()
        if name not in initial_meshes:
            initial_meshes[name]=snapshots[name] if snapshots and name in snapshots else uv.Mesh(job[0])
    from uv_straight_solver_stacks import prepare
    stacks=prepare(tasks,initial_meshes,shell_views,uv._constraint_positions)
    last_run.update(input_shells=len(tasks),solved_shells=len(stacks.jobs),
                    stack_groups=stacks.groups,stacked_shells=len(stacks.followers),
                    stack_constraint_conflicts=stacks.conflicts)
    tasks=stacks.jobs
    settled=set()  # Near-isometric after the first pass: only the final polish is left.
    geometry={};metrics={};bridge_errors={};bridge_views={}
    def configure(view,job,reference):
        view.adaptive_solver=True;view.solve_stats={}
        view.relax_axis=axis
        name=view.path.fullPathName();key=(name,min(job[1]))
        if name not in geometry:geometry[name]=view.fn.getPoints()
        view.solver_geometry=geometry[name]
        if key in metrics:view.metric_lengths=metrics[key]
        view.bridge_check=relax_bridge and reference is None
        return key
    def remember(view,job,key,result,final):
        if len(job)>6:
            # Exact output mask in addition to the solver's fixed variables.
            result=dict(result)
            result.update({i:job[4][i] for i in job[6]})
        if axis is not None:
            frozen=1-uv._axis(axis)
            result={i:tuple(job[5][i][d] if d==frozen else p[d] for d in (0,1)) for i,p in result.items()}
        if final and axis is None and not job[2]:
            optimized = optimize_surface(view, result, job[3], job[5])
            if optimized is not result:
                view.solve_stats['surface_optimized'] = True
                result = optimized
        if job[2]:
            result = preserve_orientation(result, job[5], view.faces, view.solve_stats,
                                          guided=job[2], pins=job[3], axis=axis)
        if final and not job[2] and result != job[5]:
            guarded = safe_boundary_step(result, job[5], view.faces)
            if guarded is not result:
                view.solve_stats['boundary_step_limited'] = True
                result = guarded
        metrics[key]=view.metric_lengths
        if view.bridge_check:
            bridge_errors[key]=view.solve_stats.get('edge_rms',float('inf'));bridge_views[key]=view
        last_run['stages'].append(dict(view.solve_stats,uvs=len(job[1])))
        return result
    def calculate(view,job,count,reference=None):
        key=configure(view,job,reference)
        result=uv._relaxed_positions(view,job[1],job[2],job[3],count,anchor_weight,reference)
        view.solve_stats['backend']='CPU'
        return remember(view,job,key,result,reference is not None)
    def calculate_batch(mesh_jobs,count,final=False):
        views=[(mesh,job,view) for mesh,jobs in mesh_jobs for job,view in shell_views(mesh,jobs)]
        positions=defaultdict(dict)
        mode=os.environ.get('SHELLSHIFTER_SOLVER_BACKEND','auto').lower()
        eligible=[(job,view) for _,job,view in views if axis is None and not job[2] and 3<=len(job[1])<=256]
        use_gpu=mode!='cpu' and (mode=='gpu' or (len(eligible)>=8 and sum(len(job[1]) for job,_ in eligible)>=256))
        completed=set()
        if final:
            for job,view in eligible:
                if (view.name,min(job[1])) not in settled:continue
                key=configure(view,job,job[5]);view.solve_stats['backend']='settled'
                positions[view.name].update(remember(view,job,key,{i:view.points[i] for i in job[1]},True))
                completed.add(key);last_run['settled_shells']=last_run.get('settled_shells',0)+1
            eligible=[(job,view) for job,view in eligible if (view.name,min(job[1])) not in completed]
        if use_gpu and eligible:
            # Build a complete numerical snapshot before touching device memory.
            from uv_straight_pack_gpu import GPUUnavailable
            prepared=[]
            for job,view in eligible:
                reference=job[5] if final else None;key=configure(view,job,reference)
                state=uv._relaxed_positions(view,job[1],job[2],job[3],count,anchor_weight,reference,prepare_only=True)
                prepared.append((job,view,key,state))
            # A dispatch lasts as long as its slowest island: batch similar sizes.
            prepared.sort(key=lambda entry:len(entry[0][1]))
            try:
                from uv_straight_solver_gpu import backend
                device=backend();start=time.perf_counter()
                results=device.solve([entry[3] for entry in prepared])
                last_run['gpu_seconds']+=time.perf_counter()-start;last_run['gpu_device']=device.name
            except (GPUUnavailable,OSError,MemoryError) as error:
                last_run['gpu_fallback']=str(error)
            else:
                for (job,view,key,state),(result,stats) in zip(prepared,results):
                    view.solve_stats.update(stats)
                    result=uv._finish_relaxed_positions(view,job[1],job[2],job[3],result,state['scale'],state['reference'],True,view.solve_stats)
                    positions[view.name].update(remember(view,job,key,result,final));completed.add(key);last_run['gpu_shells']+=1
        for mesh,job,view in views:
            if (view.name,min(job[1])) not in completed:
                positions[mesh.name].update(calculate(view,job,count,job[5] if final else None))
        for mesh, _ in mesh_jobs:
            positions[mesh.name].update(recovered.get(mesh.name, {}))
        return [(mesh,positions[mesh.name]) for mesh,_ in mesh_jobs]
    grouped=defaultdict(list)
    for job in tasks:grouped[job[0].fullPathName()].append(job)
    recovered = defaultdict(dict)
    if axis is None:
        for name, jobs in grouped.items():
            fitted = fit_free_shells(initial_meshes[name], jobs, iterations, relax_bridge)
            fitted.update(fit_selections(initial_meshes[name], [job for job in jobs if len(job) > 6]))
            for result in fitted.values():
                recovered[name].update(result)
                last_run['stages'].append(dict(backend='CPU', uvs=len(result), free_surface=True))
            grouped[name] = [job for job in jobs if min(job[1]) not in fitted]
            # Length fitting tears narrow triangles beside a guide apart, so refine valid charts instead.
            guided = [job for job in grouped[name] if job[2] and len(job[1]) > 96]
            if guided:
                from uv_straight_unwrap import Surface
                mesh = initial_meshes[name]
                surface = Surface(mesh, shell_ids={mesh.shell_ids[min(job[1])] for job in guided})
                done = set()
                for job, view in shell_views(mesh, guided):
                    _, shell, groups, pins = job[:4]
                    aligned = uv._constraint_positions(view, groups, pins)
                    start = uv._guided_start(view, shell, groups, aligned, pins)
                    result = _refine_chart(surface, shell, {i: start[i] for i in shell}, GUIDED_STEPS, groups, pins)
                    if result is not None:
                        recovered[name].update(result)
                        done.add(min(shell))
                        last_run['stages'].append(dict(backend='CPU', uvs=len(shell), guided_surface=True))
                grouped[name] = [job for job in grouped[name] if min(job[1]) not in done]
    if recovered and not any(grouped.values()):
        write_batch(stacks.expand([(initial_meshes[name], recovered[name]) for name in grouped]))
        return
    if relax_bridge:
        first_iterations=min(100,max(20,int(iterations)//3))
        plans=calculate_batch([(initial_meshes[name],jobs) for name,jobs in grouped.items()],first_iterations)
        write_batch(stacks.expand(plans))
        bridge_iterations=max(5,min(20,int(iterations)//20))
        for mesh,positions in plans:
            native_shell=set()
            fixed_unselected={}
            for job in grouped[mesh.name]:
                needed=True
                try:
                    # Maya's native Relax does not enforce the custom H/V guides.
                    if job[2] or set(job[3])==job[1]:needed=False
                    elif not job[2] and bridge_errors.get((mesh.name,min(job[1])),float('inf'))<=.015:
                        needed=needs_native_bridge(bridge_views[(mesh.name,min(job[1]))],job,positions)
                    if not needed and not job[2]:settled.add((mesh.name,min(job[1])))
                    if needed:needed=native_can_help(bridge_views[(mesh.name,min(job[1]))],job,positions)
                except (ValueError,RuntimeError,np.linalg.LinAlgError):needed=True
                if not needed:
                    last_run['native_skipped']+=1;continue
                last_run['native_called']+=1
                native_shell.update(job[1])
                if len(job)>6:fixed_unselected.update({i:job[4][i] for i in job[6]})
            if native_shell:
                last_run['native_batches']+=1
                try:
                    from uv_straight_unfold_bridge import relax as isolated_relax
                    details=(isolated_relax(mesh,native_shell,bridge_iterations,fixed=fixed_unselected)
                             if fixed_unselected else isolated_relax(mesh,native_shell,bridge_iterations))
                    last_run.setdefault('isolated_native',[]).append(details)
                except (ValueError,RuntimeError) as error:
                    last_run.setdefault('native_fallback',[]).append(str(error))
                    # A direct native fallback has no transient-anchor channel.
                    # Keep the constrained custom result for partial selections.
                    if not fixed_unselected:uv._maya_relax_bridge(mesh,native_shell,{},bridge_iterations)
    mesh_jobs=[]
    for name,jobs in grouped.items():
        if relax_bridge:
            # Unfold changes coordinates only: retain topology and shell IDs,
            # but always read fresh evaluated UV arrays after the native stage.
            # Writing UVs to a mesh with construction history inserts a node,
            # which leaves the earlier MFnMesh empty (0 vertices): rebind it.
            import maya.api.OpenMaya as om
            mesh=copy(initial_meshes[name]);mesh.fn=om.MFnMesh(mesh.path);u,v=mesh.fn.getUVs(mesh.uv_set)
            mesh.points=dict(enumerate(zip(u,v)))
        else:mesh=initial_meshes[name]
        # Some Maya versions let untangleUV move native pins. Restore their
        # exact source coordinates in the numerical state before the last solve.
        for job in jobs:mesh.points.update(job[4])
        mesh_jobs.append((mesh,jobs))
    plans=calculate_batch(mesh_jobs,iterations,final=True)
    write_batch(stacks.expand(plans))
