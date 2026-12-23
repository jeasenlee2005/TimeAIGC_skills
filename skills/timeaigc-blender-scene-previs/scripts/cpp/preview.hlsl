// Adapted from Chase AI cpp-motion-guide, commit 59217c675c8528a8ebcd5c2c71b4d9f5f5cad00d.
// Copyright (c) 2026 Chase AI. MIT license in LICENSE.
// TimeAIGC changes: calibrated per-frame camera bases, dynamic dimensions, scene and actor meshes, 2x supersampling.
// Integer frame indices, pixel-centred perspective projection.
// One instance is one triangle. Changing the viewing pass does not change poses.
cbuffer CameraConstants : register(b0) {
    float4 origin;        // point.xyz, far clip
    float4 forward;       // direction.xyz, near
    float4 horizontal;    // right.xyz, focal length in pixels
    float4 vertical;      // up.xyz, fog distance
    float4 light;         // normalized light.xyz, shadow flag
    float4 horizon;       // low.rgb, width
    float4 zenith;        // high.rgb, height
    uint4 settings;           // pass, shadow, reserved ...
};
struct TriInput {
    float3 a : A;
    uint paint : PAINT;
    float3 b : B;
    uint group : GROUP;
    float3 c : C;
    uint index : SV_VertexID;
};
struct Vertex {
    float4 position : SV_POSITION;
    nointerpolation float3 rgb : COLOR0;
    nointerpolation uint group : GROUP;
    noperspective float3 weights : WEIGHT;
};
float3 paint(uint k){
    return float3((k>>16)&255,(k>>8)&255,k&255);
}
float4 project(float3 p) {
    float3 delta=p-origin.xyz;
    float z=dot(delta,forward.xyz);
    float2 pxy=float2(dot(delta,horizontal.xyz),dot(delta,vertical.xyz))*horizontal.w;
    float depth=forward.w*(origin.w-z)/(origin.w-forward.w);
    return float4(pxy*2/float2(horizon.w,zenith.w),depth,z);
}
Vertex Draw(TriInput v) {
    Vertex o=(Vertex)0;
    o.position=project(v.index==0?v.a:v.index==1?v.b:v.c);
    o.rgb=paint(v.paint);
    float3 n=cross(v.b-v.a,v.c-v.a);
    n/=max(length(n),1.e-10);
    if(dot(n,v.a-origin.xyz)>0)n=-n;
    o.rgb=o.rgb*(.76+.12*n.y+.27*max(0.,dot(n,light.xyz)))+float3(2.55,3.57,5.1);
    return o;
}
float4 Screen(uint i:SV_VertexID):SV_POSITION {
    return float4(i==2?3:-1,i==1?3:-1,0,1);
}
float4 Sky(float4 p:SV_POSITION):SV_TARGET { return float4(.6,.6,.6,1); }
float4 Surface(Vertex v):SV_TARGET { return float4(v.rgb/255.,1); }
