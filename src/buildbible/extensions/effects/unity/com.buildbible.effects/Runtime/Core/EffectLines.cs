using System;
using System.Collections.Generic;

namespace BuildBible.Effects
{
    /// <summary>A point of a thin strip: its place (z to the viewer, as in the Studio), its colour, which edge it is and how hot.</summary>
    public struct EffectLinePoint { public float x, y, z, r, g, b, a, across, heat; }

    /// <summary>Strips turned to the viewer: what particles draw behind them, threads between neighbours, lightnings. Grows as it is filled and is used again.</summary>
    public sealed unsafe class EffectLines
    {
        public const int Parts = 24, Fork = 9, Bolts = 64, Links = 5;
        public EffectLinePoint[] points = new EffectLinePoint[256];
        public int[] faces = new int[768];
        public int pointCount, faceCount;
        public void Clear() { pointCount = 0; faceCount = 0; }

        private void Strip(double px, double py, double pz, double dx, double dy, double dz, double* back, double half, EffectColour c, double hot, double alpha)
        {
            double x = dy * back[2] - dz * back[1], y = dz * back[0] - dx * back[2], z = dx * back[1] - dy * back[0], far = Math.Sqrt(x * x + y * y + z * z), k = far > 1e-9 ? half / far : 0;
            x *= k; y *= k; z *= k;
            if (pointCount + 2 > points.Length) Array.Resize(ref points, points.Length * 2);
            for (int side = 1; side > -2; side -= 2)
                points[pointCount++] = new EffectLinePoint { x = (float)(px + x * side), y = (float)(py + y * side), z = (float)(pz + z * side), r = (float)c.r, g = (float)c.g, b = (float)c.b, a = (float)alpha, across = side, heat = (float)hot };
        }
        private void Piece()
        {
            if (faceCount + 6 > faces.Length) Array.Resize(ref faces, faces.Length * 2);
            int v = pointCount; faces[faceCount++] = v - 4; faces[faceCount++] = v - 3; faces[faceCount++] = v - 2; faces[faceCount++] = v - 3; faces[faceCount++] = v - 1; faces[faceCount++] = v - 2;
        }

        /// <summary>Behind every particle along the way it has come. ``ways`` — the ways of the particles in their order, ``stride`` numbers for each.</summary>
        public void Tails(EffectField* f, EffectParticle* list, int* order, int alive, double scale, double seen, double* ways, int stride, double* back)
        {
            int points = f->tailParts + 1;
            for (int k = 0; k < alive; k++)
            {
                EffectParticle* p = list + order[k]; double* way = ways + (long)order[k] * stride; double wide = p->size * scale;
                for (int i = 0; i < points; i++)
                {
                    int a = Math.Max(0, i - 1) * 3, b = Math.Min(points - 1, i + 1) * 3; double left = 1 - i / (double)(points - 1);
                    Strip(way[i * 3], way[i * 3 + 1], way[i * 3 + 2], way[a] - way[b], way[a + 1] - way[b + 1], way[a + 2] - way[b + 2], back, wide * f->tailWidth * .5 * Math.Sqrt(left), p->line, p->glow, p->alpha * seen * left * left);
                    if (i > 0) Piece();
                }
            }
        }

        // ---- lightnings ----

        private static double Chance(double n) { double s = Math.Sin(n * 91.3458) * 47453.5453; return s - Math.Floor(s); }
        private static void Cross(double* a, double* b, double* o)
        {
            double x = a[1] * b[2] - a[2] * b[1], y = a[2] * b[0] - a[0] * b[2], z = a[0] * b[1] - a[1] * b[0], n = Math.Sqrt(x * x + y * y + z * z);
            if (n < 1e-6) { o[0] = 1; o[1] = 0; o[2] = 0; } else { o[0] = x / n; o[1] = y / n; o[2] = z / n; }
        }
        private static double Wave(int i) => i == 0 ? 3 : i == 1 ? 7 : i == 2 ? 15 : 31;
        private static double Weight(int i) => i == 0 ? .5 : i == 1 ? .3 : i == 2 ? .2 : .1;
        private static void Broken(double* a, double* b, int parts, double jag, double seed, double* back, double* points)
        {
            double* way = stackalloc double[3], side = stackalloc double[3]; for (int k = 0; k < 3; k++) way[k] = b[k] - a[k];
            double far = Math.Sqrt(way[0] * way[0] + way[1] * way[1] + way[2] * way[2]); Cross(way, back, side);
            for (int i = 0; i <= parts; i++)
            {
                double t = i / (double)parts, hold = Math.Min(1, Math.Min(t * 6, (1 - t) * 6)), off = 0, deep = 0;
                for (int w = 0; w < 4; w++)
                {
                    double n = Wave(w), by = Weight(w), x = t * n + seed * 3.7, j = Math.Floor(x), v = x - j;
                    off += (Chance(j + n * 13 + seed) * (1 - v) + Chance(j + 1 + n * 13 + seed) * v - .5) * by; deep += (Chance(j + n * 29 + seed) - .5) * by * .4;
                }
                for (int k = 0; k < 3; k++) points[i * 3 + k] = a[k] + way[k] * t + (side[k] * off + back[k] * deep) * far * jag * hold;
            }
        }

        private void Line(EffectField* f, EffectParticle* p, double* points, int n, bool main, double grown, double seen, double* back)
        {
            int shown = main ? Math.Max(1, (int)Math.Floor((n - 1) * grown + .5)) : grown >= .98 ? n - 1 : 0;
            for (int i = 0; i <= shown && shown > 0; i++)
            {
                int a = Math.Max(0, i - 1) * 3, b = Math.Min(n - 1, i + 1) * 3; double left = main ? 1 : 1 - i / (double)(n - 1);
                Strip(points[i * 3], points[i * 3 + 1], points[i * 3 + 2], points[b] - points[a], points[b + 1] - points[a + 1], points[b + 2] - points[a + 2], back, f->boltWidth * 2.6 * (main ? 1 : .5) * (.35 + .65 * left), p->line, p->glow, p->alpha * seen * (main ? 1 : .35 + .65 * left));
                if (i > 0) Piece();
            }
        }

        /// <summary>Where the lightnings strike at a moment.</summary>
        public static void Struck(EffectField* f, EffectParticle* list, int* living, int alive, double t, List<(double x, double y, double z)> struck)
        {
            double mx, my, mz; EffectMath.SourceAt(f, t, &mx, &my, &mz); double* b = stackalloc double[3]; struck.Clear();
            for (int k = 0; k < alive && k < Bolts; k++) if (End(f, list, living, alive, k, mx, my, mz, b)) struck.Add((b[0], b[1], b[2]));
        }
        /// <summary>The far end of the lightning of one particle; false — it has none now.</summary>
        private static bool End(EffectField* f, EffectParticle* list, int* living, int alive, int k, double mx, double my, double mz, double* b)
        {
            EffectParticle* p = list + living[k], next = null; var aim = (EffectAim)f->bolt - 1; if (Math.Min(1, p->bolt) <= .001) return false;
            if (aim == EffectAim.Next) next = list + living[(k + 1) % alive]; else if (aim == EffectAim.Near) { int n = Nearest(list, living, alive, k); if (n >= 0) next = list + living[n]; }
            if (aim == EffectAim.Next || aim == EffectAim.Near) { if (next == null || next == p) return false; b[0] = next->x; b[1] = next->y; b[2] = next->z; }
            else if (aim == EffectAim.Middle) { b[0] = mx; b[1] = my; b[2] = mz; }
            else if (aim == EffectAim.Axis) { b[0] = mx + f->boltX; b[1] = p->y + f->boltY; b[2] = f->boltZ; }
            else { b[0] = f->boltX; b[1] = f->boltY; b[2] = f->boltZ; }
            return true;
        }
        /// <summary>A lightning from every particle: to a point, to the middle of the source, to the axis, to the next particle or to the nearest. ``list`` lies in the order of the numbers of the particles.</summary>
        public void Lightnings(EffectField* f, EffectParticle* list, int* living, int alive, double t, double seen, double* back)
        {
            double mx, my, mz; EffectMath.SourceAt(f, t, &mx, &my, &mz);
            double* a = stackalloc double[3], b = stackalloc double[3], main = stackalloc double[(Parts + 1) * 3], fork = stackalloc double[(Fork + 1) * 3], along = stackalloc double[3], side = stackalloc double[3], at = stackalloc double[3], to = stackalloc double[3];
            for (int k = 0; k < alive && k < Bolts; k++)
            {
                if (!End(f, list, living, alive, k, mx, my, mz, b)) continue;
                EffectParticle* p = list + living[k]; double grown = Math.Min(1, p->bolt); a[0] = p->x; a[1] = p->y; a[2] = p->z;
                double seed = p->index * 7.31 + Math.Floor((t - f->start) * f->boltRate) * 1.77 + f->seed;
                Broken(a, b, Parts, f->boltJag, seed, back, main); Line(f, p, main, Parts + 1, true, grown, seen, back);
                for (int j = 0; j < 3; j++) along[j] = b[j] - a[j];
                double far = Math.Sqrt(along[0] * along[0] + along[1] * along[1] + along[2] * along[2]); for (int j = 0; j < 3; j++) along[j] /= Math.Max(1e-6, far);
                Cross(along, back, side);
                for (int i = 0; i < f->boltForks; i++)
                {
                    double s = seed + i * 17.13 + 5, turn = (Chance(s + 1) < .5 ? -1 : 1) * (.45 + .75 * Chance(s + 2)), go = far * (.14 + .24 * Chance(s + 3)), c = Math.Cos(turn), d = Math.Sin(turn); int from = (int)Math.Floor((.12 + .7 * Chance(s)) * Parts) * 3;
                    for (int j = 0; j < 3; j++) { at[j] = main[from + j]; to[j] = at[j] + (along[j] * c + side[j] * d) * go; }
                    Broken(at, to, Fork, f->boltJag * .9, s + 7, back, fork); Line(f, p, fork, Fork + 1, false, grown, seen, back);
                }
            }
        }
        private static int Closest(EffectParticle* list, int* living, int alive, int i)
        {
            int best = -1; double least = double.PositiveInfinity; EffectParticle* p = list + living[i];
            for (int j = 0; j < alive; j++) { if (j == i) continue; EffectParticle* o = list + living[j]; double x = o->x - p->x, y = o->y - p->y, z = o->z - p->z, d = x * x + y * y + z * z; if (d < least) { least = d; best = j; } }
            return best;
        }
        /// <summary>The nearest of the others; −1 when that one is led here already, for two lines over each other are one.</summary>
        private static int Nearest(EffectParticle* list, int* living, int alive, int k) { int j = Closest(list, living, alive, k); return j < 0 || (j < k && Closest(list, living, alive, j) == k) ? -1 : j; }

        // ---- threads ----

        private readonly Dictionary<long, List<int>> cells = new Dictionary<long, List<int>>();
        private readonly Stack<List<int>> spare = new Stack<List<int>>();
        private byte[] links = new byte[64];
        private static long Cell(long x, long y, long z) => ((x & 0x1fffff) << 42) | ((y & 0x1fffff) << 21) | (z & 0x1fffff);

        /// <summary>Threads between particles that are near each other: the nearer, the brighter.</summary>
        public void Threads(EffectField* f, EffectParticle* list, int* living, int alive, double seen, double* back)
        {
            foreach (var one in cells.Values) { one.Clear(); spare.Push(one); }
            cells.Clear(); if (links.Length < alive) links = new byte[alive]; else Array.Clear(links, 0, links.Length);
            double reach = f->webReach; int most = Math.Min(f->count * Links, 6000), made = 0;
            for (int i = 0; i < alive && made < most; i++)
            {
                EffectParticle* p = list + living[i]; long cx = (long)Math.Floor(p->x / reach), cy = (long)Math.Floor(p->y / reach), cz = (long)Math.Floor(p->z / reach);
                for (int x = -1; x < 2; x++) for (int y = -1; y < 2; y++) for (int z = -1; z < 2; z++)
                {
                    if (!cells.TryGetValue(Cell(cx + x, cy + y, cz + z), out var near)) continue;
                    foreach (int j in near)
                    {
                        EffectParticle* o = list + living[j]; double dx = p->x - o->x, dy = p->y - o->y, dz = p->z - o->z, far = Math.Sqrt(dx * dx + dy * dy + dz * dz);
                        if (far >= reach || links[i] >= Links || links[j] >= Links || made >= most) continue;
                        links[i]++; links[j]++; double bright = f->webBright * (1 - far / reach * (far / reach)), hot = (p->glow + o->glow) / 2;
                        Strip(p->x, p->y, p->z, dx, dy, dz, back, f->webWidth / 2, p->line, hot, Math.Min(1, p->alpha * seen * 1.5) * bright);
                        Strip(o->x, o->y, o->z, dx, dy, dz, back, f->webWidth / 2, o->line, hot, Math.Min(1, o->alpha * seen * 1.5) * bright); Piece(); made++;
                    }
                }
                long key = Cell(cx, cy, cz); if (!cells.TryGetValue(key, out var mine)) cells[key] = mine = spare.Count > 0 ? spare.Pop() : new List<int>();
                mine.Add(i);
            }
        }
    }
}
