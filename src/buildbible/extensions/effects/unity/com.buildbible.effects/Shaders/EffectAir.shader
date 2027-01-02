// What is seen through the air an effect bends, as in bend.mjs of the Studio. Passes: 0 — the picture read from a place aside, 1 — as it is, back to the game.
Shader "Hidden/BuildBible/Effects/Air"
{
    HLSLINCLUDE
    #pragma target 4.5
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/DeclareDepthTexture.hlsl"
    #include "Packages/com.unity.render-pipelines.core/Runtime/Utilities/Blit.hlsl"
    TEXTURE2D_X(_EffectAir);   // how far aside: x, y in shares of the picture; how far the air is, how much of it lies over each other
    static const float most = 0.22;   // of the picture: many particles over each other would tear it
    float4 Seen(float2 p) { return SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_LinearClamp, p, 0); }
    /// How far what is solid stands from the eye.
    float Stands(float2 p)
    {
        float d = SampleSceneDepth(p); if (unity_OrthoParams.w < 0.5) return LinearEyeDepth(d, _ZBufferParams);
#if UNITY_REVERSED_Z
        d = 1.0 - d;
#endif
        return lerp(_ProjectionParams.y, _ProjectionParams.z, d);
    }
    float2 Aside(float2 at)
    {
        float4 air = SAMPLE_TEXTURE2D_X_LOD(_EffectAir, sampler_LinearClamp, at, 0); float2 off = air.xy; float far = length(off); if (far > most) off *= most / far;
        return air.a > 0.0 && Stands(at + off) < air.z / air.a - 0.02 ? float2(0.0, 0.0) : off;
    }
    // glass and hot air part the colours a little, at most by a thousandth of the picture
    float4 Bent(Varyings i) : SV_Target
    {
        float2 at = i.texcoord, off = Aside(at); float4 c = Seen(at + off); float far = length(off); if (far < 3e-5) return c;
        float2 part = off * min(0.07, 0.001 / far); return float4(Seen(at + off - part).r, c.g, Seen(at + off + part).b, c.a);
    }
    float4 Plain(Varyings i) : SV_Target { return Seen(i.texcoord); }
    ENDHLSL
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        Cull Off ZWrite Off ZTest Always
        Pass { HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Bent
            ENDHLSL }
        Pass { HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Plain
            ENDHLSL }
    }
}
