"""Metric camera math shared by the shot planner and the local partial renderer."""
from __future__ import annotations
from math import sin, cos, radians, hypot, dist, sqrt, isfinite
from director_model import require


def add(a,b):
    return [x+y for x,y in zip(a,b)]


def sub(a,b):
    return [x-y for x,y in zip(a,b)]


def scale(a,k):
    return [x*k for x in a]


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def unit(a):
    n=hypot(*a)
    require(n>1e-8 and isfinite(n),"机位与目标过近或朝向不明确")
    return scale(a,1/n)


def cross(a,b):
    x,y,z=a
    i,j,k=b
    return [y*k-z*j,z*i-x*k,x*j-y*i]


def actor_pos(take,who,f):
    row=take.track["frames"][f]["actors"][who]
    return [row[3],-row[11],row[7]]


def basis(cam,up=None,base=None):
    ray=unit(sub(cam["target"],cam["position"]))
    r=cross(ray,up or [0,0,1])
    if hypot(*r)<1e-7:
        # An explicit up vector must be usable, including on a vertical shot.
        require(up is None and base is not None,"此机位正俯或正仰，请保留参考朝向")
        r=[base[0],-base[8],base[4]]
        r=sub(r,scale(ray,dot(r,ray)))
    r=unit(r)
    u=unit(cross(r,ray))
    theta=radians(cam.get("roll_degrees",0))
    return sub(scale(r,cos(theta)),scale(u,sin(theta))),add(scale(u,cos(theta)),scale(r,sin(theta))),ray


def projection(take,cam,up,f,point):
    row=take.track["frames"][f]
    r,u,ray=basis(cam,up,row["camera"])
    delta=sub(point,cam["position"])
    depth=dot(delta,ray)
    require(depth>row["near"] and depth<row["far"],"指定人物不在镜头前方的可视范围内")
    w,h=take.timeline["width"],take.timeline["height"]
    focal=max(w,h)*cam["lens"]/36
    return (.5+dot(delta,r)*focal/w/depth,.5-dot(delta,u)*focal/h/depth)


def aim(take,cam,up,f,point,x,y):
    """Move the aim point, keeping the selected actor and camera position fixed."""
    w,h=take.timeline["width"],take.timeline["height"]
    focal=max(w,h)*cam["lens"]/36
    ray=unit(sub(point,cam["position"]))
    dx,dy=(x-.5)*w/focal,(.5-y)*h/focal
    alpha=1/sqrt(1+dx*dx+dy*dy)
    row=take.track["frames"][f]
    target_depth=dist(point,cam["position"])
    orientation=ray
    for _ in range(14):
        cam["target"]=add(cam["position"],scale(orientation,target_depth))
        r,u,_=basis(cam,up,row["camera"])
        orientation=unit(sub(ray,scale(add(scale(r,dx),scale(u,dy)),alpha)))
    cam["target"]=add(cam["position"],scale(orientation,target_depth))
    require(dist(projection(take,cam,up,f,point),[x,y])<.005,"人物在该机位难以稳定入画，请手动调整")


def gl_frame(take,f,cam,up):
    """Convert Blender Z-up camera columns to the v2.3 Y-up 3x4 render track."""
    original=take.track["frames"][f]
    r,u,ray=basis(cam,up,original["camera"])
    cols=(r,u,scale(ray,-1),cam["position"])
    pose=[sign*c[k] for k,sign in ((0,1),(2,1),(1,-1)) for c in cols]
    return {**original,"camera":pose,"focal_px":max(take.timeline["width"],take.timeline["height"])*cam["lens"]/36}
