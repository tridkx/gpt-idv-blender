"""Read float vertex streams in the mobile NeoX mesh, including per-section colors."""

import io
import struct
import numpy as np
from core.mesh_loader.parsers.new_parser import bones_is_16


def valid_weights(joints,weights,bone_count):
    if not bone_count:return not weights.size
    if joints.shape!=weights.shape or not len(weights):return False
    if not np.isfinite(weights).all() or weights.min() < -.00001 or weights.max() > 1.001:
        return False
    totals=weights.sum(1)
    return bool(np.any(totals>.99) and
                np.all((totals==0) | np.isclose(totals,1,atol=.006)) and
                np.all(joints[weights>0]<bone_count) and np.all(joints[weights>0]>=0))


def read_streams(raw):
    f=io.BytesIO(raw)
    def take(fmt):
        return struct.unpack("<"+fmt,f.read(struct.calcsize("<"+fmt)))
    _,version,_,kind,_=take("I4H")
    bones={}
    count=0
    if kind in (1,4):
        count,=take("H")
        wide=version==4 and bones_is_16(f,count)
        parents=take(str(count)+("H" if wide else "B"))
        parents=[-1 if p==(65535 if wide else 255) else p for p in parents]
        names=[]
        for _ in parents:
            raw_name=f.read(32).split(b"\0",1)[0]
            try:name=raw_name.decode()
            except UnicodeDecodeError:name=raw_name.decode("gb18030", errors="backslashreplace")
            names.append(name.replace(" ","_"))
        if take("B")[0]:f.seek(28*count,1)
        matrices=np.frombuffer(f.read(64*count),"<f4").reshape(count,4,4)
        bones.update(parent_connections=parents,names=names,matrix=matrices)
        if take("B")[0]:raise ValueError("unknown skeleton extension")
    elif kind not in (0,3):raise ValueError("unsupported skeleton layout")
    f.seek(take("I")[0])
    inside,=take("H")
    if not 1<=inside<=10000:raise ValueError("invalid mesh directory")
    main,*_=take(str(inside)+"I")
    f.seek(main)
    sections=[]
    while True:
        v,t,u,colors=take("IIBB")
        if v>1000000 or t>1000000 or u>8 or colors>8:raise ValueError("invalid section")
        sections.append((v,t,u,colors))
        if take("H")[0]==1:break
        f.seek(-2,1)
    n,faces=take("II")
    if n!=sum(r[0] for r in sections) or faces!=sum(r[1] for r in sections):raise ValueError("section totals differ")
    def array(dtype,rows,width):
        return np.frombuffer(f.read(np.dtype(dtype).itemsize*rows*width),dtype).reshape(rows,width)
    pos=array("<f4",n,3);normal=array("<f4",n,3)
    lengths=np.linalg.norm(normal,axis=1)
    usable=lengths[np.isfinite(lengths) & (lengths>0)]
    if not np.isfinite(pos).all() or len(usable)<n/2 or np.quantile(abs(usable-1),.9)>.04:
        raise ValueError("non-float position/normal layout")
    flag,=take("H")
    if flag==1:f.seek(12*n,1)
    elif flag:f.seek(flag*4,1)
    indices=array("<u2",faces,3)
    if indices.max()>=n:raise ValueError("face index exceeds vertex count")
    uv=[]
    for v,_,layers,_ in sections:
        uv.append(array("<f4",v,2) if layers else np.zeros((v,2)))
        if layers>1:f.seek(8*v*(layers-1),1)
    if count:
        start=f.tell()
        colors=sum(v*c for v,_,_,c in sections)*4
        for skip in dict.fromkeys((colors,0)):
            for width in ("<u2","u1"):
                f.seek(start+skip)
                try:
                    joints=array(width,n,4)
                    weights=array("<f4",n,4)
                except ValueError:continue
                if valid_weights(joints,weights,count):break
            else:continue
            break
        else:raise ValueError("unresolved skin weights")
        bones.update(joints=joints,weights=weights)
    return {"mesh":dict(position=pos,normal=normal,face=indices,uv=np.concatenate(uv),extra=sections),"bones":bones}
