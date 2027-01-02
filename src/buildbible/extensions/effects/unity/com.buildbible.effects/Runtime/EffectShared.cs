using System.Collections.Generic;
using UnityEngine;

namespace BuildBible.Effects
{
    /// <summary>Forms of particles and the block of noise that the effects of a game have in common. Made by EffectImport.</summary>
    public sealed class EffectShared : ScriptableObject { public Texture3D block; public List<Mesh> forms = new List<Mesh>(); }
}
