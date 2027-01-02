using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace BuildBible.Effects.Editor
{
    /// <summary>What stands in a file of an effect and is needed to play it.</summary>
    public sealed class EffectFile
    {
        public string schema = "", name = "";
        public double duration = 1, lightPower, lightReach = .6, pivotX, pivotY;
        /// <summary>It goes round without a jerk: the layers are those of a round together with what is left of the one before (EffectLoop).</summary>
        public bool loop;
        /// <summary>How the whole effect moves.</summary>
        public EffectKey[] keys = Array.Empty<EffectKey>();
        /// <summary>The layers of particles; the others are played by whoever knew them before.</summary>
        public readonly List<EffectLayer> clouds = new List<EffectLayer>();
        /// <summary>Kinds of layers that are not particles, by the names of the layers.</summary>
        public readonly Dictionary<string, string> others = new Dictionary<string, string>();
        /// <summary>The version of the format: the number after the point.</summary>
        public int Version => int.TryParse(schema.Substring(schema.LastIndexOf('.') + 1), out int v) ? v : 0;
    }

    /// <summary>Reads the file as the Studio writes it. What is not given is the usual value of the format.</summary>
    public static class EffectReader
    {
        public static EffectFile Read(string json)
        {
            if (!(new Words(json).Whole() is Dictionary<string, object> file)) throw new InvalidDataException("This is not a file of an effect.");
            var out_ = new EffectFile { schema = Text(file, "schema", ""), name = Text(file, "name", ""), duration = Number(file, "duration", 1) };
            if (file.TryGetValue("stage", out var s) && s is Dictionary<string, object> stage && stage.TryGetValue("light", out var i) && i is Dictionary<string, object> light) { out_.lightPower = Number(light, "power", .6); out_.lightReach = Number(light, "reach", .6); }
            EffectCheck.Duration(out_.duration); out_.loop = Flag(file, "loop", false); out_.keys = Keys(file, "The effect");
            if (file.TryGetValue("unity", out var u) && u is Dictionary<string, object> unity && unity.TryGetValue("pivot", out var v) && v is Dictionary<string, object> pivot) { out_.pivotX = Number(pivot, "x", 0); out_.pivotY = Number(pivot, "y", 0); }
            if (!(file.TryGetValue("layers", out var list) && list is List<object> layers)) throw new InvalidDataException("The effect has no layers.");
            foreach (var one in layers)
            {
                var l = one as Dictionary<string, object> ?? throw new InvalidDataException("A layer is not a set of values."); string mode = Text(l, "renderMode", "billboard");
                if (mode == "burst3d" || mode == "mesh3d") { EffectCheck.Layer(l, out_.duration); out_.clouds.Add(Layer(l, mode == "mesh3d", out_.duration, out_.clouds.Count + out_.others.Count, out_.lightPower > 0)); } else out_.others[Text(l, "id", "")] = mode;
            }
            EffectCheck.Births(out_.clouds);
            if (out_.loop) { var round = EffectLoop.Of(out_.clouds, out_.duration); out_.clouds.Clear(); out_.clouds.AddRange(round); }
            return out_;
        }

        private static readonly string[] Channels = Array.ConvertAll(Enum.GetNames(typeof(EffectChannel)), n => n.ToLowerInvariant()), Eases = Array.ConvertAll(Enum.GetNames(typeof(EffectEase)), n => n.ToLowerInvariant());
        /// <summary>The keys of a layer or of the whole effect, by their seconds.</summary>
        public static EffectKey[] Keys(Dictionary<string, object> owner, string called)
        {
            if (!owner.TryGetValue("keys", out var said)) return Array.Empty<EffectKey>();
            var all = EffectCheck.Keys(said, called); all.Sort((a, b) => Number(a, "at", 0).CompareTo(Number(b, "at", 0))); var keys = new List<EffectKey>();
            foreach (var k in all) for (int c = 0; c < Channels.Length; c++) if (k.TryGetValue(Channels[c], out var v)) keys.Add(new EffectKey { channel = c, ease = Array.IndexOf(Eases, Text(k, "ease", "smooth")), at = Number(k, "at", 0), value = (double)v });
            return keys.ToArray();
        }

        private static EffectLayer Layer(Dictionary<string, object> l, bool solid, double duration, int order, bool lit)
        {
            double N(string key, double usual) => Number(l, key, usual);
            var r = new EffectLayer
            {
                id = Text(l, "id", ""), name = Text(l, "name", ""), asset = solid ? "" : Text(l, "asset", "").Replace('\\', '/'), visible = Flag(l, "visible", true), additive = Text(l, "blend", "normal") == "additive", square = Text(l, "aspectMode", "native") == "square", solid = solid, lit = lit,
                form = solid ? Text(l, "meshShape", "chip") : Text(l, "burstShape", "soft"), easing = Text(l, "easing", "linear"), trailPath = Text(l, "trailPath", "arc"), tint = Text(l, "tint", "#ffffff"),
                start = N("start", 0), end = N("end", duration), z = N("z", order), xStart = N("xStart", N("x", 0)), xEnd = N("xEnd", N("x", 0)), yStart = N("yStart", N("y", 0)), yEnd = N("yEnd", N("y", 0)), scaleStart = N("scaleStart", 1), scaleEnd = N("scaleEnd", 1), rotationStart = N("rotationStart", 0),
                opacityStart = N("opacityStart", 1), opacityEnd = N("opacityEnd", 1), fadeIn = N("fadeIn", 0), fadeOut = N("fadeOut", 0), tiltX = N("tiltX", 0), tiltY = N("tiltY", 0), particleLife = N("particleLife", .8), emissionDuration = N("emissionDuration", 0), emitterRadius = N("emitterRadius", .05),
                particleSpeed = N("particleSpeed", 2), particleSpread = N("particleSpread", 65), gravity = N("gravity", 5), drag = N("drag", .3), particleSize = N("particleSize", .15), sizeEnd = N("sizeEnd", .04), spin = N("spin", 180), strength = N("strength", 1), trailCurve = N("trailCurve", 1),
                particleCount = (int)N("particleCount", 24), seed = (int)N("seed", 1), keys = Keys(l, "Layer «" + Text(l, "name", "") + "»"), blow = N("blow", 0),
            };
            r.from = r.start; r.runs = r.end; r.behind = r.keys.Length > 0 && Flag(l, "behind", false); r.hold = r.behind ? N("hold", 0) : 0;
            if (l.TryGetValue("swell", out var w) && w is Dictionary<string, object> swell) { r.swell = Number(swell, "by", 1); r.swellX = Number(swell, "x", 0); r.swellY = Number(swell, "y", 0); }
            if (!l.TryGetValue("flow", out var g) || !(g is Dictionary<string, object> flow)) return r;
            var nodes = new List<EffectNode>();
            foreach (var one in flow.TryGetValue("nodes", out var all) && all is List<object> list ? list : new List<object>())
            {
                var n = (Dictionary<string, object>)one; var node = new EffectNode { id = Text(n, "id", ""), type = Text(n, "type", ""), from = Text(n, "from", ""), drive = Text(n, "drive", "one"), enabled = Flag(n, "enabled", true) };
                var numberKeys = new List<string>(); var numbers = new List<double>(); var wordKeys = new List<string>(); var words = new List<string>();
                if (n.TryGetValue("params", out var p) && p is Dictionary<string, object> values) foreach (var pair in values) { if (pair.Value is double v) { numberKeys.Add(pair.Key); numbers.Add(v); } else if (pair.Value is string said) { wordKeys.Add(pair.Key); words.Add(said); } }
                node.numberKeys = numberKeys.ToArray(); node.numbers = numbers.ToArray(); node.wordKeys = wordKeys.ToArray(); node.words = words.ToArray(); nodes.Add(node);
            }
            r.nodes = nodes.ToArray(); r.output = Text(flow, "output", "source"); return r;
        }

        public static double Number(Dictionary<string, object> o, string key, double usual) => o.TryGetValue(key, out var v) && v is double n ? n : usual;
        public static string Text(Dictionary<string, object> o, string key, string usual) => o.TryGetValue(key, out var v) && v is string s ? s : usual;
        public static bool Flag(Dictionary<string, object> o, string key, bool usual) => o.TryGetValue(key, out var v) && v is bool b ? b : usual;
        /// <summary>JSON as dictionaries, lists, double numbers, words and yes or no.</summary>
        public static object Json(string text) => new Words(text).Whole();

        private sealed class Words
        {
            private readonly string s; private int i;
            public Words(string text) { s = text; if (s.Length > 0 && s[0] == '\ufeff') i = 1; }
            public object Whole() { var v = Value(0); Skip(); if (i != s.Length) throw Wrong(); return v; }
            private Exception Wrong() => new InvalidDataException("The file is broken at the sign " + i + ".");
            private void Skip() { while (i < s.Length && char.IsWhiteSpace(s[i])) i++; }
            private char Next() { Skip(); return i < s.Length ? s[i] : throw Wrong(); }
            private object Value(int deep)
            {
                if (deep > 64) throw Wrong();
                char c = Next();
                if (c == '{')
                {
                    var o = new Dictionary<string, object>(); i++; if (Next() == '}') { i++; return o; }
                    while (true) { if (Next() != '"') throw Wrong(); string key = Word(); if (Next() != ':') throw Wrong(); i++; o[key] = Value(deep + 1); c = Next(); i++; if (c == '}') return o; if (c != ',') throw Wrong(); }
                }
                if (c == '[')
                {
                    var l = new List<object>(); i++; if (Next() == ']') { i++; return l; }
                    while (true) { l.Add(Value(deep + 1)); c = Next(); i++; if (c == ']') return l; if (c != ',') throw Wrong(); }
                }
                if (c == '"') return Word();
                foreach (var (word, value) in new (string, object)[] { ("true", true), ("false", false), ("null", null) }) if (string.CompareOrdinal(s, i, word, 0, word.Length) == 0) { i += word.Length; return value; }
                int from = i; while (i < s.Length && "+-.eE0123456789".IndexOf(s[i]) >= 0) i++;
                return double.TryParse(s.Substring(from, i - from), NumberStyles.Float, CultureInfo.InvariantCulture, out double n) ? n : throw Wrong();
            }
            private string Word()
            {
                var b = new StringBuilder(); i++;
                while (i < s.Length && s[i] != '"')
                {
                    if (s[i] != '\\') { b.Append(s[i++]); continue; }
                    if (i + 1 >= s.Length) throw Wrong();
                    char c = s[i + 1]; i += 2;
                    if (c == 'u') { if (i + 4 > s.Length || !int.TryParse(s.Substring(i, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out int u)) throw Wrong(); b.Append((char)u); i += 4; }
                    else b.Append(c == 'n' ? '\n' : c == 't' ? '\t' : c == 'r' ? '\r' : c == 'b' ? '\b' : c == 'f' ? '\f' : c);
                }
                if (i >= s.Length) throw Wrong();
                i++; return b.ToString();
            }
        }
    }
}
