// Puts together the programs of the video card for all the cases and, where Windows has its compiler, compiles them: an error is seen here and not in a game.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using BuildBible.Effects;
using BuildBible.Effects.Editor;

internal static unsafe class Programs
{
    [DllImport("d3dcompiler_47.dll")] private static extern int D3DCompile(byte[] text, IntPtr size, string name, IntPtr defines, IntPtr include, string entry, string target, uint flags, uint more, out IntPtr code, out IntPtr errors);
    private delegate IntPtr PointerOf(IntPtr blob); private delegate uint Release(IntPtr blob);
    private static string Words(IntPtr blob) { if (blob == IntPtr.Zero) return ""; var table = *(IntPtr**)blob; return Marshal.PtrToStringAnsi(Marshal.GetDelegateForFunctionPointer<PointerOf>(table[3])(blob)) ?? ""; }

    // What the shader library of the engine gives to these programs.
    private const string LIBRARY = @"
#define TEXTURE2D(n) Texture2D n
#define TEXTURE3D(n) Texture3D n
#define SAMPLER(n) SamplerState n
#define SAMPLE_TEXTURE2D(t,s,p) t.Sample(s,p)
#define SAMPLE_TEXTURE3D_LOD(t,s,p,l) t.SampleLevel(s,p,l)
float4x4 UNITY_MATRIX_M, UNITY_MATRIX_V, UNITY_MATRIX_VP, UNITY_MATRIX_I_V, UNITY_MATRIX_P, UNITY_MATRIX_I_M;
";
    internal static int Check(List<object> cases, string package, string to)
    {
        var programs = new EffectPrograms(File.ReadAllText(package + "/Editor/Generated/EffectPrograms.json")); var all = new Dictionary<string, EffectProgram>();
        foreach (Dictionary<string, object> one in cases) foreach (var layer in EffectReader.Read((string)one["effect"]).clouds)
        { using var swarm = new EffectSwarm(layer); foreach (bool lit in new[] { true, false }) { layer.lit = lit; foreach (bool lamps in new[] { true, false }) foreach (var p in programs.For(layer, swarm.path, lamps).Values) all[p.name] = p; } }
        string Whole(string text) => Regex.Replace(text, "#include \"Packages/([^\"]+)\"", m => m.Groups[1].Value.StartsWith("com.buildbible.effects/") ? Whole(File.ReadAllText(package + m.Groups[1].Value.Substring("com.buildbible.effects".Length))) : LIBRARY);
        var wrong = new List<string>();
        void Compile(string name, string text, string entry, string target)
        {
            var bytes = Encoding.ASCII.GetBytes(text); int result = D3DCompile(bytes, (IntPtr)bytes.Length, name, IntPtr.Zero, IntPtr.Zero, entry, target, 0, 0, out var _, out var errors);
            string said = Words(errors); if (result < 0) lock (wrong) wrong.Add(name + " " + entry + ": " + said);
        }
        if (to != null) { Directory.CreateDirectory(to); foreach (var p in all.Values) File.WriteAllText(to + "/" + p.name + ".shader", p.text); }
        if (OperatingSystem.IsWindows())
            Parallel.ForEach(all.Values, p => { string inside = p.text.Substring(p.text.IndexOf("HLSLPROGRAM") + 11); inside = Whole(Regex.Replace(inside.Substring(0, inside.IndexOf("ENDHLSL")), @"#pragma[^\n]*", "")); Compile(p.name, inside, "EffectVertex", "vs_5_0"); Compile(p.name, inside, "EffectFragment", "ps_5_0"); });
        Console.WriteLine("{\"programs\":" + all.Count + ",\"compiled\":" + (OperatingSystem.IsWindows() ? "true" : "false") + "}"); foreach (var w in wrong.Take(20)) Console.Error.WriteLine(w);
        return wrong.Count;
    }
}
