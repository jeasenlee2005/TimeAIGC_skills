// TimeAIGC v2.3 adapter for Chase AI cpp-motion-guide (see LICENSE).
// No user-written C++ or dynamic libraries. stdin contains a checked, little-endian frame packet.
#include "api.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <stdexcept>
#include <vector>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif

int width=0,height=0;
namespace {
using Mat = std::array<float,12>;
struct Frame {
    Constants camera{};
    std::vector<Mat> actors;
};
struct Range { size_t start, count; };
std::vector<Range> groups;
std::vector<Triangle> geometry;
std::vector<Frame> frames;
void take(void* dest, size_t bytes) {
    if (std::fread(dest,1,bytes,stdin)!=bytes) throw std::runtime_error("Truncated input");
}
unsigned number(){
    uint32_t n;
    take(&n,4);
    return n;
}
void floats(float* dest, size_t count){
    take(dest,count*sizeof(float));
    for(size_t i=0;i<count;i++) if(!std::isfinite(dest[i])) throw std::runtime_error("Invalid pose");
}
Float3 apply(const Mat& m, Float3 p) {
    Float3 v;
    v.x=m[0]*p.x+m[1]*p.y+m[2]*p.z+m[3];
    v.y=m[4]*p.x+m[5]*p.y+m[6]*p.z+m[7];
    v.z=m[8]*p.x+m[9]*p.y+m[10]*p.z+m[11];
    return v;
}
Float3 column(const Mat& m, unsigned col,float sign=1.f) {
    Float3 v;
    v.x=m[col]*sign; v.y=m[4+col]*sign; v.z=m[8+col]*sign;
    return v;
}
int sample(int i, Constants* camera, const Triangle** dst){
    const auto& f=frames.at(i);
    *camera=f.camera;
    thread_local std::vector<Triangle> current=geometry;
    for(size_t j=1;j<groups.size();j++){
        const auto& g=groups[j];
        const Mat& m=f.actors.at(j-1);
        for(size_t i=g.start;i<g.start+g.count;i++){
            const auto& base=geometry[i];
            auto& t=current[i];
            t.a=apply(m,base.a);
            t.b=apply(m,base.b);
            t.c=apply(m,base.c);
        }
    }
    *dst=current.data();
    return int(current.size());
}
void readPacket(){
    if(number()!=0x33564154u) throw std::runtime_error("Wrong bundle profile");
    unsigned w=number(),h=number(),n=number(),groupsCount=number();
    if(!w||!h||w>8192||h>8192||uint64_t(w)*h>16777216||!n||n>100000||
        !groupsCount||groupsCount>1024||n*groupsCount>4000000) throw std::runtime_error("Unsupported dimensions or length");
    width=int(w*2);height=int(h*2);
    for(unsigned i=0;i<groupsCount;i++){
        const auto count=number();
        if(!count || count+geometry.size()>4000000) throw std::runtime_error("Triangle limit");
        size_t offset=geometry.size();
        groups.push_back({offset,count});
        geometry.resize(offset+count);
        take(geometry.data()+offset,count*sizeof(Triangle));
    }
    frames.resize(n);
    for(auto& frame:frames){
        Mat m;
        floats(m.data(),m.size());
        float v[3];
        floats(v,3);
        if(v[0]<=0||v[1]<=0||v[2]<=v[1])throw std::runtime_error("Invalid camera");
        // Consume the actual basis. Exact overhead shots need no cross product with world-up.
        Constants& c=frame.camera;
        c.origin=Float4(column(m,3),v[2]);
        c.forward=Float4(column(m,2,-1),v[1]);
        c.horizontal=Float4(column(m,0),2*v[0]);
        c.vertical=Float4(column(m,1),v[2]);
        const double norm=std::sqrt(.46*.46+.83*.83+.32*.32);
        c.sun.v.x=float(.46/norm); c.sun.v.y=float(.83/norm); c.sun.v.z=float(.32/norm);
        c.low.w=float(width);c.high.w=float(height);
        frame.actors.resize(groupsCount-1);
        for(auto& a:frame.actors)floats(a.data(),a.size());
    }
    if(std::fgetc(stdin)!=EOF)throw std::runtime_error("Trailing data in packet");
}
}

int main(){
#ifdef _WIN32
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    try {
        readPacket();
        std::fprintf(stderr,"Loaded %zu triangles, %zu groups, %zu frames at %dx%d\n",
                     geometry.size(),groups.size(),frames.size(),width/2,height/2);
        return renderGuide(int(frames.size()),sample);
    } catch(const std::exception& e){
        std::fprintf(stderr,"%s\n",e.what());
        return 1;
    }
}
