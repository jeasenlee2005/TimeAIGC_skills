// Adapted from Chase AI cpp-motion-guide, commit 59217c675c8528a8ebcd5c2c71b4d9f5f5cad00d.
// Copyright (c) 2026 Chase AI. MIT license in LICENSE.
// TimeAIGC changes: calibrated per-frame camera bases, dynamic dimensions, scene and actor meshes, 2x supersampling.
// Portable, off-screen C++17 renderer for the same Sample interface as Direct3D.
// Only the CPU and a pipe to FFmpeg are needed. Coordinates match preview.hlsl.
#include "api.hpp"
#include <algorithm>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <exception>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace {

struct V {
    double x, y, z;
    V operator+(V b) const { return {x+b.x, y+b.y, z+b.z}; }
    V operator-(V b) const { return {x-b.x, y-b.y, z-b.z}; }
    V operator*(double f) const { return {x*f, y*f, z*f}; }
    double dot(V b) const { return x*b.x+y*b.y+z*b.z; }
    V cross(V b) const { return {y*b.z-z*b.y, z*b.x-x*b.z, x*b.y-y*b.x}; }
};
V vec(Float3 p) { return {p.x,p.y,p.z}; }
V mix(V a, V b, double t) { return a+(b-a)*t; }
unsigned char channel(double x) {
    return static_cast<unsigned char>(std::min(255.,std::max(0.,x)));
}

class Raster {
    Constants cam{};
    V eye{}, right{}, up{}, forward{}, sun{}, sky{}, horizon{};
    std::vector<float> invDepth = std::vector<float>(width*height);
    std::vector<unsigned char> rgb = std::vector<unsigned char>(width*height*3);

    void put(int i, V color) {
        auto* p = rgb.data() + 3*i;
        p[0]=channel(color.x); p[1]=channel(color.y); p[2]=channel(color.z);
    }

    void clear() {
        std::fill(invDepth.begin(), invDepth.end(), 0.f);
        std::fill(rgb.begin(),rgb.end(),static_cast<unsigned char>(153));
    }

    V camera(V world) const {
        const V p=world-eye;
        return {p.dot(right),p.dot(up),p.dot(forward)};
    }
    V project(V p) const {
        const double f=cam.horizontal.w/p.z;
        return {width*.5-.5+f*p.x, height*.5-.5-f*p.y, 1./p.z};
    }

    // Interpolate reciprocal depth at integer screen samples. Clamp before
    // integer conversion so a triangle crossing the lens can fill the frame.
    void triangle(V a, V b, V c, const V& color, unsigned g) {
        a=project(a); b=project(b); c=project(c);
        V e=b-a, f=c-a;
        const double det=e.x*f.y-e.y*f.x;
        if(!std::isfinite(det) || std::abs(det)<1e-10) return;
        const double left=std::max(0.,std::min({a.x,b.x,c.x}));
        const double top=std::max(0.,std::min({a.y,b.y,c.y}));
        const double rightmost=std::min(width-1.,std::max({a.x,b.x,c.x}));
        const double bottom=std::min(height-1.,std::max({a.y,b.y,c.y}));
        if(left>rightmost || top>bottom) return;
        const int x0=int(std::ceil(left)), x1=int(rightmost);
        const int y0=int(std::ceil(top)), y1=int(bottom);
        const double ux=f.y/det, uy=-f.x/det, vx=-e.y/det, vy=e.x/det;
        for(int y=y0;y<=y1;++y) {
            double u=ux*(x0-a.x)+uy*(y-a.y), v=vx*(x0-a.x)+vy*(y-a.y);
            for(int x=x0;x<=x1;++x,u+=ux,v+=vx) {
                if(u< -1.e-9 || v< -1.e-9 || u+v>1.000000001) continue;
                const int i=y*width+x;
                const float inv=float(a.z+e.z*u+f.z*v);
                if(!(inv>invDepth[i]) || inv<1.f/cam.origin.w) continue;
                invDepth[i]=inv;
                put(i,color);
            }
        }
    }

    void draw(const Triangle& t) {
        V a=vec(t.a), b=vec(t.b), c=vec(t.c);
        unsigned group=t.group;
        const double nearZ=cam.forward.w;
        V color{double((t.color>>16)&255),double((t.color>>8)&255),double(t.color&255)};
        V n=(b-a).cross(c-a);
        n=n*((n.dot(a-eye)>0?-1.:1.)/std::max(1.e-10,std::sqrt(n.dot(n))));
        color=color*(.76+.12*n.y+.27*std::max(0.,n.dot(sun)))+V{3.05,4.07,5.6};
        a=camera(a); b=camera(b); c=camera(c);
        if(a.z>=nearZ && b.z>=nearZ && c.z>=nearZ) {
            triangle(a,b,c,color,group);
            return;
        }
        // Clip in camera space before the perspective divide.
        V points[4], prev=c;
        int count=0;
        for(V p:{a,b,c}) {
            if((prev.z>=nearZ)!=(p.z>=nearZ))
                points[count++]=mix(prev,p,(nearZ-prev.z)/(p.z-prev.z));
            if(p.z>=nearZ) points[count++]=p;
            prev=p;
        }
        for(int k=2;k<count;++k)
            triangle(points[0],points[k-1],points[k],color,group);
    }
public:
    void frame(int index, Sample sample) {
        const Triangle* triangles=nullptr;
        const int count=sample(index,&cam,&triangles);
        if(count<0 || (count>0 && !triangles)) throw std::runtime_error("Scene sampling failed");
        eye=vec(cam.origin.v); right=vec(cam.horizontal.v); up=vec(cam.vertical.v);
        forward=vec(cam.forward.v); sun=vec(cam.sun.v);
        horizon=vec(cam.low.v); sky=vec(cam.high.v);
        clear();
        for(int i=0;i<count;++i) draw(triangles[i]);
    }
    bool write() const {
        std::vector<unsigned char> resolved(width*height*3/4);
        auto* dst=resolved.data();
        for(int y=0;y<height;y+=2) for(int x=0;x<width;x+=2){
            for(int k=0;k<3;++k){
                int i=(y*width+x)*3+k,j=i+width*3;
                *dst++=static_cast<unsigned char>((int(rgb[i])+rgb[i+3]+rgb[j]+rgb[j+3]+2)/4);
            }
        }
        return std::fwrite(resolved.data(),1,resolved.size(),stdout)==resolved.size();
    }
};
} // namespace

int renderGuide(int count,Sample sample) {
#ifdef _WIN32
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    const int workers=std::min(count,int(std::clamp(std::thread::hardware_concurrency(),1u,4u)));
    std::fprintf(stderr,"Hardware adapter: CPU (C++ software renderer, %d workers)\n",workers);
    // Each worker owns one color/depth pair. Never buffer a whole movie.
    std::mutex lock;
    std::condition_variable ready;
    bool failed=false;
    int next=0;
    auto fail=[&](const char* message) {
        std::lock_guard<std::mutex> guard(lock);
        if(!failed) std::fprintf(stderr,"%s\n",message);
        failed=true;
        ready.notify_all();
    };
    auto worker=[&](int id) {
        try {
            Raster image;
            for(int i=id;i<count;i+=workers) {
                image.frame(i,sample);
                std::unique_lock<std::mutex> guard(lock);
                ready.wait(guard,[&]{ return failed || next==i; });
                if(failed) return;
                if(!image.write()) throw std::runtime_error("Could not pipe frame to FFmpeg");
                ++next;
                ready.notify_all();
            }
        } catch(const std::exception& ex) { fail(ex.what()); }
    };
    std::vector<std::thread> pool;
    try {
        pool.reserve(workers);
        for(int id=0;id<workers;++id) pool.emplace_back(worker,id);
    } catch(const std::exception& ex) { fail(ex.what()); }
    for(auto& thread:pool) thread.join();
    return failed || std::fflush(stdout)!=0 ? 1 : 0;
}
