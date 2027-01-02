using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;

namespace BuildBible.Effects.Editor
{
    /// <summary>
    /// Says no to a file the Studio would not have written: a graph that goes in a circle hangs the editor, a number out of its limits takes all the memory.
    /// The rules are those of effect.mjs and flow.mjs, the limits come from format.mjs (EffectLimits).
    /// </summary>
    internal static class EffectCheck
    {
        private static readonly Dictionary<string, object> Format = Set(EffectReader.Json(EffectLimits.Text)), Flow = Set(Format["flow"]), Params = Set(Flow["params"]), Numbers = Set(Format["numbers"]), Choices = Set(Format["choices"]), Limits = Set(Format["limits"]);
        private static readonly HashSet<string> Signals = new HashSet<string>(List(Flow["signals"]).Cast<string>()), Whole = new HashSet<string>(List(Format["whole"]).Cast<string>());
        private static readonly Regex Id = new Regex("^[a-zA-Z0-9_-]{1,64}$"), Tint = new Regex("^#[0-9a-fA-F]{6}$");

        private static Dictionary<string, object> Set(object o) => o as Dictionary<string, object> ?? throw new InvalidDataException("A set of values is expected.");
        private static List<object> List(object o) => o as List<object> ?? throw new InvalidDataException("A list is expected.");
        private static bool Finite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);
        private static void Need(bool ok, string layer, string words) { if (!ok) throw new InvalidDataException("Layer «" + layer + "»: " + words); }

        public static void Duration(double duration) { var span = List(Limits["duration"]); if (!Finite(duration) || duration < (double)span[0] || duration > (double)span[1]) throw new InvalidDataException("The length of the effect does not fit the format."); }

        /// <summary>Keys as the format allows them: each has its second, a known ease and says something within its limits.</summary>
        public static List<Dictionary<string, object>> Keys(object said, string called)
        {
            void Right(bool ok, string words) { if (!ok) throw new InvalidDataException(called + ": " + words); }
            var format = Set(Format["keys"]); var table = Set(format["layer"]); var eases = List(format["eases"]); var all = List(said).Select(Set).ToList(); Right(all.Count <= (double)format["most"], "too many keys."); var seconds = new HashSet<double>();
            foreach (var k in all)
            {
                Right(k.TryGetValue("at", out var at) && at is double second && second >= 0 && second <= (double)List(Limits["duration"])[1] && seconds.Add(second), "a key has no second of its own."); Right(!k.TryGetValue("ease", out var ease) || eases.Contains(ease), "the ease of a key is not known: " + ease); int told = 0;
                foreach (var pair in k) { if (pair.Key == "at" || pair.Key == "ease") continue; Right(table.TryGetValue(pair.Key, out var range), "a key tells what is not known: " + pair.Key); var r = List(range); Right(pair.Value is double v && v >= (double)r[4] && v <= (double)r[5], "«" + pair.Key + "» of a key does not fit the format."); told++; }
                Right(told > 0, "a key tells nothing.");
            }
            return all;
        }

        public static void Layer(Dictionary<string, object> l, double duration)
        {
            string called = EffectReader.Text(l, "name", EffectReader.Text(l, "id", ""));
            foreach (var pair in Numbers)
            {
                if (!l.TryGetValue(pair.Key, out var said)) continue;
                var range = List(pair.Value); Need(said is double v && Finite(v) && !(range[0] is double least && v < least) && !(range[1] is double most && v > most) && (!Whole.Contains(pair.Key) || v == Math.Floor(v)), called, "«" + pair.Key + "» does not fit the format.");
            }
            double start = EffectReader.Number(l, "start", 0), end = EffectReader.Number(l, "end", duration); Need(start < end && end <= duration, called, "it ends before it begins or after the effect.");
            foreach (var pair in Choices) if (l.TryGetValue(pair.Key, out var word)) Need(List(pair.Value).Contains(word), called, "«" + pair.Key + "» is not known: " + word);
            Need(!l.TryGetValue("tint", out var tint) || tint is string t && Tint.IsMatch(t), called, "the colour is not #RRGGBB.");
            Need(!l.TryGetValue("hold", out var hold) || hold is double h && h >= 0 && h <= 1, called, "«hold» does not fit the format."); Need(!l.TryGetValue("blow", out var blow) || blow is double b && Math.Abs(b) <= 400, called, "«blow» does not fit the format.");
            if (l.TryGetValue("swell", out var swell)) { var s = Set(swell); Need(s.TryGetValue("by", out var by) && by is double k && k >= 1 && k <= 1000 && s.TryGetValue("x", out var x) && x is double && s.TryGetValue("y", out var y) && y is double, called, "«swell» does not fit the format."); }
            if (!l.TryGetValue("flow", out var flow)) return;
            Graph(Set(flow), called); var nodes = List(Set(flow)["nodes"]).Select(Set).ToList(); string lined = (string)List(Format["without"]).FirstOrDefault(w => nodes.Exists(n => w.Equals(n["type"]) && EffectReader.Flag(n, "enabled", true)));
            Need(lined == null || EffectReader.Number(l, "particleCount", 24) <= (double)Format["lined"], called, "with the node «" + lined + "» it has too many particles.");
            Need(nodes.Count(n => EffectSwarm.IsPaint((string)n["type"])) <= EffectParticle.Paints, called, "more than " + EffectParticle.Paints + " nodes of the picture.");
        }

        private static void Graph(Dictionary<string, object> flow, string called)
        {
            var nodes = List(flow.TryGetValue("nodes", out var all) ? all : null).Select(Set).ToList(); Need(nodes.Count <= (double)Flow["limit"], called, "the graph has too many nodes.");
            var signal = new Dictionary<string, bool> { ["source"] = false, ["life"] = true, ["random"] = true, ["one"] = true }; var by = new Dictionary<string, Dictionary<string, object>>();
            foreach (var n in nodes)
            {
                string id = EffectReader.Text(n, "id", ""), type = EffectReader.Text(n, "type", ""); Need(Id.IsMatch(id) && id != "sink" && !signal.ContainsKey(id), called, "a node has no name of its own: " + id);
                Need(Params.ContainsKey(type), called, "the node «" + type + "» is not known."); signal[id] = Signals.Contains(type); by[id] = n;
                var fields = Set(Params[type]); var given = Set(n.TryGetValue("params", out var p) ? p : null);
                foreach (var field in fields)
                {
                    given.TryGetValue(field.Key, out var v); bool fits;
                    if (field.Value is List<object> range) fits = v is double d && d >= (double)range[range.Count > 3 ? 3 : 0] && d <= (double)range[range.Count > 3 ? 4 : 1];   // where a slider goes less far than the file may, the last two say how far
                    else if (field.Value is Dictionary<string, object> kind) fits = v is string && (!kind.TryGetValue("of", out var words) || List(words).Contains(v));
                    else fits = v is string colour && Tint.IsMatch(colour);
                    Need(fits, called, "«" + field.Key + "» of the node «" + type + "» does not fit the format.");
                }
            }
            bool Is(string id, bool wanted) => signal.TryGetValue(id, out bool what) && what == wanted;
            Need(Is(EffectReader.Text(flow, "output", ""), false), called, "the graph has no way out.");
            foreach (var n in nodes)
            {
                bool leads = Signals.Contains((string)n["type"]); string port = leads ? "drive" : "from"; Need(Is(EffectReader.Text(n, "drive", ""), true) && (leads || Is(EffectReader.Text(n, "from", ""), false)), called, "ports of different kinds are tied together.");
                int steps = 0; for (string id = (string)n["id"]; by.TryGetValue(id, out var at); id = EffectReader.Text(at, port, "")) Need(steps++ < by.Count, called, "the graph goes in a circle.");
            }
        }

        /// <summary>Particles born of another layer: it is there, and the way back makes no circle. All the particles together are not too many.</summary>
        public static void Births(List<EffectLayer> clouds)
        {
            if (clouds.Sum(l => l.particleCount) > (double)Limits["instances"]) throw new InvalidDataException("The effect has too many particles.");
            string Of(EffectLayer l) { var born = l.nodes.Where(n => n.type == "born").ToList(); Need(born.Count < 2, l.name, "its particles are born of two layers."); return born.Count == 0 ? "" : born[0].Word("layer"); }
            foreach (var l in clouds)
            {
                var at = l; int steps = 0;
                for (string id = Of(at); id.Length > 0; id = Of(at)) { at = clouds.Find(o => o.id == id); Need(at != null && ++steps < clouds.Count, l.name, "the layer its particles are born of is gone, or they are born in a circle."); }
            }
        }
    }
}
