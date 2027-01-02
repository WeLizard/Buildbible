using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace BuildBible.Effects
{
    /// <summary>
    /// Shows the layers of particles of an effect at a second it is told. It keeps no time of its own: whoever plays the effect says when,
    /// so that particles, pictures and sounds go together and any moment can be opened at once.
    /// </summary>
    [ExecuteAlways, DisallowMultipleComponent]
    public sealed class EffectView : MonoBehaviour
    {
        /// <summary>How many places in the order of drawing one layer takes. Whoever draws layers of his own among these puts them at the number of the layer times this.</summary>
        public const int Places = 16;
        private static readonly List<EffectView> Seen = new List<EffectView>(); private static bool stirred;
        private readonly List<EffectCloud> clouds = new List<EffectCloud>(); private readonly List<EffectSwarm> swarms = new List<EffectSwarm>(); private readonly Plane[] sides = new Plane[6];
        private int order; private bool apart; private float far;
        private double at, power = 1; private int seed; private bool asked; [NonSerialized] private bool built, awake;   // what was shown last: an effect that is switched off is told its second too, and takes memory only when it is seen

        public EffectAsset Asset { get; private set; }
        /// <summary>How many particles the layers have room for.</summary>
        public int Count { get; private set; }
        /// <summary>A steep wall the effect stands at, in the world. Pictures turned to the viewer are moved off it, so that it does not cut them. Null — there is none.</summary>
        public Plane? Wall { get; set; }
        /// <summary>Whether what gives light in the effect lights the things of the game, too: up to four lamps without shadows, as many as the settings of the game let through.</summary>
        public bool Shines { get; set; } = true;
        private Transform carried; private readonly List<Light> lights = new List<Light>(); private readonly List<EffectShine> shining = new List<EffectShine>();

        /// <summary>
        /// Takes an effect to be shown; null — nothing more is shown. ``order`` — the order of sorting in the game. The layers make one SortingGroup, so the
        /// whole effect lies before or behind other transparent things by its distance. ``apart`` — layers of other kinds are drawn among these: whoever draws
        /// them keeps the group on an object above, and every layer goes by its own number in the effect.
        /// </summary>
        public void Take(EffectAsset asset, int order = 0, bool apart = false)
        {
            Free(); Asset = asset; this.order = order; this.apart = apart; asked = false; Count = 0; if (asset == null) return;
            foreach (var part in asset.parts) Count += part.layer.particleCount;
            if (!TryGetComponent<SortingGroup>(out var group)) { if (apart) return; group = gameObject.AddComponent<SortingGroup>(); }
            group.enabled = !apart; group.sortingOrder = order;
        }
        private void Build()
        {
            built = true; Holding.Add(this); stirred = true; if (Asset.keys.Length > 0) carried = EffectBodies.Node(transform, "Carried by keys");
            foreach (var part in Asset.parts) { var cloud = new EffectCloud(part, carried != null ? carried : transform, transform, apart ? order + Mathf.RoundToInt((float)(part.layer.z * Places)) : clouds.Count * Places); clouds.Add(cloud); swarms.Add(cloud.swarm); }
            EffectSwarm.Bind(swarms);
        }

        /// <summary>Puts everything where it is at a second. ``seedBy`` — another roll of chance, ``strength`` — how hard particles are thrown.</summary>
        public void Show(double t, int seedBy = 0, double strength = 1)
        {
            at = t; seed = seedBy; power = strength; asked = true; if (!awake || Asset == null) return;
            if (!built) Build();
            double whole = 1; var sway = EffectSway.Still;
            if (carried != null) { sway = EffectKeys.Whole(Asset.keys, t, Asset.pivotX, Asset.pivotY, out whole); EffectBodies.Put(carried, sway); if (Math.Abs(sway.wide * sway.tall * sway.deep) < 1e-9) whole = 0; }
            EffectSwarm.Births(swarms, seedBy, strength, EffectCloud.Births); foreach (var c in clouds) c.Count(t, whole, sway);
            Unity.Jobs.JobHandle.ScheduleBatchedJobs(); foreach (var c in clouds) c.Place(Wall);
            Shine();
        }
        /// <summary>The brightest layers that give light become lamps.</summary>
        private void Shine()
        {
            shining.Clear(); foreach (var c in clouds) if (c.Lamp(out var l)) shining.Add(l);
            shining.Sort(Brightest); if (shining.Count > EffectLamps.Most) shining.RemoveRange(EffectLamps.Most, shining.Count - EffectLamps.Most);
            while (Shines && lights.Count < shining.Count) { var one = EffectBodies.Node(transform, "Lamp").gameObject.AddComponent<Light>(); one.type = LightType.Point; one.shadows = LightShadows.None; lights.Add(one); }
            for (int i = 0; i < lights.Count; i++)
            {
                lights[i].enabled = Shines && i < shining.Count; if (!lights[i].enabled) continue;
                var s = shining[i]; lights[i].transform.position = s.at; lights[i].range = s.reach; lights[i].color = new Color(s.colour.x, s.colour.y, s.colour.z).gamma; lights[i].intensity = s.force;
            }
        }
        private static readonly Comparison<EffectShine> Brightest = (a, b) => b.force.CompareTo(a.force);

        private void Free(bool now = false) { foreach (var c in clouds) c.Dispose(now); foreach (var l in lights) if (l != null) EffectBodies.Drop(l.gameObject, now); if (carried != null) EffectBodies.Drop(carried.gameObject, now); carried = null; lights.Clear(); shining.Clear(); clouds.Clear(); swarms.Clear(); built = false; Holding.Remove(this); }
        private void OnEnable() { awake = true; Seen.Add(this); if (Seen.Count == 1) RenderPipelineManager.beginCameraRendering += Before; if (asked) Show(at, seed, power); }
        private void OnDisable() { awake = false; Seen.Remove(this); if (Seen.Count == 0) RenderPipelineManager.beginCameraRendering -= Before; }
        private void OnDestroy() => Free();
        /// <summary>Those that hold memory the engine does not free by itself.</summary>
        private static readonly HashSet<EffectView> Holding = new HashSet<EffectView>();
#if UNITY_EDITOR
        /// <summary>The editor forgets everything when scripts are taken in anew and when a game begins; what was kept outside of its sight would stay for good.</summary>
        [UnityEditor.InitializeOnLoadMethod] private static void Mind() => UnityEditor.AssemblyReloadEvents.beforeAssemblyReload += () => { foreach (var one in new List<EffectView>(Holding)) one.Free(true); EffectBodies.Clear(); EffectLight.Clear(); EffectAir.Clear(); };
#endif

        private static void Before(ScriptableRenderContext context, Camera camera)
        {
            EffectLight.Begin(); EffectAir.Begin(); var eye = camera.transform; foreach (var one in Seen) one.far = Vector3.Dot(one.transform.position - eye.position, eye.forward);
            Seen.Sort(FarFirst); for (int i = 0; i < Seen.Count; i++) Seen[i].Turn(camera, i);
            if (stirred) { stirred = false; SortingGroup.UpdateAllSortingGroups(); }   // the engine has put the groups in order before the cameras began
            EffectLight.Enqueue(camera); EffectAir.Enqueue(camera);
        }
        private static readonly Comparison<EffectView> FarFirst = (a, b) => a.order != b.order ? a.order.CompareTo(b.order) : b.far.CompareTo(a.far);
        /// <summary>Whether a camera sees the scene of the effect: a window of the editor with a scene of its own sees that one alone, and nobody else sees it.</summary>
        private bool Same(UnityEngine.SceneManagement.Scene only)
        {
            if (only.IsValid()) return only == gameObject.scene;
#if UNITY_EDITOR
            return !UnityEditor.SceneManagement.EditorSceneManager.IsPreviewScene(gameObject.scene);
#else
            return true;
#endif
        }
        /// <summary>Turns the effect to a camera. ``rank`` — which it is from the farthest.</summary>
        private void Turn(Camera camera, int rank)
        {
            if (clouds.Count == 0 || (camera.cullingMask & 1 << gameObject.layer) == 0 || !Same(camera.scene)) return;
            GeometryUtility.CalculateFrustumPlanes(camera, sides); var back = transform.InverseTransformVector(-camera.transform.forward).normalized; back.z = -back.z; bool lit = Asset.lightPower > 0; if (!apart) Order(back);
            foreach (var c in clouds)
            {
                if (!c.Shown || !GeometryUtility.TestPlanesAABB(sides, c.Room)) continue;
                c.Turn(back, camera, shining); if (lit) EffectLight.Add(Asset.light, Asset.lightPower, Asset.lightReach, rank, c.Drawn); if (c.Air != null) EffectAir.Add(Asset.bend, c.Air);
            }
        }
        /// <summary>Layers lie by their numbers. Of those with the same number the one whose form has its middle nearer to the viewer is upper, then the later in the list: so does the Studio.</summary>
        private void Order(Vector3 back)
        {
            for (int from = 0, to; from < clouds.Count; from = to)
            {
                for (to = from + 1; to < clouds.Count && clouds[to].Number == clouds[from].Number; to++) { }
                for (int i = from; i < to; i++)
                {
                    int under = 0; float near = Vector3.Dot(back, clouds[i].Middle);
                    for (int k = from; k < to; k++) { float other = Vector3.Dot(back, clouds[k].Middle); if (k != i && (Mathf.Abs(other - near) < 1e-6f ? k < i : other < near)) under++; }
                    stirred |= clouds[i].Sort((from + under) * Places);
                }
            }
        }
    }
}
