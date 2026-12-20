"""Optional Rust library for packing preparation. Without it the Python code does the same work."""
import ctypes as ct
import gc
import math
import os
import tempfile
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from uv_straight_deps import np

_dll=None
_tried=False
error=None


class NativeError(RuntimeError):
    pass


def _unpack():
    from uv_straight_pack_native_data import DATA,SHA256
    folder=Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir())/'ShellShifter'/'Native'
    path=folder/('pack_'+SHA256[:16]+'.dll')
    # The name follows the content, so an update never replaces a loaded library.
    if path.is_file() and sha256(path.read_bytes()).hexdigest()==SHA256:return path
    import base64,zlib
    data=zlib.decompress(base64.b85decode(DATA))
    if sha256(data).hexdigest()!=SHA256:raise ValueError('The packing library is damaged.')
    folder.mkdir(parents=True,exist_ok=True)
    staged=folder/('%s.%d.new'%(path.name,os.getpid()))
    try:
        staged.write_bytes(data);os.replace(staged,path)
    finally:staged.unlink(missing_ok=True)
    return path


def available():
    """Load once. Antivirus, read-only folders and other systems fall back to Python."""
    global _dll,_tried,error
    if not _tried:
        _tried=True
        try:
            if os.name!='nt':raise OSError('The packing library is built for Windows only.')
            library=ct.CDLL(str(_unpack()))
            for name in ('ss_triangles','ss_overlaps','ss_groups','ss_union'):getattr(library,name)
            _dll=library
        except Exception as problem:error=str(problem)
    return _dll is not None


def _ptr(array):return array.ctypes.data_as(ct.c_void_p)
def _size(value):return ct.c_size_t(value)


def triangles(mesh):
    """Like _triangles_by_shell without filters; each shell is an (n,3,2) array."""
    points=np.array(list(mesh.points.values()),dtype=np.float64).reshape(-1,2)
    uv_counts,uv_ids=mesh.fn.getAssignedUVs(mesh.uv_set)
    vertex_counts,vertex_ids=mesh.fn.getVertices()
    tri_counts,tri_vertices=mesh.fn.getTriangles()
    uc,ui,vc,vi,tc,tv,shells=[np.array(list(a),dtype=np.int32) for a in
        (uv_counts,uv_ids,vertex_counts,vertex_ids,tri_counts,tri_vertices,mesh.shell_ids)]
    if not len(uc)==len(vc)==len(tc) or len(points)!=len(shells):raise NativeError('Unexpected mesh arrays.')
    out=np.empty((len(tv)//3,3,2));owners=np.empty(len(uc),np.int32);offsets=np.empty(len(uc)+1,np.int64);count=ct.c_int64()
    if _dll.ss_triangles(_size(len(uc)),_ptr(uc),_ptr(ui),_size(len(ui)),_ptr(vc),_ptr(vi),_size(len(vi)),_ptr(tc),_ptr(tv),
            _size(len(tv)),_ptr(points),_ptr(shells),_size(len(points)),_ptr(out),_ptr(owners),_ptr(offsets),ct.byref(count)):
        raise NativeError('Triangle extraction failed.')
    cuts=offsets[:count.value+1].tolist()
    return {owner:out[a:b] for owner,a,b in zip(owners[:count.value].tolist(),cuts,cuts[1:])}


def _joined(surfaces):
    arrays=[np.asarray(s,dtype=np.float64).reshape(-1,3,2) for s in surfaces]
    offsets=np.zeros(len(arrays)+1,np.int64);offsets[1:]=np.cumsum([len(a) for a in arrays])
    return np.concatenate(arrays) if arrays else np.empty((0,3,2)),offsets


def overlap_groups(surfaces,threads):
    points,offsets=_joined(surfaces);labels=np.empty(len(surfaces),np.int64)
    status=_dll.ss_overlaps(_ptr(points),_ptr(offsets),_size(len(surfaces)),_size(threads),_ptr(labels))
    if status==2:raise ValueError('Invalid UV overlap coordinates.')
    if status:raise NativeError('Overlap search failed.')
    result=defaultdict(list)
    for i,label in enumerate(labels.tolist()):result[label].append(i)
    return list(result.values())


def union_area(points,grid,target_size):
    area=ct.c_double();points=np.ascontiguousarray(points,dtype=np.float64)
    status=_dll.ss_union(_ptr(points),_size(len(points)),ct.c_double(grid),*map(ct.c_double,target_size),
                         _size(max(1,min(4,(os.cpu_count() or 2)//2))),ct.byref(area))
    if status==2:raise ValueError('Invalid UV area coordinates.')
    if status:raise NativeError('Area measurement failed.')
    return area.value


def _tuples(array):
    x=array.reshape(-1,6).T.tolist()
    return list(zip(zip(x[0],x[1]),zip(x[2],x[3]),zip(x[4],x[5])))


def groups(items,threads,progress=None):
    """Same values as uv_straight_pack_prepare.group_geometry for every item."""
    from uv_straight_pack_prepare import density_scale
    points,offsets=_joined([source for item in items for source in item[0]])
    a,b,c=points[:,0],points[:,1],points[:,2]
    areas=np.abs((b[:,0]-a[:,0])*(c[:,1]-a[:,1])-(b[:,1]-a[:,1])*(c[:,0]-a[:,0]))*.5
    cuts=offsets.tolist();scales=[];largest=[];bounds=[0];at=0
    for sources,norms,target_ids,normalize_density,*options in items:
        first=at;at+=len(sources)
        # Sum as the Python versions do, so scales match to the last bit.
        total=(lambda v:float(np.sum(v))) if cuts[at]-cuts[first]>=2048 else (lambda v:sum(v.tolist()))
        mapped=[total(areas[cuts[i]:cuts[i+1]]) for i in range(first,at)]
        scales.append(density_scale(mapped,norms,target_ids,normalize_density,bool(options and options[0])))
        largest.append(max(mapped));bounds.append(cuts[at])
    count=len(items);starts=np.array(bounds,np.int64);scale=np.array(scales,np.float64)
    stacked=np.array([len(item[0])>1 for item in items],np.uint8)
    out=np.empty_like(points);kept=np.empty(count,np.int64);low=np.empty((count,2));size=np.empty((count,2));union=np.zeros(count)
    if _dll.ss_groups(_ptr(points),_ptr(starts),_size(count),_ptr(scale),_ptr(stacked),_size(threads),
            _ptr(out),_ptr(kept),_ptr(low),_ptr(size),_ptr(union)):raise NativeError('Group preparation failed.')
    result=[];collecting=gc.isenabled();gc.disable()  # GC only rescans the millions of new tuples.
    try:
        for i,(minimum,box,n) in enumerate(zip(low.tolist(),size.tolist(),kept.tolist())):
            if progress:progress('Preparing packing groups...',i,count)
            # Single shells leave union at zero, so their mapped area is used.
            result.append((tuple(minimum),scales[i],tuple(box),_tuples(out[bounds[i]:bounds[i]+n]),
                           max(largest[i]*scales[i]**2,float(union[i]))))
    finally:
        if collecting:gc.enable()
    return result
