using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Rendering;
using UnityEngine.Rendering.RenderGraphModule;
using UnityEngine.Rendering.Universal;

namespace BuildBible.Effects
{
    /// <summary>
    /// The light of the camera for the effects that ask for it, as light.mjs draws it in the Studio: they are drawn into a picture of their own that
    /// remembers any brightness, its bright places are spread wide, and the whole is laid over the game. Nothing in the settings of the game is changed.
    /// </summary>
    internal sealed class EffectLight : ScriptableRenderPass
    {
        private const int Steps = 6;
        private static readonly int Source = Shader.PropertyToID("_BlitTexture"), Bias = Shader.PropertyToID("_BlitScaleBias"), Level = Shader.PropertyToID("_BlitMipLevel"), Spilt = Shader.PropertyToID("_EffectSpilt"), Step = Shader.PropertyToID("_EffectStep");
        private static readonly EffectLight Pass = new EffectLight { renderPassEvent = RenderPassEvent.BeforeRenderingPostProcessing, requiresIntermediateTexture = true };
        private static readonly MaterialPropertyBlock Values = new MaterialPropertyBlock(); private static Material material;

        private sealed class Group { public float power, reach; public readonly List<(Renderer one, int rank)> all = new List<(Renderer, int)>(); }
        private readonly List<Group> groups = new List<Group>();

        internal static void Begin() => Pass.groups.Clear();
        internal static void Clear() { Begin(); EffectBodies.Drop(material, true); }
        /// <summary>``rank`` — which the effect is from the farthest.</summary>
        internal static void Add(Shader by, float power, float reach, int rank, List<Renderer> all)
        {
            if (by == null || all.Count == 0) return;
            if (material == null) material = new Material(by) { hideFlags = HideFlags.HideAndDontSave };
            var group = Pass.groups.Find(g => g.power == power && g.reach == reach); if (group == null) Pass.groups.Add(group = new Group { power = power, reach = reach });
            foreach (var r in all) group.all.Add((r, rank));
        }
        internal static void Enqueue(Camera camera)
        {
            if (Pass.groups.Count == 0) return;
            Enqueue(camera, Pass);
        }
        internal static void Enqueue(Camera camera, ScriptableRenderPass pass)
        {
            var renderer = camera.TryGetComponent<UniversalAdditionalCameraData>(out var data) ? data.scriptableRenderer : UniversalRenderPipeline.asset != null ? UniversalRenderPipeline.asset.scriptableRenderer : null; renderer?.EnqueuePass(pass);
        }

        private sealed class Bodies { public readonly List<(Renderer one, Material by, long place)> all = new List<(Renderer, Material, long)>(); }
        private sealed class Sheet { public TextureHandle from, spilt; public Vector4 step; public int pass; }

        public override void RecordRenderGraph(RenderGraph graph, ContextContainer frame)
        {
            var targets = frame.Get<UniversalResourceData>(); if (targets.isActiveTargetBackBuffer) return;
            foreach (var group in groups)
            {
                var desc = Like(graph, targets.activeColorTexture, "Effects"); var whole = Drawn(graph, "Effects: bodies", desc, targets.activeDepthTexture, group.all);
                desc.msaaSamples = MSAASamples.None; desc.clearBuffer = false; var steps = new List<(TextureHandle at, int w, int h)>(); var was = (at: whole, w: desc.width, h: desc.height);
                for (int i = 0, w = desc.width, h = desc.height; i < Steps && Mathf.Min(w, h) > 8; i++)
                {
                    desc.width = w = Mathf.Max(2, w >> 1); desc.height = h = Mathf.Max(2, h >> 1); desc.name = "Effects light " + i; var next = (at: graph.CreateTexture(desc), w, h);
                    Draw(graph, "Effects: bright", next.at, AccessFlags.Write, was.at, default, new Vector4(1f / was.w, 1f / was.h), i == 0 ? 0 : 1); steps.Add(next); was = next;
                }
                if (steps.Count == 0) continue;
                for (int i = steps.Count - 1; i > 0; i--) Draw(graph, "Effects: spread", steps[i - 1].at, AccessFlags.ReadWrite, steps[i].at, default, new Vector4(1f / steps[i].w, 1f / steps[i].h, .35f + .75f * group.reach), 2);
                Draw(graph, "Effects: over the game", targets.activeColorTexture, AccessFlags.ReadWrite, whole, steps[0].at, new Vector4(0, 0, group.power * .55f), 3);
            }
        }
        /// <summary>A clear picture as large as another one that remembers any number.</summary>
        internal static TextureDesc Like(RenderGraph graph, TextureHandle other, string name) { var desc = graph.GetTextureDesc(other); desc.name = name; desc.format = GraphicsFormat.R16G16B16A16_SFloat; desc.clearBuffer = true; desc.clearColor = Color.clear; desc.filterMode = FilterMode.Bilinear; desc.wrapMode = TextureWrapMode.Clamp; desc.bindTextureMS = false; desc.useMipMap = false; return desc; }
        /// <summary>Renderers drawn into a picture of their own behind what is solid in the game; the last pass of their programs is the one for it.</summary>
        internal static TextureHandle Drawn(RenderGraph graph, string name, TextureDesc desc, TextureHandle depth, List<(Renderer one, int rank)> all)
        {
            var to = graph.CreateTexture(desc); using var builder = graph.AddRasterRenderPass<Bodies>(name, out var data); data.all.Clear();
            foreach (var (r, rank) in all) if (r != null && !r.forceRenderingOff && r.sharedMaterial != null) data.all.Add((r, r.sharedMaterial, rank * 65536L + r.sortingOrder));
            data.all.Sort((a, b) => a.place.CompareTo(b.place)); builder.SetRenderAttachment(to, 0); builder.SetRenderAttachmentDepth(depth, AccessFlags.ReadWrite);
            builder.SetRenderFunc((Bodies d, RasterGraphContext c) => { foreach (var (one, by, _) in d.all) if (one != null) c.cmd.DrawRenderer(one, by, 0, by.passCount - 1); }); return to;
        }
        private static void Draw(RenderGraph graph, string name, TextureHandle to, AccessFlags how, TextureHandle from, TextureHandle spilt, Vector4 step, int pass)
        {
            using var builder = graph.AddRasterRenderPass<Sheet>(name, out var data); data.from = from; data.spilt = spilt; data.step = step; data.pass = pass;
            builder.UseTexture(from); if (spilt.IsValid()) builder.UseTexture(spilt); builder.SetRenderAttachment(to, 0, how);
            builder.SetRenderFunc((Sheet d, RasterGraphContext c) =>
            {
                Values.Clear(); Values.SetTexture(Source, d.from); if (d.spilt.IsValid()) Values.SetTexture(Spilt, d.spilt); Values.SetVector(Bias, new Vector4(1, 1, 0, 0)); Values.SetFloat(Level, 0); Values.SetVector(Step, d.step);
                c.cmd.DrawProcedural(Matrix4x4.identity, material, d.pass, MeshTopology.Triangles, 3, 1, Values);
            });
        }
    }
}
