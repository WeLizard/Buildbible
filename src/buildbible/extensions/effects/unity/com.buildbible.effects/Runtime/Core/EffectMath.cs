using System;

namespace BuildBible.Effects
{
    /// <summary>
    /// Where every particle is at a moment, how it goes and how it looks: the same formulas as the Studio has in particles.mjs, flow.mjs and
    /// cloud.mjs, in the same order and in double numbers. Right-handed as there: x to the right, y up, z to the viewer.
    /// Nothing of an engine is used, so that the numbers are checked against the Studio without one.
    /// </summary>
    public static unsafe class EffectMath
    {
        private const double Rad = Math.PI / 180, Turn = 2 * Math.PI, Golden = 2.3999632297286535;

        private static double Mix(double a, double b, double t) => a + (b - a) * t;
        private static double Clamp(double v, double a, double b) => Math.Max(a, Math.Min(b, v));
        private static double Clamp01(double v) => Math.Max(0, Math.Min(1, v));
        private static double Smooth(double v) { double t = Clamp01(v); return t * t * (3 - 2 * t); }
        private static double Long(double x, double y) => Math.Sqrt(x * x + y * y);
        private static double Long(double x, double y, double z) => Math.Sqrt(x * x + y * y + z * z);

        /// <summary>Chance from 0 to 1 for a particle; the channel says which of its properties.</summary>
        public static double Chance(int seed, int index, int channel)
        {
            unchecked
            {
                uint x = (uint)seed + (uint)(index + 1) * 747796405u + (uint)(channel + 1) * 2891336453u;
                x = (x ^ (x >> 16)) * 2246822519u; x = (x ^ (x >> 13)) * 3266489917u;
                return (x ^ (x >> 16)) / 4294967296.0;
            }
        }

        /// <summary>A direction turned by the tilt of the layer: about Z, then Y, then X.</summary>
        private static void Tilt(ref double x, ref double y, ref double z, double tiltX, double tiltY, double turn)
        {
            double a = turn * Rad, b = tiltY * Rad, c = tiltX * Rad;
            double u = Math.Cos(a) * x - Math.Sin(a) * y, v = Math.Sin(a) * x + Math.Cos(a) * y;
            double uu = Math.Cos(b) * u + Math.Sin(b) * z, w = -Math.Sin(b) * u + Math.Cos(b) * z;
            x = uu; y = Math.Cos(c) * v - Math.Sin(c) * w; z = Math.Sin(c) * v + Math.Cos(c) * w;
        }

        // ---- signals ----

        private static double Hash(double n) { double s = Math.Sin(n * 127.1) * 43758.5453; return s - Math.Floor(s); }
        private static double Unrest(double v) { double i = Math.Floor(v), t = Smooth(v - i); return Hash(i) * (1 - t) + Hash(i + 1) * t; }

        /// <summary>What leads a node, from 0 to 1. ``fell`` — how long ago the particle met a floor; below zero — it has not.</summary>
        public static double Control(EffectField* f, EffectStep* n, double life, double random, double fell)
        {
            double v = n->source == 1 ? life : n->source == 2 ? random : 1;
            for (int i = 0; i < n->signalCount; i++)
            {
                EffectStep* p = f->signals + n->signals + i;
                switch (p->kind)
                {
                    case EffectKind.Touch: v = fell < 0 ? 0 : p->a > .001 ? Smooth(fell / p->a) * v : v; break;
                    case EffectKind.Wave: v = .5 - .5 * Math.Cos(Turn * (p->a * v + p->b)); break;
                    case EffectKind.Kick: v = v < p->a ? Smooth(v / p->a) : Math.Exp(-p->b * (v - p->a) / Math.Max(.05, 1 - p->a)) * (1 - Smooth((v - .85) / .15)); break;
                    case EffectKind.Flicker: v = 1 - p->b * Unrest(random * 97 + p->a * v); break;
                    case EffectKind.Bell: { double u = (v - p->a) / p->b; v = Math.Exp(-.5 * u * u); break; }
                    case EffectKind.Spring: v = Math.Max(0, 1 - Math.Exp(-p->b * v) * Math.Cos(Turn * p->a * v)); break;
                    case EffectKind.Window: { double edge = Math.Max(.001, p->c); v = Smooth((v - p->a) / edge + .5) * (1 - Smooth((v - p->b) / edge + .5)); break; }
                    default: v = v < .5 ? p->a + (p->b - p->a) * v * 2 : p->b + (p->c - p->b) * (v * 2 - 1); break;
                }
            }
            return v;
        }

        // ---- birth ----

        private static void OnShape(EffectField* f, EffectStep* n, int i, double* at, double* away, double* round)
        {
            int seed = f->seed; double size = n->a, even = n->d, count = f->count;
            double u = Chance(seed, i, 10), w = Chance(seed, i, 11), spread = i * .618034;
            u += ((i + .5) / count - u) * even; w += (spread - Math.Floor(spread) - w) * even;
            double ax = 0, ay = 0, az = 0, ox = 0, oy = 1, oz = 0, rx = 1, ry = 0, rz = 0;
            switch ((EffectForm)n->choice)
            {
                case EffectForm.Line: ax = (u - .5) * 2 * size; break;
                case EffectForm.Box: ax = (u - .5) * 2 * size; ay = (w - .5) * 2 * size; az = (Chance(seed, i, 12) - .5) * 2 * size; break;
                case EffectForm.Ring:
                case EffectForm.Disc:
                {
                    bool disc = n->choice == (int)EffectForm.Disc;
                    double a = disc && even > .5 ? i * Golden : u * Turn, far = disc ? size * Math.Sqrt(even > .5 ? u : w) : size;
                    ox = Math.Cos(a); oy = Math.Sin(a); rx = -oy; ry = ox; ax = ox * far; ay = oy * far; break;
                }
                case EffectForm.Gauss:
                {
                    ax = Gauss(seed, i, 10, 11) * size * .5; ay = Gauss(seed, i, 12, 15) * size * .5; az = Gauss(seed, i, 16, 17) * size * .5;
                    double far = Long(ax, ay, az); if (far == 0) far = 1;
                    ox = ax / far; oy = ay / far; oz = az / far; rx = -oz; ry = 0; rz = ox; break;
                }
                case EffectForm.Sunflower:
                {
                    double a = i * Golden, far = size * Math.Sqrt((i + .5) / count) * (1 + (Chance(seed, i, 10) - .5) * .3 * (1 - even));
                    ox = Math.Cos(a); oy = Math.Sin(a); rx = -oy; ry = ox; ax = ox * far; ay = oy * far; break;
                }
                case EffectForm.Knot:
                {
                    double a = u * 2 * Math.PI, x1, y1, z1, x2, y2, z2; Knot(a, &x1, &y1, &z1); Knot(a + .01, &x2, &y2, &z2);
                    double far = Long(x2 - x1, y2 - y1, z2 - z1), flat = Long(x1, y1);
                    ax = x1 * size; ay = y1 * size; az = z1 * size; rx = (x2 - x1) / far; ry = (y2 - y1) / far; rz = (z2 - z1) / far; ox = x1 / flat; oy = y1 / flat; break;
                }
                case EffectForm.Heart:
                {
                    double a = u * 2 * Math.PI, far = (even > .5 ? 1 : Math.Sqrt(w) * .25 + .75) * size / 17, s = Math.Sin(a);
                    ax = 16 * s * s * s * far; ay = (13 * Math.Cos(a) - 5 * Math.Cos(2 * a) - 2 * Math.Cos(3 * a) - Math.Cos(4 * a) + 2.5) * far;
                    double flat = Long(ax, ay); if (flat == 0) flat = 1;
                    ox = ax / flat; oy = ay / flat; rx = -oy; ry = ox; break;
                }
                case EffectForm.Helix:
                {
                    double a = u * 6 * Math.PI, far = size * .35;
                    ox = Math.Cos(a); oy = 0; oz = Math.Sin(a); rx = -oz; ry = .12; rz = ox; ax = ox * far; ay = (u - .5) * 2 * size; az = oz * far; break;
                }
                case EffectForm.Wings:
                {
                    double side = i % 2 != 0 ? 1 : -1, a = .12 + 1.25 * u, far = (.34 + .5 * Math.Sin(Math.PI * Math.Min(1, .2 + u * .75))) * (1 - .35 * u) * w;
                    ox = side * Math.Sin(a); oy = -Math.Cos(a); oz = -.12 * u; rx = side * Math.Cos(a); ry = Math.Sin(a);
                    ax = (side * (.1 + .72 * u) + ox * far) * size; ay = (.42 * Math.Sin(Math.Min(1, u * 1.15) * 2.2) + oy * far) * size; az = (-.3 * u * u + oz * far) * size; break;
                }
                default:
                {
                    double c = n->choice == (int)EffectForm.Dome ? 1 - u : 1 - 2 * u, s = Math.Sqrt(Math.Max(0, 1 - c * c)), a = even > .5 ? i * Golden : w * Math.PI * 2;
                    double far = n->choice == (int)EffectForm.Ball ? size * Math.Pow(Chance(seed, i, 12), 1 / 3.0) : size;
                    ox = s * Math.Cos(a); oy = c; oz = s * Math.Sin(a); rx = -Math.Sin(a); rz = Math.Cos(a); ax = ox * far; ay = oy * far; az = oz * far; break;
                }
            }
            Tilt(ref ax, ref ay, ref az, f->tiltX, f->tiltY, 0); Tilt(ref ox, ref oy, ref oz, f->tiltX, f->tiltY, 0); Tilt(ref rx, ref ry, ref rz, f->tiltX, f->tiltY, 0);
            at[0] = ax; at[1] = ay; at[2] = az; away[0] = ox; away[1] = oy; away[2] = oz; round[0] = rx; round[1] = ry; round[2] = rz;
        }
        private static double Gauss(int seed, int i, int one, int two) => Math.Sqrt(-2 * Math.Log(1 - Chance(seed, i, one) * .9999)) * Math.Cos(2 * Math.PI * Chance(seed, i, two));
        private static void Knot(double b, double* x, double* y, double* z) { double k = .64 + .28 * Math.Cos(3 * b); *x = Math.Cos(2 * b) * k; *y = Math.Sin(2 * b) * k; *z = .28 * Math.Sin(3 * b); }

        /// <summary>How the particle is born. The layer it may be born of has its own births counted already.</summary>
        public static void Birth(EffectField* f, int i, EffectBirth* b)
        {
            *b = default; b->hit = -1;
            int seed = f->seed, count = f->count;
            double birth = f->start + i / (double)Math.Max(1, count - 1) * f->emissionDuration;
            if (f->waves > 0)
            {
                int each = (count + f->waves - 1) / f->waves;
                birth = f->start + i % f->waves * f->wavePause + i / f->waves / (double)Math.Max(1, each - 1) * f->emissionDuration;
            }
            b->life = f->particleLife * Mix(.8, 1.2, Chance(seed, i, 0));
            double sx, sy, sz, cvx = 0, cvy = 0, cvz = 0; bool carried = f->bornWhen >= 0;
            if (carried)
            {
                double* from = stackalloc double[6]; double time;
                if (!CameFrom(f, i, from, &time)) return;
                birth = time + Chance(seed, i, 13) * f->emissionDuration; sx = from[0]; sy = from[1]; sz = from[2]; cvx = from[3]; cvy = from[4]; cvz = from[5];
            }
            else ComesFrom(f, birth, &sx, &sy, &sz);
            double cos = Mix(1, Math.Cos(f->particleSpread * Rad), Chance(seed, i, 1)), sin = Math.Sqrt(Math.Max(0, 1 - cos * cos)), phi = Chance(seed, i, 2) * Math.PI * 2;
            double tx = sin * Math.Cos(phi), ty = cos, tz = sin * Math.Sin(phi); Tilt(ref tx, ref ty, ref tz, f->tiltX, f->tiltY, f->rotationStart);
            double speed = f->particleSpeed * Mix(.65, 1.15, Chance(seed, i, 3)) * f->strength, angle = Chance(seed, i, 4) * Math.PI * 2, aside = Math.Sqrt(Chance(seed, i, 5)) * f->emitterRadius;
            b->born = 1; b->birth = birth; b->random = Chance(seed, i, 9); b->vx = tx * speed; b->vy = ty * speed; b->vz = tz * speed;
            b->ox = sx + Math.Cos(angle) * aside; b->oy = sy; b->oz = sz + Math.Sin(angle) * aside; b->cx = sx; b->cy = sy; b->cz = sz; b->big = 1;
            double* at = stackalloc double[9];
            for (int k = 0; k < f->shapeCount; k++)
            {
                EffectStep* n = f->shapes + k; OnShape(f, n, i, at, at + 3, at + 6);
                double by = Mix(.8, 1.1, Chance(seed, i, 3)) * f->strength;
                b->ox += at[0]; b->oy += at[1]; b->oz += at[2];
                b->vx += (at[3] * n->b + at[6] * n->c) * by; b->vy += (at[4] * n->b + at[7] * n->c) * by; b->vz += (at[5] * n->b + at[8] * n->c) * by;
            }
            for (int k = 0; k < f->throwCount; k++) { EffectStep* n = f->throws + k; double by = Control(f, n, 0, b->random, -1) * f->strength; b->vx += n->a * by; b->vy += n->b * by; b->vz += n->c * by; }
            if (f->behind != 0)
            {   // the source is as the keys say at this moment, and so is what comes out of it
                var s = Posed(f, birth - f->from, 0, 0, 0, sx, sy, sz); s.Bring(ref b->ox, ref b->oy, ref b->oz); s.Swing(ref b->vx, ref b->vy, ref b->vz); b->big = s.deep;
            }
            if (carried) { b->vx += cvx * f->carry; b->vy += cvy * f->carry; b->vz += cvz * f->carry; }
            if (f->touched != 0) b->hit = FirstHit(f, b);
        }

        private static bool CameFrom(EffectField* f, int i, double* at, double* time)
        {
            EffectField* p = f->parent; if (p == null || f->deep > 4) return false;
            int parents = Math.Min(Crowd, p->count), which = p->count > Crowd ? (int)((long)(i % Crowd) * p->count / Crowd) : i % p->count;   // of a crowd only some have children: so does the Studio
            EffectBirth* b = p->births + which; if (b->born == 0) return false;
            double age = Math.Min(b->life, p->end - b->birth) - .0001;
            if (f->bornWhen == (int)EffectMoment.Hit) { age = FirstHit(p, b); if (age < 0 || b->birth + age > p->end) return false; }
            if (f->bornWhen == (int)EffectMoment.Along) { int each = Math.Max(1, (f->count + parents - 1) / parents); age *= (i / parents + Chance(f->seed, i, 14)) / each; }
            if (age < 0) return false;
            EffectState s; Placed(p, b, age, &s); Pulled(p, b, b->birth + age, &s);
            if (SwayAt(p, b->birth + age, out var sway)) { sway.Bring(ref s.x, ref s.y, ref s.z); sway.Swing(ref s.vx, ref s.vy, ref s.vz); }
            if (f->swell != 1) { double k = 1 / f->swell; s.x = f->swellX + (s.x - f->swellX) * k; s.y = f->swellY + (s.y - f->swellY) * k; s.z *= k; s.vx *= k; s.vy *= k; s.vz *= k; }   // it will be swollen with its own cloud
            at[0] = s.x; at[1] = s.y; at[2] = s.z; at[3] = s.vx; at[4] = s.vy; at[5] = s.vz; *time = b->birth + age; return true;
        }

        // ---- keys ----

        private const int Crowd = 2000;
        private static double Key(EffectField* f, EffectChannel channel, double at, double otherwise) => EffectKeys.Value(f->keys, f->keyCount, channel, at, otherwise);
        private static bool Told(EffectField* f, EffectChannel channel) => EffectKeys.Told(f->keys, f->keyCount, channel);
        /// <summary>Of a cloud the size and the turn in its keys are those of the whole of it.</summary>
        private static EffectSway Posed(EffectField* f, double at, double x, double y, double z, double cx, double cy, double cz) => EffectKeys.Pose(x, y, z, Key(f, EffectChannel.Scale, at, 1), Key(f, EffectChannel.Wide, at, 1), Key(f, EffectChannel.Tall, at, 1), Key(f, EffectChannel.Turn, at, 0), cx, cy, cz);

        /// <summary>Where the source of particles is. With keys the whole cloud goes along them from where its own numbers put it, unless its particles stay behind.</summary>
        public static void SourceAt(EffectField* f, double t, double* x, double* y, double* z) => SourceAt(f, t, null, x, y, z);
        private static void SourceAt(EffectField* f, double t, double* along, double* x, double* y, double* z)
        {
            double phase = Clamp01((t - f->from) / Math.Max(.001, f->runs - f->from)); *x = along != null ? along[0] : Mix(f->xStart, f->xEnd, phase); *y = along != null ? along[1] : Mix(f->yStart, f->yEnd, phase); *z = along != null ? along[2] : 0;
            if (f->keyCount == 0) return;
            for (int c = 0; c < 3; c++)
            {
                var channel = (EffectChannel)c; if (!Told(f, channel)) continue;
                double* to = c == 0 ? x : c == 1 ? y : z; double rest = c == 0 ? f->xStart : c == 1 ? f->yStart : 0;
                *to = f->behind != 0 ? Key(f, channel, t - f->from, 0) + (along != null ? along[c] - rest : 0) : along != null ? along[c] : rest;
            }
        }
        /// <summary>The same of a layer whose source goes its own way, too: along the curve of its path while it gives birth.</summary>
        private static void ComesFrom(EffectField* f, double t, double* x, double* y, double* z)
        {
            if (f->solid == 0 || f->pathUsed == 0) { SourceAt(f, t, null, x, y, z); return; }
            double* along = stackalloc double[3]; PathPoint(f, Clamp01((t - f->start) / Math.Max(.001, f->emissionDuration)), along, along + 1, along + 2); SourceAt(f, t, along, x, y, z);
        }
        /// <summary>The wind of a flight, and how much of what stays behind is still drawn after its source.</summary>
        private static void Pulled(EffectField* f, EffectBirth* b, double t, EffectState* s)
        {
            if (f->blow != 0) s->x -= f->blow * (t - b->birth);
            if (f->hold == 0 || f->behind == 0 || f->bornWhen >= 0) return;
            double x, y, z; ComesFrom(f, t, &x, &y, &z); s->x += f->hold * (x - b->cx); s->y += f->hold * (y - b->cy); s->z += f->hold * (z - b->cz);
        }
        /// <summary>How the keys have moved a cloud by a moment, about its source, and how many times larger it stands; false — it is not moved as a whole.</summary>
        public static bool SwayAt(EffectField* f, double t, out EffectSway s)
        {
            s = EffectSway.Still; bool keyed = f->keyCount > 0 && f->behind == 0; if (!keyed && f->swell == 1) return false;
            if (keyed)
            {
                double x, y, z, at = t - f->from; SourceAt(f, t, null, &x, &y, &z); double By(EffectField* l, EffectChannel c, double was) => Told(l, c) ? Key(l, c, at, 0) - was : 0;
                s = Posed(f, at, By(f, EffectChannel.X, x), By(f, EffectChannel.Y, y), By(f, EffectChannel.Z, z), x, y, z);
            }
            if (f->swell != 1) { double k = f->swell; s.wide *= k; s.tall *= k; s.deep *= k; s.x = f->swellX + (s.x - f->swellX) * k; s.y = f->swellY + (s.y - f->swellY) * k; s.z *= k; }
            return true;
        }

        /// <summary>A point of the way of a layer: an arc, a sweep that comes back, a spiral or a broken line.</summary>
        public static void PathPoint(EffectField* l, double p, double* px, double* py, double* pz)
        {
            double dx = l->xEnd - l->xStart, dy = l->yEnd - l->yStart, bend = l->trailCurve, q = 1 - p, x = dx * p, y = dy * p, z = 0;
            switch ((EffectPath)l->path)
            {
                case EffectPath.Sweep: z = Math.Sin(2 * Math.PI * p) * bend * .32; x += 3 * q * p * bend; y += q * p * (2 * p - 1) * bend * .6; break;
                case EffectPath.Spiral: { double a = 4 * Math.PI * p; z = bend * Math.Sin(Math.PI * p); x += bend * q * (Math.Cos(a) - 1); y += bend * q * Math.Sin(a); break; }
                case EffectPath.Lightning:
                {
                    double step = p * 16; int i = (int)Math.Floor(step); double far = Long(dx, dy); if (far == 0) far = 1;
                    double one = i <= 0 || i >= 16 ? 0 : Chance(l->seed, i, 11) * 2 - 1, two = i + 1 <= 0 || i + 1 >= 16 ? 0 : Chance(l->seed, i + 1, 11) * 2 - 1, shift = bend * Mix(one, two, step - i) / far;
                    z = bend * Math.Sin(5 * Math.PI * p); x -= dy * shift; y += dx * shift; break;
                }
                default: y += Math.Sin(Math.PI * p) * bend; break;
            }
            Tilt(ref x, ref y, ref z, l->tiltX, l->tiltY, 0);
            *px = l->xStart + x; *py = l->yStart + y; *pz = z;
        }

        // ---- movement ----

        private static double Field(double x, double y, double z, double k) => Math.Sin(x + 1.7 * k) * Math.Cos(1.3 * y - .9 * k) + Math.Sin(.9 * y + 2.1 * z + k) * .7 + Math.Cos(1.7 * z - 1.1 * x + 2.3 * k) * .6;
        private static double Twice(double x, double y, double z, double k) => Field(x, y, z, k) + .45 * Field(2.1 * x + 3.1, 2.1 * y - 1.7, 2.1 * z + .6, k + 2.4);
        /// <summary>A whirl without sources: particles go round each other and never gather in heaps.</summary>
        public static void Curl(double x, double y, double z, double* o)
        {
            const double e = .05, d = 1 / (2 * e);
            o[0] = (Twice(x, y + e, z, 2) - Twice(x, y - e, z, 2) - Twice(x, y, z + e, 1) + Twice(x, y, z - e, 1)) * d * .4;
            o[1] = (Twice(x, y, z + e, 0) - Twice(x, y, z - e, 0) - Twice(x + e, y, z, 2) + Twice(x - e, y, z, 2)) * d * .4;
            o[2] = (Twice(x + e, y, z, 1) - Twice(x - e, y, z, 1) - Twice(x, y + e, z, 0) + Twice(x, y - e, z, 0)) * d * .4;
        }

        private static void Chaos(int kind, double x, double y, double z, double* o)
        {
            if (kind == 0)
            {
                double a = (x * .77 - y * .25) * 26, b = (x + y * .3) * 26, c = (z + 1) * 25, p = 10 * (b - a), q = a * (28 - c) - b;
                o[0] = (.3 * p + .25 * q) / 12.506 * .35; o[1] = (.77 * q - p) / 12.506 * .35; o[2] = (a * b - 8 / 3.0 * c) / 25 * .35;
            }
            else if (kind == 1)
            {
                double a = x * 1.6, b = y * 1.6, c = z * 1.25 + .7;
                o[0] = ((c - .7) * a - 3.5 * b) / 1.6; o[1] = (3.5 * a + (c - .7) * b) / 1.6; o[2] = (.6 + .95 * c - c * c * c / 3 - (a * a + b * b) * (1 + .25 * c) + .1 * c * a * a * a) / 1.25;
            }
            else if (kind == 2)
            {
                double a = x * 4.2, b = y * 4.2, c = z * 4.2;
                o[0] = (Math.Sin(b) - .19 * a) / 4.2 * 5; o[1] = (Math.Sin(c) - .19 * b) / 4.2 * 5; o[2] = (Math.Sin(a) - .19 * c) / 4.2 * 5;
            }
            else
            {
                double a = x * 9 - 3, b = y * 9 - 3, c = z * 9 - 3;
                o[0] = (-1.89 * a - 4 * b - 4 * c - b * b) / 9 * .45; o[1] = (-1.89 * b - 4 * c - 4 * a - c * c) / 9 * .45; o[2] = (-1.89 * c - 4 * a - 4 * b - a * a) / 9 * .45;
            }
        }

        /// <summary>How far a point is from an obstacle and which way leads out of it, {far, x, y, z}; less than nothing — the point has got into it.</summary>
        private static void Away(EffectStep* p, double x, double y, double z, double* o)
        {
            var form = (EffectBody)(p->choice & 3); double c = Math.Cos(p->f), s = Math.Sin(p->f), k = Math.Cos(p->g), m = Math.Sin(p->g), dx = x - p->a, dy = y - p->b, dz = z - p->c, half = p->d, up = c * dy - s * dx;
            double a = c * dx + s * dy, b = k * up + m * dz, d = k * dz - m * up, far = b;
            if (form == EffectBody.Plane) { a = d = 0; b = 1; }
            else
            {
                if (form == EffectBody.Pillar) { double e = Math.Max(0, p->e - half); b -= Clamp(b, -e, e); }
                if (form == EffectBody.Box)
                {
                    double ea = Math.Abs(a) - half, eb = Math.Abs(b) - p->e, ed = Math.Abs(d) - half; far = Math.Max(ea, Math.Max(eb, ed)); bool into = far <= 0, first = ea == far, second = eb == far && !first;
                    a = (a < 0 ? -1 : 1) * (into ? first ? 1 : 0 : Math.Max(0, ea)); b = (b < 0 ? -1 : 1) * (into ? second ? 1 : 0 : Math.Max(0, eb)); d = (d < 0 ? -1 : 1) * (into ? first || second ? 0 : 1 : Math.Max(0, ed));
                }
                double all = Long(a, b, d);
                if (form != EffectBody.Box) far = all - half; else if (far > 0) far = all;
                if (all > 1e-6) { a /= all; b /= all; d /= all; } else { a = 1; b = d = 0; }
            }
            double turned = k * b - m * d, way = (p->choice & 4) != 0 ? -1 : 1;
            o[0] = far * way - p->j; o[1] = (c * a - s * turned) * way; o[2] = (s * a + c * turned) * way; o[3] = (m * b + k * d) * way;
        }

        /// <summary>A step of the clock; true — the particle has met a floor or an obstacle.</summary>
        private static bool Step(EffectField* f, EffectBirth* b, EffectState* s, double dt, double time)
        {
            double drag = f->drag, gravity = f->gravity, x = s->x, y = s->y, z = s->z, vx = s->vx, vy = s->vy, vz = s->vz; bool hit = false;
            double k = drag < .0001 ? dt : (1 - Math.Exp(-drag * dt)) / drag, before = y;
            x += vx * k; z += vz * k; y += vy * k - gravity * (drag < .0001 ? dt * dt / 2 : (dt - k) / drag);
            vx *= 1 - drag * k; vz *= 1 - drag * k; vy = vy * (1 - drag * k) - gravity * k;
            double* whirl = stackalloc double[4];
            for (int i = 0; i < f->motionCount; i++)
            {
                EffectStep* n = f->motion + i; double v = Control(f, n, time / b->life, b->random, -1), h = dt * v, ax = vx, ay = vy, az = vz;
                switch (n->kind)
                {
                    case EffectKind.Wind: vx += n->a * h; vy += n->b * h; vz += n->c * h; break;
                    case EffectKind.Gravity: vy -= n->a * h; break;
                    case EffectKind.Vortex: { double c = Math.Cos(n->a * h), r = Math.Sin(n->a * h); vx = c * ax - r * az; vz = r * ax + c * az; break; }
                    case EffectKind.Turbulence:
                    {
                        double phase = 2 * Math.PI * (n->b * time + b->random), by = h * n->a;
                        vx += by * Math.Sin(phase); vy += by * Math.Cos(phase * 1.17); vz += by * Math.Sin(phase * .79); break;
                    }
                    case EffectKind.Curl:
                    {
                        double at = (time + b->birth + f->late) * n->c;   // the winds of the last round go on as they went
                        Curl((x + b->ox) * n->b + f->seed * .37, (y - at) * n->b, (z + b->oz) * n->b + at * .6, whirl);
                        vx += whirl[0] * n->a * h; vy += whirl[1] * n->a * h; vz += whirl[2] * n->a * h; break;
                    }
                    case EffectKind.Attract:
                    {
                        double dx = n->a - x - b->ox, dy = n->b - y, dz = n->c - z - b->oz, far = Long(dx, dy, dz), pull = n->d * h / Math.Max(.05, far) * Smooth(far / Math.Max(.001, n->e));
                        vx += dx * pull; vy += dy * pull; vz += dz * pull;
                        if (far < n->e) { double calm = Math.Exp(-8 * h * (1 - far / n->e)); vx *= calm; vy *= calm; vz *= calm; }
                        break;
                    }
                    case EffectKind.Orbit:
                    {
                        bool flat = n->choice == 1; double rx = x + b->ox - b->cx, ry = flat ? y - b->cy : z + b->oz, r = Math.Max(.05, Long(rx, ry)), ux = rx / r, uy = ry / r;
                        double va = vx, vb = flat ? vy : vz, round = -uy * va + ux * vb, turn = (n->a - round) * (1 - Math.Exp(-6 * h)), into = -n->b * h;
                        vx = va - uy * turn + ux * into;
                        if (flat) { vy = vb + ux * turn + uy * into; vz += n->c * h; } else { vz = vb + ux * turn + uy * into; vy += n->c * h; }
                        break;
                    }
                    case EffectKind.Chaos:
                    {
                        double by = 1 / Math.Max(.01, n->a), keep = Clamp01(v), fast = n->b * n->a;
                        Chaos(n->choice, Clamp((x + b->ox - b->cx) * by, -1.6, 1.6), Clamp((z + b->oz) * by, -1.6, 1.6), Clamp((y - b->cy) * by, -1.6, 1.6), whirl);
                        vx += (whirl[0] * fast - vx) * keep; vz += (whirl[1] * fast - vz) * keep; vy += (whirl[2] * fast - vy) * keep; break;
                    }
                    case EffectKind.Brake: { double calm = Math.Exp(-n->a * h); vx *= calm; vy *= calm; vz *= calm; break; }
                }
                if (n->kind == EffectKind.Floor)
                {
                    if (y < n->a && vy < 0 && before >= n->a - 1e-8) { hit = true; y = n->a + (n->a - y) * n->b * v; vy *= -n->b * v; vx *= 1 - n->c; vz *= 1 - n->c; }
                }
                else if (n->kind == EffectKind.Block)
                {
                    Away(n, x + b->ox, y, z + b->oz, whirl); double nx = whirl[1], ny = whirl[2], nz = whirl[3]; if (whirl[0] >= 0) continue;
                    x -= nx * whirl[0]; y -= ny * whirl[0]; z -= nz * whirl[0]; double into = vx * nx + vy * ny + vz * nz; if (into >= 0) continue;
                    double back = n->h * v, sx = vx - nx * into, sy = vy - ny * into, sz = vz - nz * into, slide = Long(sx, sy, sz), keep = slide > 1e-6 ? Math.Max(0, 1 + n->i * (1 + back) * into / slide) : 0;
                    hit = true; vx = sx * keep - nx * into * back; vy = sy * keep - ny * into * back; vz = sz * keep - nz * into * back;
                }
                else { x += (vx - ax) * dt / 2; y += (vy - ay) * dt / 2; z += (vz - az) * dt / 2; }
            }
            s->x = x; s->y = y; s->z = z; s->vx = vx; s->vy = vy; s->vz = vz; return hit;
        }

        private static void Begin(EffectBirth* b, EffectState* s) { *s = default; s->y = b->oy; s->vx = b->vx; s->vy = b->vy; s->vz = b->vz; }
        private static double Middle(int i) => i / 60.0 + 1 / 120.0;

        private static double FirstHit(EffectField* f, EffectBirth* b)
        {
            bool stops = false; for (int i = 0; i < f->motionCount; i++) stops |= f->motion[i].kind == EffectKind.Floor || f->motion[i].kind == EffectKind.Block;
            if (!stops) return -1;
            EffectState s; Begin(b, &s);
            for (int i = 0, n = (int)Math.Floor(b->life * 60); i < n; i++) if (Step(f, b, &s, 1 / 60.0, Middle(i))) return (i + 1) / 60.0;
            return -1;
        }

        /// <summary>Where a particle is at an age and how fast it goes, counted from its birth.</summary>
        public static void Placed(EffectField* f, EffectBirth* b, double age, EffectState* s)
        {
            if (f->motionCount > 0)
            {
                int whole = (int)Math.Floor(age * 60); Begin(b, s);
                for (int i = 0; i < whole; i++) Step(f, b, s, 1 / 60.0, Middle(i));
                Rest(f, b, s, age, whole); return;
            }
            double d = f->drag, left = d < .0001 ? 1 : Math.Exp(-d * age), way = d < .0001 ? age : (1 - left) / d;
            s->x = b->ox + b->vx * way; s->y = b->oy + b->vy * way + (d < .0001 ? -.5 * f->gravity * age * age : -f->gravity * (age - way) / d); s->z = b->oz + b->vz * way;
            s->vx = b->vx * left; s->vy = b->vy * left - f->gravity * way; s->vz = b->vz * left;
        }
        private static void Rest(EffectField* f, EffectBirth* b, EffectState* s, double age, int whole)
        {
            double rest = age - whole / 60.0; if (rest > 0) Step(f, b, s, rest, whole / 60.0 + rest / 2);
            s->x += b->ox; s->z += b->oz;
        }

        /// <summary>The same, going on from where the particle was counted to the last time. What is between whole steps never goes back into the count.</summary>
        private static void Moved(EffectField* f, int index, EffectBirth* b, double age, EffectState* s)
        {
            if (f->motionCount == 0 || f->states == null) { Placed(f, b, age, s); return; }
            int whole = (int)Math.Floor(age * 60); EffectState* kept = f->states + index; double* track = f->track == null ? null : f->track + (long)index * f->trackSteps * 6;
            if (track != null)
            {
                if (kept->done < 0) { Begin(b, kept); Note(track, 0, kept); }
                while (kept->done < whole) { int i = kept->done; Step(f, b, kept, 1 / 60.0, Middle(i)); kept->done = i + 1; Note(track, i + 1, kept); }
                double* at = track + whole * 6; s->x = at[0]; s->y = at[1]; s->z = at[2]; s->vx = at[3]; s->vy = at[4]; s->vz = at[5];
            }
            else
            {
                if (kept->done < 0 || kept->done > whole) { Begin(b, kept); kept->done = 0; }
                while (kept->done < whole) { int i = kept->done; Step(f, b, kept, 1 / 60.0, Middle(i)); kept->done = i + 1; }
                *s = *kept;
            }
            Rest(f, b, s, age, whole);
        }
        private static void Note(double* track, int i, EffectState* s) { double* at = track + i * 6; at[0] = s->x; at[1] = s->y; at[2] = s->z; at[3] = s->vx; at[4] = s->vy; at[5] = s->vz; }

        private static double Framed(EffectField* f, double t) => f->framed == 0 ? t : f->start + Math.Floor((t - f->start) * f->frames + 1e-6) / f->frames;

        // ---- looks ----

        private static double Flared(double beat, double own, double strength)
        {
            double i = Math.Floor(beat), v = beat - i, lit = Hash(i * 1.7 + own * 91) > .45 ? Math.Max(Math.Exp(-v * 6), Math.Exp(-Math.Abs(v - .35) * 16) * .8) : 0;
            return i - Math.Floor(i / 64) * 64 + Math.Min(.99, lit * strength);
        }
        private static EffectColour Between(EffectColour a, EffectColour b, double t) => new EffectColour(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t);
        /// <summary>A colour dyed by a matter: its brightness says which of the four colours it takes.</summary>
        internal static EffectColour Dyed(EffectColour c, EffectStep* n, double k)
        {
            double v = Clamp01(Math.Sqrt(Math.Max(0, c.r * .3 + c.g * .59 + c.b * .11)) + n->b) * 2.999, w = n->a * k, more = 1 + n->c * Smooth((v / 2.999 - .5) / .45);
            EffectColour to = Between(v < 1 ? n->one : v < 2 ? n->two : n->three, v < 1 ? n->two : v < 2 ? n->three : n->four, v - Math.Floor(v));
            return new EffectColour(c.r + (to.r * more - c.r) * w, c.g + (to.g * more - c.g) * w, c.b + (to.b * more - c.b) * w);
        }

        /// <summary>A particle at a moment; what was counted before is used again, so going forward costs one step.</summary>
        public static void At(EffectField* f, int index, double t, EffectParticle* p)
        {
            p->alive = 0; t = Framed(f, t);
            EffectBirth* b = f->births + index; if (b->born == 0) return;
            double age = t - b->birth, life = b->life; if (age < 0 || age >= life || t > f->end) return;
            EffectState s; Moved(f, index, b, age, &s); Pulled(f, b, t, &s);
            double way = age / life, fade = Clamp01((1 - way) / .3); int seed = f->seed;
            *p = default; p->alive = 1; p->index = index; p->age = age; p->life = life; p->random = b->random;
            p->x = s.x; p->y = s.y; p->z = s.z; p->vx = s.vx; p->vy = s.vy; p->vz = s.vz;
            p->size = Mix(f->particleSize, f->sizeEnd, way) * Mix(.75, 1.25, Chance(seed, index, 6)) * b->big; p->alpha = f->eaten != 0 ? 1 : fade * fade * (3 - 2 * fade);
            p->spin = Chance(seed, index, 7) * 360 + age * f->spin; p->spinY = Chance(seed, index, 8) * 360 + age * f->spin * .73; p->bolt = 1;
            double fell = b->hit >= 0 && age >= b->hit ? age - b->hit : -1, mix = 0; int painted = 0; EffectStep* gradient = null;
            for (int i = 0; i < f->lookCount; i++)
            {
                EffectStep* n = f->looks + i; double v = Control(f, n, way, b->random, fell);
                switch (n->kind)
                {
                    case EffectKind.Size: p->size = Math.Min(20, p->size * (n->a + (n->b - n->a) * v)); break;
                    case EffectKind.Opacity: p->alpha *= n->a + (n->b - n->a) * v; break;
                    case EffectKind.Color: case EffectKind.Ramp: gradient = n; mix = v; break;
                    case EffectKind.Glow: p->glow = n->a * v; break;
                    case EffectKind.Stretch: p->stretch = n->a * v; p->most = n->b; p->always = n->c * v; break;
                    case EffectKind.Bolt: p->bolt = v; break;
                    case EffectKind.Erode: p->erode = v; break;
                    case EffectKind.Pop: p->size *= Math.Max(.02, 1 - Math.Exp(-n->b * 1.6 * age) * Math.Cos(2 * Math.PI * n->b * age) * n->a * v - (age < .02 ? .5 * n->a * v : 0)); break;
                    case EffectKind.Flare: p->paint[painted++] = (float)Flared(age * n->b + b->random * 37, b->random, v); break;
                    default: p->paint[painted++] = (float)v; break;
                }
            }
            p->colour = f->tint;
            if (gradient != null)
            {
                double at = Clamp(mix, 0, .99999) * (gradient->kind == EffectKind.Ramp ? 3 : 1); int i = (int)Math.Floor(at);
                p->colour = Between(i == 0 ? gradient->one : i == 1 ? gradient->two : gradient->three, i == 0 ? gradient->two : i == 1 ? gradient->three : gradient->four, at - i);
            }
            if (f->lamped != 0) p->lamp = Control(f, &f->lamp, way, b->random, fell);
        }

        // ---- turning and the numbers for the video card ----

        private struct Spin { public double x, y, z, w; public Spin(double x, double y, double z, double w) { this.x = x; this.y = y; this.z = z; this.w = w; } }
        private static Spin Euler(double x, double y, double z)
        {
            double a = Math.Cos(x / 2), b = Math.Cos(y / 2), c = Math.Cos(z / 2), d = Math.Sin(x / 2), e = Math.Sin(y / 2), g = Math.Sin(z / 2);
            return new Spin(d * b * c + a * e * g, a * e * c - d * b * g, a * b * g + d * e * c, a * b * c - d * e * g);
        }
        private static Spin Times(Spin a, Spin b) => new Spin(a.x * b.w + a.w * b.x + a.y * b.z - a.z * b.y, a.y * b.w + a.w * b.y + a.z * b.x - a.x * b.z, a.z * b.w + a.w * b.z + a.x * b.y - a.y * b.x, a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z);
        /// <summary>The shortest turn from the upright axis (``up``) or from the viewer to a direction of length one.</summary>
        private static Spin To(bool up, double x, double y, double z)
        {
            double r = (up ? y : z) + 1; Spin q;
            if (r < 2.220446049250313e-16) q = up ? new Spin(0, 0, 1, 0) : new Spin(0, -1, 0, 0);
            else q = up ? new Spin(z, 0, -x, r) : new Spin(-y, x, 0, r);
            double k = 1 / Math.Sqrt(q.x * q.x + q.y * q.y + q.z * q.z + q.w * q.w); return new Spin(q.x * k, q.y * k, q.z * k, q.w * k);
        }
        private static Spin Upright(double angle) => new Spin(0, Math.Sin(angle / 2), 0, Math.Cos(angle / 2));
        private static Spin Across(double angle) => new Spin(0, 0, Math.Sin(angle / 2), Math.Cos(angle / 2));

        /// <summary>A particle as the video card takes it; also gives it the colour of the lines that are drawn from it.</summary>
        public static void Write(EffectField* f, double t, double seen, double scale, EffectParticle* p, EffectInstance* o)
        {
            double s = p->size * scale, fast = p->stretch > 0 ? Math.Min(p->most, Long(p->vx, p->vy, p->vz) * p->stretch) : 0, far = 1 + fast + p->always;
            *o = default; o->x = (float)p->x; o->y = (float)p->y; o->z = (float)p->z; o->index = p->index;
            o->sx = (float)(s * (f->picture != 0 ? f->aspect : 1)); o->sy = (float)(s * far * (f->droplet != 0 && far == 1 ? 1.5 : 1)); o->sz = (float)s;
            o->r = (float)p->colour.r; o->g = (float)p->colour.g; o->b = (float)p->colour.b; o->a = (float)(p->alpha * seen);
            o->random = (float)p->random; o->age = (float)(p->age / p->life); o->erode = (float)p->erode; o->glow = (float)p->glow;
            for (int i = 0; i < 12 && i < f->paints; i++) o->more[i] = (float)p->paint[i];
            Spin q = default; EffectTurn turn = EffectTurn.Own;
            if (f->face != 0)
            {
                double x = 0, y = 1, z = 0;
                if (f->faceBy == 1) { x = p->vx; y = p->vy; z = p->vz; }
                else if (f->faceBy == 0) { double mz; SourceAt(f, t, &x, &y, &mz); x = p->x - x; y = p->y - y; z = p->z; }
                Unit(ref x, ref y, ref z);
                if (f->faceRise != 0) { x += (0 - x) * f->faceRise; y += (1 - y) * f->faceRise; z += (0 - z) * f->faceRise; Unit(ref x, ref y, ref z); }
                double own = (f->faceRoll + p->age * f->spin) * Rad;
                if (f->facePlate != 0) q = Times(To(false, x, y, z), Across(own));
                else if (f->solid != 0) q = Times(To(true, x, y, z), Upright(own + p->random * 6.2832));
                else { turn = EffectTurn.Along; q = new Spin(x, y, z, own); }
            }
            else if (f->shell != 0) q = Times(Euler(f->tiltX * Rad, f->tiltY * Rad, f->rotationStart * Rad), Upright(p->random * (f->shellStill != 0 ? 0 : 6.2832) + p->age * f->spin * Rad));
            else if (f->flat != 0) q = Euler(f->flatX * Rad, f->flatY * Rad, (f->upright != 0 ? f->rotationStart + p->age * f->spin : p->spin) * Rad);
            else if (fast > .02 && f->solid != 0) { double k = 1 / Long(p->vx, p->vy, p->vz); q = To(true, p->vx * k, p->vy * k, p->vz * k); }
            else if (fast > .02) { turn = EffectTurn.Along; q = new Spin(p->vx, p->vy, p->vz, 0); }
            else if (f->solid != 0 || f->tumbling != 0) q = Euler(p->spin * Rad, p->spinY * Rad, p->spin * .37 * Rad);
            else if (f->volume != 0) { turn = EffectTurn.Viewer; q = new Spin(0, 0, 0, 0); }
            else { turn = EffectTurn.Viewer; q = new Spin(0, 0, 0, ((f->sheet != 0 && f->sheetOwn == 0) || f->upright != 0 ? f->rotationStart + p->age * f->spin : p->spin) * Rad); }
            o->turn = (float)turn; o->qx = (float)q.x; o->qy = (float)q.y; o->qz = (float)q.z; o->qw = (float)q.w;
            p->line = p->colour; for (int i = 0; i < f->dyeCount && f->lines != 0; i++) { int at = f->dyes[i].choice; p->line = Dyed(p->line, f->dyes + i, p->paint[at]); }
        }
        private static void Unit(ref double x, ref double y, ref double z) { double k = x * x + y * y + z * z; if (k < 1e-8) { x = 0; y = 1; z = 0; return; } k = 1 / Math.Sqrt(k); x *= k; y *= k; z *= k; }

        /// <summary>Names of those that live and have a size, in the order of their numbers.</summary>
        public static int Living(EffectParticle* list, int count, int* living) { int n = 0; for (int i = 0; i < count; i++) if (list[i].alive != 0 && list[i].size > 0) living[n++] = i; return n; }

        /// <summary>Puts the farthest first: what lies over what is seen only when they are drawn in this order. ``spare`` — as many places again.</summary>
        public static void Sort(EffectParticle* list, int* order, int n, double* back, double* deep, int* spare)
        {
            if (n > Few) { Sift(list, order, n, back, (uint*)deep, spare); return; }
            for (int i = 0; i < n; i++) { EffectParticle* p = list + order[i]; deep[order[i]] = p->x * back[0] + p->y * back[1] + p->z * back[2]; }
            int* from = order, to = spare;
            for (int wide = 1; wide < n; wide *= 2)
            {
                for (int start = 0; start < n; start += wide * 2)
                {
                    int a = start, mid = Math.Min(start + wide, n), b = mid, end = Math.Min(start + wide * 2, n);
                    for (int k = start; k < end; k++) to[k] = a < mid && (b >= end || deep[from[a]] <= deep[from[b]]) ? from[a++] : from[b++];
                }
                int* other = from; from = to; to = other;
            }
            if (from != order) for (int i = 0; i < n; i++) order[i] = from[i];
        }

        private const int Few = 2000;
        /// <summary>The same for a crowd: by eleven signs of the distance at a time, so a hundred thousand take no longer than they are many.</summary>
        private static void Sift(EffectParticle* list, int* order, int n, double* back, uint* keys, int* spare)
        {
            const int Wide = 2048; int* many = stackalloc int[Wide * 3]; for (int i = 0; i < Wide * 3; i++) many[i] = 0;
            for (int i = 0; i < n; i++)
            {
                EffectParticle* p = list + order[i]; float far = (float)(p->x * back[0] + p->y * back[1] + p->z * back[2]); uint k = *(uint*)&far; k = (k & 0x80000000u) != 0 ? ~k : k | 0x80000000u; keys[order[i]] = k;
                many[k & 2047]++; many[Wide + (k >> 11 & 2047)]++; many[Wide * 2 + (k >> 22)]++;
            }
            int* from = order, to = spare;
            for (int pass = 0; pass < 3; pass++)
            {
                int* at = many + pass * Wide; int sum = 0; for (int i = 0; i < Wide; i++) { int c = at[i]; at[i] = sum; sum += c; }
                int by = pass * 11; for (int i = 0; i < n; i++) to[at[keys[from[i]] >> by & 2047]++] = from[i];
                int* other = from; from = to; to = other;
            }
            for (int i = 0; i < n; i++) order[i] = from[i];
        }

        /// <summary>The way a particle has come, from its head back: ``steps`` parts of it, three numbers for every point.</summary>
        public static void WayBack(EffectField* f, int index, double t, double* points)
        {
            t = Framed(f, t); EffectBirth* b = f->births + index; double age = t - b->birth, far = Math.Min(f->tailTime, age); int steps = f->tailParts; EffectState s;
            for (int i = 0; i <= steps; i++) { Moved(f, index, b, Math.Max(0, age - far * i / steps), &s); Pulled(f, b, b->birth + Math.Max(0, age - far * i / steps), &s); points[i * 3] = s.x; points[i * 3 + 1] = s.y; points[i * 3 + 2] = s.z; }
        }
    }
}
