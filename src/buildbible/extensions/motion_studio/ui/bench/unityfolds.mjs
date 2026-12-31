// The component and the shader that show the folds of the skin in Unity. They live here as text, next to the maps they
// read (foldout.mjs), so the archive never holds files of different versions. The folds are laid over the material a face
// already has: a second pass brightens and darkens it, so a toon face stays toon and nobody's shader has to be rewritten.

export const FOLDS_FILE = 'FaceFolds.cs';
export const FOLDS_SHADER_FILE = 'FaceFolds.shader';

export const FOLDS_CODE = `// Folds of the skin that come and go with the shapes of a face. Made on BuildBible's animation bench.
// Put it on the object with the face (its Skinned Mesh Renderer) and give it the *.folds.json and the four maps saved with
// it. The strength of every fold is read from the blend shapes each frame, so any clip or live capture calls them.
using System;
using System.Collections.Generic;
using UnityEngine;

[ExecuteAlways]
[DisallowMultipleComponent]
[RequireComponent(typeof(SkinnedMeshRenderer))]
[AddComponentMenu("Animation/Face Folds")]
public sealed class FaceFolds : MonoBehaviour
{
    [SerializeField] TextAsset data;
    [SerializeField] Texture2D normal, places1, places2, side;
    [SerializeField] Shader shader;
    [Range(0f, 1.5f)] public float amount = 1f;
    [Tooltip("How much darker the bottom of a fold is.")]
    [Range(0f, 1f)] public float dark = 0.35f;
    [Tooltip("How bright the skin stays on the side away from the light: the higher, the softer the folds.")]
    [Range(0.05f, 1f)] public float ambient = 0.45f;
    [Tooltip("The light the folds are shaded by. Empty: the sun of the scene.")]
    public Light sun;

    [Serializable] class Settings { public string schema, mesh, material; public bool mirrored; public float from; public Place[] places; }
    [Serializable] class Place { public string id; public Pull[] left, right; }
    [Serializable] class Pull { public string shape; public float k; [NonSerialized] public int index = -1; [NonSerialized] public float full = 100f; }

    static readonly int Left1 = Shader.PropertyToID("_FoldsLeft1"), Left2 = Shader.PropertyToID("_FoldsLeft2"), Right1 = Shader.PropertyToID("_FoldsRight1"), Right2 = Shader.PropertyToID("_FoldsRight2");
    static readonly int Look = Shader.PropertyToID("_FoldsLook"), Way = Shader.PropertyToID("_FoldsLight");

    SkinnedMeshRenderer face;
    Settings set;
    Material over;
    Mesh before, own;
    Material[] worn;

    void OnEnable()
    {
        face = GetComponent<SkinnedMeshRenderer>();
        if (data == null || normal == null || places1 == null || places2 == null || side == null || face.sharedMesh == null) return;
        set = JsonUtility.FromJson<Settings>(data.text);
        if (set == null || set.schema != "face-folds/v1") { Debug.LogError("FaceFolds: this is not a folds file", this); set = null; return; }
        var use = shader != null ? shader : Shader.Find("BuildBible/Face Folds");
        if (use == null) { Debug.LogError("FaceFolds: put FaceFolds.shader beside this component", this); set = null; return; }
        int found = 0;
        foreach (var p in set.places) { found += Find(p.left); found += Find(p.right); }
        if (found == 0) { Debug.LogWarning("FaceFolds: this mesh has none of the shapes named in the file", this); set = null; return; }
        over = new Material(use) { hideFlags = HideFlags.HideAndDontSave, renderQueue = 2460 };
        over.SetTexture("_FoldsNormal", normal); over.SetTexture("_FoldsPlaces1", places1); over.SetTexture("_FoldsPlaces2", places2); over.SetTexture("_FoldsSide", side);
        over.SetFloat("_FoldsBoth", set.mirrored ? 1f : 0f);
        Wear();
    }

    int Find(Pull[] list)
    {
        int found = 0;
        var mesh = face.sharedMesh;
        foreach (var p in list)
        {
            p.index = mesh.GetBlendShapeIndex(p.shape);
            // FBX puts the name of the group before the name of the shape
            for (int i = 0; p.index < 0 && i < mesh.blendShapeCount; i++) if (mesh.GetBlendShapeName(i).EndsWith("." + p.shape, StringComparison.Ordinal)) p.index = i;
            if (p.index < 0) continue;
            p.full = Mathf.Max(1e-4f, mesh.GetBlendShapeFrameWeight(p.index, mesh.GetBlendShapeFrameCount(p.index) - 1));
            found++;
        }
        return found;
    }

    // One more material draws the last piece of a mesh once more. When the skin is another piece, it is repeated at the end.
    void Wear()
    {
        worn = face.sharedMaterials;
        before = face.sharedMesh;
        int skin = before.subMeshCount - 1;
        for (int i = 0; i < worn.Length && i < before.subMeshCount; i++)
            if (worn[i] != null && !string.IsNullOrEmpty(set.material) && worn[i].name.StartsWith(set.material, StringComparison.Ordinal)) skin = i;
        if (skin != before.subMeshCount - 1 || worn.Length != before.subMeshCount)
        {
            own = Instantiate(before);
            own.hideFlags = HideFlags.HideAndDontSave;
            own.subMeshCount = before.subMeshCount + 1;
            own.SetSubMesh(before.subMeshCount, before.GetSubMesh(skin));
            face.sharedMesh = own;
        }
        var all = new List<Material>(worn);
        while (all.Count < before.subMeshCount) all.Add(null);
        if (all.Count > before.subMeshCount) all.RemoveRange(before.subMeshCount, all.Count - before.subMeshCount);
        all.Add(over);
        face.sharedMaterials = all.ToArray();
    }

    void OnDisable()
    {
        if (worn != null) face.sharedMaterials = worn;
        if (own != null) { face.sharedMesh = before; Drop(own); }
        if (over != null) Drop(over);
        worn = null; own = null; over = null; set = null;
    }

    static void Drop(UnityEngine.Object o) { if (Application.isPlaying) Destroy(o); else DestroyImmediate(o); }

    void LateUpdate() { Apply(); }

    /// <summary>Set the folds by the shapes as they are now.</summary>
    public void Apply()
    {
        if (set == null || over == null) return;
        Vector4 l1 = default, l2 = default, r1 = default, r2 = default;
        for (int z = 0; z < set.places.Length && z < 8; z++)
        {
            float l = Depth(set.places[z].left), r = Depth(set.places[z].right);
            if (z < 4) { l1[z] = l; r1[z] = r; } else { l2[z - 4] = l; r2[z - 4] = r; }
        }
        over.SetVector(Left1, l1); over.SetVector(Left2, l2); over.SetVector(Right1, r1); over.SetVector(Right2, r2);
        var light = sun != null ? sun : RenderSettings.sun;
        over.SetVector(Way, light != null ? -light.transform.forward : new Vector3(0.3f, 0.8f, 0.5f).normalized);
        over.SetVector(Look, new Vector4(dark, ambient, 0f, 0f));
    }

    float Depth(Pull[] list)
    {
        float v = 0f;
        foreach (var p in list) if (p.index >= 0) v += p.k * Mathf.Max(0f, face.GetBlendShapeWeight(p.index) / p.full);
        float x = Mathf.Clamp01((v - set.from) / (1f - set.from));
        return x * x * (3f - 2f * x) * amount;
    }
}
`;

export const FOLDS_SHADER = `// The folds of the skin over any material of a face: what is under them is multiplied by how the light changes there.
// Drawn by FaceFolds.cs. One pass without a light mode: Built-in and URP both draw it.
Shader "BuildBible/Face Folds"
{
    Properties
    {
        [Normal] _FoldsNormal ("Folds, normal map", 2D) = "bump" {}
        _FoldsPlaces1 ("Places 1-4", 2D) = "black" {}
        _FoldsPlaces2 ("Places 5-8", 2D) = "black" {}
        _FoldsSide ("Side and bottom", 2D) = "gray" {}
    }
    SubShader
    {
        Tags { "RenderType" = "Transparent" "Queue" = "AlphaTest+10" "IgnoreProjector" = "True" }
        Pass
        {
            Blend DstColor SrcColor
            ZWrite Off
            ZTest LEqual
            Offset -1, -1
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #include "UnityCG.cginc"

            sampler2D _FoldsNormal, _FoldsPlaces1, _FoldsPlaces2, _FoldsSide;
            float4 _FoldsLeft1, _FoldsLeft2, _FoldsRight1, _FoldsRight2, _FoldsLook, _FoldsLight;
            float _FoldsBoth;

            struct Body { float4 vertex : POSITION; float3 normal : NORMAL; float4 tangent : TANGENT; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Skin { float4 at : SV_POSITION; float2 uv : TEXCOORD0; float3 n : TEXCOORD1; float3 t : TEXCOORD2; float3 b : TEXCOORD3; UNITY_VERTEX_OUTPUT_STEREO };

            Skin vert(Body v)
            {
                Skin o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Skin, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.at = UnityObjectToClipPos(v.vertex);
                o.uv = v.uv;
                o.n = UnityObjectToWorldNormal(v.normal);
                o.t = UnityObjectToWorldDir(v.tangent.xyz);
                o.b = cross(o.n, o.t) * v.tangent.w * unity_WorldTransformParams.w;
                return o;
            }

            float Lit(float3 n) { return lerp(_FoldsLook.y, 1.0, saturate(dot(n, _FoldsLight.xyz))); }

            fixed4 frag(Skin i) : SV_Target
            {
                float4 side = tex2D(_FoldsSide, i.uv);
                float k = side.r;
                float4 a = _FoldsBoth > 0.5 ? max(_FoldsLeft1, _FoldsRight1) : lerp(_FoldsRight1, _FoldsLeft1, k);
                float4 b = _FoldsBoth > 0.5 ? max(_FoldsLeft2, _FoldsRight2) : lerp(_FoldsRight2, _FoldsLeft2, k);
                float w = min(1.5, dot(tex2D(_FoldsPlaces1, i.uv), a) + dot(tex2D(_FoldsPlaces2, i.uv), b));
                clip(w - 0.004);
                float3 m = UnpackNormal(tex2D(_FoldsNormal, i.uv)), n = normalize(i.n);
                float3 bent = normalize(normalize(i.t) * m.x * w + normalize(i.b) * m.y * w + n * m.z);
                float change = Lit(bent) / max(0.05, Lit(n)) * (1.0 - _FoldsLook.x * side.g * min(1.0, w));
                return fixed4((change * 0.5).xxx, 1.0);
            }
            ENDCG
        }
    }
    Fallback Off
}
`;
