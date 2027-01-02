using System;
using System.Collections.Generic;
using UnityEngine;

namespace BuildBible.Effects
{
    /// <summary>A layer of particles with all it is drawn by. Made by EffectImport, edited in the Studio and not here.</summary>
    [Serializable]
    public sealed class EffectPart
    {
        public EffectLayer layer;
        /// <summary>The form of one particle.</summary>
        public Mesh form;
        /// <summary>From the farthest: the outline, the haze around, the lines behind, lightnings, threads, the far wall of a shell, the particles. EffectCloud gives them their places.</summary>
        public Material outline, halo, tail, bolt, web, far, main;
        /// <summary>How it bends the air; then, when nothing of it is seen itself, there are no others.</summary>
        public Material air;
        /// <summary>Which share of the picture from its middle to the edge is drawn upon.</summary>
        public float drawn = 1;
    }

    /// <summary>The layers of particles of an effect and its light.</summary>
    public sealed class EffectAsset : ScriptableObject
    {
        public float duration = 1, lightPower, lightReach = .6f;
        /// <summary>The program of the light. It is held here so that it goes into a build of the game together with the effect; null — the effect has no light.</summary>
        public Shader light;
        /// <summary>The same of the air it bends.</summary>
        public Shader bend;
        /// <summary>It goes round: after the last second comes the first one without a jerk. Whoever plays it takes the second by the remainder of ``duration``.</summary>
        public bool loop;
        /// <summary>How the whole effect moves and the point it is held by.</summary>
        public EffectKey[] keys = Array.Empty<EffectKey>(); public double pivotX, pivotY;
        public List<EffectPart> parts = new List<EffectPart>();
    }
}
