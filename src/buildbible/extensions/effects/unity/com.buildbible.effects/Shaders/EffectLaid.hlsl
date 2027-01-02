// The Studio lays colours over each other as the screen shows them, a game — as light falls. Half-seen colours come out otherwise: a light mist
// is thicker in the game, a dark edge is thinner. Here a colour is given such a share that over a background of usual brightness it looks as in
// the Studio; what is wholly seen stays as it is. Brightness is taken for the square of what the screen shows. Effects with the light of the
// camera do without it: the Studio lays them over its ground as light.
#ifndef BUILDBIBLE_EFFECT_LAID
#define BUILDBIBLE_EFFECT_LAID
float _Dst;   // how the background is taken: 1 — colours add up
float4 Laid(float4 c)
{
    static const float usual = 0.3; float3 s = sqrt(saturate(c.rgb));
    if (_Dst < 1.5) return float4(min(s * (2.0 * usual + c.a * s), (1.0 - usual * usual) / max(c.a, 0.002)), c.a);
    float m = dot(s, float3(0.3, 0.59, 0.11)); return float4(c.rgb, c.a * (2.0 * usual + c.a * (m - usual)) / (m + usual));
}
#endif
