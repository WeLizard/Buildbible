using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.InteropServices;

namespace BuildBible.Effects
{
    /// <summary>
    /// The particles of a layer in memory of their own: the graph as steps, how every particle is born, where it was counted to.
    /// The counting itself is in EffectMath; here is only what it reads. Must be freed.
    /// </summary>
    public sealed unsafe class EffectSwarm : IDisposable
    {
        private static readonly HashSet<string> Shells = new HashSet<string> { "tube", "funnel", "dome", "globe", "ground", "crescent", "helix", "surge", "hoop" };
        private static readonly HashSet<string> Flats = new HashSet<string> { "soft", "puff", "ring", "streak", "bolt" };
        private static readonly HashSet<string> Uprights = new HashSet<string> { "flame", "comet", "glint", "bubble", "star", "funnel", "hole", "rune", "hex", "crystal", "moth", "slash", "beam", "veil", "wave", "pixel", "plus", "clash" };
        private static readonly HashSet<string> Tumbling = new HashSet<string> { "petal", "leaf", "feather" };
        private static readonly HashSet<string> Volumes = new HashSet<string> { "smoke", "blast" };

        /// <summary>What the picture of a particle is: one of the looks, ``picture``, ``body``, ``shell`` or ``mist``.</summary>
        public static string LookOf(EffectLayer l) => l.solid ? l.form == "mist" ? "mist" : Shells.Contains(l.form) ? "shell" : "body" : l.asset.Length > 0 ? "picture" : Flats.Contains(l.form) ? "body" : l.form;
        public static bool IsShell(string form) => Shells.Contains(form);

        public readonly EffectLayer layer;
        public readonly EffectField* field;
        /// <summary>The nodes of the graph that count, from the source to the output.</summary>
        public readonly List<EffectNode> path = new List<EffectNode>();
        private EffectSwarm parent;
        private readonly List<IntPtr> memory = new List<IntPtr>();
        private int seedOffset = int.MinValue; private double strengthBy;

        public EffectSwarm(EffectLayer layer)
        {
            this.layer = layer; field = Take<EffectField>(1); string look = LookOf(layer); var f = field;
            f->start = layer.start; f->end = layer.end; f->xStart = layer.xStart; f->xEnd = layer.xEnd; f->yStart = layer.yStart; f->yEnd = layer.yEnd; f->rotationStart = layer.rotationStart; f->tiltX = layer.tiltX; f->tiltY = layer.tiltY; f->spin = layer.spin;
            f->from = layer.from; f->runs = layer.runs > layer.from ? layer.runs : layer.end; f->late = layer.late; f->behind = layer.behind ? 1 : 0; f->hold = layer.hold; f->blow = layer.blow; f->swell = layer.swell; f->swellX = layer.swellX; f->swellY = layer.swellY;
            f->keyCount = layer.keys.Length; f->keys = Take<EffectKey>(f->keyCount); for (int i = 0; i < f->keyCount; i++) f->keys[i] = layer.keys[i];
            f->particleLife = layer.particleLife; f->emissionDuration = layer.emissionDuration; f->emitterRadius = layer.emitterRadius; f->particleSpeed = layer.particleSpeed; f->particleSpread = layer.particleSpread; f->gravity = layer.gravity; f->drag = layer.drag;
            f->particleSize = layer.particleSize; f->sizeEnd = layer.sizeEnd; f->trailCurve = layer.trailCurve; f->count = layer.particleCount; f->solid = layer.solid ? 1 : 0; f->tint = Colour(layer.tint); f->bornWhen = -1;
            f->path = (int)(EffectPath)Enum.Parse(typeof(EffectPath), layer.trailPath.Length > 0 ? layer.trailPath : "arc", true); f->pathUsed = f->path;
            f->shell = look == "shell" ? 1 : 0; f->shellStill = layer.form == "crescent" || layer.form == "surge" ? 1 : 0; f->picture = look == "picture" ? 1 : 0; f->upright = !layer.solid && Uprights.Contains(look) ? 1 : 0; f->tumbling = !layer.solid && Tumbling.Contains(look) ? 1 : 0;
            f->volume = !layer.solid && Volumes.Contains(look) ? 1 : 0; f->droplet = layer.solid && layer.form == "droplet" ? 1 : 0; f->aspect = layer.square ? 1 : layer.aspect;
            try { Compile(); } catch { Dispose(); throw; }
            f->births = Take<EffectBirth>(f->count);
            if (f->motionCount > 0) f->states = Take<EffectState>(f->count);
            if (f->motionCount > 0 && f->tail != 0) { f->trackSteps = (int)Math.Ceiling(f->particleLife * 1.2 * 60) + 2; f->track = Take<double>((long)f->count * f->trackSteps * 6); }
        }

        private T* Take<T>(long n) where T : unmanaged
        {
            long bytes = Math.Max(1, n) * sizeof(T); var at = Marshal.AllocHGlobal(new IntPtr(bytes)); memory.Add(at);
            for (long i = 0; i < bytes; i += int.MaxValue) new Span<byte>((byte*)at + i, (int)Math.Min(int.MaxValue, bytes - i)).Clear();
            return (T*)at;
        }

        private void Compile()
        {
            var nodes = new Dictionary<string, EffectNode>(); foreach (var n in layer.nodes) nodes[n.id] = n;
            int guard = 0; for (string id = layer.output; id != "source" && id.Length > 0; id = nodes[id].from) { if (++guard > 64 || !nodes.ContainsKey(id)) throw new InvalidOperationException("The graph of particles is broken: " + id); if (nodes[id].enabled) path.Insert(0, nodes[id]); }
            List<EffectStep> shapes = new List<EffectStep>(), throws = new List<EffectStep>(), motion = new List<EffectStep>(), looks = new List<EffectStep>(), dyes = new List<EffectStep>(), signals = new List<EffectStep>(); var f = field;
            bool used = false; int painted = 0;
            // the signals that count are those the output is reached by, switched off nodes of the path too: a touch among them makes every particle look for its floor
            guard = 0; for (string id = layer.output; id != "source" && id.Length > 0 && ++guard < 4096; id = nodes[id].from) for (string s = nodes[id].drive; nodes.TryGetValue(s, out var n) && ++guard < 4096; s = n.drive) used |= n.type == "touch" && n.enabled;
            f->touched = used ? 1 : 0;
            foreach (var n in path)
            {
                var step = Step(n); step.signals = signals.Count;
                var chain = new List<EffectStep>(); string from = n.drive; for (guard = 0; nodes.TryGetValue(from, out var s) && guard < 64; from = s.drive, guard++) if (s.enabled) chain.Insert(0, Step(s));
                step.source = from == "life" ? 1 : from == "random" ? 2 : 0; step.signalCount = chain.Count; signals.AddRange(chain);
                switch (step.kind)
                {
                    case EffectKind.Shape: shapes.Add(step); break;
                    case EffectKind.Throw: throws.Add(step); break;
                    case EffectKind.Waves: f->waves = (int)Math.Ceiling(n.Number("count")); f->wavePause = n.Number("pause"); break;
                    case EffectKind.Born: f->bornWhen = n.Word("layer").Length > 0 ? (int)(EffectMoment)Enum.Parse(typeof(EffectMoment), n.Word("when"), true) : -1; f->carry = n.Number("carry"); BornOf = n.Word("layer"); break;
                    case EffectKind.Frames: f->framed = 1; f->frames = n.Number("rate"); break;
                    case EffectKind.Tail: f->tail = 1; f->tailTime = n.Number("time"); f->tailWidth = n.Number("width"); f->tailParts = f->count > 600 ? 5 : f->count > 200 ? 8 : 14; f->lines = 1; break;
                    case EffectKind.Web: f->web = 1; f->webReach = n.Number("reach"); f->webWidth = n.Number("width"); f->webBright = n.Number("bright"); f->lines = 1; break;
                    case EffectKind.Flat: f->flat = 1; f->flatX = n.Number("x"); f->flatY = n.Number("y"); break;
                    case EffectKind.Face: f->face = 1; f->faceBy = n.Word("by") == "way" ? 1 : n.Word("by") == "out" ? 0 : 2; f->facePlate = n.Word("how") == "plate" ? 1 : 0; f->faceRise = n.Number("rise"); f->faceRoll = n.Number("roll"); break;
                    case EffectKind.Ink: break;
                    case EffectKind.Lamp: f->lamped = 1; f->lamp = step; break;
                    case EffectKind.Wind: case EffectKind.Gravity: case EffectKind.Vortex: case EffectKind.Turbulence: case EffectKind.Curl: case EffectKind.Attract: case EffectKind.Orbit: case EffectKind.Chaos: case EffectKind.Brake: case EffectKind.Floor: case EffectKind.Block: motion.Add(step); break;
                    default:
                        if (step.kind == EffectKind.Bolt) { f->bolt = 1 + (int)(EffectAim)Enum.Parse(typeof(EffectAim), n.Word("to"), true); f->boltX = n.Number("x"); f->boltY = n.Number("y"); f->boltZ = n.Number("z"); f->boltJag = n.Number("jag"); f->boltForks = (int)Math.Floor(n.Number("forks") + .5); f->boltWidth = n.Number("width"); f->boltRate = n.Number("rate"); f->lines = 1; }
                        if (step.kind == EffectKind.Erode) f->eaten = 1;
                        if (step.kind == EffectKind.Bend) f->air = n.Number("body") > 0 ? 1 : 2;
                        if (step.kind == EffectKind.Sheet) { f->sheet = 1; f->sheetOwn = n.Word("take") == "own" ? 1 : 0; f->lift = n.Number("lift"); f->aspect = (layer.square ? 1 : layer.aspect) * Math.Floor(n.Number("rows") + .5) / Math.Floor(n.Number("columns") + .5); }
                        if (IsPaint(step.kind)) { if (step.kind == EffectKind.Tinge) { var dye = step; dye.choice = painted; dyes.Add(dye); } painted++; }
                        looks.Add(step); break;
                }
            }
            if (painted > EffectParticle.Paints) throw new InvalidOperationException("More than " + EffectParticle.Paints + " nodes of the picture.");
            f->paints = painted;
            f->shapes = Keep(shapes, out f->shapeCount); f->throws = Keep(throws, out f->throwCount); f->motion = Keep(motion, out f->motionCount); f->looks = Keep(looks, out f->lookCount); f->dyes = Keep(dyes, out f->dyeCount); f->signals = Keep(signals, out f->signalCount);
        }
        private EffectStep* Keep(List<EffectStep> list, out int count) { count = list.Count; var at = Take<EffectStep>(count); for (int i = 0; i < count; i++) at[i] = list[i]; return at; }
        /// <summary>The layer the particles are born of, '' when they come from the source.</summary>
        public string BornOf { get; private set; } = "";

        public static bool IsPaint(string type) => IsPaint(KindOf(type));
        public static bool IsPaint(EffectKind kind) => kind >= EffectKind.Warp && kind <= EffectKind.Bend;
        /// <summary>The nodes that change the picture of a particle, in the order of the graph.</summary>
        public static List<EffectNode> PaintOf(List<EffectNode> path) => path.FindAll(n => IsPaint(KindOf(n.type)));
        private static EffectKind KindOf(string type) => Enum.TryParse(type, true, out EffectKind kind) && kind != EffectKind.None ? kind : throw new InvalidOperationException("This player does not know the node «" + type + "».");
        private static int Choice<T>(string word) => Convert.ToInt32(Enum.Parse(typeof(T), word, true), CultureInfo.InvariantCulture);

        private static EffectStep Step(EffectNode n)
        {
            var s = new EffectStep { kind = KindOf(n.type) }; double N(string key) => n.Number(key); EffectColour C(string key) => Colour(n.Word(key));
            switch (s.kind)
            {
                case EffectKind.Shape: s.choice = Choice<EffectForm>(n.Word("form")); s.a = N("size"); s.b = N("out"); s.c = N("around"); s.d = N("even"); break;
                case EffectKind.Throw: case EffectKind.Wind: s.a = N("x"); s.b = N("y"); s.c = N("z"); break;
                case EffectKind.Gravity: s.a = N("g"); break;
                case EffectKind.Vortex: s.a = N("speed"); break;
                case EffectKind.Turbulence: s.a = N("power"); s.b = N("frequency"); break;
                case EffectKind.Curl: s.a = N("power"); s.b = N("scale"); s.c = N("flow"); break;
                case EffectKind.Attract: s.a = N("x"); s.b = N("y"); s.c = N("z"); s.d = N("power"); s.e = N("near"); break;
                case EffectKind.Orbit: s.choice = n.Word("axis") == "z" ? 1 : 0; s.a = N("speed"); s.b = N("pull"); s.c = N("lift"); break;
                case EffectKind.Chaos: s.choice = Array.IndexOf(new[] { "lorenz", "aizawa", "thomas", "halvorsen" }, n.Word("kind")); s.a = N("size"); s.b = N("speed"); break;
                case EffectKind.Brake: s.a = N("power"); break;
                case EffectKind.Floor: s.a = N("level"); s.b = N("bounce"); s.c = N("friction"); break;
                case EffectKind.Block:
                    s.choice = Choice<EffectBody>(n.Word("form")) + (n.Word("side") == "in" ? 4 : 0); s.a = N("x"); s.b = N("y"); s.c = N("z"); s.d = N("size") / 2; s.e = N("tall") / 2;
                    s.f = N("turn") * Math.PI / 180; s.g = N("lean") * Math.PI / 180; s.h = N("bounce"); s.i = N("friction"); s.j = N("gap"); break;
                case EffectKind.Size: case EffectKind.Opacity: s.a = N("start"); s.b = N("end"); break;
                case EffectKind.Color: s.one = C("start"); s.two = C("end"); break;
                case EffectKind.Ramp: s.one = C("a"); s.two = C("b"); s.three = C("c"); s.four = C("d"); break;
                case EffectKind.Glow: s.a = N("power"); break;
                case EffectKind.Lamp: s.a = N("power"); s.b = N("reach"); s.one = C("color"); break;
                case EffectKind.Stretch: s.a = N("amount"); s.b = N("most"); s.c = N("always"); break;
                case EffectKind.Pop: s.a = N("power"); s.b = N("speed"); break;
                case EffectKind.Tinge: s.one = C("a"); s.two = C("b"); s.three = C("c"); s.four = C("d"); s.a = N("power"); s.b = N("lift"); s.c = N("shine"); break;
                case EffectKind.Flare: s.a = N("power"); s.b = N("rate"); break;
                case EffectKind.Curve: s.a = N("start"); s.b = N("mid"); s.c = N("end"); break;
                case EffectKind.Wave: s.a = N("frequency"); s.b = N("phase"); break;
                case EffectKind.Kick: s.a = N("peak"); s.b = N("fall"); break;
                case EffectKind.Flicker: s.a = N("speed"); s.b = N("depth"); break;
                case EffectKind.Window: s.a = N("from"); s.b = N("to"); s.c = N("edge"); break;
                case EffectKind.Touch: s.a = N("soft"); break;
                case EffectKind.Bell: s.a = N("peak"); s.b = N("width"); break;
                case EffectKind.Spring: s.a = N("times"); s.b = N("fall"); break;
            }
            return s;
        }

        /// <summary>A colour of the file as light adds up (linear), the way the Studio counts it.</summary>
        public static EffectColour Colour(string hex)
        {
            if (hex == null || hex.Length != 7 || !int.TryParse(hex.Substring(1), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out int v)) return new EffectColour(1, 1, 1);
            double L(int c) { double k = c / 255.0; return k < .04045 ? k * .0773993808 : Math.Pow(k * .9478672986 + .0521327014, 2.4); }
            return new EffectColour(L((v >> 16) & 255), L((v >> 8) & 255), L(v & 255));
        }

        // ---- births ----

        /// <summary>Names the layer the particles are born of; its own births must be counted first.</summary>
        private void Of(EffectSwarm other) { parent = other; field->parent = other == null ? null : other.field; seedOffset = int.MinValue; }
        public EffectSwarm Parent => parent;
        /// <summary>Says to every layer whose particles it is born of.</summary>
        public static void Bind(List<EffectSwarm> all) { foreach (var s in all) s.Of(s.BornOf.Length > 0 ? all.Find(o => o.layer.id == s.BornOf) : null); }
        /// <summary>Counts the births anew when the variant is another one; ``count`` — by whom, when not by this very thread.</summary>
        public static void Births(List<EffectSwarm> all, int seedBy, double strength, Action<EffectSwarm> count = null)
        {
            foreach (var s in all) s.Count(all, seedBy, strength, count, 0);
        }
        private void Count(List<EffectSwarm> all, int seedBy, double strength, Action<EffectSwarm> count, int deep)
        {
            if (deep > all.Count) throw new InvalidOperationException("Particles are born in a circle.");
            parent?.Count(all, seedBy, strength, count, deep + 1);
            if (!Vary(seedBy, strength)) return;
            if (count != null) count(this); else for (int i = 0; i < field->count; i++) EffectMath.Birth(field, i, field->births + i);
        }
        /// <summary>Makes ready for a count of the births when the variant has changed: true — they have to be counted anew.</summary>
        private bool Vary(int seedBy, double strength)
        {
            if (seedBy == seedOffset && strength == strengthBy) return false;
            seedOffset = seedBy; strengthBy = strength; var f = field; f->seed = unchecked(layer.seed + seedBy); f->strength = layer.strength * strength;
            f->deep = f->bornWhen < 0 ? 0 : 1 + (parent == null ? 0 : parent.field->deep); Rewind(); return true;
        }
        /// <summary>Forgets where the particles were counted to.</summary>
        public void Rewind() { if (field->states != null) for (int i = 0; i < field->count; i++) field->states[i].done = -1; }
        public void Dispose() { foreach (var at in memory) Marshal.FreeHGlobal(at); memory.Clear(); }
    }
}
