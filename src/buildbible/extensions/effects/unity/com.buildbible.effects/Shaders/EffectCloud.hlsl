// How a particle stands before the viewer. Numbers of a particle come from EffectMath, points of its form from a mesh in which the form is
// repeated; the programs of the picture are put together when an effect is taken in (EffectPrograms) and go after this file.
#ifndef BUILDBIBLE_EFFECT_CLOUD
#define BUILDBIBLE_EFFECT_CLOUD
#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
#include "Packages/com.buildbible.effects/Shaders/EffectLaid.hlsl"

TEXTURE2D(_Map); SAMPLER(sampler_Map); TEXTURE2D(_Motion); SAMPLER(sampler_Motion);
float grow, grain, soft, ink, shadeBy; float3 inkColour;
#ifdef EFFECT_LIT
static const float hdr = 1.0;
#else
static const float hdr = 0.0;
#endif

static float2 place; static float4 tint, vLife, shade; static float longer; static float3 normal_, body_; static float4 more0, more1, more2, frag_;
#ifdef EFFECT_BEND
static float4 bent_; static float deep_;
#endif
#include "Packages/com.buildbible.effects/Shaders/EffectFunctions.hlsl"

struct EffectInstance { float4 place, turn, size, tint, life, more0, more1, more2; };   // as in EffectField.cs
StructuredBuffer<EffectInstance> _Particles;
float _Alive;
float _Lift;   // what stands on the ground is held by its foot: how much of its size a picture goes up
float4 _Wall;   // away from a steep wall the effect stands at, and which share of a picture is drawn; w = 0 — there is none
float _WallAt;  // how far that wall is from the middle of the world
float4x4 _Facing;   // keys have pressed or turned the cloud: what a step on a picture turned to the viewer comes to in the world; the last number is 1 when it is given
float4x4 _Ways;     // how a way of the cloud lies in the world when only its turns are counted

struct EffectPoint { float3 position : POSITION; float3 normal : NORMAL; float3 uv : TEXCOORD0; float4 color : COLOR; };
struct EffectSpot
{
    float4 clip : SV_POSITION; float3 place : TEXCOORD0; float4 tint : TEXCOORD1; float4 life : TEXCOORD2; float4 shade : TEXCOORD3; float3 normal : TEXCOORD4; float3 body : TEXCOORD5;
    float4 more0 : TEXCOORD6; float4 more1 : TEXCOORD7; float4 more2 : TEXCOORD8;
#ifdef EFFECT_LAMPS
    float3 eye : TEXCOORD9; float4 mid : TEXCOORD10;
#endif
#ifdef EFFECT_BEND
    float4 bent : TEXCOORD9; float deep : TEXCOORD10;
#endif
};

float3 Turned(float3 v, float4 q) { return v + 2.0 * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
/// A way in the place of the layer, where z goes to the viewer, as a way in the world.
float3 Abroad(float3 v) { return mul((float3x3)UNITY_MATRIX_M, float3(v.x, v.y, -v.z)); }
/// The same of what stands upright on a surface: a pressed body turns its sides the other way.
float3 Side(float3 v) { return mul(float3(v.x, v.y, -v.z), (float3x3)UNITY_MATRIX_I_M); }

EffectSpot EffectVertex(EffectPoint v)
{
    EffectSpot o = (EffectSpot)0; uint n = (uint)(v.uv.z + 0.5); o.clip = float4(2.0, 2.0, 2.0, 1.0);
    if (n >= (uint)_Alive) return o;
    EffectInstance p = _Particles[n]; float3 at = v.position, out_ = v.normal;
#ifdef RELIEF
    body_ = at * 2.0; float high_ = puff_(body_, p.life.x, p.life.y, RELIEF_SCALE, RELIEF_FLOW), step_ = 0.07; float3 one_ = normalize(cross(out_, abs(out_.y) < 0.9 ? float3(0.0, 1.0, 0.0) : float3(1.0, 0.0, 0.0))), two_ = cross(out_, one_);
    at += out_ * RELIEF * 0.5 * (high_ - 0.35);
    out_ = normalize(out_ - RELIEF * ((puff_(body_ + one_ * step_, p.life.x, p.life.y, RELIEF_SCALE, RELIEF_FLOW) - high_) * one_ + (puff_(body_ + two_ * step_, p.life.x, p.life.y, RELIEF_SCALE, RELIEF_FLOW) - high_) * two_) / step_);
#endif
    float3 right = UNITY_MATRIX_I_V._m00_m10_m20, up = UNITY_MATRIX_I_V._m01_m11_m21, back = UNITY_MATRIX_I_V._m02_m12_m22;
    float3 middle = mul(UNITY_MATRIX_M, float4(p.place.x, p.place.y, -p.place.z, 1.0)).xyz, world; float big = length(UNITY_MATRIX_M._m00_m10_m20);
    bool held = _Facing._m33 > 0.5; float3 wide_ = held ? mul((float3x3)_Facing, right) : right * big, tall_ = held ? mul((float3x3)_Facing, up) : up * big, near_ = held ? mul((float3x3)_Facing, back) : back * big;
    middle += tall_ * (_Lift * p.size.z);
#ifdef EFFECT_BEND
    float2 x_, y_; float half_;   // how a step on the square goes before the eye
#ifdef EFFECT_LIES
    half_ = p.size.x * grow * 0.5; float3 one_ = Abroad(Turned(float3(1.0, 0.0, 0.0), p.turn)), two_ = Abroad(Turned(float3(0.0, 1.0, 0.0), p.turn)); x_ = mul((float3x3)UNITY_MATRIX_V, one_).xy; y_ = mul((float3x3)UNITY_MATRIX_V, two_).xy; world = middle + (one_ * at.x + two_ * at.y) * half_ * 2.0;
#else
    half_ = max(p.size.x, min(p.size.y, p.size.x * 3.0)) * grow * 0.5; x_ = float2(big, 0.0); y_ = float2(0.0, big); world = middle + (right * at.x + up * at.y) * half_ * 2.0 * big;
#endif
#ifdef UNITY_UV_STARTS_AT_TOP
    float down_ = -1.0;
#else
    float down_ = 1.0;
#endif
    o.normal = float3(0.0, 0.0, 1.0); o.deep = -mul(UNITY_MATRIX_V, float4(world, 1.0)).z; float2 lens_ = float2(UNITY_MATRIX_P._m00, UNITY_MATRIX_P._m11 * down_) * half_ * 0.5 / mul(UNITY_MATRIX_VP, float4(world, 1.0)).w; o.bent = float4(x_ * lens_, y_ * lens_);
#elif defined(EFFECT_HALO)
    float2 far = at.xy * (max(p.size.x, min(p.size.y, p.size.x * 3.0)) * grow * big); world = middle + right * far.x + up * far.y; o.normal = float3(0.0, 0.0, 1.0);
#else
    at *= p.size.xyz + grow * p.size.x;
    if (p.place.w < 0.5) { world = middle + Abroad(Turned(at, p.turn)); o.normal = normalize(mul((float3x3)UNITY_MATRIX_V, Side(Turned(out_, p.turn)))); }
    else
    {
        float angle = p.turn.w; if (p.place.w > 1.5) { float3 way = held ? mul((float3x3)_Ways, float3(p.turn.x, p.turn.y, -p.turn.z)) : Abroad(p.turn.xyz); angle += atan2(dot(way, up), dot(way, right)) - 1.5707963; }
        float s = sin(angle), c = cos(angle);
        if (_Wall.w > 0.0)
        {   // a picture turned to the viewer goes into the wall with its edge: it is moved off by as much as has gone in
            float2 half_ = p.size.xy * (0.5 * _Wall.w); float wide = half_.x * dot(wide_ * c + tall_ * s, _Wall.xyz), tall = half_.y * dot(tall_ * c - wide_ * s, _Wall.xyz);
            middle += _Wall.xyz * max(0.0, sqrt(wide * wide + tall * tall) - dot(middle, _Wall.xyz) - _WallAt);
        }
        at.xy = float2(c * at.x - s * at.y, s * at.x + c * at.y); out_.xy = float2(c * out_.x - s * out_.y, s * out_.x + c * out_.y);
        world = middle + wide_ * at.x + tall_ * at.y + near_ * at.z; o.normal = normalize(out_);
    }
#endif
    o.clip = mul(UNITY_MATRIX_VP, float4(world, 1.0)); o.place = float3(v.uv.xy * 2.0 - 1.0, p.size.y / max(0.00001, p.size.x)); o.body = v.position * 2.0;
    o.tint = p.tint; o.life = p.life; o.shade = v.color; o.more0 = p.more0; o.more1 = p.more1; o.more2 = p.more2;
#ifdef EFFECT_LAMPS
    o.eye = mul(UNITY_MATRIX_V, float4(world, 1.0)).xyz; o.mid = float4(mul(UNITY_MATRIX_V, float4(middle, 1.0)).xyz, p.size.x * 0.5 * big);
#endif
    return o;
}

void EffectTake(EffectSpot i)
{
    place = i.place.xy; longer = i.place.z; tint = i.tint; vLife = i.life; shade = i.shade; normal_ = i.normal; body_ = i.body; more0 = i.more0; more1 = i.more1; more2 = i.more2; frag_ = i.clip;
#ifdef EFFECT_LAMPS
    eye_ = i.eye; mid_ = i.mid;
#endif
#ifdef EFFECT_BEND
    bent_ = i.bent; deep_ = i.deep;
#endif
}
#endif
