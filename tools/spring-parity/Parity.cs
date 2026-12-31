using System; using System.Collections.Generic; using System.IO; using UnityEngine; using UnityEditor;
public static class Parity {
  [Serializable] class B { public string name; public int parent; public Vector3 p; public Quaternion q; }
  [Serializable] class F { public Vector3 p, hand; public Quaternion hq, lq; }
  [Serializable] class R { public B[] bones; public F[] frames; public string[] ends; public Vector3[] tails; public int n; }
  static Vector3 V(Vector3 v) => new Vector3(-v.x, v.y, v.z);
  static Quaternion Q(Quaternion q) => new Quaternion(q.x, -q.y, -q.z, q.w);
  public static void Run() {
    var text = Resources.Load<TextAsset>("run").text; var r = JsonUtility.FromJson<R>(text); var log = "";
    foreach (float yaw in new[]{0f, 180f}) foreach (float scale in new[]{1f, 2f}) {
      var top = new GameObject("Hero"); var model = new GameObject("Model"); model.transform.SetParent(top.transform, false); model.transform.localRotation = Quaternion.Euler(0, yaw, 0);
      top.transform.localScale = Vector3.one * scale;
      var ts = new List<Transform>(); var by = new Dictionary<string, Transform>();
      foreach (var b in r.bones) { var t = new GameObject(b.name).transform; t.SetParent(b.parent < 0 ? model.transform : ts[b.parent], false); t.localPosition = V(b.p); t.localRotation = Q(b.q); ts.Add(t); by[b.name] = t; }
      top.SetActive(false); var s = top.AddComponent<SpringChains>(); Give(s);
      top.SetActive(true); s.Build();
      float worst = 0, sum = 0; int at = 0, n = 0;
      for (int f = 0; f < r.frames.Length; f++) {
        for (int i = 0; i < ts.Count; i++) ts[i].localRotation = Q(r.bones[i].q);
        by["Hips"].localPosition = V(r.frames[f].p); by["Hips"].localRotation = Q(r.frames[f].hq); by["ThighL"].localRotation = Q(r.frames[f].lq); by["ArmL"].localPosition = V(r.frames[f].hand);
        s.Simulate(1f / 60f);
        for (int k = 0; k < r.n; k++) { // the end of a joint is the head of the bone after it
          if (r.ends[k] == "") continue;
          var want = model.transform.TransformPoint(V(r.tails[f * r.n + k])); float d = (by[r.ends[k]].position - want).magnitude / scale; sum += d; n++; if (d > worst) { worst = d; at = f; } }
      }
      log += $"yaw {yaw} scale {scale}: worst {worst * 1000f:F3} mm at frame {at}, mean {sum / n * 1000f:F4} mm over {n}\n";
      UnityEngine.Object.DestroyImmediate(top);
    }
    File.WriteAllText("springs.txt", log);
    // Cloth moves in play mode only
    EditorSettings.enterPlayModeOptionsEnabled = true; EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload;
    new GameObject("Trial").AddComponent<ClothTrial>();
    EditorApplication.EnterPlaymode();
  }
  public static void Give(SpringChains s) =>
    typeof(SpringChains).GetField("data", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).SetValue(s, Resources.Load<TextAsset>("tail"));
}
