// BuildBible — plan of the world, Unity adapter (Editor only).
// Copy this file into any folder named "Editor" of a Unity project (for example Assets/BuildBible/Editor/).
//
// Menu "BuildBible/Мир":
//   «Папка обмена…»     — once per computer: the folder world/ of the project's BuildBible companion.
//   «Выгрузить сцену»   — writes <folder>/<scene name>/scene.world.json: the geometry of the open scene
//                          (format buildbible.world v1). The Studio and agents build the map from it.
//   «Применить правки»  — reads <folder>/<scene name>/edits.json (made in the Studio or by an agent) and
//                          changes the open scene: places prefabs, moves and removes objects, builds roads,
//                          platforms and ramps. One Undo step; the scene is NOT saved — look, then save.
//                          Writes apply_report.json and exports the scene again.
// Nothing here talks to the network or to BuildBible itself: the two sides only share the folder.
#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace BuildBible.World
{
    public static class BuildBibleWorld
    {
        const string FolderKey = "BuildBible.World.Folder";
        const string CatalogKey = "BuildBible.World.CatalogFolders";
        public const string RootName = "BuildBible World";
        public const float FlatMax = 0.6f;
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        public static string Folder { get => EditorPrefs.GetString(FolderKey, ""); set => EditorPrefs.SetString(FolderKey, value ?? ""); }

        /// <summary>Folders of the project whose prefabs are offered to place on the map, ';' between them.</summary>
        public static string CatalogFolders { get => EditorPrefs.GetString(CatalogKey, ""); set => EditorPrefs.SetString(CatalogKey, value ?? ""); }

        [MenuItem("BuildBible/Мир/Папка обмена…", false, 1)]
        static void PickFolder()
        {
            var picked = EditorUtility.OpenFolderPanel("Папка world спутника BuildBible", Folder, "");
            if (!string.IsNullOrEmpty(picked)) Folder = picked;
        }

        [MenuItem("BuildBible/Мир/Папки каталога пропов…", false, 2)]
        static void PickCatalog()
        {
            var picked = EditorUtility.OpenFolderPanel("Папка с префабами для каталога", Application.dataPath, "");
            if (string.IsNullOrEmpty(picked)) return;
            var rel = "Assets" + picked.Replace('\\', '/').Substring(Application.dataPath.Replace('\\', '/').Length);
            var list = CatalogFolders.Split(';').Where(s => s.Length > 0).ToList();
            if (!list.Contains(rel)) list.Add(rel);
            CatalogFolders = string.Join(";", list);
            Debug.Log("[BuildBible] Папки каталога: " + CatalogFolders);
        }

        [MenuItem("BuildBible/Мир/Выгрузить сцену", false, 20)]
        public static void ExportMenu()
        {
            var path = Export(SceneManager.GetActiveScene(), null);
            Debug.Log("[BuildBible] План мира выгружен: " + path);
        }

        [MenuItem("BuildBible/Мир/Применить правки", false, 21)]
        public static void ApplyMenu()
        {
            var report = Apply(SceneManager.GetActiveScene(), null);
            Debug.Log("[BuildBible] " + report + " Сцена не сохранена: посмотрите и сохраните (Ctrl+Z — отменить всё).");
        }

        public static string MapId(Scene scene)
        {
            var id = new string((scene.name ?? "scene").Select(c => char.IsLetterOrDigit(c) && c < 128 || c == '_' || c == '-' || c == '.' ? c : '_').ToArray());
            id = id.TrimStart('.', '-', '_');
            return string.IsNullOrEmpty(id) ? "scene" : (id.Length > 64 ? id.Substring(0, 64) : id);
        }

        public static string MapFolder(Scene scene, string folder)
        {
            var root = string.IsNullOrEmpty(folder) ? Folder : folder;
            if (string.IsNullOrEmpty(root))
                throw new InvalidOperationException("Не задана папка обмена: BuildBible → Мир → Папка обмена… (папка world спутника проекта).");
            return Path.Combine(root, MapId(scene));
        }

        // ---- export ---------------------------------------------------------------------------------------

        public static string Export(Scene scene, string folder)
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode) throw new InvalidOperationException("Выгрузка — только вне Play Mode.");
            var dir = MapFolder(scene, folder);
            Directory.CreateDirectory(dir);
            var w = new Json();
            w.Open('{').Key("format").Str("buildbible.world").Key("version").Num(1);
            w.Key("source").Open('{').Key("kind").Str("unity").Key("name").Str(scene.name).Key("scene").Str(scene.path)
                .Key("exported_at").Str(DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", Inv))
                .Key("scene_sha256").Str(scene.isDirty || string.IsNullOrEmpty(scene.path) ? null : Sha(scene.path))
                .Key("dirty").Bool(scene.isDirty).Key("unity").Str(Application.unityVersion).Close('}');
            w.Key("units").Str("m").Key("up").Str("y");

            var filters = scene.GetRootGameObjects().SelectMany(r => r.GetComponentsInChildren<MeshFilter>(false))
                .Where(f => f.sharedMesh != null && f.TryGetComponent<MeshRenderer>(out var mr) && mr.enabled && f.gameObject.activeInHierarchy).ToArray();
            var ids = Ids(filters.Select(f => (UnityEngine.Object)f.gameObject).ToArray());
            var instanceRoots = new Dictionary<GameObject, List<Bounds>>();
            var outer = filters.Select(f => PrefabUtility.GetOutermostPrefabInstanceRoot(f.gameObject)).ToArray();
            var distinct = outer.Where(g => g != null).Distinct().ToArray();
            var outerIds = Ids(distinct.Select(g => (UnityEngine.Object)g).ToArray());
            var idOf = new Dictionary<GameObject, string>();
            for (int n = 0; n < distinct.Length; n++) idOf[distinct[n]] = outerIds[n];
            w.Key("objects").Open('[');
            for (int n = 0; n < filters.Length; n++)
            {
                var f = filters[n];
                var root = outer[n];
                if (root != null)
                {
                    if (!instanceRoots.TryGetValue(root, out var list)) instanceRoots[root] = list = new List<Bounds>();
                    list.Add(f.GetComponent<MeshRenderer>().bounds);
                }
                WriteMesh(w, f, ids[n], root != null ? idOf[root] : null);
            }
            w.Close(']');

            var roots = instanceRoots.Keys.ToArray();
            var rootIds = roots.Select(g => idOf[g]).ToArray();
            var catalog = new Dictionary<string, (string name, Vector3 size, int count, float scale)>();
            var scales = new Dictionary<string, List<float>>();
            w.Key("instances").Open('[');
            for (int n = 0; n < roots.Length; n++)
            {
                var g = roots[n];
                var b = instanceRoots[g][0];
                foreach (var x in instanceRoots[g]) b.Encapsulate(x);
                var asset = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(g);
                w.Open('{').Key("id").Str(rootIds[n]).Key("name").Str(g.name).Key("path").Str(PathOf(g.transform)).Key("prefab").Str(asset)
                    .Key("pos").Vec(g.transform.position).Key("yaw").Num(g.transform.eulerAngles.y).Key("bounds").Box(b).Close('}');
                if (!string.IsNullOrEmpty(asset))
                {
                    catalog[asset] = catalog.TryGetValue(asset, out var c) ? (c.name, c.size, c.count + 1, 1) : (Path.GetFileNameWithoutExtension(asset), b.size, 1, 1);
                    if (!scales.TryGetValue(asset, out var many)) scales[asset] = many = new List<float>();
                    many.Add(Largest(g.transform.lossyScale));
                }
            }
            w.Close(']');
            foreach (var asset in scales.Keys)
            {   // as big as the scene has it, but not turned: the box of a copy is wider when the copy stands askew
                var go = AssetDatabase.LoadAssetAtPath<GameObject>(asset);
                if (go == null || !Measure(go, out var size) || Largest(go.transform.localScale) < 1e-6f) continue;
                var many = scales[asset].OrderBy(v => v).ToArray();
                var k = many[many.Length / 2] / Largest(go.transform.localScale);
                catalog[asset] = (catalog[asset].name, size * k, catalog[asset].count, k);
            }

            var lights = scene.GetRootGameObjects().SelectMany(r => r.GetComponentsInChildren<Light>(false)).Where(l => l.enabled).ToArray();
            var lightIds = Ids(lights.Select(l => (UnityEngine.Object)l.gameObject).ToArray());
            w.Key("lights").Open('[');
            for (int n = 0; n < lights.Length; n++)
            {
                var l = lights[n];
                w.Open('{').Key("id").Str(lightIds[n]).Key("name").Str(l.name).Key("path").Str(PathOf(l.transform)).Key("type").Str(l.type.ToString().ToLowerInvariant())
                    .Key("pos").Vec(l.transform.position).Key("range").Num(l.range).Key("intensity").Num(l.intensity).Close('}');
            }
            w.Close(']');

            foreach (var folderPath in CatalogFolders.Split(';').Where(s => s.Length > 0 && AssetDatabase.IsValidFolder(s)))
                foreach (var guid in AssetDatabase.FindAssets("t:Prefab t:Model", new[] { folderPath }))
                {
                    var asset = AssetDatabase.GUIDToAssetPath(guid);
                    if (catalog.ContainsKey(asset)) continue;
                    var go = AssetDatabase.LoadAssetAtPath<GameObject>(asset);
                    if (go != null && Measure(go, out var size)) catalog[asset] = (go.name, size, 0, 1);
                }
            w.Key("catalog").Open('[');
            foreach (var kv in catalog.OrderBy(k => k.Value.name))
                w.Open('{').Key("id").Str(kv.Key).Key("name").Str(kv.Value.name).Key("size").Vec(kv.Value.size).Key("in_scene").Num(kv.Value.count).Key("scale").Num(kv.Value.scale).Close('}');
            w.Close(']');
            w.Close('}');
            var file = Path.Combine(dir, "scene.world.json");
            var tmp = file + ".tmp";
            File.WriteAllText(tmp, w.ToString(), new UTF8Encoding(false));
            if (File.Exists(file)) File.Delete(file);
            File.Move(tmp, file);
            return file;
        }

        static void WriteMesh(Json w, MeshFilter f, string id, string instance)
        {
            var mesh = f.sharedMesh;
            var m = f.transform.localToWorldMatrix;
            var local = mesh.vertices;
            var v = new Vector3[local.Length];
            for (int i = 0; i < local.Length; i++) v[i] = m.MultiplyPoint3x4(local[i]);
            if (v.Length == 0) return;
            var b = new Bounds(v[0], Vector3.zero);
            foreach (var p in v) b.Encapsulate(p);
            var tris = mesh.triangles;
            var mats = f.GetComponent<MeshRenderer>().sharedMaterials.Where(x => x != null).Select(x => x.name).Distinct();
            w.Open('{').Key("id").Str(id).Key("name").Str(f.name).Key("path").Str(PathOf(f.transform));
            if (instance != null) w.Key("instance").Str(instance);
            w.Key("material").Open('['); foreach (var name in mats) w.Str(name); w.Close(']');
            w.Key("pos").Vec(f.transform.position).Key("yaw").Num(f.transform.eulerAngles.y).Key("bounds").Box(b);
            w.Key("hull").Open('['); foreach (var p in Hull(v)) w.Open('[').Num(p.x).Num(p.y).Close(']'); w.Close(']');
            // up-facing triangles of surfaces: low objects, or mostly facing up (paving with curbs, a slab)
            var up = new List<int>();
            double upArea = 0, allArea = 0;
            for (int i = 0; i + 2 < tris.Length; i += 3)
            {
                var c = Vector3.Cross(v[tris[i + 1]] - v[tris[i]], v[tris[i + 2]] - v[tris[i]]);
                var len = c.magnitude;
                allArea += len / 2;
                if (len > 0 && c.y / len >= 0.7f) { upArea += len / 2; up.Add(i); }
            }
            var surface = up.Count > 0 && upArea >= 1 && (b.size.y <= FlatMax || upArea >= 0.45 * allArea) && up.Count <= 200000;
            if (surface)
            {
                w.Key("tris").Open('[');
                foreach (var i in up) for (int k = 0; k < 3; k++) { var p = v[tris[i + k]]; w.Num(p.x, 2).Num(p.y, 2).Num(p.z, 2); }
                w.Close(']');
            }
            else if (Mathf.Max(b.size.x, b.size.z) > 10)
            {
                var islands = Islands(v, tris);
                if (islands.Count > 1 && islands.Count <= 5000)
                {
                    w.Key("islands").Open('[');
                    foreach (var ib in islands) w.Box(ib, 2);
                    w.Close(']');
                }
            }
            w.Close('}');
        }

        static List<Bounds> Islands(Vector3[] v, int[] tris)
        {
            var weld = new Dictionary<Vector3Int, int>();
            var key = new int[v.Length];
            for (int i = 0; i < v.Length; i++)
            {
                var k = new Vector3Int(Mathf.RoundToInt(v[i].x * 1000), Mathf.RoundToInt(v[i].y * 1000), Mathf.RoundToInt(v[i].z * 1000));
                if (!weld.TryGetValue(k, out var idx)) weld[k] = idx = weld.Count;
                key[i] = idx;
            }
            var parent = Enumerable.Range(0, weld.Count).ToArray();
            int Find(int i) { while (parent[i] != i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; }
            for (int i = 0; i + 2 < tris.Length; i += 3)
            {
                int a = Find(key[tris[i]]), b = Find(key[tris[i + 1]]), c = Find(key[tris[i + 2]]);
                parent[b] = a; parent[Find(c)] = a;
            }
            var boxes = new Dictionary<int, Bounds>();
            for (int i = 0; i < v.Length; i++)
            {
                var r = Find(key[i]);
                if (boxes.TryGetValue(r, out var bb)) { bb.Encapsulate(v[i]); boxes[r] = bb; } else boxes[r] = new Bounds(v[i], Vector3.zero);
            }
            return boxes.Values.ToList();
        }

        static List<Vector2> Hull(Vector3[] v)
        {
            var pts = v.Select(p => new Vector2(Mathf.Round(p.x * 100) / 100, Mathf.Round(p.z * 100) / 100)).Distinct()
                .OrderBy(p => p.x).ThenBy(p => p.y).ToList();
            if (pts.Count <= 2) return pts;
            float Cross(Vector2 o, Vector2 a, Vector2 b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
            var lower = new List<Vector2>();
            foreach (var p in pts) { while (lower.Count >= 2 && Cross(lower[lower.Count - 2], lower[lower.Count - 1], p) <= 0) lower.RemoveAt(lower.Count - 1); lower.Add(p); }
            var upper = new List<Vector2>();
            for (int i = pts.Count - 1; i >= 0; i--) { var p = pts[i]; while (upper.Count >= 2 && Cross(upper[upper.Count - 2], upper[upper.Count - 1], p) <= 0) upper.RemoveAt(upper.Count - 1); upper.Add(p); }
            lower.RemoveAt(lower.Count - 1); upper.RemoveAt(upper.Count - 1);
            lower.AddRange(upper);
            return lower;
        }

        static bool Measure(GameObject asset, out Vector3 size)
        {
            var box = BoundsOf(asset, Matrix4x4.identity);   // with the turn and the scale of the asset itself: so it comes to the scene
            size = box?.size ?? Vector3.zero;
            return box != null;
        }

        static float Largest(Vector3 v) => Mathf.Max(Mathf.Abs(v.x), Mathf.Abs(v.y), Mathf.Abs(v.z));

        /// <summary>The box of everything that is drawn in it, seen from the given frame.</summary>
        static Bounds? BoundsOf(GameObject asset, Matrix4x4 root)
        {
            Bounds? box = null;
            foreach (var f in asset.GetComponentsInChildren<MeshFilter>(true))
            {
                if (f.sharedMesh == null) continue;
                var m = root * f.transform.localToWorldMatrix;
                var mb = f.sharedMesh.bounds;
                for (int i = 0; i < 8; i++)
                {
                    var c = mb.center + Vector3.Scale(mb.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1));
                    var p = m.MultiplyPoint3x4(c);
                    if (box == null) box = new Bounds(p, Vector3.zero); else { var bb = box.Value; bb.Encapsulate(p); box = bb; }
                }
            }
            return box;
        }

        static string[] Ids(UnityEngine.Object[] objects)
        {
            var ids = new GlobalObjectId[objects.Length];
            GlobalObjectId.GetGlobalObjectIdsSlow(objects, ids);
            return ids.Select(i => i.ToString()).ToArray();
        }

        static string PathOf(Transform t)
        {
            var parts = new List<string>();
            for (; t != null; t = t.parent) parts.Add(t.name.Replace("/", "∕"));
            parts.Reverse();
            return string.Join("/", parts);
        }

        static string Sha(string assetPath)
        {
            var full = Path.GetFullPath(assetPath);
            if (!File.Exists(full)) return null;
            using (var sha = SHA256.Create()) using (var s = File.OpenRead(full))
                return BitConverter.ToString(sha.ComputeHash(s)).Replace("-", "").ToLowerInvariant();
        }

        // ---- apply ----------------------------------------------------------------------------------------

        [Serializable] class EditsDoc { public string format; public int version; public Edit[] edits; }
        [Serializable]
        class Edit
        {
            public string id, op, prefab, target, kind = "road", material_from, name, note;
            public float x, y, z, yaw, scale = 1, width = 6, lift = 0.03f, top, y_from, y_to;
            public bool ground = true, centre;
            public float[] points, ground_y, size, stub;
            public float Hint(int i) => ground_y != null && i < ground_y.Length ? ground_y[i] : float.NaN;
        }

        public static string Apply(Scene scene, string folder)
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode) throw new InvalidOperationException("Правки — только вне Play Mode.");
            var dir = MapFolder(scene, folder);
            var file = Path.Combine(dir, "edits.json");
            if (!File.Exists(file)) throw new FileNotFoundException("Нет правок: " + file);
            var text = File.ReadAllText(file);
            var doc = JsonUtility.FromJson<EditsDoc>(text);
            if (doc == null || doc.format != "buildbible.world-edits" || doc.version != 1)
                throw new InvalidOperationException("edits.json — не правки плана мира версии 1");
            Physics.SyncTransforms();
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("BuildBible: правки плана мира");
            var group = Undo.GetCurrentGroup();
            var root = scene.GetRootGameObjects().FirstOrDefault(g => g.name == RootName);
            if (root == null)
            {
                root = new GameObject(RootName);
                SceneManager.MoveGameObjectToScene(root, scene);
                Undo.RegisterCreatedObjectUndo(root, "BuildBible World");
            }
            var wanted = new HashSet<string>((doc.edits ?? new Edit[0]).Select(e => "BB " + e.id));
            foreach (Transform child in root.transform.Cast<Transform>().ToArray())
                if (child.name.StartsWith("BB ") && !wanted.Contains(child.name)) Undo.DestroyObjectImmediate(child.gameObject);

            var results = new Json();
            results.Open('[');
            int ok = 0, failed = 0;
            foreach (var e in doc.edits ?? new Edit[0])
            {
                string status = "applied", message = "", made = null;
                Vector3? at = null;
                try
                {
                    var go = ApplyOne(e, root, out message);
                    if (go != null) { made = PathOf(go.transform); at = go.transform.position; }
                    ok++;
                }
                catch (Exception ex) { status = "failed"; message = ex.Message; failed++; }
                results.Open('{').Key("id").Str(e.id).Key("op").Str(e.op).Key("status").Str(status).Key("message").Str(message).Key("object").Str(made);
                if (at.HasValue) results.Key("pos").Vec(at.Value);
                results.Close('}');
            }
            results.Close(']');
            Undo.CollapseUndoOperations(group);
            EditorSceneManager.MarkSceneDirty(scene);
            var report = new Json();
            report.Open('{').Key("format").Str("buildbible.world-apply").Key("version").Num(1)
                .Key("edits_sha256").Str(ShaText(text)).Key("applied_at").Str(DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", Inv))
                .Key("scene").Str(scene.path).Key("saved").Bool(false).Key("applied").Num(ok).Key("failed").Num(failed)
                .Key("results").Raw(results.ToString()).Close('}');
            File.WriteAllText(Path.Combine(dir, "apply_report.json"), report.ToString(), new UTF8Encoding(false));
            Export(scene, folder);
            return $"Правок применено {ok}, не вышло {failed}. Отчёт: {Path.Combine(dir, "apply_report.json")}.";
        }

        static GameObject ApplyOne(Edit e, GameObject root, out string message)
        {
            message = "";
            var name = "BB " + e.id;
            var existing = root.transform.Find(name)?.gameObject;
            switch (e.op)
            {
                case "place":
                {
                    if (e.stub != null && e.stub.Length == 3) return Stub(e, root, existing, name, out message);
                    var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(e.prefab);
                    if (prefab == null) throw new Exception("нет образца " + e.prefab);
                    var go = existing;
                    if (go == null || PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(go) != e.prefab)
                    {
                        if (go != null) Undo.DestroyObjectImmediate(go);
                        go = (GameObject)PrefabUtility.InstantiatePrefab(prefab, root.scene);
                        Undo.RegisterCreatedObjectUndo(go, name);
                        go.transform.SetParent(root.transform, true);
                        go.name = name;
                    }
                    Undo.RecordObject(go.transform, name);
                    var y = e.ground ? Ground(e.x, e.z, go, e.Hint(0), out message) : e.y;
                    var turn = Quaternion.Euler(0, e.yaw, 0);
                    go.transform.localScale = prefab.transform.localScale * e.scale;
                    go.transform.SetPositionAndRotation(Vector3.zero, prefab.transform.rotation);
                    var b = BoundsOf(go, Matrix4x4.identity) ?? new Bounds();
                    if (e.size != null && e.size.Length == 3 && Largest(b.size) > 1e-4f)
                    {   // as big as the plan shows it, whatever scale the model was imported with
                        var k = e.scale * Mathf.Max(e.size) / Largest(b.size);
                        go.transform.localScale *= k;
                        b = new Bounds(b.center * k, b.size * k);
                    }
                    // a raw model with its origin anywhere: the middle of its bottom comes to the place
                    var off = e.centre ? turn * new Vector3(b.center.x, b.min.y, b.center.z) : Vector3.zero;
                    go.transform.SetPositionAndRotation(new Vector3(e.x, y, e.z) - off, turn * prefab.transform.rotation);
                    return go;
                }
                case "move":
                {
                    var go = Find(e.target);
                    Undo.RecordObject(go.transform, name);
                    var y = e.ground ? Ground(e.x, e.z, go, e.Hint(0), out message) : e.y;
                    var eu = go.transform.eulerAngles;
                    go.transform.SetPositionAndRotation(new Vector3(e.x, y, e.z), Quaternion.Euler(eu.x, e.yaw, eu.z));
                    return go;
                }
                case "remove":
                {
                    GameObject go;
                    try { go = Find(e.target); }
                    catch (Exception) { message = "уже убран раньше"; return null; }
                    var path = PathOf(go.transform);
                    Undo.DestroyObjectImmediate(go);
                    message = "убран " + path;
                    return null;
                }
                case "road":
                case "platform":
                case "ramp":
                {
                    var go = existing;
                    if (go == null)
                    {
                        go = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer), typeof(MeshCollider));
                        Undo.RegisterCreatedObjectUndo(go, name);
                        go.transform.SetParent(root.transform, false);
                    }
                    else Undo.RegisterFullObjectHierarchyUndo(go, name);
                    go.transform.localPosition = Vector3.zero;
                    go.transform.localRotation = Quaternion.identity;
                    go.transform.localScale = Vector3.one;
                    var mesh = e.op == "road" ? Road(e, go, out message) : e.op == "platform" ? Platform(e, go) : Ramp(e, go);
                    mesh.name = name;
                    go.GetComponent<MeshFilter>().sharedMesh = mesh;
                    go.GetComponent<MeshCollider>().sharedMesh = mesh;
                    var mat = MaterialFrom(e.material_from);
                    if (mat != null) go.GetComponent<MeshRenderer>().sharedMaterial = mat;
                    else if (go.GetComponent<MeshRenderer>().sharedMaterial == null) message += (message.Length > 0 ? "; " : "") + "материал не задан: назначьте сами";
                    go.isStatic = true;
                    return go;
                }
            }
            throw new Exception("неизвестная правка " + e.op);
        }

        /// <summary>A plain box as big as the thing will be: it is walked around and seen in the scene until the model is made.</summary>
        static GameObject Stub(Edit e, GameObject root, GameObject existing, string name, out string message)
        {
            message = "заглушка: модели пока нет";
            var go = existing;
            if (go == null || PrefabUtility.IsPartOfPrefabInstance(go) || go.GetComponent<BoxCollider>() == null)
            {
                if (go != null) Undo.DestroyObjectImmediate(go);
                go = ObjectFactory.CreatePrimitive(PrimitiveType.Cube);
                SceneManager.MoveGameObjectToScene(go, root.scene);
                go.transform.SetParent(root.transform, true);
                go.name = name;
                var pipeline = UnityEngine.Rendering.GraphicsSettings.defaultRenderPipeline;
                if (pipeline != null && pipeline.defaultMaterial != null) go.GetComponent<MeshRenderer>().sharedMaterial = pipeline.defaultMaterial;
            }
            Undo.RecordObject(go.transform, name);
            var size = new Vector3(e.stub[0], e.stub[1], e.stub[2]) * e.scale;
            go.transform.localScale = size;
            var y = e.ground ? Ground(e.x, e.z, go, e.Hint(0), out _) : e.y;
            go.transform.SetPositionAndRotation(new Vector3(e.x, y + size.y / 2, e.z), Quaternion.Euler(0, e.yaw, 0));
            return go;
        }

        static GameObject Find(string id)
        {
            if (string.IsNullOrEmpty(id) || !GlobalObjectId.TryParse(id, out var gid)) throw new Exception("неверный id объекта");
            var obj = GlobalObjectId.GlobalObjectIdentifierToObjectSlow(gid);
            var go = obj as GameObject ?? (obj as Component)?.gameObject;
            if (go == null) throw new Exception("объект не найден в сцене (сцена изменилась после выгрузки?)");
            return go;
        }

        static Material MaterialFrom(string id)
        {
            if (string.IsNullOrEmpty(id)) return null;
            try { return Find(id).GetComponent<Renderer>()?.sharedMaterial; } catch { return null; }
        }

        /// <summary>Height of the ground under (x, z). ``hint`` is the ground by the map (NaN if unknown): a collider
        /// near it wins (a tree crown or a roof above is skipped); without one the map's height is taken.</summary>
        static float Ground(float x, float z, GameObject self, float hint, out string message)
        {
            message = "";
            var hits = Physics.RaycastAll(new Vector3(x, 1000, z), Vector3.down, 2000, ~0, QueryTriggerInteraction.Ignore)
                .Where(h => (self == null || !h.collider.transform.IsChildOf(self.transform)) && !h.collider.transform.name.StartsWith("BB "))
                .OrderBy(h => h.distance).ToArray();
            if (!float.IsNaN(hint))
            {
                var near = hits.Where(h => Mathf.Abs(h.point.y - hint) <= 0.5f).ToArray();
                if (near.Length > 0) return near[0].point.y;
                message = "коллайдера у земли нет: высота по карте";
                return hint;
            }
            if (hits.Length == 0) { message = "под точкой нет коллайдера: поставлено на y 0"; return 0; }
            return hits[0].point.y;
        }

        static Vector2[] Points(Edit e)
        {
            if (e.points == null || e.points.Length < 4) throw new Exception("мало точек");
            var pts = new Vector2[e.points.Length / 2];
            for (int i = 0; i < pts.Length; i++) pts[i] = new Vector2(e.points[2 * i], e.points[2 * i + 1]);
            return pts;
        }

        static Mesh Road(Edit e, GameObject self, out string message)
        {
            message = "";
            var pts = Points(e);
            var half = e.width / 2;
            var verts = new List<Vector3>(); var uvs = new List<Vector2>(); var tris = new List<int>();
            float along = 0;
            for (int i = 0; i < pts.Length; i++)
            {
                var dirIn = i > 0 ? (pts[i] - pts[i - 1]).normalized : (pts[1] - pts[0]).normalized;
                var dirOut = i < pts.Length - 1 ? (pts[i + 1] - pts[i]).normalized : dirIn;
                var dir = (dirIn + dirOut).normalized;
                if (dir.sqrMagnitude < 1e-6f) dir = dirOut;
                var side = new Vector2(-dir.y, dir.x);
                var miter = half / Mathf.Max(0.3f, Vector2.Dot(side, new Vector2(-dirOut.y, dirOut.x)));
                if (i > 0) along += Vector2.Distance(pts[i], pts[i - 1]);
                foreach (var s in new[] { -1f, 1f })
                {
                    var p = pts[i] + side * miter * s;
                    var y = Ground(p.x, p.y, self, e.Hint(i), out var why) + e.lift;
                    if (why.Length > 0) message = why;
                    verts.Add(new Vector3(p.x, y, p.y));
                    uvs.Add(new Vector2((s + 1) / 2 * e.width, along));
                }
                if (i > 0)
                {
                    int a = 2 * (i - 1), b = a + 1, c = a + 2, d = a + 3;
                    tris.AddRange(new[] { a, b, c, b, d, c });  // clockwise seen from above: faces up
                }
            }
            return Build(verts, uvs, tris);
        }

        static Mesh Platform(Edit e, GameObject self)
        {
            var pts = Points(e).ToList();
            if (Area(pts) < 0) pts.Reverse();
            var bottom = Mathf.Min(e.top, pts.Select((p, i) => Ground(p.x, p.y, self, e.Hint(i), out _)).Min()) - 0.2f;
            var verts = new List<Vector3>(); var uvs = new List<Vector2>(); var tris = new List<int>();
            foreach (var p in pts) { verts.Add(new Vector3(p.x, e.top, p.y)); uvs.Add(p); }
            foreach (var t in EarClip(pts)) tris.Add(t);
            Walls(pts, i => e.top, bottom, verts, uvs, tris);
            return Build(verts, uvs, tris);
        }

        static Mesh Ramp(Edit e, GameObject self)
        {
            var p = Points(e);
            var dir = (p[1] - p[0]).normalized;
            var side = new Vector2(-dir.y, dir.x) * (e.width / 2);
            var quad = new List<Vector2> { p[0] - side, p[1] - side, p[1] + side, p[0] + side };
            if (Area(quad) < 0) quad.Reverse();
            float H(Vector2 q) => Mathf.Lerp(e.y_from, e.y_to, Mathf.Clamp01(Vector2.Dot(q - p[0], dir) / Mathf.Max(0.01f, Vector2.Distance(p[0], p[1]))));
            var bottom = Mathf.Min(Mathf.Min(e.y_from, e.y_to), Mathf.Min(Ground(p[0].x, p[0].y, self, e.Hint(0), out _), Ground(p[1].x, p[1].y, self, e.Hint(1), out _))) - 0.2f;
            var verts = new List<Vector3>(); var uvs = new List<Vector2>(); var tris = new List<int>();
            foreach (var q in quad) { verts.Add(new Vector3(q.x, H(q), q.y)); uvs.Add(q); }
            tris.AddRange(new[] { 0, 2, 1, 0, 3, 2 });
            Walls(quad, i => H(quad[i]), bottom, verts, uvs, tris);
            return Build(verts, uvs, tris);
        }

        static void Walls(List<Vector2> ring, Func<int, float> top, float bottom, List<Vector3> verts, List<Vector2> uvs, List<int> tris)
        {
            for (int i = 0; i < ring.Count; i++)
            {
                int j = (i + 1) % ring.Count;
                int b = verts.Count;
                verts.Add(new Vector3(ring[i].x, top(i), ring[i].y)); verts.Add(new Vector3(ring[j].x, top(j), ring[j].y));
                verts.Add(new Vector3(ring[j].x, bottom, ring[j].y)); verts.Add(new Vector3(ring[i].x, bottom, ring[i].y));
                var len = Vector2.Distance(ring[i], ring[j]);
                uvs.Add(new Vector2(0, top(i))); uvs.Add(new Vector2(len, top(j))); uvs.Add(new Vector2(len, bottom)); uvs.Add(new Vector2(0, bottom));
                tris.AddRange(new[] { b, b + 1, b + 2, b, b + 2, b + 3 });
            }
        }

        static float Area(List<Vector2> p)
        {
            float a = 0;
            for (int i = 0; i < p.Count; i++) { var q = p[(i + 1) % p.Count]; a += p[i].x * q.y - q.x * p[i].y; }
            return a / 2;
        }

        /// <summary>Triangles of a simple polygon (counter-clockwise in X/Z), wound to face up in Unity.</summary>
        static IEnumerable<int> EarClip(List<Vector2> p)
        {
            var idx = Enumerable.Range(0, p.Count).ToList();
            var outTris = new List<int>();
            int guard = 0;
            while (idx.Count > 3 && guard++ < 10000)
            {
                bool clipped = false;
                for (int k = 0; k < idx.Count; k++)
                {
                    int a = idx[(k + idx.Count - 1) % idx.Count], b = idx[k], c = idx[(k + 1) % idx.Count];
                    var ab = p[b] - p[a]; var ac = p[c] - p[a];
                    if (ab.x * ac.y - ab.y * ac.x <= 0) continue;
                    bool inside = idx.Any(m => m != a && m != b && m != c && InTri(p[m], p[a], p[b], p[c]));
                    if (inside) continue;
                    outTris.AddRange(new[] { a, c, b });
                    idx.RemoveAt(k);
                    clipped = true;
                    break;
                }
                if (!clipped) break;
            }
            if (idx.Count == 3) outTris.AddRange(new[] { idx[0], idx[2], idx[1] });
            return outTris;
        }

        static bool InTri(Vector2 p, Vector2 a, Vector2 b, Vector2 c)
        {
            float d1 = (p.x - b.x) * (a.y - b.y) - (a.x - b.x) * (p.y - b.y);
            float d2 = (p.x - c.x) * (b.y - c.y) - (b.x - c.x) * (p.y - c.y);
            float d3 = (p.x - a.x) * (c.y - a.y) - (c.x - a.x) * (p.y - a.y);
            bool neg = d1 < 0 || d2 < 0 || d3 < 0, pos = d1 > 0 || d2 > 0 || d3 > 0;
            return !(neg && pos);
        }

        static Mesh Build(List<Vector3> verts, List<Vector2> uvs, List<int> tris)
        {
            var mesh = new Mesh();
            if (verts.Count > 65000) mesh.indexFormat = UnityEngine.Rendering.IndexFormat.UInt32;
            mesh.SetVertices(verts); mesh.SetUVs(0, uvs); mesh.SetTriangles(tris, 0);
            mesh.RecalculateNormals(); mesh.RecalculateBounds();
            return mesh;
        }

        static string ShaText(string text)
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(new UTF8Encoding(false).GetBytes(text))).Replace("-", "").ToLowerInvariant();
        }

        // ---- a small JSON writer (invariant numbers, escaped strings) ------------------------------------

        class Json
        {
            readonly StringBuilder sb = new StringBuilder(1 << 20);
            readonly Stack<bool> first = new Stack<bool>();
            bool afterKey;

            void Sep()
            {
                if (afterKey) { afterKey = false; return; }
                if (first.Count == 0) return;
                if (first.Peek()) { first.Pop(); first.Push(false); } else sb.Append(',');
            }
            public Json Open(char c) { Sep(); sb.Append(c); first.Push(true); return this; }
            public Json Close(char c) { first.Pop(); sb.Append(c); return this; }
            public Json Key(string k) { Sep(); Esc(k); sb.Append(':'); afterKey = true; return this; }
            public Json Raw(string raw) { Sep(); sb.Append(raw); return this; }
            public Json Bool(bool b) { Sep(); sb.Append(b ? "true" : "false"); return this; }
            public Json Str(string s) { Sep(); if (s == null) sb.Append("null"); else Esc(s); return this; }
            public Json Num(double v, int digits = 3)
            {
                Sep();
                if (double.IsNaN(v) || double.IsInfinity(v)) sb.Append('0');
                else sb.Append(Math.Round(v, digits).ToString("0.###", Inv));
                return this;
            }
            public Json Vec(Vector3 v) => Open('[').Num(v.x).Num(v.y).Num(v.z).Close(']');
            public Json Box(Bounds b, int digits = 3) => Open('[').Num(b.min.x, digits).Num(b.min.y, digits).Num(b.min.z, digits)
                .Num(b.max.x, digits).Num(b.max.y, digits).Num(b.max.z, digits).Close(']');
            void Esc(string s)
            {
                sb.Append('"');
                foreach (var ch in s)
                {
                    if (ch == '"' || ch == '\\') sb.Append('\\').Append(ch);
                    else if (ch < 32) sb.Append("\\u").Append(((int)ch).ToString("x4"));
                    else sb.Append(ch);
                }
                sb.Append('"');
            }
            public override string ToString() => sb.ToString();
        }
    }
}
#endif
