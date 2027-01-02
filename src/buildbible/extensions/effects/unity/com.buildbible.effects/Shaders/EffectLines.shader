// Thin strips turned to the viewer: what is left behind particles, threads between them and lightnings.
Shader "BuildBible/Effects/Lines"
{
    Properties
    {
        [HideInInspector] _Bolt ("Lightning", Float) = 0
        [HideInInspector] _Src ("", Float) = 5
        [HideInInspector] _Dst ("", Float) = 10
        [HideInInspector] _SrcAlpha ("", Float) = 1
        [HideInInspector] _DstAlpha ("", Float) = 10
    }
    HLSLINCLUDE
    #pragma target 4.5
    #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
    #include "Packages/com.buildbible.effects/Shaders/EffectFunctions.hlsl"
    #include "Packages/com.buildbible.effects/Shaders/EffectLaid.hlsl"
    float _Bolt;
    struct LinePoint { float3 position : POSITION; float4 tone : COLOR; float2 more : TEXCOORD0; };
    struct LineSpot { float4 clip : SV_POSITION; float4 tone : TEXCOORD0; float2 more : TEXCOORD1; };
    LineSpot LineVertex(LinePoint v) { LineSpot o; o.clip = mul(UNITY_MATRIX_VP, mul(UNITY_MATRIX_M, float4(v.position.x, v.position.y, -v.position.z, 1.0))); o.tone = v.tone; o.more = v.more; return o; }
    float4 Line(LineSpot i, float hdr)
    {
        float x = min(1.0, abs(i.more.x)), hot = i.more.y, core = smoothstep(0.24, 0.07, x), near_ = smoothstep(0.5, 0.1, x);
        float a = i.tone.a * (_Bolt > 0.5 ? min(1.0, core + near_ * 0.5 + pow(1.0 - x, 2.2) * 0.42) : 1.0 - x * x);
        if (a < 0.002) discard;
        float3 plain = hdr > 0.5 ? i.tone.rgb * (1.0 + hot) : heated(i.tone.rgb, hot);
        float3 bolt = hdr > 0.5 ? lerp(i.tone.rgb, float3(1.0, 1.0, 1.0), core * 0.6) * (1.0 + hot) : lerp(plain, float3(1.0, 1.0, 1.0), core * 0.88);
        return float4(_Bolt > 0.5 ? bolt : plain, min(1.0, a));
    }
    ENDHLSL
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" "Queue" = "Transparent" "RenderType" = "Transparent" "IgnoreProjector" = "True" }
        Cull Off ZWrite Off Blend [_Src] [_Dst], [_SrcAlpha] [_DstAlpha]
        Pass
        {
            Tags { "LightMode" = "UniversalForward" }
            HLSLPROGRAM
            #pragma vertex LineVertex
            #pragma fragment LineFragment
            float4 LineFragment(LineSpot i) : SV_Target { return Laid(Line(i, 0.0)); }
            ENDHLSL
        }
        Pass
        {
            Tags { "LightMode" = "EffectLight" }
            HLSLPROGRAM
            #pragma vertex LineVertex
            #pragma fragment LineFragment
            float4 LineFragment(LineSpot i) : SV_Target { return Line(i, 1.0); }
            ENDHLSL
        }
    }
}
