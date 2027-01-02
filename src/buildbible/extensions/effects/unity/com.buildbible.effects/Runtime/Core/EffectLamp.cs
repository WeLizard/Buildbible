using System;
using System.Collections.Generic;

namespace BuildBible.Effects
{
    /// <summary>The light a layer throws round itself: where it stands, how strong it is and how far it reaches, in the place of the layer.</summary>
    public struct EffectLamp
    {
        public double x, y, z, power, reach; public EffectColour colour;
        /// <summary>A quarter of the reach away a thing is seen in its full colour by a lamp of strength one.</summary>
        public static double Force(double power, double reach) => power * (reach / 4) * (reach / 4);
    }

    /// <summary>The particles of a layer with the node of light shine together as one lamp (lamps.mjs of the Studio).</summary>
    public static unsafe class EffectLamps
    {
        /// <summary>How many lamps an effect may have at once: the brightest of them.</summary>
        public const int Most = 4;
        private const double Seen = .08; private const int Crowd = 500, Asked = 60;   // of a crowd the Studio follows so many here

        /// <summary>What the layer shines at this moment; false — nothing. ``struck`` — where its lightnings strike: one is as bright at its end as at its beginning.</summary>
        public static bool Together(EffectField* f, EffectParticle* list, int* living, int alive, double seen, List<(double x, double y, double z)> struck, out EffectLamp lamp)
        {
            lamp = default; if (f->lamped == 0) return false;
            double sum = 0, square = 0, x = 0, y = 0, z = 0; int many = f->count; void Take(EffectParticle* p) { double w = Math.Max(0, p->alpha * seen * p->lamp); sum += w; square += w * w; x += p->x * w; y += p->y * w; z += p->z * w; }
            if (many > Crowd && f->lines == 0) { int by = Math.Max(1, many / Asked); for (int i = 0; i < f->count; i += by) if (list[i].alive != 0) Take(list + i); many = (f->count + by - 1) / by; }
            else for (int i = 0; i < alive; i++) Take(list + living[i]);
            if (sum < 1e-4) return false;
            double each = square / sum; x /= sum; y /= sum; z /= sum;
            if (struck != null && struck.Count > 0) { double a = 0, b = 0, c = 0; foreach (var e in struck) { a += e.x; b += e.y; c += e.z; } x = (x + a / struck.Count) / 2; y = (y + b / struck.Count) / 2; z = (z + c / struck.Count) / 2; }
            lamp.x = x; lamp.y = y; lamp.z = z; lamp.power = f->lamp.a * each * Math.Min(1, sum / each / Math.Max(1, Seen * many)); lamp.reach = f->lamp.b; lamp.colour = f->lamp.one;
            for (int i = 0; i < f->dyeCount; i++) lamp.colour = EffectMath.Dyed(lamp.colour, f->dyes + i, 1);
            return true;
        }
    }
}
