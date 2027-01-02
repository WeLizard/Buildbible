using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace BuildBible.Effects.Editor
{
    /// <summary>A program of the video card for one look of particles and the values of nodes it asks for.</summary>
    public sealed class EffectProgram
    {
        /// <summary>The name of the shader and of its file; the same program has the same name in every effect.</summary>
        public string name, text;
        public bool block, sheet;
        public readonly List<Value> values = new List<Value>();
        public struct Value { public string name, key; public int node; public bool colour; }
    }

    /// <summary>Puts programs together out of the pieces the Studio draws with (Generated/EffectPrograms.json, made by tools/effects_unity.mjs).</summary>
    public sealed class EffectPrograms
    {
        private sealed class Node { public bool keeps, block; public string moves, works, sheet; public List<(string key, bool colour)> values = new List<(string, bool)>(); }
        private sealed class Look { public string code; public bool block, inked; }
        private readonly Dictionary<string, Node> nodes = new Dictionary<string, Node>();
        private readonly Dictionary<string, Look> looks = new Dictionary<string, Look>();
        private readonly string[] main, outline; private readonly string last; private readonly Dictionary<string, object> bend;

        public EffectPrograms(string json)
        {
            var all = (Dictionary<string, object>)EffectReader.Json(json);
            string S(object o, string key) => EffectReader.Text((Dictionary<string, object>)o, key, ""); bool B(object o, string key) => EffectReader.Flag((Dictionary<string, object>)o, key, false);
            main = ((List<object>)all["main"]).Cast<string>().ToArray(); outline = ((List<object>)all["outline"]).Cast<string>().ToArray(); last = (string)all["last"]; bend = (Dictionary<string, object>)all["bend"];
            foreach (var l in (List<object>)all["looks"]) looks[S(l, "name")] = new Look { code = S(l, "code"), block = B(l, "block"), inked = B(l, "inked") };
            foreach (var n in (List<object>)all["nodes"])
            {
                var node = new Node { keeps = B(n, "keeps"), block = B(n, "block"), moves = S(n, "moves"), works = S(n, "works"), sheet = S(n, "sheet") };
                foreach (var v in (List<object>)((Dictionary<string, object>)n)["values"]) node.values.Add((S(v, "key"), B(v, "colour")));
                nodes[S(n, "key")] = node;
            }
        }

        /// <summary>Has the look an edge to be outlined: light and smoke have none.</summary>
        public bool Inked(string look) => looks.TryGetValue(look, out var l) && l.inked;
        /// <summary>A heap of puffs stands out of its shell: it needs a finer net.</summary>
        public static bool Relief(List<EffectNode> paint) => paint.Exists(n => n.type == "stream" && n.Number("relief") != 0);

        private static string KeyOf(EffectNode n)
        {
            string kind = n.Word("kind"); if (kind.Length == 0) kind = n.Word("form"); if (kind.Length == 0) kind = n.Word("take");
            return n.type + kind + (n.Number("relief") != 0 ? "~" : "");
        }

        /// <summary>``look`` — what EffectSwarm.LookOf says or ``halo``; ``paint`` — the nodes of the picture; ``round`` — the shell is a dome or a globe; ``lit`` — drawn for the light of the camera; ``lamps`` — the effect lights its bodies itself; ``firm`` — a body that has sides of its own and not a puff.</summary>
        public EffectProgram Make(string look, List<EffectNode> paint, bool outlined, bool round, bool lit, bool lamps = false, bool firm = false)
        {
            bool halo = look == "halo"; if (!looks.TryGetValue(look, out var l)) throw new InvalidOperationException("This player does not know the look «" + look + "».");
            var made = new EffectProgram(); var kept = new List<string>(); string moves = "", works = "", sheet = "", declared = "", properties = ""; int relief = -1; bool stream = false;
            for (int i = 0; i < paint.Count; i++)
            {
                if (halo && paint[i].type != "tinge") continue;   // the haze around a body is dyed as the body is, and that is all
                string key = KeyOf(paint[i]); if (!nodes.TryGetValue(key, out var n)) throw new InvalidOperationException("This player does not know the node «" + key + "».");
                string own = i.ToString(), by = i < 12 ? "more" + i / 4 + "." + "xyzw"[i % 4] : "1.0"; string Mine(string s) => s.Replace("p0_", "p" + own + "_").Replace("more0.x", by).Replace("at_0", "at_" + own);
                foreach (var (name, colour) in n.values)
                {
                    string called = "p" + own + "_" + name; made.values.Add(new EffectProgram.Value { name = called, key = name, node = i, colour = colour });
                    declared += (colour ? "float3 " : "float ") + called + "; "; properties += "        [HideInInspector] " + called + (colour ? " (\"\", Vector) = (1,1,1,1)\n" : " (\"\", Float) = 0\n");
                }
                if (n.keeps) { kept.Add("at_" + own); moves = "at_" + own + " = at;\n  " + moves; }
                if (n.moves.Length > 0) moves = Mine(n.moves) + "\n  " + moves;
                if (n.works.Length > 0) works += Mine(n.works) + "\n  ";
                if (n.sheet.Length > 0) sheet = Mine(n.sheet);
                stream |= n.block; if (relief < 0 && key.EndsWith("~", StringComparison.Ordinal)) relief = i;
            }
            if (kept.Count > 0) moves = "float2 " + string.Join(", ", kept) + "; " + moves;
            bool picture = look == "picture"; var part = outlined ? outline : main;
            string body = part[0] + moves + part[1] + (picture && sheet.Length > 0 ? sheet + " body *= tint.rgb;" : l.code) + part[2] + (picture ? last : "") + part[3] + (outlined ? "" : works + part[4]);
            made.block = l.block || stream; made.sheet = picture && sheet.Length > 0;
            string defines = (lit ? "            #define EFFECT_LIT\n" : "") + (lamps && !halo && !outlined ? "            #define EFFECT_LAMPS\n" + (firm ? "            #define FIRM\n" : "") : "") + (halo ? "            #define EFFECT_HALO\n" : "") + (made.block ? "            #define EFFECT_BLOCK\n" : "") + (picture ? "            #define EFFECT_SHEET\n" : "") + (stream ? "            #define ROUND " + (round ? 1 : 0) + "\n" : "")
                + (look == "shell" && relief >= 0 ? "            #define RELIEF p" + relief + "_relief\n            #define RELIEF_SCALE p" + relief + "_scale\n            #define RELIEF_FLOW p" + relief + "_flow\n" : "");
            string inside = defines + "            " + declared + "\n            #include \"Packages/com.buildbible.effects/Shaders/EffectCloud.hlsl\"\n            float4 EffectPaint()\n            {" + body + "\n            }\n            float4 EffectFragment(EffectSpot i) : SV_Target { EffectTake(i); return " + (lit ? "EffectPaint()" : "Laid(EffectPaint())") + "; }\n";
            return Whole(made, look, inside, properties, look + (outlined ? ", its outline" : "") + (lit ? ", for the light of the camera" : "") + string.Concat(paint.Where(n => !halo || n.type == "tinge").Select(n => " · " + KeyOf(n))), lit ? "EffectLight" : "UniversalForward", "[_Src] [_Dst], [_SrcAlpha] [_DstAlpha]");
        }

        /// <summary>The program of the air a layer bends: how far aside every point of the picture is taken. ``lies`` — the squares lie as the layer says and do not turn to the viewer.</summary>
        public EffectProgram Air(List<EffectNode> paint, bool lies)
        {
            int i = paint.FindLastIndex(n => n.type == "bend"); string kind = paint[i].Word("kind"); if (!bend.TryGetValue(kind, out var code)) throw new InvalidOperationException("This player does not know how to bend the air: «" + kind + "».");
            var made = new EffectProgram(); string properties = "        [HideInInspector] bendPower (\"\", Float) = 1\n        [HideInInspector] bendScale (\"\", Float) = 1\n        [HideInInspector] bendFlow (\"\", Float) = 1\n";
            string inside = "            #define EFFECT_BEND\n" + (lies ? "            #define EFFECT_LIES\n" : "") + "            float bendPower, bendScale, bendFlow;\n            #include \"Packages/com.buildbible.effects/Shaders/EffectCloud.hlsl\"\n            float4 EffectPaint()\n            {\n  "
                + ((string)code).Replace("STRENGTH", i < 12 ? "more" + i / 4 + "." + "xyzw"[i % 4] : "1.0") + "\n            }\n            float4 EffectFragment(EffectSpot i) : SV_Target { EffectTake(i); return EffectPaint(); }\n";
            return Whole(made, "air", inside, properties, "the air it bends, " + kind, "EffectAir", "One One");
        }

        private static EffectProgram Whole(EffectProgram made, string look, string inside, string properties, string said, string mode, string blend)
        {
            made.name = look + "_" + Short(inside + properties);
            made.text = @"// Put together when an effect was taken in: " + said + @"
// Do not edit: the pieces come from the Studio (com.buildbible.effects/Editor/Generated).
Shader ""BuildBible/Effects/Made/" + made.name + @"""
{
    Properties
    {
        [HideInInspector] [NoScaleOffset] _Map ("""", 2D) = ""white"" {}
        [HideInInspector] [NoScaleOffset] _Motion ("""", 2D) = ""black"" {}
        [HideInInspector] [NoScaleOffset] _Block ("""", 3D) = """" {}
        [HideInInspector] grow ("""", Float) = 0
        [HideInInspector] grain ("""", Float) = 2.4
        [HideInInspector] soft ("""", Float) = 0.12
        [HideInInspector] ink ("""", Float) = 0
        [HideInInspector] shadeBy ("""", Float) = 0.3
        [HideInInspector] inkColour ("""", Vector) = (0,0,0,1)
" + properties + @"        [HideInInspector] _Cull ("""", Float) = 0
        [HideInInspector] _ZWrite ("""", Float) = 0
        [HideInInspector] _Src ("""", Float) = 5
        [HideInInspector] _Dst ("""", Float) = 10
        [HideInInspector] _SrcAlpha ("""", Float) = 1
        [HideInInspector] _DstAlpha ("""", Float) = 10
    }
    SubShader
    {
        Tags { ""RenderPipeline"" = ""UniversalPipeline"" ""Queue"" = ""Transparent"" ""RenderType"" = ""Transparent"" ""IgnoreProjector"" = ""True"" }
        Pass
        {
            Tags { ""LightMode"" = """ + mode + @""" }
            Cull [_Cull] ZWrite [_ZWrite] Blend " + blend + @"
            HLSLPROGRAM
            #pragma target 4.5
            #pragma vertex EffectVertex
            #pragma fragment EffectFragment
" + inside + @"            ENDHLSL
        }
    }
}
";
            made.text = made.text.Replace("\r\n", "\n"); return made;
        }

        private static string Short(string text) { using var sha = SHA256.Create(); return BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(text.Replace("\r\n", "\n"))), 0, 6).Replace("-", "").ToLowerInvariant(); }

        /// <summary>All the programs of a layer: which drawing of it takes which. ``lamps`` — some layer of the effect lights what is round it.</summary>
        public Dictionary<string, EffectProgram> For(EffectLayer layer, List<EffectNode> path, bool lamps = false)
        {
            string look = EffectSwarm.LookOf(layer); var paint = EffectSwarm.PaintOf(path); bool round = layer.form == "dome" || layer.form == "globe"; var glow = path.FindLast(n => n.type == "glow");
            var all = new Dictionary<string, EffectProgram>(); var air = path.FindLast(n => n.type == "bend"); bool lies = path.Exists(n => n.type == "flat"); if (air != null) { all["air"] = Air(paint, lies); if (air.Number("body") <= 0) return all; }   // what only bends the air is not drawn itself
            all["main"] = Make(look, paint, false, round, layer.lit, lamps && !layer.additive, (layer.solid && look != "mist") || lies);
            if (Inked(look) && path.Exists(n => n.type == "ink")) all["outline"] = Make(look, paint, true, round, layer.lit);
            if (glow != null && glow.Number("halo") > 0) all["halo"] = Make("halo", paint, false, round, layer.lit);
            return all;
        }
    }
}
