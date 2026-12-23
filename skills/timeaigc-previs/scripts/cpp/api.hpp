// Adapted from Chase AI cpp-motion-guide, commit 59217c675c8528a8ebcd5c2c71b4d9f5f5cad00d.
// Copyright (c) 2026 Chase AI. MIT license in LICENSE.
// TimeAIGC changes: calibrated per-frame camera bases, dynamic dimensions, scene and actor meshes, 2x supersampling.
#pragma once
// Binary interface between each short film and the single shared renderer.
// No heap allocations cross the boundary. Four workers may sample concurrently.
struct Float3 {
    float x,y,z;
    Float3()=default;
    template<class T> Float3(const T& p):x(float(p.x)),y(float(p.y)),z(float(p.z)){}
};
struct Float4 {
    Float3 v; float w;
    Float4()=default;
    template<class T> Float4(const T& p,double d):v(p),w(float(d)){}
};
struct Triangle { Float3 a; unsigned color; Float3 b; unsigned group; Float3 c; };
struct Constants { Float4 origin,forward,horizontal,vertical,sun,low,high; unsigned layer,shadow,pad[2]; };
static_assert(sizeof(Triangle)==44 && sizeof(Constants)==128, "GPU buffer layout");
using Sample = int (*)(int,Constants*,const Triangle**);

extern int width,height;
int renderGuide(int count,Sample makeFrame);
