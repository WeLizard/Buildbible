using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.RenderGraphModule;
using UnityEngine.Rendering.Universal;

namespace BuildBible.Effects
{
    /// <summary>
    /// The air an effect bends, as bend.mjs draws it in the Studio: particles say into a picture of their own how far aside the game is seen through them,
    /// then what the camera has drawn is read by it. What stands before the air is not seen through it.
    /// </summary>
    internal sealed class EffectAir : ScriptableRenderPass
    {
        private static readonly int Source = Shader.PropertyToID("_BlitTexture"), Bias = Shader.PropertyToID("_BlitScaleBias"), Level = Shader.PropertyToID("_BlitMipLevel"), Far = Shader.PropertyToID("_EffectAir"), Deep = Shader.PropertyToID("_CameraDepthTexture");
        private static readonly EffectAir Pass = Made(); private static readonly MaterialPropertyBlock Values = new MaterialPropertyBlock(); private static Material material;
        private readonly List<(Renderer one, int rank)> all = new List<(Renderer, int)>();
        private static EffectAir Made() { var pass = new EffectAir { renderPassEvent = RenderPassEvent.BeforeRenderingPostProcessing + 1, requiresIntermediateTexture = true }; pass.ConfigureInput(ScriptableRenderPassInput.Depth); return pass; }   // after the light of the effects is laid over the game

        internal static void Begin() => Pass.all.Clear();
        internal static void Clear() { Begin(); EffectBodies.Drop(material, true); }
        internal static void Add(Shader by, Renderer one) { if (by == null) return; if (material == null) material = new Material(by) { hideFlags = HideFlags.HideAndDontSave }; Pass.all.Add((one, 0)); }
        internal static void Enqueue(Camera camera) { if (Pass.all.Count > 0) EffectLight.Enqueue(camera, Pass); }

        private sealed class Sheet { public TextureHandle from, far, deep; public int pass; }

        public override void RecordRenderGraph(RenderGraph graph, ContextContainer frame)
        {
            var targets = frame.Get<UniversalResourceData>(); if (targets.isActiveTargetBackBuffer) return;
            var far = EffectLight.Drawn(graph, "Effects: the air", EffectLight.Like(graph, targets.activeColorTexture, "Effects air"), targets.activeDepthTexture, all);
            var desc = graph.GetTextureDesc(targets.activeColorTexture); desc.name = "Effects seen through the air"; desc.msaaSamples = MSAASamples.None; desc.bindTextureMS = false; desc.clearBuffer = false; desc.useMipMap = false; desc.filterMode = FilterMode.Bilinear; desc.wrapMode = TextureWrapMode.Clamp; var seen = graph.CreateTexture(desc);
            var deep = targets.cameraDepthTexture.IsValid() ? targets.cameraDepthTexture : SystemInfo.usesReversedZBuffer ? graph.defaultResources.blackTexture : graph.defaultResources.whiteTexture;
            Draw(graph, "Effects: seen through the air", seen, targets.activeColorTexture, far, deep, 0); Draw(graph, "Effects: back to the game", targets.activeColorTexture, seen, default, default, 1);
        }
        private static void Draw(RenderGraph graph, string name, TextureHandle to, TextureHandle from, TextureHandle far, TextureHandle deep, int pass)
        {
            using var builder = graph.AddRasterRenderPass<Sheet>(name, out var data); data.from = from; data.far = far; data.deep = deep; data.pass = pass;
            builder.UseTexture(from); if (far.IsValid()) { builder.UseTexture(far); builder.UseTexture(deep); } builder.SetRenderAttachment(to, 0, AccessFlags.WriteAll);
            builder.SetRenderFunc((Sheet d, RasterGraphContext c) =>
            {
                Values.Clear(); Values.SetTexture(Source, d.from); if (d.far.IsValid()) { Values.SetTexture(Far, d.far); Values.SetTexture(Deep, d.deep); } Values.SetVector(Bias, new Vector4(1, 1, 0, 0)); Values.SetFloat(Level, 0);
                c.cmd.DrawProcedural(Matrix4x4.identity, material, d.pass, MeshTopology.Triangles, 3, 1, Values);
            });
        }
    }
}
