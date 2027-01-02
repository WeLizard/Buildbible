// The light of the camera, as in light.mjs of the Studio: what is brighter than the screen can show spills round itself, and the brightest
// goes to white. Passes: 0 — half the size and only what is bright, 1 — half the size, 2 — spread over the larger one, 3 — laid over the game.
Shader "Hidden/BuildBible/Effects/Light"
{
    HLSLINCLUDE
    #pragma target 4.5
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
    #include "Packages/com.unity.render-pipelines.core/Runtime/Utilities/Blit.hlsl"
    TEXTURE2D_X(_EffectSpilt);
    float4 _EffectStep;   // a point of what is read: x, y; the share or the power
    float3 Seen(float2 p) { return SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_LinearClamp, p, 0).rgb; }
    float3 Bright(float2 p, float from)
    {
        float3 c = min(Seen(p), 24.0); if (from <= 0.0) return c;
        float most = max(c.r, max(c.g, c.b)), over = max(0.0, most - from); return c * over * over / (over + 0.35) / max(most, 0.0001);
    }
    float4 Down(float2 at, float from)
    {
        float2 one = _EffectStep.xy; float3 c = Bright(at, from) * 0.25;
        c += (Bright(at + float2(-1.0, -1.0) * one, from) + Bright(at + float2(-1.0, 1.0) * one, from) + Bright(at + float2(1.0, -1.0) * one, from) + Bright(at + float2(1.0, 1.0) * one, from)) * 0.125;
        c += (Bright(at + float2(-1.6, 0.0) * one, from) + Bright(at + float2(1.6, 0.0) * one, from) + Bright(at + float2(0.0, 1.6) * one, from) + Bright(at + float2(0.0, -1.6) * one, from)) * 0.0625;
        return float4(c, 1.0);
    }
    float4 First(Varyings i) : SV_Target { return Down(i.texcoord, 0.85); }
    float4 Next(Varyings i) : SV_Target { return Down(i.texcoord, 0.0); }
    float4 Up(Varyings i) : SV_Target
    {
        float2 at = i.texcoord, one = _EffectStep.xy; float3 c = Seen(at) * 4.0;
        c += (Seen(at + float2(one.x, 0.0)) + Seen(at - float2(one.x, 0.0)) + Seen(at + float2(0.0, one.y)) + Seen(at - float2(0.0, one.y))) * 2.0;
        c += Seen(at + one) + Seen(at - one) + Seen(at + float2(one.x, -one.y)) + Seen(at - float2(one.x, -one.y));
        return float4(c / 16.0 * _EffectStep.z, 1.0);
    }
    // Each colour comes to its end by itself, as on a film: a hot orange goes through yellow to white and not to pink.
    float3 Shown(float3 c) { float m = max(c.r, max(c.g, c.b)); c = lerp(c, m.xxx, smoothstep(2.0, 16.0, m) * 0.35); return lerp(c, 0.6 + 0.4 * (1.0 - exp(-(c - 0.6) / 0.4)), step(0.6, c)); }
    float4 Last(Varyings i) : SV_Target
    {
        float4 c = SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_LinearClamp, i.texcoord, 0); c.rgb += SAMPLE_TEXTURE2D_X_LOD(_EffectSpilt, sampler_LinearClamp, i.texcoord, 0).rgb * _EffectStep.z;
        return float4(Shown(c.rgb), min(1.0, c.a));
    }
    ENDHLSL
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        Cull Off ZWrite Off ZTest Always
        Pass { HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment First
            ENDHLSL }
        Pass { HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Next
            ENDHLSL }
        Pass { Blend One One
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Up
            ENDHLSL }
        Pass { Blend One OneMinusSrcAlpha, Zero One
            HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Last
            ENDHLSL }
    }
}
