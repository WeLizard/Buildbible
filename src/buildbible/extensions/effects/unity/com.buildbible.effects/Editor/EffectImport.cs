using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;

namespace BuildBible.Effects.Editor
{
    /// <summary>
    /// Makes an EffectAsset of a file of an effect: programs of the video card, materials, forms and ways between frames. What many effects share —
    /// the programs, the forms and the block of noise — lies once in the ``shared`` folder.
    /// </summary>
    public static class EffectImport
    {
        private const string Package = "Packages/com.buildbible.effects/";
        /// <summary>All the bodies of a layer are one mesh: so many points take about 80 MB. The heaviest effect of the shelves has 170 thousand.</summary>
        private const long MostPoints = 1500000;

        /// <summary>``path`` — where the asset is to lie, ``shared`` — the folder of what is common, ``picture`` — the texture for a picture as the file names it. Null — the effect has no particles.</summary>
        public static EffectAsset Take(EffectFile file, string path, string shared, Func<string, Texture2D> picture)
        {
            if (file.clouds.Count == 0) { AssetDatabase.DeleteAsset(path); return null; }
            var programs = new EffectPrograms(File.ReadAllText(Path.GetFullPath(Package + "Editor/Generated/EffectPrograms.json"))); var common = EffectCommon.At(shared); var made = new List<(EffectPart part, Dictionary<string, EffectProgram> by, List<EffectNode> path)>();
            var read = new List<(EffectLayer layer, List<EffectNode> path)>();
            foreach (var layer in file.clouds)
            {
                var map = layer.asset.Length > 0 ? picture(layer.asset) : null; if (layer.asset.Length > 0 && map == null) throw new InvalidDataException("Layer «" + layer.name + "» has no picture: " + layer.asset);
                layer.aspect = map == null ? 1 : map.width / (double)map.height; using var swarm = new EffectSwarm(layer); read.Add((layer, swarm.path));
            }
            bool lamps = read.Exists(r => r.path.Exists(n => n.type == "lamp")); foreach (var (layer, nodes) in read) made.Add((new EffectPart { layer = layer }, programs.For(layer, nodes, lamps), nodes));
            common.Programs(made.SelectMany(m => m.by.Values).ToList());   // all the files first: then the engine takes them in once

            // The effect as it was stays whole until everything for the new one is there.
            var fresh = new List<Object>(); var ways = new Dictionary<string, Texture2D>(); made = made.OrderBy(m => m.part.layer.z).ToList();
            try { foreach (var (part, by, nodes) in made) if (part.layer.of.Length > 0) Same(part, made.Find(m => m.part.layer.id == part.layer.of).part); else Dress(fresh, part, by, nodes, common, picture, ways); }
            catch { foreach (var one in fresh) Object.DestroyImmediate(one); throw; }
            var asset = AssetDatabase.LoadAssetAtPath<EffectAsset>(path); if (asset == null) { asset = ScriptableObject.CreateInstance<EffectAsset>(); AssetDatabase.CreateAsset(asset, path); }
            foreach (var old in AssetDatabase.LoadAllAssetsAtPath(path)) if (old != null && old != asset) Object.DestroyImmediate(old, true);
            foreach (var one in fresh) AssetDatabase.AddObjectToAsset(one, asset);
            asset.duration = (float)file.duration; asset.lightPower = (float)file.lightPower; asset.lightReach = (float)file.lightReach; asset.light = file.lightPower > 0 ? AssetDatabase.LoadAssetAtPath<Shader>(Package + "Shaders/EffectLight.shader") : null; asset.bend = made.Exists(m => m.part.air != null) ? AssetDatabase.LoadAssetAtPath<Shader>(Package + "Shaders/EffectAir.shader") : null; asset.loop = file.loop; asset.keys = file.keys; asset.pivotX = file.pivotX; asset.pivotY = file.pivotY; asset.parts.Clear(); asset.parts.AddRange(made.Select(m => m.part));
            EditorUtility.SetDirty(asset); AssetDatabase.SaveAssetIfDirty(asset); return asset;
        }

        /// <summary>What is left of the round before is drawn by the very same things as its layer.</summary>
        private static void Same(EffectPart to, EffectPart of) { to.form = of.form; to.outline = of.outline; to.halo = of.halo; to.tail = of.tail; to.bolt = of.bolt; to.web = of.web; to.far = of.far; to.main = of.main; to.air = of.air; to.drawn = of.drawn; }
        private static void Dress(List<Object> fresh, EffectPart part, Dictionary<string, EffectProgram> by, List<EffectNode> nodes, EffectCommon common, Func<string, Texture2D> picture, Dictionary<string, Texture2D> ways)
        {
            var l = part.layer; string look = EffectSwarm.LookOf(l); var paint = EffectSwarm.PaintOf(nodes); EffectNode Last(string type) => nodes.FindLast(n => n.type == type); EffectNode ink = Last("ink"), erode = Last("erode"), glow = Last("glow"), sheet = Last("sheet");
            bool shell = look == "shell", heaps = EffectPrograms.Relief(paint); part.form = common.Form(shell ? l.form : l.solid || look == "body" ? l.form : "square", shell, heaps);
            if ((long)part.form.vertexCount * l.particleCount > MostPoints) throw new InvalidDataException("Layer «" + l.name + "»: " + l.particleCount + " bodies of " + part.form.vertexCount + " points are too heavy for a game. Take fewer particles or a simpler body.");
            Texture2D map = l.asset.Length > 0 ? picture(l.asset) : null, way = null;
            if (map != null)
            {
                int columns = sheet == null ? 1 : Whole(sheet.Number("columns")), rows = sheet == null ? 1 : Whole(sheet.Number("rows")), count = sheet == null ? 1 : Math.Max(1, Math.Min(columns * rows, Whole(sheet.Number("count"))));
                string key = l.asset + "|" + columns + "|" + rows + "|" + count; bool flows = sheet != null && sheet.Word("take") != "own" && sheet.Number("smooth") > 0; var frames = EffectPictures.Frames(map, columns, rows, count, out part.drawn);
                if (flows && !ways.TryGetValue(key, out way)) { way = EffectPictures.Ways(frames, columns, rows); way.name = "Ways of " + Path.GetFileNameWithoutExtension(l.asset); fresh.Add(way); ways[key] = way; }
            }
            Material Made(string what, EffectProgram program, bool additive, CullMode cull)
            {
                var m = new Material(program == null ? common.Lines : common.Program(program)) { name = l.name + what, hideFlags = HideFlags.HideInHierarchy }; fresh.Add(m);
                m.SetFloat("_Src", (float)BlendMode.SrcAlpha); m.SetFloat("_Dst", (float)(additive ? BlendMode.One : BlendMode.OneMinusSrcAlpha)); m.SetFloat("_SrcAlpha", (float)(additive ? BlendMode.SrcAlpha : BlendMode.One)); m.SetFloat("_DstAlpha", (float)(additive ? BlendMode.One : BlendMode.OneMinusSrcAlpha));
                if (program == null) m.SetShaderPassEnabled("UniversalForward", !l.lit);
                else
                {
                    m.SetFloat("_Cull", (float)cull); m.SetFloat("grain", erode == null ? 2.4f : (float)erode.Number("grain")); m.SetFloat("soft", erode == null ? .12f : (float)erode.Number("soft")); m.SetFloat("shadeBy", ink == null ? .3f : (float)ink.Number("shade")); if (ink != null) m.SetVector("inkColour", Colour(ink.Word("color")));
                    foreach (var v in program.values) if (v.colour) m.SetVector(v.name, Colour(paint[v.node].Word(v.key))); else m.SetFloat(v.name, (float)paint[v.node].Number(v.key));
                    if (map != null && look == "picture" && what != " haze") m.SetTexture("_Map", map); if (way != null && program.sheet) m.SetTexture("_Motion", way); if (program.block) m.SetTexture("_Block", common.Block);
                }
                return m;
            }
            if (by.TryGetValue("air", out var air))
            {
                var bend = Last("bend"); part.air = new Material(common.Program(air)) { name = l.name + " air", hideFlags = HideFlags.HideInHierarchy }; fresh.Add(part.air); part.air.SetFloat("bendPower", (float)bend.Number("power")); part.air.SetFloat("bendScale", (float)bend.Number("scale")); part.air.SetFloat("bendFlow", (float)bend.Number("flow")); part.air.SetFloat("grow", (float)bend.Number("size"));
                if (!by.ContainsKey("main")) return;
            }
            if (by.TryGetValue("outline", out var edge)) { part.outline = Made(" outline", edge, false, l.solid ? CullMode.Front : CullMode.Off); part.outline.SetFloat("grow", (float)ink.Number("width") * 2); part.outline.SetFloat("ink", (float)ink.Number("width") * 2); }
            if (by.TryGetValue("halo", out var haze)) { part.halo = Made(" haze", haze, true, CullMode.Off); part.halo.SetFloat("grow", 1.6f + 5 * (float)glow.Number("halo")); }
            if (Last("tail") != null) part.tail = Made(" tails", null, l.additive, CullMode.Off);
            if (Last("bolt") != null) { part.bolt = Made(" lightnings", null, l.additive, CullMode.Off); part.bolt.SetFloat("_Bolt", 1); }
            if (Last("web") != null) part.web = Made(" threads", null, l.additive, CullMode.Off);
            if (shell) part.far = Made(" far wall", by["main"], l.additive, CullMode.Front);
            part.main = Made("", by["main"], l.additive, l.solid ? CullMode.Back : CullMode.Off);
            if (shell && heaps && !l.additive) { part.far.SetFloat("_ZWrite", 1); part.main.SetFloat("_ZWrite", 1); }   // heaps of smoke cut into each other as solid bodies do
        }
        private static int Whole(double v) => (int)Math.Floor(v + .5);
        private static Vector4 Colour(string hex) { var c = EffectSwarm.Colour(hex); return new Vector4((float)c.r, (float)c.g, (float)c.b, 1); }

        /// <summary>A picture of particles as the Studio reads it: of its full size, with smaller copies for the distance. True — the settings were changed.</summary>
        public static bool Picture(TextureImporter importer)
        {
            importer.GetSourceTextureWidthAndHeight(out int w, out int h); int size = Mathf.Clamp(Mathf.NextPowerOfTwo(Mathf.Max(w, h)), 32, 16384);
            if (importer.mipmapEnabled && importer.filterMode == FilterMode.Trilinear && importer.maxTextureSize == size && importer.textureCompression == TextureImporterCompression.CompressedHQ) return false;
            importer.mipmapEnabled = true; importer.filterMode = FilterMode.Trilinear; importer.wrapMode = TextureWrapMode.Clamp; importer.maxTextureSize = size; importer.npotScale = TextureImporterNPOTScale.None; importer.alphaIsTransparency = true; importer.sRGBTexture = true; importer.textureCompression = TextureImporterCompression.CompressedHQ; return true;
        }
    }

    /// <summary>What the effects of a game share: programs, forms, the block of noise.</summary>
    internal sealed class EffectCommon
    {
        private readonly string folder, path; private EffectShared asset;
        internal static EffectCommon At(string folder) => new EffectCommon(folder);
        private EffectCommon(string folder)
        {
            this.folder = folder; path = folder + "/EffectShared.asset"; Directory.CreateDirectory(folder + "/Programs"); asset = AssetDatabase.LoadAssetAtPath<EffectShared>(path);
            if (asset == null) { asset = ScriptableObject.CreateInstance<EffectShared>(); AssetDatabase.CreateAsset(asset, path); }
        }
        internal Shader Lines => AssetDatabase.LoadAssetAtPath<Shader>("Packages/com.buildbible.effects/Shaders/EffectLines.shader");

        private string PathOf(EffectProgram p) => folder + "/Programs/" + p.name + ".shader";
        internal void Programs(List<EffectProgram> all)
        {
            bool some = false; foreach (var p in all) if (!File.Exists(PathOf(p)) || File.ReadAllText(PathOf(p)) != p.text) { File.WriteAllText(PathOf(p), p.text); some = true; }
            if (some) AssetDatabase.Refresh();
            // A program that has not come out with the package as it was before is tried again: the pieces it takes from the package may be mended by now.
            foreach (var p in all) { var shader = AssetDatabase.LoadAssetAtPath<Shader>(PathOf(p)); if (shader == null || ShaderUtil.ShaderHasError(shader)) AssetDatabase.ImportAsset(PathOf(p), ImportAssetOptions.ForceUpdate); }
        }
        internal Shader Program(EffectProgram p) { var shader = AssetDatabase.LoadAssetAtPath<Shader>(PathOf(p)); if (shader == null || ShaderUtil.ShaderHasError(shader)) throw new InvalidOperationException("The program «" + p.name + "» was not taken in by the engine."); return shader; }

        private bool sure;   // the block of noise is the one of this package
        internal Texture3D Block
        {
            get
            {
                if (sure && asset.block != null) return asset.block;
                sure = true; var numbers = EffectNoise.Block(); var data = new ushort[numbers.Length]; for (int i = 0; i < data.Length; i++) data[i] = Mathf.FloatToHalf(numbers[i]);
                if (asset.block != null)
                {
                    if (!asset.block.GetPixelData<ushort>(0).SequenceEqual(data)) { asset.block.SetPixelData(data, 0); asset.block.Apply(false, false); EditorUtility.SetDirty(asset.block); Save(); }
                    return asset.block;
                }
                var t = new Texture3D(EffectNoise.Size, EffectNoise.Size, EffectNoise.Size, TextureFormat.RGBAHalf, false) { name = "Block of noise", wrapMode = TextureWrapMode.Repeat, filterMode = FilterMode.Bilinear }; t.SetPixelData(data, 0); t.Apply(false, false);
                AssetDatabase.AddObjectToAsset(t, asset); asset.block = t; Save(); return t;
            }
        }
        internal Mesh Form(string name, bool shell, bool fine)
        {
            string called = name + (fine && shell ? " fine" : ""); var mesh = asset.forms.Find(m => m != null && m.name == called);
            var form = shell ? fine ? EffectForms.Shell(name, 96, 56) : EffectForms.Shell(name, 64, 20) : EffectForms.Given(File.ReadAllText(Path.GetFullPath("Packages/com.buildbible.effects/Editor/Generated/EffectForms.json")), name); int n = form.points.Length / 3;
            Vector3 Three(float[] from, int i) => new Vector3(from[i * 3], from[i * 3 + 1], from[i * 3 + 2]);
            var points = Enumerable.Range(0, n).Select(i => Three(form.points, i)).ToArray(); var normals = Enumerable.Range(0, n).Select(i => Three(form.normals, i)).ToArray(); var uv = Enumerable.Range(0, n).Select(i => new Vector2(form.uv[i * 2], form.uv[i * 2 + 1])).ToArray();
            var colours = form.colours.Length == 0 ? Array.Empty<Color>() : Enumerable.Range(0, n).Select(i => new Color(form.colours[i * 4], form.colours[i * 4 + 1], form.colours[i * 4 + 2], form.colours[i * 4 + 3])).ToArray();
            for (int i = 0; i < form.faces.Length; i += 3) (form.faces[i + 1], form.faces[i + 2]) = (form.faces[i + 2], form.faces[i + 1]);   // the face of a body goes round the other way in this engine
            if (mesh != null && mesh.vertices.SequenceEqual(points) && mesh.normals.SequenceEqual(normals) && mesh.uv.SequenceEqual(uv) && mesh.colors.SequenceEqual(colours) && mesh.triangles.SequenceEqual(form.faces)) return mesh;
            bool old = mesh != null; if (old) mesh.Clear(); else mesh = new Mesh { name = called };   // a form of an older package is redrawn where it lies: effects hold on to it
            mesh.vertices = points; mesh.normals = normals; mesh.uv = uv; if (colours.Length > 0) mesh.colors = colours; mesh.triangles = form.faces; if (old) EditorUtility.SetDirty(mesh); else { AssetDatabase.AddObjectToAsset(mesh, asset); asset.forms.Add(mesh); } Save(); return mesh;
        }
        private void Save() { EditorUtility.SetDirty(asset); AssetDatabase.SaveAssetIfDirty(asset); }
    }

    /// <summary>What is read out of pictures when an effect is taken in.</summary>
    internal static class EffectPictures
    {
        /// <summary>The frames as small grey pictures, the upper line first; ``drawn`` — which share of a frame from its middle to the edge is drawn upon.</summary>
        internal static float[][] Frames(Texture2D map, int columns, int rows, int count, out float drawn)
        {
            const int side = EffectMotion.Side; var whole = new Texture2D(2, 2, TextureFormat.RGBA32, false); byte[] bytes = File.ReadAllBytes(AssetDatabase.GetAssetPath(map)); float most = 0;
            try
            {
                if (!whole.LoadImage(bytes)) throw new InvalidDataException("The picture cannot be read: " + map.name);
                int w = whole.width, h = whole.height; var all = whole.GetPixels32(); var frames = new float[count][]; var grey = new Vector2[w * h];   // how much light comes through a point, how dense it is
                for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { var c = all[(h - 1 - y) * w + x]; grey[y * w + x] = new Vector2((c.r + c.g + c.b) / 765f * c.a / 255f, c.a / 255f); }
                // A browser makes a picture smaller from its nearest larger half; where the spots of a drawing go depends on it.
                for (double more = Math.Min(w / (double)columns, h / (double)rows) / side; more >= 2 && w > 1 && h > 1; more /= 2) { grey = Half(grey, w, h, false); w >>= 1; grey = Half(grey, h, w, true); h >>= 1; }
                for (int i = 0; i < count; i++)
                {
                    var one = frames[i] = new float[side * side]; int ox = i % columns * side, oy = i / columns * side;
                    for (int y = 0; y < side; y++) for (int x = 0; x < side; x++)
                    {
                        float px = (ox + x + .5f) * w / (columns * side) - .5f, py = (oy + y + .5f) * h / (rows * side) - .5f; int l = Mathf.FloorToInt(px), k = Mathf.FloorToInt(py);
                        Vector2 At(int a, int b) => grey[Mathf.Clamp(b, 0, h - 1) * w + Mathf.Clamp(a, 0, w - 1)];
                        var c = Vector2.Lerp(Vector2.Lerp(At(l, k), At(l + 1, k), px - l), Vector2.Lerp(At(l, k + 1), At(l + 1, k + 1), px - l), py - k);
                        one[y * side + x] = c.x * .7f + c.y * .3f; if (c.y > .05f) { float u = (x + .5f) / side * 2 - 1, v = (y + .5f) / side * 2 - 1; most = Mathf.Max(most, u * u + v * v); }
                    }
                }
                drawn = Mathf.Clamp(Mathf.Sqrt(most), .05f, 1); return frames;
            }
            finally { Object.DestroyImmediate(whole); }
        }
        /// <summary>Half the points along lines of ``n``; ``down`` — the lines go down and not across. An odd point is shared by its neighbours.</summary>
        private static Vector2[] Half(Vector2[] from, int n, int lines, bool down)
        {
            int m = n >> 1; var to = new Vector2[m * lines]; bool odd = n % 2 == 1;
            for (int k = 0; k < lines; k++) for (int i = 0; i < m; i++)
            {
                int p = down ? i * 2 * lines + k : k * n + i * 2, step = down ? lines : 1;
                to[down ? i * lines + k : k * m + i] = odd ? (from[p] + from[p + step] * 2 + from[p + step * 2]) * .25f : (from[p] + from[p + step]) * .5f;
            }
            return to;
        }
        internal static Texture2D Ways(float[][] frames, int columns, int rows)
        {
            var numbers = EffectMotion.Of(frames, columns, rows); var data = new ushort[numbers.Length]; for (int i = 0; i < data.Length; i++) data[i] = Mathf.FloatToHalf(numbers[i]);
            var t = new Texture2D(columns * EffectMotion.Side, rows * EffectMotion.Side, TextureFormat.RGBAHalf, false, true) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Bilinear, hideFlags = HideFlags.HideInHierarchy }; t.SetPixelData(data, 0); t.Apply(false, false); return t;
        }
    }
}
