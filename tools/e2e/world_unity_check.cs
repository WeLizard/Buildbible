// The engine's side of tools/e2e/world_unity_check.py: a small scene, what the Studio sends taken by the adapter itself, and after every step the scene told in facts.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.SceneManagement;
using BuildBible.World;

public static class WorldUnityCheck
{
    [Serializable] class Fact { public string path, tag, material, shader, mesh; public bool active, collider; public Vector3 pos, min, max; public float yaw; }
    [Serializable] class Facts { public string scene; public bool dirty; public List<Fact> objects = new List<Fact>(); }

    static string Arg(string name) { var all = Environment.GetCommandLineArgs(); return all[Array.IndexOf(all, name) + 1]; }
    static string root;

    public static void Run()
    {
        root = Arg("-bbRoot");
        try { Walk(); Finish(0); }
        catch (Exception e) { UnityEngine.Debug.LogException(e); Finish(1); }
    }

    static void Finish(int code)
    {
        EditorPrefs.DeleteKey("BuildBible.World.Folder:" + Application.dataPath);
        EditorApplication.Exit(code);
    }

    static void Walk()
    {
        Directory.CreateDirectory("Assets/Props"); Directory.CreateDirectory("Assets/Scenes"); AssetDatabase.Refresh();
        var data = ScriptableObject.CreateInstance<UniversalRendererData>(); AssetDatabase.CreateAsset(data, "Assets/Renderer.asset");
        var pipeline = UniversalRenderPipelineAsset.Create(data); AssetDatabase.CreateAsset(pipeline, "Assets/Pipeline.asset");
        GraphicsSettings.defaultRenderPipeline = pipeline;

        var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        var prefab = new GameObject("Crate");
        Box("Body", new Vector3(3, 1, 0), new Vector3(1, 2, .5f)).transform.SetParent(prefab.transform, false);   // its origin is far from its middle
        var asset = PrefabUtility.SaveAsPrefabAsset(prefab, "Assets/Props/Crate.prefab"); UnityEngine.Object.DestroyImmediate(prefab);
        var sun = new GameObject("Sun", typeof(Light)); sun.GetComponent<Light>().type = LightType.Directional; sun.transform.rotation = Quaternion.Euler(50, -30, 0);
        Box("Yard__lawn", new Vector3(0, -.05f, 0), new Vector3(60, .1f, 60));
        Box("Street__road", new Vector3(0, .01f, -14), new Vector3(60, .02f, 6));
        Box("Table", new Vector3(-3, .375f, 2), new Vector3(1.4f, .75f, .8f));
        Box("Cup", new Vector3(-3, .8f, 2), new Vector3(.1f, .1f, .1f)).tag = "Player";
        ((GameObject)PrefabUtility.InstantiatePrefab(asset, scene)).transform.position = new Vector3(5, 0, 5);
        Box("Plate", new Vector3(-8, .9f, 9), new Vector3(.3f, .1f, .3f)).transform.SetParent(Box("Desk", new Vector3(-8, .4f, 8), new Vector3(1, .8f, 1)).transform, true);
        Box("Lamp", new Vector3(-3, 2.5f, 12), new Vector3(.2f, .4f, .2f));
        EditorSceneManager.SaveScene(scene, "Assets/Scenes/Town.unity");

        BuildBibleWorld.Folder = Path.Combine(root, "comp", "world");
        BuildBibleWorld.Export(scene, null);
        Step("first", scene);
        Undo.PerformUndo(); Tell("undone", scene); Undo.PerformRedo(); Tell("redone", scene);
        Shot("town", new Vector3(16, 14, -22), new Vector3(0, 0, -2));
        EditorSceneManager.SaveScene(scene);
        scene = EditorSceneManager.OpenScene("Assets/Scenes/Town.unity", OpenSceneMode.Single);    // the memory of places is read from the file again
        Step("second", scene);
        Step("back", scene);
        Step("clear", scene);
        EditorSceneManager.SaveScene(scene);

        BuildBibleWorld.Export(scene, null);
        Step("nested", scene);
        GameObject.Find("Desk").transform.position += new Vector3(3, 0, 0);
        new GameObject("Own lamp", typeof(Light)).transform.SetParent(GameObject.Find("BB chest").transform, false);
        EditorSceneManager.SaveScene(scene);
        scene = EditorSceneManager.OpenScene("Assets/Scenes/Town.unity", OpenSceneMode.Single);
        Step("hands", scene);
        Step("home", scene);
        EditorSceneManager.SaveScene(scene);

        Box("BB King-size", new Vector3(-12, .3f, 12), new Vector3(2, .6f, 2));                    // a bed of the scene that is only called like ours
        Step("taken", scene);
        var stool = GameObject.Find("BB stool").transform;
        stool.SetParent(new GameObject("Hall").transform, true);
        Box("Own cup", stool.position, new Vector3(.1f, .1f, .1f)).transform.SetParent(stool, true);
        BuildBibleWorld.Export(scene, null);
        Step("given", scene);
        scene = EditorSceneManager.OpenScene("Assets/Scenes/Town.unity", OpenSceneMode.Single);
        Step("lost", scene);
        scene = EditorSceneManager.OpenScene("Assets/Scenes/Town.unity", OpenSceneMode.Single);
        Step("found", scene);

        Step("made", scene);
        Made("made");
        Step("again", scene);
        Made("again");
        Step("end", scene);
        AssetDatabase.DeleteAsset(BuildBibleWorld.MapsFolder + "/Home.unity");
        Step("gone", scene);
    }

    /// <summary>The adapter looks at the scene as it is now, the Studio asks, the adapter takes it by its own way of waiting, the scene is told.</summary>
    static void Step(string name, Scene scene)
    {
        Call("Notice");
        Python(name);
        Call("Take");
        Tell(name, scene);
    }

    static object Call(string name)
    {
        try { return typeof(BuildBibleWorld).GetMethod(name, BindingFlags.NonPublic | BindingFlags.Static).Invoke(null, null); }
        catch (TargetInvocationException e) { throw e.InnerException; }
    }

    static void Made(string step)
    {
        foreach (var path in Directory.GetFiles(BuildBibleWorld.MapsFolder, "*.unity"))
        {
            var scene = EditorSceneManager.OpenScene(path.Replace('\\', '/'), OpenSceneMode.Additive);
            SceneManager.SetActiveScene(scene);
            Tell($"{step}-{scene.name}", scene);
            if (step == "made")
            {
                var all = scene.GetRootGameObjects().SelectMany(g => g.GetComponentsInChildren<Renderer>()).Select(r => r.bounds).ToArray();
                var b = all[0]; foreach (var one in all) b.Encapsulate(one);
                var far = Mathf.Max(b.size.x, b.size.z);
                Beside(scene, false);
                Shot(scene.name, b.center + new Vector3(.45f, .6f, -.7f) * far, b.center);
                Shot(scene.name + "-top", b.center + Vector3.up * 200, b.center, far * .52f);
                Beside(scene, true);
            }
            EditorSceneManager.CloseScene(scene, true);
        }
    }

    /// The scene that is open beside a map is not in its picture, neither things nor light.
    static void Beside(Scene map, bool seen)
    {
        for (var i = 0; i < SceneManager.sceneCount; i++)
        {
            var other = SceneManager.GetSceneAt(i);
            if (other == map || !other.isLoaded) continue;
            foreach (var root in other.GetRootGameObjects())
            {
                foreach (var r in root.GetComponentsInChildren<Renderer>(true)) r.forceRenderingOff = !seen;
                foreach (var l in root.GetComponentsInChildren<Light>(true)) l.enabled = seen;
            }
        }
    }

    static GameObject Box(string name, Vector3 at, Vector3 size)
    {
        var go = GameObject.CreatePrimitive(PrimitiveType.Cube);
        go.name = name; go.transform.position = at; go.transform.localScale = size;
        go.GetComponent<Renderer>().sharedMaterial = GraphicsSettings.defaultRenderPipeline.defaultMaterial;
        return go;
    }

    static void Python(string stage)
    {
        var start = new ProcessStartInfo(Arg("-bbPython"), $"-X utf8 -B \"{Arg("-bbScript")}\" --stage {stage} \"{root}\"") { UseShellExecute = false, RedirectStandardError = true, RedirectStandardOutput = true, CreateNoWindow = true };
        using (var run = Process.Start(start))
        {
            var wrong = run.StandardError.ReadToEnd(); run.WaitForExit();
            if (run.ExitCode != 0) throw new Exception($"stage {stage}: {wrong}");
        }
    }

    static void Tell(string name, Scene scene)
    {
        var said = new Facts { scene = scene.path, dirty = scene.isDirty };
        foreach (var t in scene.GetRootGameObjects().SelectMany(g => g.GetComponentsInChildren<Transform>(true)))
        {
            var r = t.GetComponent<Renderer>(); var f = t.GetComponent<MeshFilter>();
            var path = t.name; for (var p = t.parent; p != null; p = p.parent) path = p.name + "/" + path;
            said.objects.Add(new Fact { path = path, tag = t.tag, active = t.gameObject.activeInHierarchy, pos = t.position, yaw = t.eulerAngles.y, collider = t.GetComponent<Collider>() != null,
                material = r != null && r.sharedMaterial != null ? r.sharedMaterial.name : "", shader = r != null && r.sharedMaterial != null ? r.sharedMaterial.shader.name : "", mesh = f != null && f.sharedMesh != null ? f.sharedMesh.name : "",
                min = r != null ? r.bounds.min : Vector3.zero, max = r != null ? r.bounds.max : Vector3.zero });
        }
        Directory.CreateDirectory(Path.Combine(root, "facts"));
        File.WriteAllText(Path.Combine(root, "facts", name + ".json"), JsonUtility.ToJson(said));
    }

    static void Shot(string name, Vector3 from, Vector3 at, float flat = 0)
    {
        var go = new GameObject("Eye", typeof(Camera)); var eye = go.GetComponent<Camera>();
        go.transform.position = from; go.transform.LookAt(at, flat > 0 ? Vector3.forward : Vector3.up);
        eye.farClipPlane = 2000; eye.clearFlags = CameraClearFlags.SolidColor; eye.backgroundColor = new Color(.62f, .74f, .84f); eye.fieldOfView = 45;
        if (flat > 0) { eye.orthographic = true; eye.orthographicSize = flat; }
        var target = new RenderTexture(1280, 800, 24); eye.targetTexture = target; eye.Render();
        RenderTexture.active = target; var picture = new Texture2D(1280, 800, TextureFormat.RGB24, false); picture.ReadPixels(new Rect(0, 0, 1280, 800), 0, 0); picture.Apply(); RenderTexture.active = null;
        Directory.CreateDirectory(Path.Combine(root, "shots"));
        File.WriteAllBytes(Path.Combine(root, "shots", name + ".png"), picture.EncodeToPNG());
        eye.targetTexture = null; UnityEngine.Object.DestroyImmediate(go); UnityEngine.Object.DestroyImmediate(target); UnityEngine.Object.DestroyImmediate(picture);
    }
}
