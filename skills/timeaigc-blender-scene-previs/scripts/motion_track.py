"""Frame-indexed camera motion shared by the three renderers. No bpy dependency."""
import bisect
import math


def validate_shot(shot, count, validate_camera):
    keys = shot.get("camera_keys")
    cameras = [shot["camera_start"], shot.get("camera_end", shot["camera_start"])]
    if keys is not None:
        if not isinstance(keys, list) or len(keys) < 2 or count < 2:
            raise ValueError("camera_keys needs at least two distinct frames")
        frames = [k["frame"] for k in keys]
        if (any(type(i) is not int for i in frames) or frames != sorted(set(frames))
                or frames[0] != 0 or frames[-1] != count - 1):
            raise ValueError("camera_keys must increase from 0 through shot frame count minus 1")
        for k in keys:
            validate_camera(k)
        for endpoint, key in zip(cameras, [keys[0], keys[-1]]):
            if values(endpoint) != values(key):
                raise ValueError("camera_keys endpoints must match camera_start and camera_end")
        cameras += keys
    for c in cameras:
        if type(c.get("roll_degrees", 0)) not in (int,float) or not math.isfinite(c.get("roll_degrees", 0)):
            raise ValueError("Non-finite roll")
    if shot.get("camera_interpolation", "linear") not in ("linear", "smooth"):
        raise ValueError("Unknown camera_interpolation")
    # Validate the actual samples. A valid pair can still point at itself in between.
    for i in range(count):
        sample(shot, i, count)


def values(cam):
    return [*cam["position"], *cam["target"], cam.get("lens", 28), cam.get("roll_degrees", 0)]


def sample(shot, frame, count):
    keys = shot.get("camera_keys")
    if not keys:
        a = shot["camera_start"]
        b = shot.get("camera_end", a)
        u = frame / max(1, count - 1)
        if shot.get("camera_interpolation") == "smooth":
            u = u*u*(3-2*u)
        v = [x + (y-x)*u for x, y in zip(values(a), values(b))]
    else:
        times = [k["frame"] for k in keys]
        j = min(len(keys)-1, bisect.bisect_right(times, frame))
        i = j-1
        dt = times[j]-times[i]
        u = (frame-times[i])/dt
        left, right = values(keys[i]), values(keys[j])
        if shot.get("camera_interpolation") != "smooth":
            v = [x+(y-x)*u for x, y in zip(left, right)]
        else:
            # Shape-preserving cubic Hermite. Do not overshoot gates, lens or roll.
            def slope(k, d):
                if k == 0 or k == len(keys)-1:
                    return (right[d]-left[d])/dt
                a, b = times[k]-times[k-1], times[k+1]-times[k]
                x, y, z = [values(keys[q])[d] for q in range(k-1, k+2)]
                p, q = (y-x)/a, (z-y)/b
                if p*q <= 0:
                    return 0
                return 3*(a+b)/((a+2*b)/p+(2*a+b)/q)
            v = [(1-u)**2*((1+2*u)*x+u*dt*slope(i,d))
                 + u*u*((3-2*u)*y+(u-1)*dt*slope(j,d))
                 for d,(x,y) in enumerate(zip(left,right))]
    if not all(map(math.isfinite, v)) or math.dist(v[:3], v[3:6]) <= .001:
        raise ValueError(f"Degenerate camera in shot {shot['id']}, local frame {frame}")
    result=dict(position=v[:3], target=v[3:6], lens=v[6], roll_degrees=v[7])
    if "camera_up" in shot:
        up=shot["camera_up"]
        if (not isinstance(up,list) or len(up)!=3 or
                any(type(x) not in (float,int) or not math.isfinite(x) for x in up)
                or not 1e-6 < math.hypot(*up) < 1e6):
            raise ValueError("camera_up requires a finite, nonzero 3D vector")
        direction=[v[i+3]-v[i] for i in range(3)]
        cos=sum(x*y for x,y in zip(direction,up))/(math.hypot(*up)*math.hypot(*direction))
        if abs(cos) > .999999:
            raise ValueError(f"camera_up parallel to sightline in shot {shot['id']}, local frame {frame}")
        result["camera_up"]=up
    return result


def orientation(direction,cam):
    """Work in Blender's axes. Preserve legacy look-at unless an explicit up is requested."""
    from mathutils import Vector, Matrix, Quaternion
    if "camera_up" in cam:
        forward=direction.normalized()
        right=forward.cross(Vector(cam["camera_up"])).normalized()
        up=right.cross(forward)
        q=Matrix((right,up,-forward)).transposed().to_quaternion()
    else:
        q=direction.to_track_quat('-Z','Y')
    if cam.get('roll_degrees'):
        q=q @ Quaternion((0,0,-1),math.radians(cam['roll_degrees']))
    return q


def swept_box(a, b, obj, pad=0, height=0):
    """Conservative segment / oriented-box intersection. Touching the floor is OK."""
    angle=-math.radians(obj.get("rotation_z",0))
    cs,sn=math.cos(angle),math.sin(angle)
    def local(p):
        x,y,z=[v-c for v,c in zip(p,obj["location"])]
        return x*cs-y*sn,x*sn+y*cs,z+(height+sole)/2
    # Allow shallow surface seams under the feet, never shrink a camera ray.
    sole=min(.005,height*.01)
    lo,hi=0.,1.
    extent=[obj["size"][0]/2+pad,obj["size"][1]/2+pad,(obj["size"][2]+height-sole)/2]
    for start,end,radius in zip(local(a),local(b),extent):
        radius-=1e-6
        if abs(end-start)<1e-12:
            if abs(start)>=radius:
                return False
            continue
        enter,leave=sorted(((-radius-start)/(end-start),(radius-start)/(end-start)))
        lo,hi=max(lo,enter),min(hi,leave)
        if lo>=hi:
            return False
    return True


def swept_warnings(spec,clip):
    boxes=[o for o in spec["objects"] if o.get("collidable",True) and o["kind"]=="box"]
    warnings=set()
    for shot in clip["shots"]:
        count=round((shot["end"]-shot["start"])*clip.get("fps",12))
        last=None
        for i in range(count):
            point=sample(shot,i,count)["position"]
            for obj in boxes:
                if swept_box(last or point,point,obj,.03):
                    warnings.add(f"camera {shot['id']} intersects {obj['id']}")
            last=point
    for actor in clip.get("actors",[]):
        height=actor.get("height",actor.get("height_m",actor.get("measurements_m",{}).get("head_top_height",1)))
        for a,b in zip(actor["keys"],actor["keys"][1:]):
            for obj in boxes:
                if swept_box(a["position"],b["position"],obj,.16,height):
                    warnings.add(f"actor {actor['id']} intersects {obj['id']}")
    return sorted(warnings)
