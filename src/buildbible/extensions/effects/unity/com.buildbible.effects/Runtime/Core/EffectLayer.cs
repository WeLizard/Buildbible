using System;

namespace BuildBible.Effects
{
    /// <summary>A node of the graph of particles as it stands in the file: numbers and words by their names.</summary>
    [Serializable]
    public sealed class EffectNode
    {
        public string id = "", type = "", from = "", drive = "";
        public bool enabled = true;
        public string[] numberKeys = Array.Empty<string>();
        public double[] numbers = Array.Empty<double>();
        public string[] wordKeys = Array.Empty<string>();
        public string[] words = Array.Empty<string>();

        public double Number(string key) { int i = Array.IndexOf(numberKeys, key); return i < 0 ? 0 : numbers[i]; }
        internal EffectNode Copy() => (EffectNode)MemberwiseClone();
        public string Word(string key) { int i = Array.IndexOf(wordKeys, key); return i < 0 ? "" : words[i]; }
    }

    /// <summary>A layer of particles of an effect, every value as the file says it. No part of an engine is known here.</summary>
    [Serializable]
    public sealed class EffectLayer
    {
        public string id = "", name = "", asset = "";
        public bool visible = true, additive, square;
        /// <summary>mesh3d: a body in space; else a flat picture that looks at the viewer (burst3d).</summary>
        public bool solid;
        /// <summary>meshShape of a body, burstShape of a flat one.</summary>
        public string form = "soft";
        public string easing = "linear", trailPath = "arc", tint = "#ffffff", output = "source";
        public double start, end = 1, z, xStart, xEnd, yStart, yEnd, scaleStart = 1, scaleEnd = 1, rotationStart, opacityStart = 1, opacityEnd = 1, fadeIn, fadeOut, tiltX, tiltY;
        public double particleLife = .8, emissionDuration, emitterRadius = .05, particleSpeed = 2, particleSpread = 65, gravity = 5, drag = .3, particleSize = .15, sizeEnd = .04, spin = 180, strength = 1, trailCurve = 1;
        public int particleCount = 24, seed = 1;
        /// <summary>Width of the picture over its height; 1 when there is none.</summary>
        public double aspect = 1;
        /// <summary>It is drawn for the light of the camera: colours brighter than the screen can show are kept.</summary>
        public bool lit;
        public EffectNode[] nodes = Array.Empty<EffectNode>();
        /// <summary>The keys of the layer, by their seconds.</summary>
        public EffectKey[] keys = Array.Empty<EffectKey>();
        /// <summary>Only the source goes by the keys, what has come out of it stays; ``hold`` — how much of it is still drawn after the source.</summary>
        public bool behind; public double hold;
        /// <summary>The air that runs against a thing which flies and is drawn in place: so much a second what it leaves goes back.</summary>
        public double blow;
        /// <summary>The whole cloud so many times larger than its numbers say, about a point.</summary>
        public double swell = 1, swellX, swellY;
        /// <summary>From when till when the layer goes its way: in an effect that goes round it may be seen for longer (EffectLoop).</summary>
        public double from, runs;
        /// <summary>What is left of the round before: the name of its layer and how long ago it began.</summary>
        public string of = ""; public double late;
        /// <summary>A standing body takes the place of the one of the round before: for how long, how thick it is, whether it is the old one.</summary>
        public double swap, thick; public bool old;

        /// <summary>How much of the layer is seen at a moment and how large its particles are then.</summary>
        public void At(double t, out double seen, out double scale)
        {
            double p = Ease(easing, Math.Max(0, Math.Min(1, (t - from) / Math.Max(.0001, runs - from))));
            seen = EffectKeys.Value(keys, EffectChannel.Seen, t - from, opacityStart + (opacityEnd - opacityStart) * p); scale = scaleStart + (scaleEnd - scaleStart) * p;
            if (fadeIn > 0) seen *= Math.Max(0, Math.Min(1, (t - start) / fadeIn));
            if (fadeOut > 0) seen *= Math.Max(0, Math.Min(1, (end - t) / fadeOut));
            if (swap > 0) { double s = Math.Max(0, Math.Min(1, t / swap)), left = 1 - s * s * (3 - 2 * s); seen *= old ? left : left >= 1 ? 0 : (1 - left) / (1 - left * thick); }   // together they are as thick as one
            seen = Math.Max(0, Math.Min(1, seen));
        }
        public EffectLayer Copy() => (EffectLayer)MemberwiseClone();
        /// <summary>The same with room for one particle: enough to read its graph.</summary>
        internal EffectLayer Small() { var l = Copy(); l.particleCount = 1; return l; }
        public static double Ease(string easing, double t)
        {
            switch (easing)
            {
                case "smooth": return t * t * (3 - 2 * t);
                case "easeOut": return 1 - (1 - t) * (1 - t) * (1 - t);
                case "outBack": double u = t - 1; return 1 + 2.70158 * u * u * u + 1.70158 * u * u;
                default: return t;
            }
        }
    }
}
