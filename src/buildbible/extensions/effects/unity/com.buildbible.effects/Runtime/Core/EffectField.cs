using System;

namespace BuildBible.Effects
{
    public enum EffectKind
    {
        None, Shape, Waves, Born, Throw, Frames, Tail, Web, Bolt, Flat, Face, Ink, Glow,
        Wind, Gravity, Vortex, Turbulence, Curl, Attract, Orbit, Chaos, Brake, Floor, Block,
        Size, Opacity, Color, Ramp, Lamp, Stretch, Pop, Erode,
        Warp, Twist, Repeat, Texture, Mask, Tones, Hue, Heat, Sheet, Stream, Tinge, Flare, Bend,
        Curve, Wave, Kick, Flicker, Window, Touch, Bell, Spring,
    }
    public enum EffectForm { Ring, Disc, Sphere, Ball, Line, Box, Dome, Helix, Wings, Gauss, Sunflower, Knot, Heart }
    public enum EffectBody { Plane, Ball, Pillar, Box }
    public enum EffectMoment { Death, Hit, Along }
    public enum EffectPath { Arc, Sweep, Spiral, Lightning }
    public enum EffectAim { Point, Middle, Next, Near, Axis }
    /// <summary>How a particle is turned: as its quaternion says; to the viewer by an angle; to the viewer, its top along a way.</summary>
    public enum EffectTurn { Own, Viewer, Along }

    public struct EffectColour { public double r, g, b; public EffectColour(double r, double g, double b) { this.r = r; this.g = g; this.b = b; } }

    /// <summary>A node as numbers: what it is, what leads it and up to ten values of its own (said where they are read).</summary>
    public struct EffectStep
    {
        public EffectKind kind;
        /// <summary>The form, the attractor, the axis — whatever the node has to choose from.</summary>
        public int choice;
        /// <summary>The signals that lead it, from the first to the last, in the list of signals.</summary>
        public int signals, signalCount;
        /// <summary>Where the signals begin: 0 — one, 1 — the life, 2 — the number of chance.</summary>
        public int source;
        public double a, b, c, d, e, f, g, h, i, j;
        public EffectColour one, two, three, four;
    }

    /// <summary>How a particle is born.</summary>
    public struct EffectBirth
    {
        public int born;
        public double birth, life, random, vx, vy, vz, ox, oy, oz, cx, cy, cz;
        /// <summary>How many times larger the source was when it was born.</summary>
        public double big;
        /// <summary>The age at which it first meets a floor or an obstacle; below zero — never.</summary>
        public double hit;
    }

    /// <summary>A particle that is led by nodes, counted up to a whole step of the clock.</summary>
    public struct EffectState { public double x, y, z, vx, vy, vz; public int done; }

    /// <summary>A particle at a moment.</summary>
    public unsafe struct EffectParticle
    {
        public int alive, index;
        public double x, y, z, vx, vy, vz, size, alpha, spin, spinY, random, age, life, erode, glow, stretch, most, always, bolt, lamp;
        /// <summary>``line`` — the colour of the lines drawn from it: dyed here, for a line has no program with nodes.</summary>
        public EffectColour colour, line;
        /// <summary>How many nodes of the picture a particle has room for.</summary>
        public const int Paints = 24;
        public fixed float paint[Paints];
    }

    /// <summary>A particle as the video card takes it: eight times four numbers. The place and the turn are of the Studio: z goes to the viewer.</summary>
    public unsafe struct EffectInstance
    {
        public float x, y, z, turn;
        public float qx, qy, qz, qw;
        public float sx, sy, sz, index;
        public float r, g, b, a;
        public float random, age, erode, glow;
        public fixed float more[12];
    }

    /// <summary>A layer as plain numbers and places in memory: what the counting reads for every particle.</summary>
    public unsafe struct EffectField
    {
        public double start, end, xStart, xEnd, yStart, yEnd, rotationStart, tiltX, tiltY, spin;
        public double particleLife, emissionDuration, emitterRadius, particleSpeed, particleSpread, gravity, drag, particleSize, sizeEnd, strength, trailCurve;
        public double frames, wavePause, carry;
        public double flatX, flatY, faceRise, faceRoll, aspect, lift;
        public double tailTime, tailWidth;
        public double from, runs, late, hold, blow, swell, swellX, swellY;
        public double boltX, boltY, boltZ, boltJag, boltWidth, boltRate;
        public double webReach, webWidth, webBright;
        public EffectColour tint;
        public int seed, count, solid, path, pathUsed, waves, bornWhen, touched, eaten;
        public int framed, flat, face, faceBy, facePlate, tail, tailParts, web, bolt, boltForks, sheet, sheetOwn, shell, shellStill, volume, upright, tumbling, picture, droplet, paints, lines;
        public int behind, lamped, air;
        public EffectKey* keys;
        public int keyCount;
        public EffectStep lamp;
        public EffectStep* shapes, throws, motion, looks, dyes, signals;
        public int shapeCount, throwCount, motionCount, lookCount, dyeCount, signalCount;
        public EffectBirth* births;
        public EffectState* states;
        /// <summary>Whole steps of every particle, kept while there are tails: [x, y, z, vx, vy, vz] one after another.</summary>
        public double* track;
        public int trackSteps;
        /// <summary>The layer its particles are born of.</summary>
        public EffectField* parent;
        /// <summary>A layer is asked for particles born of it: then there is none of it to be born in a circle.</summary>
        public int deep;
    }
}
