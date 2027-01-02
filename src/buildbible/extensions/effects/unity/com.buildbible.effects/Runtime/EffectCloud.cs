using System;
using System.Collections.Generic;
using Unity.Burst;
using Unity.Collections;
using Unity.Collections.LowLevel.Unsafe;
using Unity.Jobs;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;

namespace BuildBible.Effects
{
    /// <summary>A lamp of the effect in the world: where it stands, its colour as light adds up, how strong it is and how far it reaches; whose it is.</summary>
    internal struct EffectShine { internal Vector3 at, colour; internal float force, reach; internal EffectCloud of; }

    /// <summary>The particles of one layer: counted for a moment, then turned to every camera that looks at them. One body for all of them.</summary>
    internal sealed unsafe class EffectCloud : IDisposable
    {
        [BurstCompile] private struct BirthJob : IJobParallelFor { [NativeDisableUnsafePtrRestriction] public EffectField* f; public void Execute(int i) => EffectMath.Birth(f, i, f->births + i); }
        [BurstCompile] private struct AtJob : IJobParallelFor
        {
            [NativeDisableUnsafePtrRestriction] public EffectField* f; [NativeDisableUnsafePtrRestriction] public EffectParticle* list; [NativeDisableUnsafePtrRestriction] public double* ways; public int stride; public double t;
            public void Execute(int i) { EffectMath.At(f, i, t, list + i); if (ways != null && list[i].alive != 0 && list[i].size > 0) EffectMath.WayBack(f, i, t, ways + (long)i * stride); }
        }
        /// <summary>Who lives and what room they take: [least x, y, z, most x, y, z].</summary>
        [BurstCompile] private struct GatherJob : IJob
        {
            [NativeDisableUnsafePtrRestriction] public EffectField* f; [NativeDisableUnsafePtrRestriction] public EffectParticle* list; [NativeDisableUnsafePtrRestriction] public double* ways; [NativeDisableUnsafePtrRestriction] public int* living, alive; [NativeDisableUnsafePtrRestriction] public double* room;
            public int stride; public double scale, more;
            public void Execute()
            {
                int n = *alive = EffectMath.Living(list, f->count, living); for (int k = 0; k < 3; k++) { room[k] = double.MaxValue; room[k + 3] = double.MinValue; }
                for (int i = 0; i < n; i++)
                {
                    EffectParticle* p = list + living[i]; double fast = p->stretch > 0 ? Math.Min(p->most, Math.Sqrt(p->vx * p->vx + p->vy * p->vy + p->vz * p->vz) * p->stretch) : 0, far = p->size * scale * (Math.Max(1, f->aspect) * (1 + fast + p->always) * more + Math.Abs(f->lift));
                    Take(p->x, p->y, p->z, far); if (ways != null) for (int k = 0; k < stride; k += 3) { double* w = ways + (long)living[i] * stride + k; Take(w[0], w[1], w[2], p->size * scale * f->tailWidth); }
                }
            }
            private void Take(double x, double y, double z, double far) { room[0] = Math.Min(room[0], x - far); room[1] = Math.Min(room[1], y - far); room[2] = Math.Min(room[2], z - far); room[3] = Math.Max(room[3], x + far); room[4] = Math.Max(room[4], y + far); room[5] = Math.Max(room[5], z + far); }
        }
        [BurstCompile] private struct SortJob : IJob
        {
            [NativeDisableUnsafePtrRestriction] public EffectParticle* list; [NativeDisableUnsafePtrRestriction] public int* order, spare; [NativeDisableUnsafePtrRestriction] public double* deep; public int alive; public double x, y, z;
            public void Execute() { double* back = stackalloc double[3]; back[0] = x; back[1] = y; back[2] = z; EffectMath.Sort(list, order, alive, back, deep, spare); }
        }
        [BurstCompile] private struct WriteJob : IJobParallelFor
        {
            [NativeDisableUnsafePtrRestriction] public EffectField* f; [NativeDisableUnsafePtrRestriction] public EffectParticle* list; [NativeDisableUnsafePtrRestriction] public int* order; [NativeDisableUnsafePtrRestriction] public EffectInstance* to; public double t, seen, scale;
            public void Execute(int i) => EffectMath.Write(f, t, seen, scale, list + order[i], to + i);
        }
        internal static readonly Action<EffectSwarm> Births = s => new BirthJob { f = s.field }.Schedule(s.field->count, 16).Complete();

        private static readonly int Particles = Shader.PropertyToID("_Particles"), Alive = Shader.PropertyToID("_Alive"), Wall = Shader.PropertyToID("_Wall"), WallAt = Shader.PropertyToID("_WallAt"), Lift = Shader.PropertyToID("_Lift"),
            Facing = Shader.PropertyToID("_Facing"), Ways = Shader.PropertyToID("_Ways"), LampAt = Shader.PropertyToID("lampAt"), LampTone = Shader.PropertyToID("lampTone"), LampMany = Shader.PropertyToID("lampMany"), LampOwn = Shader.PropertyToID("lampOwn");
        private static readonly Vector4[] lampAt = new Vector4[EffectLamps.Most], lampTone = new Vector4[EffectLamps.Most];
        private static readonly VertexAttributeDescriptor[] LinePoint = { new VertexAttributeDescriptor(VertexAttribute.Position, VertexAttributeFormat.Float32, 3), new VertexAttributeDescriptor(VertexAttribute.Color, VertexAttributeFormat.Float32, 4), new VertexAttributeDescriptor(VertexAttribute.TexCoord0, VertexAttributeFormat.Float32, 2) };
        private const MeshUpdateFlags Quiet = MeshUpdateFlags.DontRecalculateBounds | MeshUpdateFlags.DontValidateIndices | MeshUpdateFlags.DontNotifyMeshUsers;

        internal readonly EffectSwarm swarm; private readonly EffectPart part; private readonly EffectField* f; private readonly int stride;
        private NativeArray<EffectParticle> list; private NativeArray<int> living, order, spare, alive; private NativeArray<double> deep, ways, room; private NativeArray<EffectInstance> sent;
        private GraphicsBuffer buffer; private readonly MaterialPropertyBlock values = new MaterialPropertyBlock();
        private readonly MeshRenderer tail, bolt, web; private readonly List<Renderer> drawn = new List<Renderer>(), all = new List<Renderer>(), bodies = new List<Renderer>(); private readonly List<int> places = new List<int>(); private readonly EffectLines lines;
        private readonly Transform node, home; private readonly List<(double, double, double)> struck = new List<(double, double, double)>(); private readonly bool moves; private float turned; private EffectSway whole = EffectSway.Still, own = EffectSway.Still;   // node — what the keys of the layer move, home — where the effect stands
        private double t, seen, scale; private bool shown, ready; private Vector3 readyFor; private Plane? wall; private int sorting; private JobHandle work;

        internal EffectCloud(EffectPart part, Transform parent, Transform home, int sorting)
        {
            this.part = part; this.sorting = sorting; this.home = home; var layer = part.layer; if (layer.swell != 1 || (layer.keys.Length > 0 && !layer.behind)) parent = node = EffectBodies.Node(parent, layer.name + " by its keys"); moves = node != null || parent != home; Middle = part.form.bounds.center; swarm = new EffectSwarm(part.layer); f = swarm.field; int n = f->count; stride = f->tail != 0 ? (f->tailParts + 1) * 3 : 0;
            list = new NativeArray<EffectParticle>(n, Allocator.Persistent); living = new NativeArray<int>(n, Allocator.Persistent); order = new NativeArray<int>(n, Allocator.Persistent); spare = new NativeArray<int>(n, Allocator.Persistent); deep = new NativeArray<double>(n, Allocator.Persistent);
            alive = new NativeArray<int>(1, Allocator.Persistent); room = new NativeArray<double>(6, Allocator.Persistent); ways = new NativeArray<double>(Math.Max(1, n * stride), Allocator.Persistent); sent = new NativeArray<EffectInstance>(n, Allocator.Persistent);
            buffer = new GraphicsBuffer(GraphicsBuffer.Target.Structured, n, sizeof(EffectInstance));
            // Every drawing is a renderer of its own with a place of its own, from the farthest: the outline, the haze, the lines, the far wall, the particles.
            if (part.air != null) { Air = Body(parent, " air", 7, EffectBodies.Many(EffectBodies.Square, n), part.air, false); bodies.Add(Air); } if (part.main == null) return;   // what only bends the air is not seen itself
            var many = EffectBodies.Many(part.form, n); bodies.Add(Body(parent, "", 6, many, part.main)); if (part.outline != null) bodies.Add(Body(parent, " outline", 0, many, part.outline)); if (part.far != null) bodies.Add(Body(parent, " far wall", 5, many, part.far));
            if (part.halo != null) bodies.Add(Body(parent, " haze", 1, EffectBodies.Many(EffectBodies.Square, n), part.halo));
            if (f->lines != 0) lines = new EffectLines();
            if (part.tail != null) tail = Body(parent, " tails", 2, Strips(), part.tail); if (part.bolt != null) bolt = Body(parent, " lightnings", 3, Strips(), part.bolt); if (part.web != null) web = Body(parent, " threads", 4, Strips(), part.web);
        }

        private static Mesh Strips() { var mesh = new Mesh { name = "Effect lines", hideFlags = HideFlags.DontSave, indexFormat = IndexFormat.UInt32 }; mesh.MarkDynamic(); return mesh; }
        private MeshRenderer Body(Transform parent, string what, int place, Mesh mesh, Material material, bool seen = true)
        {
            string picture = System.IO.Path.GetFileNameWithoutExtension(part.layer.asset); var one = new GameObject(part.layer.name + (picture.Length > 0 ? " [" + picture + "]" : "") + what) { layer = parent.gameObject.layer, hideFlags = HideFlags.DontSave }; one.transform.SetParent(parent, false); one.AddComponent<MeshFilter>().sharedMesh = mesh;
            var r = one.AddComponent<MeshRenderer>(); r.sharedMaterial = material; r.shadowCastingMode = ShadowCastingMode.Off; r.receiveShadows = false; r.lightProbeUsage = LightProbeUsage.Off; r.reflectionProbeUsage = ReflectionProbeUsage.Off; r.motionVectorGenerationMode = MotionVectorGenerationMode.ForceNoMotion; r.allowOcclusionWhenDynamic = false; r.sortingOrder = Within(sorting + place); r.enabled = false;
            if (seen) drawn.Add(r); all.Add(r); places.Add(place); return r;
        }

        internal List<Renderer> Drawn => drawn;
        /// <summary>What bends the air, drawn by EffectAir; null — nothing does.</summary>
        internal MeshRenderer Air { get; }
        internal Bounds Room => all[0].bounds;
        internal double Number => part.layer.z;
        /// <summary>The middle of the form of one particle; z goes to the viewer.</summary>
        internal Vector3 Middle { get; }
        /// <summary>Puts the layer at a place in the order of drawing: true — it was at another one.</summary>
        internal bool Sort(int at) { if (sorting == at) return false; sorting = at; for (int i = 0; i < all.Count; i++) all[i].sortingOrder = Within(at + places[i]); return true; }
        private static int Within(int order) => Mathf.Clamp(order, short.MinValue, short.MaxValue);   // the engine keeps no more
        internal bool Shown => shown;

        /// <summary>Begins to count a moment; nothing is waited for. ``share`` — how much of the whole effect is seen, ``by`` — how its keys carry it.</summary>
        internal void Count(double at, double share, EffectSway by)
        {
            t = at; whole = by; part.layer.At(t, out seen, out scale); seen *= share;
            if (node != null) { EffectMath.SwayAt(f, t, out own); EffectBodies.Put(node, own); if (Math.Abs(own.wide * own.tall * own.deep) < 1e-9) seen = 0; }
            turned = (float)((whole.turn + own.turn) * Mathf.Rad2Deg); shown = part.layer.visible && t >= part.layer.start && t <= part.layer.end && seen > .002; ready = false; if (!shown) return;
            var p = (EffectParticle*)list.GetUnsafePtr(); var w = f->tail != 0 ? (double*)ways.GetUnsafePtr() : null; int n = f->count;
            work = new AtJob { f = f, list = p, ways = w, stride = stride, t = t }.Schedule(n, 16);
            work = new GatherJob { f = f, list = p, ways = w, stride = stride, living = (int*)living.GetUnsafePtr(), alive = (int*)alive.GetUnsafePtr(), room = (double*)room.GetUnsafePtr(), scale = scale, more = part.air != null ? Math.Max(4, part.air.GetFloat("grow") * 1.5) : part.halo != null ? 4 : f->shell != 0 || f->solid != 0 ? 1.5 : .75 }.Schedule(work);
        }

        /// <summary>Ends the count and tells the renderers how much room is taken.</summary>
        internal void Place(Plane? wall)
        {
            work.Complete(); this.wall = wall; if (shown && alive[0] == 0) shown = false;
            foreach (var r in all) r.enabled = shown; if (!shown) return;
            var least = new Vector3((float)room[0], (float)room[1], -(float)room[5]); var most = new Vector3((float)room[3], (float)room[4], -(float)room[2]); var box = new Bounds(); box.SetMinMax(least, most);
            if (f->bolt != 0)
            {   // the far end of a lightning and how far it strays
                var aim = (EffectAim)f->bolt - 1; if (aim == EffectAim.Point || aim == EffectAim.Axis) { var end = new Vector3((float)f->boltX, (float)f->boltY, -(float)f->boltZ); box.Encapsulate(end); if (aim == EffectAim.Axis) { box.Encapsulate(least + end); box.Encapsulate(most + end); } }
                box.Encapsulate(new Vector3((float)f->xStart, (float)f->yStart)); box.Encapsulate(new Vector3((float)f->xEnd, (float)f->yEnd)); box.Expand(box.size.magnitude * (float)(f->boltJag + .4));
            }
            if (wall != null) box.Expand(box.size.magnitude);
            foreach (var r in all) r.localBounds = box;
        }

        /// <summary>What the layer shines round itself, as a lamp in the world; false — nothing.</summary>
        internal bool Lamp(out EffectShine s)
        {
            s = default; if (!shown || f->lamped == 0) return false;
            var p = (EffectParticle*)list.GetUnsafePtr(); int* who = (int*)living.GetUnsafePtr(); struck.Clear(); if (f->bolt != 0) EffectLines.Struck(f, p, who, alive[0], t, struck);
            if (!EffectLamps.Together(f, p, who, alive[0], seen, struck, out var l) || l.power <= .001) return false;
            var at = all[0].localToWorldMatrix; float big = Mathf.Max(((Vector3)at.GetColumn(0)).magnitude, ((Vector3)at.GetColumn(1)).magnitude, ((Vector3)at.GetColumn(2)).magnitude);
            s.at = at.MultiplyPoint3x4(new Vector3((float)l.x, (float)l.y, -(float)l.z)); s.colour = new Vector3((float)l.colour.r, (float)l.colour.g, (float)l.colour.b); s.reach = (float)l.reach * big; s.force = (float)EffectLamp.Force(l.power, l.reach * big); s.of = this; return true;
        }
        /// <summary>What a camera has to be told of the place the cloud is in: how its keys have pressed it, and the lamps as they stand before this camera.</summary>
        private void Stand(Camera camera, List<EffectShine> shining)
        {
            bool lit = part.main != null && shining.Count > 0; if (!moves && !lit && !lamped) return;
            if (moves)
            {   // a picture turned to the viewer is pressed as the cloud is, yet turned to him before that
                var on = Matrix4x4.Rotate(home.rotation); var inner = home.worldToLocalMatrix * all[0].localToWorldMatrix; var back = Matrix4x4.Rotate(Quaternion.Euler(0, 0, -turned)); float big = ((Vector3)home.localToWorldMatrix.GetColumn(0)).magnitude;
                var facing = on * inner * back * on.inverse * Matrix4x4.Scale(Vector3.one * big); facing.SetColumn(3, new Vector4(0, 0, 0, 1)); facing.SetRow(3, new Vector4(0, 0, 0, 1)); values.SetMatrix(Facing, facing); values.SetMatrix(Ways, home.localToWorldMatrix * Matrix4x4.Rotate(Quaternion.Euler(0, 0, turned)));
            }
            if (lit)
            {
                int self = -1; for (int i = 0; i < EffectLamps.Most; i++)
                {
                    lampAt[i] = lampTone[i] = Vector4.zero; if (i >= shining.Count) continue;
                    var s = shining[i]; var at = camera.worldToCameraMatrix.MultiplyPoint3x4(s.at); lampAt[i] = new Vector4(at.x, at.y, at.z, s.reach); lampTone[i] = s.colour * s.force; if (s.of == this) self = i;
                }
                values.SetVectorArray(LampAt, lampAt); values.SetVectorArray(LampTone, lampTone); values.SetFloat(LampOwn, part.layer.additive ? -2 : self);
            }
            values.SetFloat(LampMany, lit ? shining.Count : 0); lamped = lit; foreach (var r in bodies) r.SetPropertyBlock(values);
        }
        private bool lamped;

        /// <summary>Turns what was counted to a viewer: ``back`` — the side he is on, in the place of the layer, z goes to him.</summary>
        internal void Turn(Vector3 back, Camera camera, List<EffectShine> shining)
        {
            Stand(camera, shining); if (turned != 0) back = Quaternion.Euler(0, 0, -turned) * back; if (ready && back == readyFor) return;
            int n = alive[0]; var p = (EffectParticle*)list.GetUnsafePtr(); int* who = (int*)living.GetUnsafePtr(), now = (int*)order.GetUnsafePtr(); UnsafeUtility.MemCpy(now, who, n * sizeof(int));
            if (!part.layer.additive) new SortJob { list = p, order = now, spare = (int*)spare.GetUnsafePtr(), deep = (double*)deep.GetUnsafePtr(), alive = n, x = back.x, y = back.y, z = back.z }.Run();   // light adds up in any order
            new WriteJob { f = f, list = p, order = now, to = (EffectInstance*)sent.GetUnsafePtr(), t = t, seen = seen, scale = scale }.Schedule(n, 64).Complete();
            buffer.SetData(sent, 0, 0, n);
            if (!ready)
            {
                values.SetBuffer(Particles, buffer); values.SetFloat(Alive, n); values.SetFloat(Lift, (float)f->lift); if (wall is Plane w) { values.SetVector(Wall, new Vector4(w.normal.x, w.normal.y, w.normal.z, part.drawn)); values.SetFloat(WallAt, w.distance); } else values.SetVector(Wall, Vector4.zero); foreach (var r in bodies) r.SetPropertyBlock(values);
            }
            if (lines != null)
            {
                double* to = stackalloc double[3]; to[0] = back.x; to[1] = back.y; to[2] = back.z;
                if (tail != null) { lines.Clear(); lines.Tails(f, p, who, n, scale, seen, (double*)ways.GetUnsafePtr(), stride, to); Put(tail); }
                if (bolt != null) { lines.Clear(); lines.Lightnings(f, p, who, n, t, seen, to); Put(bolt); }
                if (web != null) { lines.Clear(); lines.Threads(f, p, who, n, seen, to); Put(web); }
            }
            ready = true; readyFor = back;
        }
        private void Put(MeshRenderer to)
        {
            var mesh = to.GetComponent<MeshFilter>().sharedMesh; int points = lines.pointCount, faces = lines.faceCount;
            if (mesh.vertexCount < points) mesh.SetVertexBufferParams(Mathf.NextPowerOfTwo(points), LinePoint);
            if (points > 0) mesh.SetVertexBufferData(lines.points, 0, 0, points, 0, Quiet);
            mesh.SetIndexBufferParams(faces, IndexFormat.UInt32); if (faces > 0) mesh.SetIndexBufferData(lines.faces, 0, 0, faces, Quiet);
            mesh.subMeshCount = 1; mesh.SetSubMesh(0, new SubMeshDescriptor(0, faces), Quiet);
        }

        public void Dispose() => Dispose(false);
        /// <summary>``now`` — the objects are destroyed at once, not at the end of the frame.</summary>
        internal void Dispose(bool now)
        {
            work.Complete(); swarm.Dispose(); buffer?.Dispose(); buffer = null;
            list.Dispose(); living.Dispose(); order.Dispose(); spare.Dispose(); alive.Dispose(); deep.Dispose(); ways.Dispose(); room.Dispose(); sent.Dispose();
            foreach (var r in all)
            {
                if (r == null) continue;
                if (!bodies.Contains(r)) EffectBodies.Drop(r.GetComponent<MeshFilter>().sharedMesh, now);
                EffectBodies.Drop(r.gameObject, now);
            }
            drawn.Clear(); all.Clear(); bodies.Clear(); if (node != null) EffectBodies.Drop(node.gameObject, now);
        }
    }

    /// <summary>Bodies for the video card: a form repeated as many times as there are particles; the number of the repetition stands by the place on the picture.</summary>
    internal static class EffectBodies
    {
        private static readonly Dictionary<(int, int), Mesh> Made = new Dictionary<(int, int), Mesh>(); private static Mesh square;
        internal static Mesh Square => square != null ? square : square = new Mesh { name = "Effect square", hideFlags = HideFlags.HideAndDontSave, vertices = new[] { new Vector3(-.5f, .5f), new Vector3(.5f, .5f), new Vector3(-.5f, -.5f), new Vector3(.5f, -.5f) }, uv = new[] { Vector2.up, Vector2.one, Vector2.zero, Vector2.right }, triangles = new[] { 0, 1, 2, 2, 1, 3 } };

        internal static Transform Node(Transform parent, string name) { var one = new GameObject(name) { layer = parent.gameObject.layer, hideFlags = HideFlags.DontSave }; one.transform.SetParent(parent, false); return one.transform; }
        /// <summary>Puts a node where keys have brought it: z of the Studio goes to the viewer.</summary>
        internal static void Put(Transform node, EffectSway s) { node.localPosition = new Vector3((float)s.x, (float)s.y, -(float)s.z); node.localRotation = Quaternion.Euler(0, 0, (float)(s.turn * Mathf.Rad2Deg)); node.localScale = new Vector3((float)s.wide, (float)s.tall, (float)s.deep); }

        internal static Mesh Many(Mesh form, int count)
        {
            int times = Mathf.Max(1, count); if ((long)times * form.vertexCount < 65536) times = Mathf.NextPowerOfTwo(times);   // small ones are shared by layers of a near count, large ones take no more than they need
            var key = (form.GetInstanceID(), times); if (Made.TryGetValue(key, out var mesh) && mesh != null) return mesh;
            var points = form.vertices; var normals = form.normals; var uv = form.uv; var colours = form.colors; var faces = form.triangles; int n = points.Length;
            var p = new Vector3[n * times]; var m = new Vector3[n * times]; var u = new Vector3[n * times]; var c = new Color[n * times]; var f = new int[faces.Length * times];
            for (int k = 0; k < times; k++)
            {
                points.CopyTo(p, k * n); if (normals.Length == n) normals.CopyTo(m, k * n);
                for (int i = 0; i < n; i++) { u[k * n + i] = new Vector3(uv[i].x, uv[i].y, k); c[k * n + i] = colours.Length == n ? colours[i] : Color.white; }
                for (int i = 0; i < faces.Length; i++) f[k * faces.Length + i] = faces[i] + k * n;
            }
            mesh = new Mesh { name = form.name + " ×" + times, hideFlags = HideFlags.HideAndDontSave, indexFormat = p.Length > 65535 ? IndexFormat.UInt32 : IndexFormat.UInt16 };
            mesh.vertices = p; mesh.normals = m; mesh.SetUVs(0, u); mesh.colors = c; mesh.SetTriangles(f, 0, false); mesh.UploadMeshData(true); return Made[key] = mesh;
        }
        internal static void Drop(Object one, bool now = false) { if (one == null) return; if (Application.isPlaying && !now) Object.Destroy(one); else Object.DestroyImmediate(one); }
        internal static void Clear() { foreach (var mesh in Made.Values) Drop(mesh, true); Made.Clear(); Drop(square, true); }
    }
}
