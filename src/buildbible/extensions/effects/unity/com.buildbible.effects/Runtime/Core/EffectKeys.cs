using System;

namespace BuildBible.Effects
{
    /// <summary>What a key may tell of a layer or of the whole effect, in the order of the format.</summary>
    public enum EffectChannel { X, Y, Z, Scale, Wide, Tall, Turn, Seen }
    public enum EffectEase { Smooth, Linear, In, Out, Back, Bounce, Spring, Hold }

    /// <summary>One value told at a second of the life: a key of the file that tells three things is three of these.</summary>
    [Serializable]
    public struct EffectKey { public int channel, ease; public double at, value; }

    /// <summary>A pose as it moves many things at once: {x, y, z} — where the zero goes, ``turn`` in radians, ``wide``, ``tall``, ``deep`` — how many times larger.</summary>
    public struct EffectSway
    {
        public double x, y, z, turn, cos, sin, wide, tall, deep;
        public static EffectSway Still => new EffectSway { cos = 1, wide = 1, tall = 1, deep = 1 };
        /// <summary>A direction as this pose has turned it.</summary>
        public void Swing(ref double ax, ref double ay, ref double az) { double a = cos * wide * ax - sin * tall * ay, b = sin * wide * ax + cos * tall * ay; ax = a; ay = b; az = deep * az; }
        /// <summary>A point where this pose has brought it.</summary>
        public void Bring(ref double ax, ref double ay, ref double az) { Swing(ref ax, ref ay, ref az); ax += x; ay += y; az += z; }
    }

    /// <summary>Keys as in keys.mjs of the Studio: between two of them a value goes by the ease of the first, what no key tells stays as it was.</summary>
    public static unsafe class EffectKeys
    {
        private static double Bounce(double t)
        {
            const double n = 7.5625, d = 2.75; if (t < 1 / d) return n * t * t;
            if (t < 2 / d) { t -= 1.5 / d; return n * t * t + .75; }
            if (t < 2.5 / d) { t -= 2.25 / d; return n * t * t + .9375; }
            t -= 2.625 / d; return n * t * t + .984375;
        }
        private static double Way(int ease, double t)
        {
            double u = t - 1;
            switch ((EffectEase)ease)
            {
                case EffectEase.In: return t * t * t;
                case EffectEase.Out: return 1 + u * u * u;
                case EffectEase.Back: return 1 + 2.70158 * u * u * u + 1.70158 * u * u;
                case EffectEase.Bounce: return Bounce(t);
                case EffectEase.Spring: return t >= 1 ? 1 : 1 - Math.Exp(-6 * t) * Math.Cos(14 * t);
                case EffectEase.Hold: return 0;
                default: return t;
            }
        }
        /// <summary>How fast a smooth way goes through a key that has another on each side: it stops there only when it turns back.</summary>
        private static double Through(EffectKey* a, EffectKey* b, EffectKey* c)
        {
            if (a == null || c == null || a->ease != 0 || b->ease != 0) return 0;
            double h = b->at - a->at, g = c->at - b->at, one = (b->value - a->value) / h, two = (c->value - b->value) / g;
            return one * two <= 0 ? 0 : 3 * (h + g) / ((2 * g + h) / one + (g + 2 * h) / two);
        }
        public static bool Told(EffectKey* keys, int count, EffectChannel channel) { for (int i = 0; i < count; i++) if (keys[i].channel == (int)channel) return true; return false; }
        /// <summary>The value of a channel at a second of the life; ``otherwise`` — when no key tells it.</summary>
        public static double Value(EffectKey* keys, int count, EffectChannel channel, double at, double otherwise)
        {
            EffectKey* before = null, from = null, to = null, after = null;
            for (int i = 0; i < count; i++) { EffectKey* k = keys + i; if (k->channel != (int)channel) continue; if (k->at <= at) { before = from; from = k; } else if (to == null) to = k; else { after = k; break; } }
            if (from == null) return to != null ? to->value : otherwise;
            if (to == null) return from->value;
            double far = to->at - from->at, t = (at - from->at) / far, a = from->value, b = to->value;
            if (from->ease != 0) return a + (b - a) * Way(from->ease, t);
            double q = 1 - t; return a * q * q * (1 + 2 * t) + b * t * t * (3 - 2 * t) + (Through(before, from, to) * q - Through(from, to, after) * t) * t * q * far;
        }
        public static double Value(EffectKey[] keys, EffectChannel channel, double at, double otherwise) { fixed (EffectKey* k = keys) return Value(k, keys.Length, channel, at, otherwise); }

        /// <summary>A pose about a point: its size, its turn in degrees and how far it has gone.</summary>
        public static EffectSway Pose(double x, double y, double z, double scale, double wide, double tall, double turn, double cx, double cy, double cz)
        {
            double a = turn * Math.PI / 180; var s = new EffectSway { turn = a, cos = Math.Cos(a), sin = Math.Sin(a), wide = scale * wide, tall = scale * tall, deep = scale }; double tx = cx, ty = cy, tz = cz; s.Swing(ref tx, ref ty, ref tz);
            s.x = x + cx - tx; s.y = y + cy - ty; s.z = z + cz - tz; return s;
        }
        /// <summary>How the keys of an effect carry all of it about the point it is held by, and how much of it is seen.</summary>
        public static EffectSway Whole(EffectKey[] keys, double t, double pivotX, double pivotY, out double seen)
        {
            double V(EffectChannel c, double rest) => Value(keys, c, t, rest); seen = V(EffectChannel.Seen, 1);
            return Pose(V(EffectChannel.X, 0), V(EffectChannel.Y, 0), V(EffectChannel.Z, 0), V(EffectChannel.Scale, 1), V(EffectChannel.Wide, 1), V(EffectChannel.Tall, 1), V(EffectChannel.Turn, 0), pivotX, pivotY, 0);
        }
    }
}
