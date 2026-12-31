// The component that plays the bench's physics in Unity. It lives here as text, next to the settings it reads:
// the page hands both files out together, so they never come from different versions. Its step is the one of
// springs.mjs (VRMC_springBone 1.0 with limits, and bodies met by the whole bone and by the cloth between chains), so a
// tail in the game moves as it does on the bench. The second component gives the same capsules to Unity's own Cloth.

export const UNITY_FILE = 'SpringChains.cs';
export const UNITY_CODE = `// Ears, a tail, hair and clothes that swing by themselves, hit the body and settle.
// Made on BuildBible's animation bench. Put it on the root of the character (the object the Animator is on) and give
// it the *.physics.json saved with it. The character must stand in its import pose when the object wakes up.
// Works with any render pipeline; bones must exist as objects (turn «Optimize Game Objects» off or expose them).
using System;
using System.Collections.Generic;
using UnityEngine;

[DefaultExecutionOrder(11000)]
[DisallowMultipleComponent]
[AddComponentMenu("Animation/Spring Chains")]
public sealed class SpringChains : MonoBehaviour
{
    const float Rate = 60f;
    const int Touches = 6;
    const float Near = 0.25f, Stretch = 1.12f, Edge = 0.03f;
    const string Schema = "spring-chains/v2";

    [SerializeField] TextAsset data;
    [Tooltip("1 - full swing, 0 - the animation as it is.")]
    [Range(0f, 1f)] public float weight = 1f;
    [Tooltip("A steady push in metres a second, for example wind.")]
    public Vector3 wind;

    [Serializable] class Settings { public string schema; public float height; public string hips; public Spot[] rest; public Joint[] joints; public Tie[] ties; public Solid[] colliders; public int[] cloth; }
    [Serializable] class Spot { public string bone; public Vector3 at; }
    // what is met not by the whole bone or not in full thickness: at rest it is too close
    [Serializable] class Odd { public int n; public float r; public bool line; }
    [Serializable] class Joint
    {
        public string bone, chain, limit; public Vector3 tip, right; public float stiffness, drag, gravity, still, radius, pitch, yaw; public int row; public bool late; public int[] whole; public Odd[] odd;
    }
    [Serializable] class Tie { public int a, b; public float at, length, radius; public int[] whole; public Odd[] odd; }
    [Serializable] class Solid { public string name, bone, shape; public Vector3 from, to; public float radius; public bool inside; }

    // until: the two have to go so far together before they can meet; their ways are kept besides the travel of the character
    sealed class Hit { public Body body; public float radius; public bool line; public int order; public double until = double.NegativeInfinity; }
    sealed class Link
    {
        public Joint set; public Transform bone; public Quaternion rest, frame, own, world, hold; public Vector3 axis, at, was, head, dir, next, seen; public float length; public bool fresh = true;
        public double path, good = double.NegativeInfinity;
        public Hit[] hits; public readonly List<Hit> near = new List<Hit>();
    }
    /// The cloth between two chains, over the same part of both bones; the one between their ends also holds them together.
    sealed class Bridge { public Link a, b; public float at, length; public double good = double.NegativeInfinity; public Hit[] hits; public readonly List<Hit> near = new List<Hit>(); }
    /// Joints that move together: none of them hangs on another.
    sealed class Row { public bool late; public readonly List<Link> links = new List<Link>(); public readonly List<Bridge> ties = new List<Bridge>(); }
    sealed class Body { public Solid set; public Transform bone; public Vector3 from, to, a, b; public float radius; public double path; public bool rides, flat; }

    /// <summary>A capsule of the body as it lies on its bone, for other components.</summary>
    public struct Capsule { public string name; public Transform bone; public Vector3 from, to; public float radius; }
    /// <summary>The capsules a ready cloth needs most: Unity's Cloth takes only a few.</summary>
    public readonly List<Capsule> forCloth = new List<Capsule>();

    readonly List<Row> rows = new List<Row>();
    readonly List<Link> links = new List<Link>();
    readonly List<Body> bodies = new List<Body>();
    Transform hips;
    Vector3 hipsAt, pace, anchor, gone;
    bool started, anchored;
    float size = 1f, edge, lastStep = 1f / Rate;
    double path;

    void Awake() { Build(); }

    /// <summary>Read the settings again, for example after the outfit has changed. Call it in the import pose.</summary>
    public void Build()
    {
        links.Clear(); bodies.Clear(); rows.Clear(); forCloth.Clear(); started = anchored = false; hips = null; gone = Vector3.zero; path = 0;
        if (data == null) return;
        var file = JsonUtility.FromJson<Settings>(data.text);
        if (file == null || file.joints == null || file.schema != Schema) { Debug.LogError("SpringChains: the settings file is of another version: download both files from the bench again", this); return; }

        var bones = new Dictionary<string, Transform>();
        foreach (var t in GetComponentsInChildren<Transform>(true)) if (!bones.ContainsKey(t.name)) bones.Add(t.name, t);
        var place = Fit(file.rest, bones);
        Func<Vector3, Vector3> world = p => transform.TransformPoint(place.MultiplyPoint3x4(p));
        Func<Vector3, Vector3> aim = v => transform.TransformDirection(place.MultiplyVector(v)).normalized;
        size = (world(Vector3.up) - world(Vector3.zero)).magnitude; edge = Edge * file.height * size;

        if (!string.IsNullOrEmpty(file.hips)) bones.TryGetValue(file.hips, out hips);
        foreach (var c in file.colliders ?? new Solid[0])
        {
            Transform bone = transform;
            if (!string.IsNullOrEmpty(c.bone) && !bones.TryGetValue(c.bone, out bone)) bone = null;
            var body = new Body { set = c, bone = bone, radius = c.radius * size };
            if (bone != null) { body.from = Into(bone, world(c.from)); body.to = Into(bone, world(c.to)); }
            body.flat = c.shape == "plane";
            bodies.Add(body);
        }
        foreach (int n in file.cloth ?? new int[0]) { var c = bodies[n]; if (c.bone != null) forCloth.Add(new Capsule { name = c.set.name, bone = c.bone, from = c.from, to = c.to, radius = c.radius }); }
        var lost = new List<string>(); var by = new List<Link>(); var swings = new HashSet<Transform>();
        foreach (var j in file.joints)
        {
            if (!bones.TryGetValue(j.bone, out var bone)) { lost.Add(j.bone); by.Add(null); continue; }
            Vector3 tip = world(j.tip), along = tip - bone.position, y = along.normalized, x = aim(j.right);
            var frame = Quaternion.LookRotation(Vector3.Cross(x, y), y);
            var link = new Link { set = j, bone = bone, rest = bone.localRotation, length = Mathf.Max(1e-4f, along.magnitude), hits = Hits(j.whole, j.odd, j.radius),
                axis = Quaternion.Inverse(bone.rotation) * y, frame = Quaternion.Inverse(bone.rotation) * frame };
            links.Add(link); by.Add(link); swings.Add(bone);
            while (rows.Count <= j.row) rows.Add(new Row());
            rows[j.row].links.Add(link); rows[j.row].late = j.late;
        }
        foreach (var t in file.ties ?? new Tie[0])
            if (by[t.a] != null && by[t.b] != null) rows[by[t.a].set.row].ties.Add(new Bridge { a = by[t.a], b = by[t.b], at = t.at, length = t.length * size, hits = Hits(t.whole, t.odd, t.radius) });
        foreach (var c in bodies) c.rides = c.bone != null && swings.Contains(c.bone);
        if (lost.Count > 0) Debug.LogWarning("SpringChains: no such bones here: " + string.Join(", ", lost), this);
    }

    Hit[] Hits(int[] whole, Odd[] odd, float radius)
    {
        var all = new List<Hit>();
        foreach (int n in whole ?? new int[0]) if (bodies[n].bone != null) all.Add(new Hit { body = bodies[n], radius = radius * size, line = true, order = n });
        foreach (var o in odd ?? new Odd[0]) if (bodies[o.n].bone != null) all.Add(new Hit { body = bodies[o.n], radius = o.r * size, line = o.line, order = o.n });
        all.Sort((x, y) => x.order.CompareTo(y.order));
        return all.ToArray();
    }

    // The file is written in the figure's own space: metres, Y up, right-handed. How that space lies in this model
    // depends on the importer, so it is found from the bones themselves.
    Matrix4x4 Fit(Spot[] spots, Dictionary<string, Transform> bones)
    {
        var from = new List<Vector3>(); var to = new List<Vector3>();
        foreach (var s in spots ?? new Spot[0]) if (bones.TryGetValue(s.bone, out var t)) { from.Add(s.at); to.Add(transform.InverseTransformPoint(t.position)); }
        var mirror = Matrix4x4.Scale(new Vector3(-1f, 1f, 1f));
        if (from.Count < 3) return mirror;
        Vector3 a = Vector3.zero, b = Vector3.zero;
        for (int i = 0; i < from.Count; i++) { a += from[i]; b += to[i]; }
        a /= from.Count; b /= from.Count;
        float wide = 0f, own = 0f;
        for (int i = 0; i < from.Count; i++) { wide += (to[i] - b).sqrMagnitude; own += (from[i] - a).sqrMagnitude; }
        float scale = Mathf.Sqrt(wide / Mathf.Max(1e-12f, own)), best = float.MaxValue;
        var found = mirror;
        for (int k = 0; k < 4; k++)
        {
            var turn = Matrix4x4.Rotate(Quaternion.Euler(0f, 90f * k, 0f)) * mirror * Matrix4x4.Scale(Vector3.one * scale);
            float miss = 0f;
            for (int i = 0; i < from.Count; i++) miss += (turn.MultiplyVector(from[i] - a) - (to[i] - b)).sqrMagnitude;
            if (miss >= best) continue;
            best = miss;
            found = Matrix4x4.Translate(b) * turn * Matrix4x4.Translate(-a);
        }
        if (best > 0.01f * wide) Debug.LogWarning("SpringChains: the character does not stand as it did on the bench, the capsules may be off", this);
        return found;
    }

    static Vector3 Into(Transform bone, Vector3 point) { return Quaternion.Inverse(bone.rotation) * (point - bone.position); }

    // The animation writes the pose after Update: bones it does not write start from their rest.
    void Update() { foreach (var l in links) if (l.bone != null) l.bone.localRotation = l.rest; }

    void LateUpdate() { Simulate(Time.deltaTime); }

    /// <summary>One frame of the swing from the pose the bones are in now.</summary>
    public void Simulate(float time)
    {
        if (links.Count == 0 || time <= 0f) return;
        foreach (var l in links) l.own = l.bone.localRotation;
        // the way the whole character has gone brings nothing closer together
        var along = Vector3.zero;
        if (hips != null) { if (anchored) along = hips.position - anchor; anchor = hips.position; anchored = true; }
        gone += along;
        Place(along, false);
        time = Mathf.Min(time, 0.1f);
        int steps = Mathf.Max(1, Mathf.CeilToInt(time * Rate - 0.01f));
        for (int i = 0; i < steps; i++) Step(time / steps);
        if (weight < 1f) foreach (var l in links) l.bone.localRotation = Quaternion.Slerp(l.own, l.bone.localRotation, weight);
    }

    void Place(Vector3 along, bool onlyRiding)
    {
        float most = 0f;
        foreach (var c in bodies)
        {
            if (c.bone == null || onlyRiding && !c.rides) continue;
            Vector3 at = c.bone.position, a, b; var turn = c.bone.rotation;
            a = at + turn * c.from; b = at + turn * c.to;
            float way = Mathf.Max((a - c.a - along).magnitude, (b - c.b - along).magnitude);
            c.path += way; most = Mathf.Max(most, way);
            c.a = a; c.b = b;
        }
        path += most;
    }

    /// <summary>Forget the swing: call it after the character has been put to another place.</summary>
    public void Settle() { foreach (var l in links) l.fresh = true; started = false; pace = Vector3.zero; }

    void Step(float dt)
    {
        float k = dt * Rate;
        // Even travel does not blow the chains back; every start, stop and sway still does.
        if (hips != null)
        {
            if (!started) { hipsAt = hips.position; started = true; }
            var speed = (hips.position - hipsAt) / dt; speed.y = 0f;
            pace = Vector3.Lerp(pace, speed, Mathf.Min(1f, 2f * dt));
            hipsAt = hips.position;
        }
        bool late = false;
        foreach (var row in rows)
        {
            // what rides on a swinging bone takes its place after that bone has moved
            if (row.late && !late) { late = true; Place(Vector3.zero, true); }
            foreach (var l in row.links) Swing(l, dt, k);
            Touch(row);
            foreach (var l in row.links) { l.was = l.at; l.at = l.next; l.bone.rotation = Quaternion.FromToRotation(l.dir, l.next - l.head) * l.world; }
        }
        lastStep = dt; gone = Vector3.zero;
    }

    void Swing(Link l, float dt, float k)
    {
        var above = l.bone.parent != null ? l.bone.parent.rotation : Quaternion.identity;
        l.world = above * l.own;
        var old = l.head + gone;
        l.head = l.bone.position; l.dir = l.world * l.axis;
        if (l.fresh) { l.at = l.was = l.head + l.dir * l.length; l.fresh = false; }
        var along = pace * (dt * l.set.still);
        l.at += along; l.was += along;
        l.next = l.at + (l.at - l.was) * (dt / lastStep * Mathf.Pow(1f - l.set.drag, k)) + l.dir * (dt * l.set.stiffness * size * k)
            + Vector3.down * (dt * l.set.gravity * size * k) + wind * (dt * dt);
        l.hold = l.world * l.frame;
        Hold(l);
        l.path += Mathf.Max((l.head - old).magnitude, (l.next - l.seen - gone).magnitude);
        l.seen = l.next;
    }

    // The end of a bone was pushed: how far it has gone, and back to its length.
    static void Went(Link l) { l.path += (l.next - l.seen).magnitude; l.seen = l.next; }
    static void Pushed(Link l) { Hold(l); Went(l); }

    // The room between a bone and a body, or a tie and a body, and the way out of it.
    static float Room(Link l, Hit h, out float s, out Vector3 way)
    {
        if (h.line) return Between(Vector3.Lerp(l.head, l.next, Near), l.next, h.body.a, h.body.b, out s, out way) - h.body.radius - h.radius;
        s = 1f;
        return Gap(h.body, l.next, out way) - h.radius;
    }
    static float Room(Bridge t, Hit h, out float s, out Vector3 way)
    {
        return Between(Vector3.Lerp(t.a.head, t.a.next, t.at), Vector3.Lerp(t.b.head, t.b.next, t.at), h.body.a, h.body.b, out s, out way) - h.body.radius - h.radius;
    }

    // What may be touched soon. Most pairs are far apart: a distance once measured says until when they cannot meet, and
    // until then it is not measured again. The list holds until the bone and the quickest body have gone the edge around it.
    void Beside(Link l, Bridge t)
    {
        var hits = t != null ? t.hits : l.hits; var near = t != null ? t.near : l.near;
        double own = t != null ? t.a.path + t.b.path : l.path, good = own + path + edge;
        near.Clear();
        if (t != null) t.good = good; else l.good = good;
        foreach (var h in hits)
        {
            if (h.until - h.body.path - own > edge) continue;
            float gap = t != null ? Room(t, h, out _, out _) : Room(l, h, out _, out _);
            h.until = h.body.flat ? double.NegativeInfinity : h.body.path + own + gap; // a plane that turns comes closer than its own points go
            if (gap < edge || h.body.flat) near.Add(h);
        }
    }

    // Bodies push the bones of a row out, the cloth between them pulls. Giving a bone its length back pushes it in again a
    // little: a few rounds leave it on the surface.
    void Touch(Row row)
    {
        float least = 1e-6f * size;
        bool hit = true;
        for (int round = 0; hit && round < Touches; round++)
        {
            hit = false;
            foreach (var l in row.links)
            {
                if (l.path + path >= l.good) Beside(l, null);
                foreach (var h in l.near)
                {
                    double ways = h.body.path + l.path;
                    if (h.until > ways) continue;
                    float gap = Room(l, h, out float s, out var way);
                    if (!h.body.flat) h.until = ways + gap;
                    if (gap >= -least) continue;
                    l.next -= way * (gap / (Near + (1f - Near) * s));
                    hit = true;
                    Pushed(l);
                }
            }
            foreach (var t in row.ties)
            {
                var line = t.b.next - t.a.next; float d = line.magnitude, most = Stretch * t.length; bool moved = false;
                if (t.at == 1f && d > most + least) { line *= (d - most) / 2f / d; t.a.next += line; t.b.next -= line; Went(t.a); Went(t.b); moved = true; }
                if (t.a.path + t.b.path + path >= t.good) Beside(null, t);
                foreach (var h in t.near)
                {
                    double ways = h.body.path + t.a.path + t.b.path;
                    if (h.until > ways) continue;
                    float gap = Room(t, h, out float s, out var way);
                    h.until = ways + gap;
                    if (gap >= -least) continue;
                    float push = -gap / (t.at * (s * s + (1f - s) * (1f - s)));
                    t.a.next += way * (push * (1f - s)); t.b.next += way * (push * s);
                    Went(t.a); Went(t.b);
                    moved = true;
                }
                if (moved) { hit = true; Pushed(t.a); Pushed(t.b); }
            }
        }
    }

    // The closest places of the segments a-b and p-q: the share along the first, the way to it from the second.
    static float Between(Vector3 a, Vector3 b, Vector3 p, Vector3 q, out float s, out Vector3 way)
    {
        Vector3 u = b - a, v = q - p, w = a - p;
        float uu = Vector3.Dot(u, u), vv = Vector3.Dot(v, v), vw = Vector3.Dot(v, w), uw = Vector3.Dot(u, w), uv = Vector3.Dot(u, v), t = 0f;
        s = 0f;
        if (uu < 1e-12f) t = vv < 1e-12f ? 0f : Mathf.Clamp01(vw / vv);
        else if (vv < 1e-12f) s = Mathf.Clamp01(-uw / uu);
        else
        {
            float flat = uu * vv - uv * uv;
            s = flat > 1e-6f * uu * vv ? Mathf.Clamp01((uv * vw - uw * vv) / flat) : 0.5f;
            t = (uv * s + vw) / vv;
            if (t < 0f) { t = 0f; s = Mathf.Clamp01(-uw / uu); } else if (t > 1f) { t = 1f; s = Mathf.Clamp01((uv - uw) / uu); }
        }
        way = w + u * s - v * t; float d = way.magnitude;
        way = d > 1e-9f ? way / d : Vector3.up;
        return d;
    }

    // The bone keeps its length and does not leave its limit.
    static void Hold(Link l)
    {
        var v = (l.next - l.head).normalized;
        if (l.set.limit != "none")
        {
            v = Quaternion.Inverse(l.hold) * v;
            if (l.set.limit == "cone")
            {
                float c = Mathf.Cos(l.set.pitch);
                if (v.y < c) { float s = Mathf.Sin(l.set.pitch), flat = Mathf.Max(1e-6f, Mathf.Sqrt(v.x * v.x + v.z * v.z)); v = new Vector3(v.x / flat * s, c, v.z / flat * s); }
            }
            else
            {
                float a = Mathf.Clamp(Mathf.Atan2(v.z, v.y), -l.set.pitch, l.set.pitch);
                float b = l.set.limit == "polar" ? Mathf.Clamp(Mathf.Asin(Mathf.Clamp(v.x, -1f, 1f)), -l.set.yaw, l.set.yaw) : 0f;
                v = new Vector3(Mathf.Sin(b), Mathf.Cos(b) * Mathf.Cos(a), Mathf.Cos(b) * Mathf.Sin(a));
            }
            v = l.hold * v;
        }
        l.next = l.head + v * l.length;
    }

    static float Gap(Body c, Vector3 p, out Vector3 way)
    {
        if (c.set.shape == "plane") { way = (c.b - c.a).normalized; return Vector3.Dot(p - c.a, way); }
        var line = c.b - c.a; float s = line.sqrMagnitude;
        float k = s > 1e-12f ? Mathf.Clamp01(Vector3.Dot(p - c.a, line) / s) : 0f;
        way = p - c.a - line * k; float d = way.magnitude;
        way = d > 1e-9f ? way / d : Vector3.up;
        if (c.set.inside) { way = -way; return c.radius - d; }
        return d - c.radius;
    }

    void OnDisable() { foreach (var l in links) if (l.bone != null) l.bone.localRotation = l.rest; Settle(); }

    void OnDrawGizmosSelected()
    {
        Gizmos.color = new Color(0.35f, 0.75f, 0.95f, 0.8f);
        foreach (var c in bodies)
        {
            if (c.bone == null || c.set.shape == "plane") continue;
            Vector3 a = c.bone.position + c.bone.rotation * c.from, b = c.bone.position + c.bone.rotation * c.to;
            Gizmos.DrawWireSphere(a, c.radius); Gizmos.DrawWireSphere(b, c.radius); Gizmos.DrawLine(a, b);
        }
        Gizmos.color = new Color(0.95f, 0.66f, 0.2f, 1f);
        foreach (var l in links) if (l.bone != null) { Gizmos.DrawLine(l.bone.position, l.at); Gizmos.DrawWireSphere(l.at, Mathf.Max(0.002f * size, l.set.radius * size)); }
    }
}
`;

export const CLOTH_FILE = 'ClothCapsules.cs';
export const CLOTH_CODE = `// Unity's own Cloth pressed by the hands, the hips and the legs of the character.
// Made on BuildBible's animation bench. Put it beside SpringChains, on the root of the character: it puts the capsules
// from the same *.physics.json on the bones and gives them to every Cloth under it. Unity's Cloth takes only a few, so
// the file names the ones a skirt needs most.
using System.Collections.Generic;
using UnityEngine;

[RequireComponent(typeof(SpringChains))]
[DisallowMultipleComponent]
[AddComponentMenu("Animation/Cloth Capsules")]
public sealed class ClothCapsules : MonoBehaviour
{
    [Tooltip("Cloth to press. Empty - every Cloth under this object.")]
    [SerializeField] Cloth[] cloths = new Cloth[0];
    [Tooltip("How far from the skin the cloth stays, metres.")]
    [Range(0f, 0.05f)] public float thicker = 0.005f;

    readonly List<CapsuleCollider> made = new List<CapsuleCollider>();

    void Start() { Put(); }

    /// <summary>Put the capsules again, for example after the outfit has changed.</summary>
    public void Put()
    {
        Take();
        foreach (var c in GetComponent<SpringChains>().forCloth)
        {
            var place = new GameObject("Cloth capsule: " + c.name).transform;
            place.gameObject.layer = c.bone.gameObject.layer;
            place.SetParent(c.bone, false);
            Vector3 a = c.bone.position + c.bone.rotation * c.from, b = c.bone.position + c.bone.rotation * c.to;
            place.SetPositionAndRotation((a + b) * 0.5f, (b - a).sqrMagnitude > 1e-10f ? Quaternion.FromToRotation(Vector3.up, b - a) : c.bone.rotation);
            var scale = place.lossyScale; float radius = c.radius + thicker;
            var capsule = place.gameObject.AddComponent<CapsuleCollider>();
            capsule.isTrigger = true;  // cloth meets it all the same, and it stops nothing else in the game
            capsule.direction = 1;
            capsule.radius = radius / Mathf.Max(1e-6f, Mathf.Abs(scale.x), Mathf.Abs(scale.z));
            capsule.height = ((b - a).magnitude + 2f * radius) / Mathf.Max(1e-6f, Mathf.Abs(scale.y));
            made.Add(capsule);
        }
        foreach (var cloth in cloths.Length > 0 ? cloths : GetComponentsInChildren<Cloth>(true))
        {
            var all = new List<CapsuleCollider>();
            foreach (var old in cloth.capsuleColliders) if (old != null && old.enabled) all.Add(old);
            all.AddRange(made);
            cloth.capsuleColliders = all.ToArray();
        }
    }

    void Take()
    {
        foreach (var c in made) if (c != null) { c.enabled = false; Destroy(c.gameObject); }
        made.Clear();
    }

    void OnDestroy() { Take(); }
}
`;
