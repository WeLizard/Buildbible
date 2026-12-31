// A sheet of Unity's own Cloth hangs by its upper edge, a hand goes through it: once with ClothCapsules, once without.
using System.Collections; using System.IO; using UnityEngine;
public sealed class ClothTrial : MonoBehaviour {
  IEnumerator Start() {
    var log = File.ReadAllText("springs.txt");
    foreach (bool on in new[]{true, false}) {
      var hero = new GameObject("Hero"); hero.SetActive(false);
      var hand = new GameObject("ArmL").transform; hand.SetParent(hero.transform, false); hand.localPosition = new Vector3(-0.42f, 1.15f, 0.05f);
      var s = hero.AddComponent<SpringChains>();
      typeof(SpringChains).GetField("data", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).SetValue(s, new TextAsset(
        "{\"schema\":\"spring-chains/v2\",\"rest\":[],\"joints\":[],\"ties\":[],\"cloth\":[0],\"colliders\":[{\"name\":\"hand\",\"bone\":\"ArmL\",\"shape\":\"capsule\",\"from\":{\"x\":0.42,\"y\":0.95,\"z\":0.05},\"to\":{\"x\":0.42,\"y\":0.75,\"z\":0.05},\"radius\":0.05}]}"));
      const int N = 21; var mesh = new Mesh(); var at = new Vector3[N * N]; var ix = new int[(N - 1) * (N - 1) * 6];
      for (int y = 0; y < N; y++) for (int x = 0; x < N; x++) at[y * N + x] = new Vector3(-0.2f, 1.1f - 0.6f * y / (N - 1), -0.3f + 0.6f * x / (N - 1));
      for (int y = 0, k = 0; y < N - 1; y++) for (int x = 0; x < N - 1; x++) { int a = y * N + x; ix[k++] = a; ix[k++] = a + 1; ix[k++] = a + N; ix[k++] = a + 1; ix[k++] = a + N + 1; ix[k++] = a + N; }
      mesh.vertices = at; mesh.triangles = ix; mesh.RecalculateNormals(); mesh.RecalculateBounds();
      var sheet = new GameObject("Sheet"); sheet.transform.SetParent(hero.transform, false);
      var skin = sheet.AddComponent<SkinnedMeshRenderer>(); skin.sharedMesh = mesh; skin.updateWhenOffscreen = true; skin.localBounds = new Bounds(new Vector3(0, 0.8f, 0), Vector3.one * 2);
      var cloth = sheet.AddComponent<Cloth>(); var hold = cloth.coefficients; for (int i = 0; i < hold.Length; i++) hold[i].maxDistance = cloth.vertices[i].y > 1.09f ? 0f : float.MaxValue; cloth.coefficients = hold;
      if (on) hero.AddComponent<ClothCapsules>();
      hero.SetActive(true);
      Time.captureFramerate = 60;
      for (int f = 0; f < 60; f++) yield return null;
      float inside = 0, pushed = 0;
      for (int f = 0; f <= 90; f++) { hand.localPosition = new Vector3(-0.42f + 0.32f * f / 90f, 1.15f, 0.05f); yield return null; }
      Vector3 low = hand.position + new Vector3(0, -0.4f, 0), high = hand.position + new Vector3(0, -0.2f, 0);
      foreach (var v in cloth.vertices) { float t = Mathf.Clamp01((v.y - low.y) / (high.y - low.y)); inside = Mathf.Max(inside, 0.05f - (v - Vector3.Lerp(low, high, t)).magnitude); pushed = Mathf.Max(pushed, v.x + 0.2f); }
      log += $"Cloth {(on ? "with the capsules" : "without them")}: capsules {cloth.capsuleColliders.Length}, the sheet moved by {pushed * 100f:F1} cm, inside the hand {inside * 100f:F1} cm\n";
      Destroy(hero); yield return null;
    }
    File.WriteAllText("result.txt", log);
#if UNITY_EDITOR
    UnityEditor.EditorApplication.Exit(0);
#endif
  }
}
