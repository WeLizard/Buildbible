using System;
using System.Collections.Generic;

namespace BuildBible.Effects
{
    /// <summary>
    /// An effect whose end goes into its beginning (loop.mjs of the Studio). The formulas stay as they are: a round is drawn together with what is left of
    /// the round before it, so its layers are made of those of the file when it is taken in.
    /// </summary>
    public static unsafe class EffectLoop
    {
        private const string Ghost = "~"; private const double Latest = 1.2;   // a particle lives up to so many times longer than its layer says
        private const int Lined = 2000, Crowd = 200000;
        private sealed class One { public EffectLayer now; public double more = 1, swap; }

        private static double Clamp(double v, double a, double b) => Math.Max(a, Math.Min(b, v));
        private static double Round(double v) => Math.Floor(v + .5);
        private static List<EffectNode> Path(EffectLayer l) { using var s = new EffectSwarm(l.Small()); return s.path; }
        private static EffectNode Last(List<EffectNode> path, string type) => path.FindLast(n => n.type == type);
        private static int Most(EffectLayer l) { foreach (var n in l.nodes) if (n.enabled && (n.type == "tail" || n.type == "web" || n.type == "bolt")) return Lined; return Crowd; }
        private static bool Moves(EffectNode n) { switch (n.type) { case "wind": case "gravity": case "vortex": case "turbulence": case "curl": case "attract": case "chaos": case "brake": case "floor": case "block": return true; default: return false; } }
        /// <summary>A body that is there from the first second to the last and goes nowhere by itself.</summary>
        private static bool Stands(EffectLayer l, List<EffectNode> path, double duration) => l.start <= .01 && l.end >= duration - .01 && l.particleLife >= duration * .99 && l.particleSpeed == 0 && l.gravity == 0
            && !path.Exists(n => n.type == "throw" || Moves(n) || (n.type == "shape" && (n.Number("out") != 0 || n.Number("around") != 0)));
        /// <summary>Particles come for most of the time: between two rounds they come on.</summary>
        private static bool GoesOn(EffectLayer l, List<EffectNode> path, double duration) => l.end - l.start >= duration * .8 && l.emissionDuration >= duration * .35 && Last(path, "waves") == null;

        /// <summary>The layers the effect is drawn of: each as it is in this round and, when there is something left of it, as it is left from the round before.</summary>
        public static List<EffectLayer> Of(List<EffectLayer> layers, double duration)
        {
            var made = new Dictionary<string, One>(); foreach (var l in layers) Make(l, layers, duration, made);
            var all = new List<EffectLayer>();
            foreach (var l in layers)
            {
                var one = made[l.id]; var now = one.now; all.Add(now); if (now.end <= duration + .001) continue;
                var was = now.Copy(); was.id += Ghost; was.of = now.id; was.start -= duration; was.end -= duration; was.from -= duration; was.runs -= duration; was.late = duration;
                string parent = Last(Path(now), "born")?.Word("layer") ?? "";
                if (parent.Length > 0 && made.TryGetValue(parent, out var source) && source.now.end > duration + .001)
                {
                    was.nodes = (EffectNode[])now.nodes.Clone();
                    for (int i = 0; i < was.nodes.Length; i++) { if (was.nodes[i].type != "born") continue; var n = was.nodes[i].Copy(); n.words = (string[])n.words.Clone(); n.words[Array.IndexOf(n.wordKeys, "layer")] += Ghost; was.nodes[i] = n; }
                }
                if (one.swap > 0)
                {   // the new one comes under the old one, which then goes
                    now.swap = was.swap = one.swap; now.thick = was.thick = now.additive ? 0 : Math.Min(.97, Alpha(now, duration / 2) * now.opacityEnd); was.old = true; was.z = now.z + .5;
                }
                all.Add(was);
            }
            return all;
        }

        private static One Make(EffectLayer l, List<EffectLayer> layers, double duration, Dictionary<string, One> made)
        {
            if (made.TryGetValue(l.id, out var ready)) return ready;
            var path = Path(l); bool last = l.end >= duration - .001, stands = Stands(l, path, duration); string of = Last(path, "born")?.Word("layer") ?? ""; var parent = of.Length > 0 ? layers.Find(o => o.id == of) : null; var waves = Last(path, "waves");
            var now = l.Copy(); var one = new One { now = now }; now.from = l.start; now.runs = l.end; made[l.id] = one;
            if (parent != null)
            {
                var source = Make(parent, layers, duration, made); one.more = source.more; now.particleCount = (int)Round(Clamp(l.particleCount * source.more, 1, Most(l))); if (last) now.end = source.now.end + l.emissionDuration + l.particleLife * Latest;
            }
            else if (GoesOn(l, path, duration))
            {
                int count = (int)Round(Clamp((l.particleCount - 1) * duration / l.emissionDuration, 1, Most(l))); one.more = count / (double)l.particleCount;
                now.start = 0; now.particleCount = count; now.emissionDuration = duration * (count - 1) / count; now.end = duration + l.particleLife * Latest;
            }
            else if (stands)
            {
                one.swap = Last(path, "frames") != null ? 0 : Math.Min(duration * .3, .5); now.end = duration + one.swap; now.particleLife = Math.Max(l.particleLife, duration * 1.8);   // it must not melt before the next one has come
            }
            else if (last) now.end = Math.Max(l.end, l.start + (waves == null ? 0 : (Math.Ceiling(waves.Number("count")) - 1) * waves.Number("pause")) + l.emissionDuration + l.particleLife * Latest);
            if (now.end > duration + .001 || stands) now.fadeIn = now.fadeOut = 0;
            return one;
        }
        private static double Alpha(EffectLayer l, double t)
        {
            using var s = new EffectSwarm(l.Small()); var all = new List<EffectSwarm> { s }; EffectSwarm.Bind(all); s.field->count = l.particleCount; s.field->seed = l.seed; s.field->strength = l.strength; EffectMath.Birth(s.field, 0, s.field->births);
            EffectParticle p; EffectMath.At(s.field, 0, t, &p); return p.alive != 0 ? p.alpha : 0;
        }
    }
}
