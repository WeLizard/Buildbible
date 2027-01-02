using System;
using System.Collections.Generic;
using System.Threading.Tasks;

namespace BuildBible.Effects.Editor
{
    /// <summary>A form of a particle as numbers: points and normals by three, places on the picture by two, colours by four, faces by three. z goes to the viewer, faces go round as in the Studio.</summary>
    public sealed class EffectForm_ { public string name; public float[] points, normals, uv, colours; public int[] faces; }

    /// <summary>The forms: flat and solid ones are written down by tools/effects_unity.mjs, the shells are counted by the formulas of shapes.mjs.</summary>
    public static class EffectForms
    {
        private const double Turn = 2 * Math.PI;

        public static EffectForm_ Given(string json, string name)
        {
            foreach (Dictionary<string, object> one in (List<object>)((Dictionary<string, object>)EffectReader.Json(json))["forms"])
            {
                if ((string)one["name"] != name) continue;
                float[] Take(string key) => ((List<object>)one[key]).ConvertAll(v => (float)(double)v).ToArray();
                return new EffectForm_ { name = name, points = Take("points"), normals = Take("normals"), uv = Take("uv"), colours = Take("colours"), faces = ((List<object>)one["faces"]).ConvertAll(v => (int)(double)v).ToArray() };
            }
            throw new InvalidOperationException("This player does not know the form «" + name + "».");
        }

        /// <summary>A surface along which a picture flows: u goes round or along, v — from the foot to the far end.</summary>
        private static void At(string name, double u, double v, double[] o)
        {
            double a, r, w, k; double Cos(double x) => Math.Cos(x); double Sin(double x) => Math.Sin(x); void Put(double x, double y, double z) { o[0] = x; o[1] = y; o[2] = z; }
            switch (name)
            {
                case "tube": Put(Cos(u * Turn) * .5, v, Sin(u * Turn) * .5); break;
                case "funnel": r = .06 + .38 * Math.Pow(v, 1.8) + .018 * Sin(v * 17); w = Math.Min(1, v * 2); Put(Cos(u * Turn) * r + .06 * w * Sin(v * 6.4), v, Sin(u * Turn) * r + .055 * w * Cos(v * 5.1)); break;
                case "dome": a = v * Math.PI / 2; Put(Cos(u * Turn) * Cos(a) * .5, Sin(a) * .5, Sin(u * Turn) * Cos(a) * .5); break;
                case "globe": a = (v - .5) * Math.PI; Put(Cos(u * Turn) * Cos(a) * .5, Sin(a) * .5, Sin(u * Turn) * Cos(a) * .5); break;
                case "ground": r = .06 + .44 * v; Put(Cos(u * Turn) * r, .05 * v * v, Sin(u * Turn) * r); break;
                case "hoop": a = (v + .5) * Turn; r = .47 + .03 * Cos(a); Put(Cos(u * Turn) * r, .03 * Sin(a), Sin(u * Turn) * r); break;
                case "crescent": a = (u - .5) * 3.7; w = .3 * Math.Pow(Sin(Math.PI * Math.Pow(u, .75)), .8); if (double.IsNaN(w)) w = 0; r = .5 - w * (1 - v); Put(Sin(a) * r, .5 * (v - .5) * w, Cos(a) * r); break;
                case "helix": a = u * Turn * 2.5; w = .13 * Math.Pow(Sin(Math.PI * u), .6); if (double.IsNaN(w)) w = 0; r = .3 + .2 * u; Put(Cos(a) * r, u + (v - .5) * w * 2, Sin(a) * r); break;
                case "surge":
                {
                    double s = Math.Abs(2 * u - 1), b = Math.Max(0, v - .42) / .58, lip; a = Math.Min(1, v / .42); w = b * 4.1; lip = Sin(w); k = Math.Pow(1 - Math.Pow(s, 2.4), .75) * (.91 + .09 * Sin(u * 9 + .6) + .05 * Sin(u * 23));
                    double x = b > 0 ? -.06 - lip * (lip > 0 ? .26 : .5) : .6 * Math.Pow(1 - a, 1.4) - .06, y = b > 0 ? .32 + (1 - Cos(w)) * .25 * (1 - .22 * b) : .32 * Math.Pow(a, 1.5); Put(x * k - .2 * s * s, y * k, (u - .5) * 1.7); break;
                }
                default: throw new InvalidOperationException("This player does not know the shell «" + name + "».");
            }
        }
        /// <summary>``across`` and ``along`` — how fine the net is: 64 and 20, for heaps that stand out of it — 96 and 56.</summary>
        public static EffectForm_ Shell(string name, int across, int along)
        {
            int row = across + 1, count = row * (along + 1), f = 0; const double e = .002; double[] p = new double[3], a = new double[3], b = new double[3], c = new double[3], d = new double[3], n = new double[3];
            var form = new EffectForm_ { name = name, points = new float[count * 3], normals = new float[count * 3], uv = new float[count * 2], colours = Array.Empty<float>(), faces = new int[across * along * 6] };
            for (int j = 0; j <= along; j++) for (int i = 0; i <= across; i++)
            {
                double u = i / (double)across, v = j / (double)along; int k = j * row + i; At(name, u, v, p); At(name, Math.Max(0, u - e), v, a); At(name, Math.Min(1, u + e), v, b); At(name, u, Math.Max(0, v - e), c); At(name, u, Math.Min(1, v + e), d);
                for (int m = 0; m < 3; m++) { int q = (m + 1) % 3, r = (m + 2) % 3; n[m] = (d[q] - c[q]) * (b[r] - a[r]) - (d[r] - c[r]) * (b[q] - a[q]); }
                double far = Math.Sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]); if (!(far > 1e-9)) { n[0] = 0; n[1] = far = 1; n[2] = 0; }
                for (int m = 0; m < 3; m++) { form.points[k * 3 + m] = (float)p[m]; form.normals[k * 3 + m] = (float)(n[m] / far); }
                form.uv[k * 2] = (float)u; form.uv[k * 2 + 1] = (float)v;
                if (i > 0 && j > 0) { int[] six = { k - row - 1, k - 1, k, k - row - 1, k, k - row }; six.CopyTo(form.faces, f); f += 6; }
            }
            return form;
        }
    }

    /// <summary>The block of noise smoke, fire and shells are cut out of, as volume.mjs counts it: big puffs, small puffs, slow unrest, fine unrest.</summary>
    public static class EffectNoise
    {
        public const int Size = 64;
        private static Func<double> Roll(int seed) => () =>
        {
            unchecked
            {
                seed += 0x6d2b79f5; int t = (seed ^ (int)((uint)seed >> 15)) * (1 | seed); t = (t + (t ^ (int)((uint)t >> 7)) * (61 | t)) ^ t;
                return (uint)(t ^ (int)((uint)t >> 14)) / 4294967296.0;
            }
        };
        private static float[] Numbers(int n, int seed) { var next = Roll(seed); var o = new float[n]; for (int i = 0; i < n; i++) o[i] = (float)next(); return o; }
        private static float[] Puffs(int n, int seed)
        {
            var at = Numbers(n * n * n * 3, seed); var o = new float[Size * Size * Size]; double k = n / (double)Size;
            Parallel.For(0, Size, z =>
            {
                for (int y = 0; y < Size; y++) for (int x = 0; x < Size; x++)
                {
                    double px = x * k, py = y * k, pz = z * k, least = 9; int cx = (int)px, cy = (int)py, cz = (int)pz;
                    for (int c = -1; c < 2; c++) for (int b = -1; b < 2; b++) for (int a = -1; a < 2; a++)
                    {
                        int j = ((cz + c + n) % n * n + (cy + b + n) % n) * n * 3 + (cx + a + n) % n * 3; double dx = cx + a + at[j] - px, dy = cy + b + at[j + 1] - py, dz = cz + c + at[j + 2] - pz;
                        least = Math.Min(least, dx * dx + dy * dy + dz * dz);
                    }
                    o[(z * Size + y) * Size + x] = (float)Math.Max(0, (Math.Sqrt(Math.Max(0, 1 - least * 1.05)) - .3) / .7);
                }
            });
            return o;
        }
        private static float[] Unrest(int n, int seed)
        {
            var at = Numbers(n * n * n, seed); var o = new float[Size * Size * Size]; double k = n / (double)Size; double Ease(double t) => t * t * t * (t * (t * 6 - 15) + 10); double L(double p, double q, double t) => p + (q - p) * t;
            double Spot(int x, int y, int z) => at[(z % n * n + y % n) * n + x % n];
            for (int z = 0, i = 0; z < Size; z++) for (int y = 0; y < Size; y++) for (int x = 0; x < Size; x++, i++)
            {
                int a = (int)(x * k), b = (int)(y * k), c = (int)(z * k); double u = Ease(x * k - a), v = Ease(y * k - b), w = Ease(z * k - c);
                o[i] = (float)L(L(L(Spot(a, b, c), Spot(a + 1, b, c), u), L(Spot(a, b + 1, c), Spot(a + 1, b + 1, c), u), v), L(L(Spot(a, b, c + 1), Spot(a + 1, b, c + 1), u), L(Spot(a, b + 1, c + 1), Spot(a + 1, b + 1, c + 1), u), v), w);
            }
            return o;
        }
        /// <summary>Four numbers for every point, x goes first.</summary>
        public static float[] Block()
        {
            float[] big = Puffs(4, 11), mid = Puffs(8, 23), small = Puffs(16, 37), s0 = Unrest(4, 41), s1 = Unrest(8, 43), s2 = Unrest(16, 47), f0 = Unrest(16, 53), f1 = Unrest(32, 59); var o = new float[big.Length * 4];
            for (int i = 0; i < big.Length; i++) { o[i * 4] = big[i]; o[i * 4 + 1] = (float)(mid[i] * .65 + small[i] * .35); o[i * 4 + 2] = (float)(s0[i] * .57 + s1[i] * .29 + s2[i] * .14); o[i * 4 + 3] = (float)(f0[i] * .65 + f1[i] * .35); }
            return o;
        }
    }

    /// <summary>How the drawing of one frame goes over into the next one, as motion.mjs finds it: for every spot of a frame, where it has gone to.</summary>
    public static class EffectMotion
    {
        public const int Side = 64; private const int Levels = 4;

        private static float[] Half(float[] from, int n) { int m = n >> 1; var to = new float[m * m]; for (int y = 0; y < m; y++) for (int x = 0; x < m; x++) { int p = y * 2 * n + x * 2; to[y * m + x] = (float)(((double)from[p] + from[p + 1] + from[p + n] + from[p + n + 1]) / 4); } return to; }
        private static float[] Blur(float[] a, int n, int r, int runs = 2)
        {
            if (r < 1) return a;
            float[] from = a, to = new float[a.Length];
            for (int k = 0; k < runs * 2; k++)
            {
                int line = k % 2 == 0 ? n : 1, along = k % 2 == 0 ? 1 : n;
                for (int i = 0; i < n; i++)
                {
                    int at = i * line; double sum = 0; for (int j = -r; j <= r; j++) sum += from[at + Math.Max(0, Math.Min(n - 1, j)) * along];
                    for (int j = 0; j < n; j++) { to[at + j * along] = (float)(sum / (r * 2 + 1)); sum += (double)from[at + Math.Min(n - 1, j + r + 1) * along] - from[at + Math.Max(0, j - r) * along]; }
                }
                var other = from; from = to; to = other == a ? new float[a.Length] : other;
            }
            return from;
        }
        private static double Spot(float[] a, int n, double x, double y)
        {
            x = x < 0 ? 0 : x > n - 1.001 ? n - 1.001 : x; y = y < 0 ? 0 : y > n - 1.001 ? n - 1.001 : y; int i = (int)x, j = (int)y, p = j * n + i; double u = x - i, v = y - j;
            return (a[p] * (1 - u) + a[p + 1] * u) * (1 - v) + (a[p + n] * (1 - u) + a[p + n + 1] * u) * v;
        }
        private static readonly double[] Coarse = { 2, 1, 1 }, Fine = { 1, .5, .25 };
        /// <summary>Where the spots of ``one`` are in ``two``, in points.</summary>
        public static void Way(float[] one, float[] two, out float[] fx, out float[] fy)
        {
            var a = new List<float[]> { one }; var b = new List<float[]> { two }; for (int i = 1; i < Levels; i++) { a.Add(Half(a[i - 1], Side >> i - 1)); b.Add(Half(b[i - 1], Side >> i - 1)); }
            int m = Side >> Levels - 1; fx = new float[m * m]; fy = new float[m * m];
            for (int level = Levels - 1; level >= 0; level--)
            {
                m = Side >> level; float[] from = a[level], to = b[level];
                if (fx.Length != m * m) { float[] ux = new float[m * m], uy = new float[m * m]; int q = m >> 1; for (int y = 0; y < m; y++) for (int x = 0; x < m; x++) { ux[y * m + x] = (float)(Spot(fx, q, (x - .5) / 2, (y - .5) / 2) * 2); uy[y * m + x] = (float)(Spot(fy, q, (x - .5) / 2, (y - .5) / 2) * 2); } fx = ux; fy = uy; }
                foreach (double step in level > 0 ? Coarse : Fine)
                {
                    float[] sx = Blur(fx, m, 2), sy = Blur(fy, m, 2), best = new float[m * m], nx = new float[m * m], ny = new float[m * m], cost = new float[m * m]; for (int p = 0; p < best.Length; p++) best[p] = float.PositiveInfinity;
                    for (int dy = -1; dy < 2; dy++) for (int dx = -1; dx < 2; dx++)
                    {
                        for (int y = 0, p = 0; y < m; y++) for (int x = 0; x < m; x++, p++) { double d = Spot(to, m, x + fx[p] + dx * step, y + fy[p] + dy * step) - from[p]; cost[p] = (float)(d * d); }
                        var even = Blur(cost, m, 2, 1);
                        for (int p = 0; p < m * m; p++) { double x = fx[p] + dx * step, y = fy[p] + dy * step, c = even[p] + .00035 * ((x - sx[p]) * (x - sx[p]) + (y - sy[p]) * (y - sy[p])) + .00001 * (dx * dx + dy * dy); if (c < best[p]) { best[p] = (float)c; nx[p] = (float)x; ny[p] = (float)y; } }
                    }
                    fx = nx; fy = ny;
                }
                fx = Blur(fx, m, 1); fy = Blur(fy, m, 1);
            }
        }
        private static void Trusted(float[] fx, float[] fy, float[] bx, float[] by, out float[] ox, out float[] oy)
        {
            var sure = new float[Side * Side]; for (int y = 0, p = 0; y < Side; y++) for (int x = 0; x < Side; x++, p++) { double u = x + fx[p], v = y + fy[p], i = fx[p] + Spot(bx, Side, u, v), j = fy[p] + Spot(by, Side, u, v); sure[p] = (float)(1 / (1 + Math.Pow(Math.Sqrt(i * i + j * j) / 3.5, 4))); }
            var even = Blur(sure, Side, 3); ox = new float[fx.Length]; oy = new float[fx.Length]; for (int p = 0; p < fx.Length; p++) { ox[p] = (float)((double)fx[p] * even[p]); oy[p] = (float)((double)fy[p] * even[p]); }
        }
        /// <summary>The ways of a whole sheet, four numbers for every point, the lowest line first: to the next frame and back, in parts of a frame. ``frames`` — small grey pictures, the upper line first.</summary>
        public static float[] Of(float[][] frames, int columns, int rows)
        {
            int count = frames.Length, wide = columns * Side; var data = new float[wide * rows * Side * 4];
            Parallel.For(0, count, i =>
            {
                float[] one = frames[i], two = frames[(i + 1) % count]; Way(one, two, out var tx, out var ty); Way(two, one, out var kx, out var ky); Trusted(tx, ty, kx, ky, out var fx, out var fy); Trusted(kx, ky, tx, ty, out var bx, out var by);
                int ox = i % columns * Side, oy = (rows - 1 - i / columns) * Side;
                for (int y = 0; y < Side; y++) for (int x = 0; x < Side; x++) { int p = (Side - 1 - y) * Side + x, q = ((oy + y) * wide + ox + x) * 4; data[q] = fx[p] / Side; data[q + 1] = -fy[p] / Side; data[q + 2] = bx[p] / Side; data[q + 3] = -by[p] / Side; }
            });
            return data;
        }
    }
}
