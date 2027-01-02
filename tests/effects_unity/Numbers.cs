// Counts effects by the player for Unity without Unity and writes the numbers down: numbers.mjs lays them against those of the Studio.
//   numbers CASES OUT — the numbers;   numbers --forms FRAMES OUT — shells, noise, ways between frames;   numbers --programs CASES PACKAGE [FOLDER] — the programs of the video card (Programs.cs);   numbers --refuse FILES — which broken files are taken
// In: a list of cases from numbers.mjs. Out: for every cloud at every moment — how many live, their numbers for the video card, points and faces of the lines.
using System;
using System.Collections.Generic;
using System.IO;
using BuildBible.Effects;
using BuildBible.Effects.Editor;

internal static unsafe class Numbers
{
    private static int Main(string[] args)
    {
        if (args[0] == "--programs") return Programs.Check((List<object>)EffectReader.Json(File.ReadAllText(args[1])), args[2], args.Length > 3 ? args[3] : null) > 0 ? 1 : 0;
        if (args[0] == "--forms") return Forms(args[1], args[2]);
        if (args[0] == "--refuse")
        {   // files the Studio would not have written: how many have been taken all the same
            var taken = new List<string>(); foreach (string text in (List<object>)EffectReader.Json(File.ReadAllText(args[1]))) { try { EffectReader.Read(text); taken.Add("1"); } catch (InvalidDataException) { taken.Add("0"); } }
            Console.WriteLine("[" + string.Join(",", taken) + "]"); return 0;
        }
        var cases = (List<object>)EffectReader.Json(File.ReadAllText(args[0])); using var to = new BinaryWriter(new BufferedStream(File.Create(args[1])));
        foreach (Dictionary<string, object> one in cases)
        {
            var file = EffectReader.Read((string)one["effect"]); var times = (List<object>)one["times"]; var facing = (List<object>)one["facing"];
            double x = (double)facing[0], y = (double)facing[1], z = (double)facing[2], w = (double)facing[3]; double* back = stackalloc double[3] { 2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y) };
            var swarms = new List<EffectSwarm>(); foreach (var layer in file.clouds) swarms.Add(new EffectSwarm(layer));
            EffectSwarm.Bind(swarms); EffectSwarm.Births(swarms, 0, 1); var lines = new EffectLines();
            foreach (double t in times) { Whole(to, file, t); foreach (var s in swarms)
            {
                EffectField* f = s.field; int n = f->count, stride = (f->tailParts + 1) * 3; s.layer.At(t, out double seen, out double scale);
                fixed (EffectParticle* list = new EffectParticle[n]) fixed (int* living = new int[n], order = new int[n], spare = new int[n]) fixed (double* deep = new double[n], ways = new double[Math.Max(1, n * stride)])
                {
                    for (int i = 0; i < n; i++) EffectMath.At(f, i, t, list + i);
                    int alive = EffectMath.Living(list, n, living); Carried(to, s, list, living, alive, t, seen);
                    if (n > 2000) { int apart = (n + 1999) / 2000, left = 0; for (int i = 0; i < alive; i++) if (living[i] % apart == 0) living[left++] = living[i]; alive = left; }   // a page without a video card shows so many of a crowd
                    for (int i = 0; i < alive; i++) order[i] = living[i];
                    if (!s.layer.additive) EffectMath.Sort(list, order, alive, back, deep, spare);
                    to.Write(alive); to.Write((float)f->lift); EffectInstance at;
                    for (int i = 0; i < alive; i++) { EffectMath.Write(f, t, seen, scale, list + order[i], &at); for (int k = 0; k < sizeof(EffectInstance) / 4; k++) to.Write(((float*)&at)[k]); }
                    lines.Clear();
                    if (f->tail != 0) { for (int i = 0; i < alive; i++) EffectMath.WayBack(f, living[i], t, ways + living[i] * stride); lines.Tails(f, list, living, alive, scale, seen, ways, stride, back); Put(to, lines); }
                    if (f->bolt != 0) { lines.Clear(); lines.Lightnings(f, list, living, alive, t, seen, back); Put(to, lines); }
                    if (f->web != 0) { lines.Clear(); lines.Threads(f, list, living, alive, seen, back); Put(to, lines); }
                }
            } }
            foreach (var s in swarms) s.Dispose();
        }
        return 0;
    }
    /// <summary>How the keys carry the whole cloud and what it shines round itself.</summary>
    private static void Carried(BinaryWriter to, EffectSwarm s, EffectParticle* list, int* living, int alive, double t, double seen)
    {
        EffectMath.SwayAt(s.field, t, out var w); foreach (double v in new[] { w.x, w.y, w.z, w.turn, w.wide, w.tall, w.deep }) to.Write((float)v);
        var struck = new List<(double, double, double)>(); if (s.field->bolt != 0) EffectLines.Struck(s.field, list, living, alive, t, struck);
        bool lit = EffectLamps.Together(s.field, list, living, alive, seen, struck, out var l); to.Write(lit ? 1 : 0); foreach (double v in new[] { l.x, l.y, l.z, l.power, l.reach, l.colour.r, l.colour.g, l.colour.b }) to.Write((float)v);
    }
    /// <summary>How an effect is carried by keys of its own.</summary>
    private static void Whole(BinaryWriter to, EffectFile file, double t)
    {
        var w = EffectKeys.Whole(file.keys, t, file.pivotX, file.pivotY, out double seen); foreach (double v in new[] { w.x, w.y, w.z, w.turn, w.wide, w.tall, w.deep, seen }) to.Write((float)v);
    }
    /// <summary>The shells, the block of noise and the ways between frames: IN — grey frames of 64 by 64, eight numbers of a point after another.</summary>
    private static int Forms(string frames, string path)
    {
        using var to = new BinaryWriter(new BufferedStream(File.Create(path))); void All(float[] list) { foreach (float v in list) to.Write(v); }
        foreach (string name in new[] { "tube", "funnel", "dome", "globe", "ground", "crescent", "helix", "surge", "hoop" }) foreach (var (across, along) in new[] { (64, 20), (96, 56) })
        { var f = EffectForms.Shell(name, across, along); All(f.points); All(f.normals); All(f.uv); foreach (int v in f.faces) to.Write((float)v); }
        All(EffectNoise.Block());
        var bytes = File.ReadAllBytes(frames); int one = EffectMotion.Side * EffectMotion.Side; var list = new float[bytes.Length / 4 / one][]; for (int i = 0; i < list.Length; i++) { list[i] = new float[one]; Buffer.BlockCopy(bytes, i * one * 4, list[i], 0, one * 4); }
        All(EffectMotion.Of(list, 3, 2)); return 0;
    }
    private static void Put(BinaryWriter to, EffectLines lines)
    {
        to.Write(lines.pointCount); to.Write(lines.faceCount);
        for (int i = 0; i < lines.pointCount; i++) { var p = lines.points[i]; foreach (float v in new[] { p.x, p.y, p.z, p.r, p.g, p.b, p.a, p.across, p.heat }) to.Write(v); }
        for (int i = 0; i < lines.faceCount; i++) to.Write(lines.faces[i]);
    }
}
