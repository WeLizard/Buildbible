// BuildBible — plan of the world, Unity adapter (Editor only).
// Copy this file into any folder named "Editor" of a Unity project (for example Assets/BuildBible/Editor/).
//
// Menu "BuildBible/Мир":
//   «Папка обмена…»     — once per computer: the folder world/ of the project's BuildBible companion.
//   «Выгрузить сцену»   — writes <folder>/<scene name>/scene.world.json: the geometry of the open scene
//                          (format buildbible.world v1). The Studio and agents build the map from it.
//   «Применить правки»  — makes the open scene be what the Studio asks for: <folder>/<scene name>/send/request.json
//                          («Отправить в игру»). Places prefabs, moves and removes objects, builds roads, platforms,
//                          ramps and houses. One Undo step; the scene is NOT saved — look, then save. Writes
//                          apply_report.json and exports the scene again.
//   «Принимать из Студии» — a request for an open scene is taken by itself, a few seconds after it was sent.
// The scene itself remembers what stands in it by the edits and where its own things stood before them. So only what
// has changed is touched, what a person has moved by hand stays, every change can be taken back, and a removed object
// is only switched off. The Studio is told what stands in send/standing.json, after an undo or a closed scene too.
// A map made in BuildBible has no scene: it gets one of its own in Assets/BuildBible/Maps, saved.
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
        const string ListenKey = "BuildBible.World.Listen";
        const string Mark = "BB ", MemoryName = "BuildBible: как было";
        public const int Version = 3;
        public const string RootName = "BuildBible World", MapsFolder = "Assets/BuildBible/Maps";
        public const float FlatMax = 0.6f;
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
        static Scene within;   // a map that is made stands on its own ground, not on that of a scene that is open beside it

        /// <summary>The folder of exchange of this project; one that was chosen before projects were told apart is taken where there is none.</summary>
        public static string Folder { get => EditorPrefs.GetString(Mine(FolderKey), EditorPrefs.GetString(FolderKey, "")); set => EditorPrefs.SetString(Mine(FolderKey), value ?? ""); }
        static string Mine(string key) => key + ":" + Application.dataPath;

        /// <summary>Whether what the Studio sends is taken without a word.</summary>
        public static bool Listens { get => EditorPrefs.GetBool(Mine(ListenKey), true); set => EditorPrefs.SetBool(Mine(ListenKey), value); }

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
            var scene = SceneManager.GetActiveScene();
            NotForeign();
            var dir = MapFolder(scene, null);
            var other = IsMade(dir) || Belongs(dir, scene) ? "" : SceneOf(dir);
            if (other != "" && !EditorUtility.DisplayDialog("План мира", $"В папке обмена уже есть план другой сцены с тем же именем: {other}. Заменить его планом сцены {scene.path}?", "Заменить", "Отмена")) return;
            var path = Export(scene, null);
            stale = true;
            Debug.Log("[BuildBible] План мира выгружен: " + path);
        }

        [MenuItem("BuildBible/Мир/Применить правки", false, 21)]
        public static void ApplyMenu()
        {
            NotForeign();
            var report = Apply(SceneManager.GetActiveScene(), null);
            Debug.Log("[BuildBible] " + report + " Сцена не сохранена: посмотрите и сохраните (Ctrl+Z — отменить всё).");
        }

        [MenuItem("BuildBible/Мир/Принимать из Студии", false, 22)]
        static void ListenMenu() => Listens = !Listens;

        [MenuItem("BuildBible/Мир/Принимать из Студии", true)]
        static bool ListenShown() { Menu.SetChecked("BuildBible/Мир/Принимать из Студии", Listens); return true; }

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
            if (IsMade(dir)) throw new InvalidOperationException("Эта карта сделана в BuildBible: её план лежит там, выгрузка сцены стёрла бы его. Чтобы выгрузить сцену отдельной картой, сохраните её под другим именем.");
            Directory.CreateDirectory(dir);
            var w = new Json();
            w.Open('{').Key("format").Str("buildbible.world").Key("version").Num(1);
            w.Key("source").Open('{').Key("kind").Str("unity").Key("name").Str(scene.name).Key("scene").Str(scene.path)
                .Key("exported_at").Str(DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", Inv))
                .Key("scene_sha256").Str(scene.isDirty || string.IsNullOrEmpty(scene.path) ? null : Sha(scene.path))
                .Key("dirty").Bool(scene.isDirty).Key("unity").Str(Application.unityVersion).Key("project").Str(Project).Close('}');
            w.Key("units").Str("m").Key("up").Str("y").Key("tells_edits").Bool(true);   // what the edits have made is marked by the number of its edit

            var rootOfMine = RootOf(scene);
            var mine = new HashSet<Transform>(Mine(scene, rootOfMine == null ? null : new Memory(rootOfMine).Stands()).Values.Select(g => g.transform));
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
                WriteMesh(w, f, ids[n], root != null ? idOf[root] : null, EditOf(f.transform, mine));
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
                    .Key("pos").Vec(g.transform.position).Key("yaw").Num(g.transform.eulerAngles.y).Key("bounds").Box(b);
                if (EditOf(g.transform, mine) is string by) w.Key("edit").Str(by);
                w.Close('}');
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
                    .Key("pos").Vec(l.transform.position).Key("range").Num(l.range).Key("intensity").Num(l.intensity);
                if (EditOf(l.transform, mine) is string by) w.Key("edit").Str(by);
                w.Close('}');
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
            Write(file, w.ToString());
            return file;
        }

        static void Write(string file, string text)
        {
            var tmp = file + ".tmp";
            File.WriteAllText(tmp, text, new UTF8Encoding(false));
            if (File.Exists(file)) File.Replace(tmp, file, null); else File.Move(tmp, file);
        }

        /// <summary>A map that BuildBible has made by its rules says so at the very start of its file.</summary>
        static bool IsMade(string dir)
        {
            var file = Path.Combine(dir, "scene.world.json");
            if (!File.Exists(file)) return false;
            using (var r = new StreamReader(file))
            {
                var head = new char[600];
                var n = r.Read(head, 0, head.Length);
                return System.Text.RegularExpressions.Regex.IsMatch(new string(head, 0, n), "\"kind\"\\s*:\\s*\"made\"");
            }
        }

        static void WriteMesh(Json w, MeshFilter f, string id, string instance, string edit)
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
            if (edit != null) w.Key("edit").Str(edit);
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

        [Serializable] class EditsDoc { public string format, id, map, title, product; public int version; public long time; public bool made, done; public Edit[] edits; public string[] gone; }
        [Serializable]
        class Edit
        {
            public string id, op, sha, prefab, target, kind = "road", material_from, name, note, group, colour;
            public float x, y, z, yaw, scale = 1, width = 6, lift = 0.03f, top, y_from, y_to, over = float.NaN;
            public bool ground = true, centre, pass, again;
            public float[] points, ground_y, size, stub, tris, boxes;
            public float Hint(int i) => ground_y != null && i < ground_y.Length ? ground_y[i] : float.NaN;
        }
        [Serializable] class ReportDoc { public string request, project; }
        [Serializable] class StudioDoc { public string format, product; }
        [Serializable] class Row { public string id, sha; public bool hand; }
        [Serializable] class StandingDoc { public string project, scene; public bool unsaved; public Row[] applied, saved; }

        /// <summary>Not now: nothing has been touched yet, the request waits until it may be done.</summary>
        class Later : InvalidOperationException { public Later(string message) : base(message) { } }

        static string RequestFile(string dir) => Path.Combine(dir, "send", "request.json");
        static string TakenFile(string dir, string id) => Path.Combine(dir, "send", id + ".taken");
        static string StandingFile(string dir) => Path.Combine(dir, "send", "standing.json");
        static string MadePath(string map) => $"{MapsFolder}/{map}.unity";
        static string Project => Path.GetDirectoryName(Application.dataPath)?.Replace('\\', '/');

        static EditsDoc Read(string file)
        {
            var doc = JsonUtility.FromJson<EditsDoc>(File.ReadAllText(file));
            if (doc == null || doc.format != "buildbible.world-send" || doc.version != 1) throw new InvalidOperationException(Path.GetFileName(file) + " — не заявка плана мира версии 1");
            return doc;
        }

        /// <summary>One request is taken once: by an editor, or by the Studio that has withdrawn it. Whoever makes the file first has it.</summary>
        static bool Claim(string dir, string id)
        {
            try
            {
                using (var f = new FileStream(TakenFile(dir, id), FileMode.CreateNew, FileAccess.Write))
                {
                    var text = new UTF8Encoding(false).GetBytes($"{{\"by\":\"engine\",\"at\":{DateTimeOffset.UtcNow.ToUnixTimeSeconds()}}}");
                    f.Write(text, 0, text.Length);
                }
                return true;
            }
            catch (IOException) { return false; }
        }

        /// <summary>The open scene becomes what was sent for it, again if need be: the person has asked by hand.</summary>
        public static string Apply(Scene scene, string folder)
        {
            var dir = MapFolder(scene, folder);
            var file = RequestFile(dir);
            if (!File.Exists(file)) throw new FileNotFoundException("Для этой сцены из Студии ещё ничего не отправляли: «План мира» → «Отправка в игру».");
            if (!Belongs(dir, scene)) throw new InvalidOperationException($"Заявка сделана для другой сцены с тем же именем: {SceneOf(dir)}.");
            var doc = Read(file);
            if (!doc.done) Claim(dir, doc.id);
            return Apply(scene, folder, doc);
        }

        static string Apply(Scene scene, string folder, EditsDoc doc, bool save = false)
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode) throw new Later("Правки — только вне Play Mode.");
            var dir = MapFolder(scene, folder);
            var dirty = scene.isDirty && !save;
            var started = DateTime.UtcNow;      // the scene is read again after this moment: the Studio knows by it that the map shows what was done
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("BuildBible: правки плана мира");
            var group = Undo.GetCurrentGroup();
            var results = new Json();
            int ok = 0, failed = 0;
            bool saved;
            within = doc.made ? scene : default;
            try
            {
                results.Open('[');
                Change(scene, doc, results, ref ok, ref failed);
                results.Close(']');
                Undo.CollapseUndoOperations(group);
                EditorSceneManager.MarkSceneDirty(scene);
                saved = save && EditorSceneManager.SaveScene(scene);
                if (save && !saved) throw new IOException("сцена не сохранилась: " + scene.path);
            }
            catch (Exception) { Undo.RevertAllDownToGroup(group); throw; }   // half of it is worse than nothing: the scene is as it was
            finally { within = default; }
            var report = new Json();
            report.Open('{').Key("format").Str("buildbible.world-apply").Key("version").Num(1).Key("request").Str(doc.id).Key("project").Str(Project)
                .Key("applied_at").Str(started.ToString("yyyy-MM-ddTHH:mm:ssZ", Inv))
                .Key("scene").Str(scene.path).Key("saved").Bool(saved).Key("dirty_before").Bool(dirty).Key("applied").Num(ok).Key("failed").Num(failed)
                .Key("results").Raw(results.ToString()).Close('}');
            if (!doc.made && !IsMade(dir)) Export(scene, folder);   // before the answer: who reads the answer reads the new map
            Note(scene, dir, saved);
            Write(Path.Combine(dir, "apply_report.json"), report.ToString());
            return $"Правок применено {ok}, не вышло {failed}. Отчёт: {Path.Combine(dir, "apply_report.json")}.";
        }

        /// <summary>What has changed since the last time is done, what is not wanted any more is taken back, the rest is not touched: neither what stands
        /// as it was put, nor what a person has moved by hand since.</summary>
        static void Change(Scene scene, EditsDoc doc, Json results, ref int ok, ref int failed)
        {
            var root = RootOf(scene);
            if (root == null)
            {
                root = new GameObject(RootName);
                if (root.scene != scene) SceneManager.MoveGameObjectToScene(root, scene);
                Undo.RegisterCreatedObjectUndo(root, "BuildBible World");
            }
            var memory = new Memory(root);
            var stands = memory.Stands();
            var mine = Mine(scene, stands, (doc.edits ?? new Edit[0]).Select(e => e.id).Concat(doc.gone ?? new string[0]));
            var rows = new List<Stand>();
            var held = new List<(GameObject go, Vector3 at, Quaternion turn)>();
            var todo = new List<Edit>();
            void Told(string id, string op, string status, string message, GameObject go)
            {
                results.Open('{').Key("id").Str(id).Key("op").Str(op).Key("status").Str(status).Key("message").Str(message).Key("object").Str(go == null ? null : PathOf(go.transform));
                if (go != null) results.Key("pos").Vec(go.transform.position);
                results.Close('}');
            }

            foreach (var e in doc.edits ?? new Edit[0])
            {
                GameObject go = null;
                var holds = stands.TryGetValue(e.id, out var was) && was.Holds(mine, out go);
                if (e.op == "keep" && was == null && mine.TryGetValue(Mark + e.id, out go)) { rows.Add(new Stand { id = e.id, op = "place", sha = "", go = go }); continue; }   // put here before anything was remembered
                if (e.op == "keep" && !holds) { failed++; Told(e.id, e.op, "failed", "в сцене этого уже нет", null); continue; }
                if (!holds || e.op != "keep" && (e.again || was.sha != e.sha)) { todo.Add(e); continue; }
                rows.Add(was);
                if (was.op == "move") held.Add((go, go.transform.position, go.transform.rotation));
            }

            var kept = new HashSet<string>(rows.Select(r => r.id));
            var fresh = todo.ToDictionary(e => e.id);
            var gone = new HashSet<string>(doc.gone ?? new string[0]);
            foreach (var was in stands.Values.ToArray())
            {
                if (kept.Contains(was.id)) continue;
                var other = fresh.TryGetValue(was.id, out var now) && (now.op != was.op || (now.target ?? "") != was.target);   // the same number, another thing
                if (now != null && !other) continue;
                if (now == null && !gone.Contains(was.id)) { rows.Add(was); continue; }   // the Studio has not said a word of it: it stays
                GameObject go; var message = "убрано";
                if (was.Scenic) message = memory.Return(was, stands.Values.Any(s => s != was && s.target == was.target && kept.Contains(s.id)), out go);
                else if (mine.TryGetValue(Mark + was.id, out go)) { Drop(go); mine.Remove(Mark + was.id); go = null; }
                else message = "уже убрано раньше";
                if (now == null) { ok++; Told(was.id, was.op, "returned", message, go); }
            }
            foreach (var id in gone.Where(id => !stands.ContainsKey(id) && !fresh.ContainsKey(id)))
                if (mine.TryGetValue(Mark + id, out var old)) { Drop(old); mine.Remove(Mark + id); ok++; Told(id, "place", "returned", "убрано", null); }

            // every thing is remembered before any is moved: one may stand within another
            foreach (var e in todo.Where(e => e.op == "move" || e.op == "remove")) if (Seek(e.target) is GameObject go) memory.Keep(go, e.target);
            var away = new HashSet<Transform>(rows.Where(r => r.op == "remove").Select(r => Seek(r.target)).Where(g => g != null).Select(g => g.transform));
            var paints = new Dictionary<string, Material>();
            foreach (var r in root.GetComponentsInChildren<MeshRenderer>(true))
                if (r.sharedMaterial != null && r.sharedMaterial.name.StartsWith(Mark + "#")) paints[r.sharedMaterial.name] = r.sharedMaterial;
            foreach (var e in todo.OrderBy(e => e.op == "remove" ? 0 : e.op == "move" ? 1 : 2).ThenBy(e => e.op == "move" ? Depth(Seek(e.target)) : 0))
            {
                mine.TryGetValue(Mark + e.id, out var existing);
                try
                {
                    if (e.op == "move" && Seek(e.target) is GameObject thing && !TakeOut(thing, away, memory, e.target)) throw new Exception("вещь — часть того, что убрано: отдельно от него в сцене не остаётся");
                    var go = ApplyOne(e, root, existing, memory, paints, out var message);
                    if (e.op == "remove" && go != null) away.Add(go.transform);
                    if (existing == null && !e.Scenic()) Sort(go, root, e);
                    rows.Add(new Stand { id = e.id, op = e.op, sha = e.sha ?? "", target = e.target ?? "", go = go });
                    ok++; Told(e.id, e.op, "applied", message, go);
                }
                catch (Exception ex)
                {
                    failed++; Told(e.id, e.op, "failed", ex.Message, null);
                    if (stands.TryGetValue(e.id, out var was) && was.op == e.op && was.Holds(mine, out _)) rows.Add(was);
                }
            }
            foreach (var r in rows.Where(r => r.op == "move" && !fresh.ContainsKey(r.id)))      // it was put elsewhere before, what it stood in goes only now
                if (Seek(r.target) is GameObject go && !TakeOut(go, away, memory, r.target)) { failed++; Told(r.id, r.op, "failed", "вещь — часть того, что убрано: отдельно от него в сцене не остаётся", null); }
            foreach (var (go, at, turn) in held.OrderBy(h => Depth(h.go)))   // what it stands in has moved, the thing itself was not asked to
                if (Vector3.Distance(go.transform.position, at) > .0005f || Quaternion.Angle(go.transform.rotation, turn) > .05f)
                {
                    Undo.RecordObject(go.transform, RootName);
                    go.transform.SetPositionAndRotation(at, turn);
                    Changed(go);
                }
            memory.Close(rows);
            foreach (var t in root.transform.Cast<Transform>().Where(t => t.childCount == 0 && !t.name.StartsWith(Mark) && t.name != MemoryName && t.GetComponents<Component>().Length == 1).ToArray()) Undo.DestroyObjectImmediate(t.gameObject);
        }

        static bool Scenic(this Edit e) => e.op == "move" || e.op == "remove";
        static GameObject RootOf(Scene scene) => scene.GetRootGameObjects().FirstOrDefault(g => g.name == RootName);
        static int Depth(GameObject go) { int n = 0; if (go != null) for (var t = go.transform.parent; t != null; t = t.parent) n++; return n; }

        /// <summary>Everything the edits have made: under the root of ours all that is marked, elsewhere, where a person has put it since, by its number.
        /// «BB King-size» in the bedroom is a bed of the scene.</summary>
        static Dictionary<string, GameObject> Mine(Scene scene, Dictionary<string, Stand> stands, IEnumerable<string> asked = null)
        {
            var mine = new Dictionary<string, GameObject>();
            var known = new HashSet<string>((stands == null ? Enumerable.Empty<string>() : stands.Keys).Concat(asked ?? Enumerable.Empty<string>()));
            foreach (var top in scene.GetRootGameObjects())
                foreach (var t in top.GetComponentsInChildren<Transform>(true))
                    if (t.name.StartsWith(Mark) && !mine.ContainsKey(t.name) && (top.name == RootName || known.Contains(t.name.Substring(Mark.Length)))) mine[t.name] = t.gameObject;
            return mine;
        }

        /// <summary>The number of the edit that has made this, null - it is of the scene, or a person has put it into a thing of ours.</summary>
        static string EditOf(Transform t, HashSet<Transform> mine)
        {
            for (; t != null; t = t.parent)
            {
                if (mine.Contains(t)) return t.name.Substring(Mark.Length);
                if (PrefabUtility.IsAddedGameObjectOverride(t.gameObject) || t.parent != null && mine.Contains(t.parent) && !PrefabUtility.IsAnyPrefabInstanceRoot(t.parent.gameObject)) return null;
            }
            return null;
        }

        /// <summary>A thing that was put elsewhere does not go away with what it stood in: it comes out of it, and goes back there when its own edit is taken back.
        /// False - it is a piece of the prefab that goes, and cannot be without it.</summary>
        static bool TakeOut(GameObject go, HashSet<Transform> away, Memory memory, string target)
        {
            Transform host = null;
            for (var t = go.transform.parent; t != null; t = t.parent) if (away.Contains(t)) host = t;
            if (host == null) return true;
            if (PrefabUtility.IsPartOfPrefabInstance(go) && PrefabUtility.GetOutermostPrefabInstanceRoot(go) != go) return false;
            Undo.SetTransformParent(go.transform, host.parent, RootName);
            memory.KeepOut(go, target);
            return true;
        }

        /// <summary>A thing of ours goes; what a person has put into it stays where it is.</summary>
        static void Drop(GameObject go)
        {
            var own = PrefabUtility.IsAnyPrefabInstanceRoot(go) ? PrefabUtility.GetAddedGameObjects(go).Select(a => a.instanceGameObject.transform) : go.transform.Cast<Transform>();
            foreach (var t in own.ToArray()) Undo.SetTransformParent(t, go.transform.parent, t.name);
            Undo.DestroyObjectImmediate(go);
        }

        /// <summary>A part of a prefab keeps a change only when it is told of it.</summary>
        static void Changed(GameObject go)
        {
            if (!PrefabUtility.IsPartOfPrefabInstance(go)) return;
            PrefabUtility.RecordPrefabInstancePropertyModifications(go);
            PrefabUtility.RecordPrefabInstancePropertyModifications(go.transform);
        }

        /// <summary>What belongs to one house or to one kind lies together under its name.</summary>
        static void Sort(GameObject go, GameObject root, Edit e)
        {
            var under = string.IsNullOrEmpty(e.group) ? root.transform : root.transform.Find(e.group.Replace('/', '∕'));
            if (under == null)
            {
                var made = new GameObject(e.group.Replace('/', '∕'));
                made.transform.SetParent(root.transform, false);
                Undo.RegisterCreatedObjectUndo(made, made.name);
                under = made.transform;
            }
            if (go.transform.parent != under) Undo.SetTransformParent(go.transform, under, go.name);
        }

        /// <summary>One edit that stands in the scene: its number, the print of what was asked and where the thing was put by it.</summary>
        class Stand
        {
            public string id, op, sha, target = "";
            public Vector3 at; public float yaw;
            public GameObject go;
            public bool Scenic => op == "move" || op == "remove";
            /// <summary>Whether the scene still has what was asked: a thing of ours may be deleted, one that was taken away - switched on again.</summary>
            public bool Holds(Dictionary<string, GameObject> mine, out GameObject thing)
            {
                thing = Scenic ? Seek(target) : mine.TryGetValue(Mark + id, out var own) ? own : null;
                return op == "remove" ? thing == null || !thing.activeSelf : thing != null;
            }
            /// <summary>Whether a person has moved it since.</summary>
            public bool Shifted(GameObject thing) => op != "remove" && sha != "" && (Vector3.Distance(thing.transform.position, at) > .02f || Mathf.Abs(Mathf.DeltaAngle(thing.transform.eulerAngles.y, yaw)) > 1);
            public string Line()
            {
                if (go != null) { at = go.transform.position; yaw = go.transform.eulerAngles.y; }
                return string.Join("|", id, op, sha, target, at.x.ToString("0.###", Inv), at.y.ToString("0.###", Inv), at.z.ToString("0.###", Inv), yaw.ToString("0.##", Inv));
            }
            public static Stand Of(string line)
            {
                var p = line.Split('|');
                if (p.Length != 8) return null;
                float F(int i) => float.TryParse(p[i], NumberStyles.Float, Inv, out var v) ? v : 0;
                return new Stand { id = p[0], op = p[1], sha = p[2], target = p[3], at = new Vector3(F(4), F(5), F(6)), yaw = F(7) };
            }
        }

        /// <summary>What was done here is kept in the scene itself, so that it is saved, undone and thrown away together with the scene: what stands by the edits,
        /// and where the things of the scene stood before them. Empty switched off objects, the game does not get them.</summary>
        class Memory
        {
            const string List = "стоит", World = "in:", Tag = "tag:", Out = "out:";
            readonly GameObject root;
            Transform host;
            public Memory(GameObject root) { this.root = root; host = root.transform.Find(MemoryName); }

            Transform Empty(string name, Transform under)
            {
                var made = new GameObject(name).transform;
                made.SetParent(under, false);
                Undo.RegisterCreatedObjectUndo(made.gameObject, RootName);
                return made;
            }
            Transform Host()
            {
                if (host != null) return host;
                host = Empty(MemoryName, root.transform);
                host.gameObject.tag = "EditorOnly";
                host.gameObject.SetActive(false);
                return host;
            }
            Transform Of(string target) => host == null ? null : host.Cast<Transform>().FirstOrDefault(t => t.name == target);
            static string ParentOf(GameObject go) => go.transform.parent == null ? "" : GlobalObjectId.GetGlobalObjectIdSlow(go.transform.parent.gameObject).ToString();

            public Dictionary<string, Stand> Stands()
            {
                var list = Of(List);
                return list == null ? new Dictionary<string, Stand>() : list.Cast<Transform>().SelectMany(t => t.name.Split('\n')).Select(Stand.Of).Where(s => s != null).GroupBy(s => s.id).ToDictionary(g => g.Key, g => g.First());
            }

            /// <summary>The place a thing has now, unless an earlier one is known.</summary>
            public void Keep(GameObject go, string target)
            {
                if (Of(target) != null) return;
                var made = Empty(target, Host());
                made.localPosition = go.transform.localPosition; made.localRotation = go.transform.localRotation; made.localScale = go.transform.localScale;
                var world = Empty(World + ParentOf(go), made);
                world.localPosition = go.transform.position; world.localRotation = go.transform.rotation;
            }
            public void KeepTag(GameObject go, string target) { var had = Of(target); if (!had.Cast<Transform>().Any(t => t.name.StartsWith(Tag))) Empty(Tag + go.tag, had); }

            /// <summary>What it was taken out into: when a person has put it under something else since, it stays there.</summary>
            public void KeepOut(GameObject go, string target)
            {
                var had = Of(target);
                foreach (var old in had.Cast<Transform>().Where(t => t.name.StartsWith(Out)).ToArray()) Undo.DestroyObjectImmediate(old.gameObject);
                Empty(Out + ParentOf(go), had);
            }

            /// <summary>A thing of the scene comes back to where it stood, unless a person has moved it since.</summary>
            public string Return(Stand was, bool shared, out GameObject go)
            {
                var had = Of(was.target);
                go = Seek(was.target);
                var message = "возвращено на место";
                if (go == null) message = "самой вещи в сцене уже нет";
                else if (had == null) message = "прежнее место не записано: оставлено, как есть";
                else
                {
                    Undo.RegisterFullObjectHierarchyUndo(go, RootName);
                    var world = had.Cast<Transform>().FirstOrDefault(t => t.name.StartsWith(World));
                    if (was.Shifted(go)) message = "в Unity передвинуто руками: оставлено там, где стоит";
                    else if (was.op == "move")
                    {
                        var under = Out + ParentOf(go);
                        if (world != null && had.Cast<Transform>().Any(t => t.name == under))
                        {
                            var home = world.name.Substring(World.Length);
                            var host = home == "" ? null : Seek(home);
                            if (home == "" || host != null) Undo.SetTransformParent(go.transform, host == null ? null : host.transform, RootName);
                        }
                        if (world == null || world.name == World + ParentOf(go)) { go.transform.localPosition = had.localPosition; go.transform.localRotation = had.localRotation; }
                        else go.transform.SetPositionAndRotation(world.localPosition, world.localRotation);
                    }
                    var tag = had.Cast<Transform>().FirstOrDefault(t => t.name.StartsWith(Tag));
                    if (tag != null && was.op == "remove") { go.tag = tag.name.Substring(Tag.Length); go.SetActive(true); message = "снова в сцене"; }
                    Changed(go);
                }
                if (had != null && !shared) Undo.DestroyObjectImmediate(had.gameObject);   // another edit of the same thing still needs it
                return message;
            }

            public void Close(List<Stand> rows)
            {
                var list = Of(List);
                if (list != null) Undo.DestroyObjectImmediate(list.gameObject);
                if (rows.Count > 0)
                {
                    list = Empty(List, Host());
                    for (int i = 0; i < rows.Count; i += 40) Empty(string.Join("\n", rows.Skip(i).Take(40).Select(r => r.Line())), list);
                }
                if (host != null && host.childCount == 0) Undo.DestroyObjectImmediate(host.gameObject);
            }
        }

        // ---- what stands in the scene, for the Studio ------------------------------------------------------

        static bool stale = true;

        /// <summary>The Studio believes the scene, not what it has asked for: a scene may be closed without being saved, undone or thrown away.</summary>
        static void Notice()
        {
            stale = false;
            foreach (var dir in Directory.GetDirectories(Folder))
            {
                var scene = OpenOne(dir);
                if (scene.IsValid()) { Note(scene, dir, false); continue; }
                var was = StandingOf(dir);
                if (was == null || !Same(was.project, Project)) continue;
                if (was.unsaved) Put(dir, was.scene, was.saved ?? new Row[0], null);
                else if (IsMade(dir) && was.applied != null && was.applied.Length > 0 && !File.Exists(MadePath(Path.GetFileName(dir)))) Put(dir, was.scene, new Row[0], null);
            }
        }

        static void Note(Scene scene, string dir, bool saved)
        {
            var root = RootOf(scene);
            var was = StandingOf(dir);
            if (root == null && was == null) return;   // nothing has ever come here
            var rows = new List<Row>();
            if (root != null)
            {
                var stands = new Memory(root).Stands();
                var mine = Mine(scene, stands);
                foreach (var s in stands.Values) if (s.Holds(mine, out var go)) rows.Add(new Row { id = s.id, sha = s.sha, hand = s.Shifted(go) });
                foreach (var name in mine.Keys.Select(k => k.Substring(Mark.Length)).Where(id => !stands.ContainsKey(id) && !id.StartsWith("#"))) rows.Add(new Row { id = name, sha = "" });
            }
            var disk = was == null ? new Row[0] : (was.unsaved ? was.saved : was.applied) ?? new Row[0];
            string Prints(IEnumerable<Row> all) => string.Join("\n", all.Select(r => r.id + " " + r.sha).OrderBy(s => s, StringComparer.Ordinal));
            Put(dir, scene.path, rows.ToArray(), saved || !scene.isDirty || Prints(rows) == Prints(disk) ? null : disk);
        }

        static StandingDoc StandingOf(string dir) => File.Exists(StandingFile(dir)) ? JsonUtility.FromJson<StandingDoc>(File.ReadAllText(StandingFile(dir))) : null;

        static void Put(string dir, string scene, Row[] applied, Row[] saved)
        {
            var w = new Json();
            void Rows(string key, Row[] rows)
            {
                w.Key(key).Open('[');
                foreach (var r in rows) { w.Open('{').Key("id").Str(r.id).Key("sha").Str(r.sha); if (r.hand) w.Key("hand").Bool(true); w.Close('}'); }
                w.Close(']');
            }
            w.Open('{').Key("format").Str("buildbible.world-standing").Key("version").Num(1).Key("project").Str(Project).Key("scene").Str(scene).Key("unsaved").Bool(saved != null);
            Rows("applied", applied);
            if (saved != null) Rows("saved", saved);
            var text = w.Close('}').ToString();
            if (File.Exists(StandingFile(dir)) && File.ReadAllText(StandingFile(dir)) == text) return;
            Directory.CreateDirectory(Path.Combine(dir, "send"));
            Write(StandingFile(dir), text);
        }

        // ---- whose map it is ------------------------------------------------------------------------------

        static string Head(string dir)
        {
            var file = Path.Combine(dir, "scene.world.json");
            if (!File.Exists(file)) return "";
            using (var r = new StreamReader(file)) { var head = new char[2000]; return new string(head, 0, r.Read(head, 0, head.Length)); }
        }
        static string Said(string head, string key)
        {
            var m = System.Text.RegularExpressions.Regex.Match(head, $"\"{key}\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");
            return m.Success ? System.Text.RegularExpressions.Regex.Unescape(m.Groups[1].Value) : "";
        }
        static string SceneOf(string dir) => Said(Head(dir), "scene");
        static bool Same(string a, string b) => string.Equals((a ?? "").Replace('\\', '/').TrimEnd('/'), (b ?? "").Replace('\\', '/').TrimEnd('/'), StringComparison.OrdinalIgnoreCase);

        /// <summary>Whether the map of this folder is of this very scene: two scenes of a project may have one name, and two projects may share a folder.</summary>
        static bool Belongs(string dir, Scene scene)
        {
            if (!scene.IsValid() || !scene.isLoaded || string.IsNullOrEmpty(scene.path) || MapId(scene) != Path.GetFileName(dir)) return false;
            if (IsMade(dir)) return Same(scene.path, MadePath(Path.GetFileName(dir)));
            var head = Head(dir); var path = Said(head, "scene"); var project = Said(head, "project");
            if (project != "" && !Same(project, Project) && Directory.Exists(project)) return false;
            return path == "" || Same(path, scene.path) || !File.Exists(path);   // a scene that has moved is still that scene
        }
        static Scene OpenOne(string dir) => Enumerable.Range(0, SceneManager.sceneCount).Select(SceneManager.GetSceneAt).FirstOrDefault(s => Belongs(dir, s));

        static GameObject ApplyOne(Edit e, GameObject root, GameObject existing, Memory memory, Dictionary<string, Material> paints, out string message)
        {
            message = "";
            var name = Mark + e.id;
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
                        if (go != null) Drop(go);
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
                    // as high over the ground as it was: its own origin may be anywhere, and a lamp hangs on its wall
                    var y = e.ground ? Ground(e.x, e.z, go, e.Hint(0), out message) + (float.IsNaN(e.over) ? go.transform.position.y - Bottom(go) : e.over) : e.y;
                    var eu = go.transform.eulerAngles;
                    go.transform.SetPositionAndRotation(new Vector3(e.x, y, e.z), Quaternion.Euler(eu.x, e.yaw, eu.z));
                    Changed(go);
                    return go;
                }
                case "remove":
                {
                    GameObject go;
                    try { go = Find(e.target); }
                    catch (Exception) { message = "уже убран раньше"; return null; }
                    // switched off and kept out of the game, not deleted: «Вернуть как было» brings it back, and a part of a prefab may not be deleted at all
                    memory.KeepTag(go, e.target);
                    Undo.RegisterFullObjectHierarchyUndo(go, name);
                    go.tag = "EditorOnly";
                    go.SetActive(false);
                    Changed(go);
                    message = "выключен " + PathOf(go.transform);
                    return go;
                }
                case "mesh":
                {
                    var go = existing;
                    if (go == null || go.GetComponent<MeshFilter>() == null)
                    {
                        if (go != null) Drop(go);
                        go = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer));
                        if (go.scene != root.scene) SceneManager.MoveGameObjectToScene(go, root.scene);
                        go.transform.SetParent(root.transform, false);
                        Undo.RegisterCreatedObjectUndo(go, name);
                    }
                    else Undo.RegisterFullObjectHierarchyUndo(go, name);
                    var mesh = Solid(e);
                    mesh.name = string.IsNullOrEmpty(e.name) ? name : e.name;
                    go.GetComponent<MeshFilter>().sharedMesh = mesh;
                    if (e.pass) { if (go.TryGetComponent<MeshCollider>(out var no)) Undo.DestroyObjectImmediate(no); }
                    else (go.TryGetComponent<MeshCollider>(out var c) ? c : go.AddComponent<MeshCollider>()).sharedMesh = mesh;
                    var renderer = go.GetComponent<MeshRenderer>();
                    if (renderer.sharedMaterial == null || renderer.sharedMaterial.name.StartsWith(Mark + "#")) renderer.sharedMaterial = Paint(e.colour, paints);   // a material the person has put on stays
                    go.transform.SetPositionAndRotation(new Vector3(e.x, e.y, e.z), Quaternion.Euler(0, e.yaw, 0));
                    go.isStatic = true;
                    return go;
                }
                case "road":
                case "platform":
                case "ramp":
                {
                    var go = existing;
                    if (go == null)
                    {
                        go = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer), typeof(MeshCollider));
                        if (go.scene != root.scene) SceneManager.MoveGameObjectToScene(go, root.scene);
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
                    var mat = MaterialFrom(e.material_from) ?? (string.IsNullOrEmpty(e.colour) ? null : Paint(e.colour, paints));
                    var renderer = go.GetComponent<MeshRenderer>();
                    if (mat != null) renderer.sharedMaterial = mat;
                    else if (renderer.sharedMaterial == null) { renderer.sharedMaterial = Paint("#8f9296", paints); message += (message.Length > 0 ? "; " : "") + "материал не задан: пока серый, назначьте сами"; }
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
                if (go != null) Drop(go);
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

        /// <summary>Triangles by three corners, and boxes by the middle, the size and the turn; every face has corners of its own, so its edges are sharp.</summary>
        static Mesh Solid(Edit e)
        {
            var verts = new List<Vector3>(); var uvs = new List<Vector2>(); var tris = new List<int>();
            for (int i = 0; e.tris != null && i + 8 < e.tris.Length; i += 9)
            {
                for (int k = 0; k < 3; k++) { var p = new Vector3(e.tris[i + 3 * k], e.tris[i + 3 * k + 1], e.tris[i + 3 * k + 2]); tris.Add(verts.Count); verts.Add(p); uvs.Add(new Vector2(p.x, p.z)); }
            }
            for (int i = 0; e.boxes != null && i + 6 < e.boxes.Length; i += 7)
            {
                var mid = new Vector3(e.boxes[i], e.boxes[i + 1], e.boxes[i + 2]);
                var half = new Vector3(e.boxes[i + 3], e.boxes[i + 4], e.boxes[i + 5]) / 2;
                var turn = Quaternion.Euler(0, e.boxes[i + 6], 0);
                foreach (var n in new[] { Vector3.up, Vector3.down, Vector3.left, Vector3.right, Vector3.forward, Vector3.back })
                {
                    var u = n.y != 0 ? Vector3.right : Vector3.up;
                    var v = Vector3.Cross(n, u);
                    int b = verts.Count;
                    foreach (var (s, t) in new[] { (-1, -1), (1, -1), (1, 1), (-1, 1) })
                    {
                        var p = Vector3.Scale(n + u * s + v * t, half);
                        verts.Add(mid + turn * p);
                        uvs.Add(n.y != 0 ? new Vector2(p.x, p.z) : new Vector2(n.x != 0 ? p.z : p.x, p.y));
                    }
                    tris.AddRange(new[] { b, b + 1, b + 2, b, b + 2, b + 3 });
                }
            }
            if (tris.Count == 0) throw new Exception("пустая форма");
            return Build(verts, uvs, tris);
        }

        /// <summary>A plain material of a colour: one for all that is painted so; it lives in the scene.</summary>
        static Material Paint(string colour, Dictionary<string, Material> paints)
        {
            var name = Mark + "#" + (colour ?? "").TrimStart('#');
            if (paints.TryGetValue(name, out var m) && m != null) return m;
            var usual = UnityEngine.Rendering.GraphicsSettings.defaultRenderPipeline?.defaultMaterial;
            m = usual != null ? new Material(usual) : new Material(Shader.Find("Standard"));
            m.name = name;
            if (!ColorUtility.TryParseHtmlString(colour ?? "", out var c)) c = Color.gray;
            foreach (var slot in new[] { "_BaseColor", "_Color" }) if (m.HasProperty(slot)) m.SetColor(slot, c);
            foreach (var slot in new[] { "_Smoothness", "_Glossiness" }) if (m.HasProperty(slot)) m.SetFloat(slot, 0.05f);
            return paints[name] = m;
        }

        // ---- what the Studio sends ------------------------------------------------------------------------

        static double next, told;
        static string last = "", why = "";
        static readonly Dictionary<string, DateTime> looked = new Dictionary<string, DateTime>();

        [InitializeOnLoadMethod]
        static void Watch()
        {
            if (Application.isBatchMode) return;   // a build or a test of somebody does not take requests
            EditorApplication.update += Tick;
            Undo.undoRedoPerformed += () => stale = true;
            EditorApplication.projectChanged += () => stale = true;
            EditorSceneManager.sceneOpened += (scene, mode) => stale = true;
            EditorSceneManager.sceneClosed += scene => stale = true;
            EditorSceneManager.sceneSaved += Saved;
        }

        /// <summary>At once: a moment later the scene may be changed again, and what has been saved is not seen any more.</summary>
        static void Saved(Scene scene)
        {
            try { if (Ours()) foreach (var dir in Directory.GetDirectories(Folder)) if (Belongs(dir, scene)) Note(scene, dir, true); }
            catch (Exception ex) { why = ex.Message; }
        }

        static void Tick()
        {
            if (EditorApplication.timeSinceStartup < next) return;
            next = EditorApplication.timeSinceStartup + 2;
            try { if (Ours()) { why = ""; if (stale && !EditorApplication.isPlayingOrWillChangePlaymode) Notice(); if (Listens) Take(); else why = "приём из Студии выключен в меню"; Pulse(); } }
            catch (Exception ex) { why = ex.Message; }
        }

        /// <summary>The folder of exchange belongs to a project of the Studio: another project of this computer does not take what is not its own.</summary>
        static bool Ours()
        {
            var file = string.IsNullOrEmpty(Folder) ? "" : Path.Combine(Folder, "studio.json");
            if (file == "" || !File.Exists(file)) return false;
            var product = JsonUtility.FromJson<StudioDoc>(File.ReadAllText(file))?.product;
            return !string.IsNullOrEmpty(product) && (Path.GetFullPath(Application.dataPath).Replace('\\', '/') + "/").StartsWith(Path.GetFullPath(product).Replace('\\', '/').TrimEnd('/') + "/", StringComparison.OrdinalIgnoreCase);
        }

        static void NotForeign()
        {
            if (!string.IsNullOrEmpty(Folder) && File.Exists(Path.Combine(Folder, "studio.json")) && !Ours()) throw new InvalidOperationException("Папка обмена принадлежит другому проекту BuildBible: выберите свою в BuildBible → Мир → Папка обмена…");
        }

        /// <summary>A word for the Studio: the editor is open, what is in it and why a request waits.</summary>
        static void Pulse()
        {
            var scene = SceneManager.GetActiveScene();
            var now = $"{scene.path}|{why}";
            if (now == last && EditorApplication.timeSinceStartup < told) return;
            last = now; told = EditorApplication.timeSinceStartup + 8;
            var w = new Json();
            w.Open('{').Key("format").Str("buildbible.world-engine").Key("adapter").Num(Version).Key("at").Num((DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds, 0)
                .Key("project").Str(Project).Key("unity").Str(Application.unityVersion).Key("scene").Str(scene.name).Key("map").Str(MapId(scene)).Key("why").Str(why).Close('}');
            Write(Path.Combine(Folder, "engine.json"), w.ToString());
        }

        static void Take()
        {
            foreach (var dir in Directory.GetDirectories(Folder))
            {
                var file = RequestFile(dir);
                if (!File.Exists(file)) continue;
                var stamp = File.GetLastWriteTimeUtc(file);
                if (looked.TryGetValue(file, out var seen) && seen == stamp) continue;
                var doc = Read(file);
                var answer = Path.Combine(dir, "apply_report.json");
                var said = File.Exists(answer) ? JsonUtility.FromJson<ReportDoc>(File.ReadAllText(answer)) : null;
                if (doc.done || said?.request == doc.id || File.Exists(TakenFile(dir, doc.id))) { looked[file] = stamp; continue; }
                var home = doc.made ? said?.project : Said(Head(dir), "project");
                if (!string.IsNullOrEmpty(home) && !Same(home, Project) && Directory.Exists(home)) { looked[file] = stamp; continue; }   // another Unity of the same project has this map
                if (DateTimeOffset.UtcNow.ToUnixTimeSeconds() - doc.time > 86400) { why = "заявка старше суток: примените её из меню BuildBible → Мир или отправьте снова"; continue; }
                if (EditorApplication.isPlayingOrWillChangePlaymode) { why = "идёт Play Mode"; return; }
                if (EditorApplication.isCompiling || EditorApplication.isUpdating) { why = "редактор собирает скрипты"; return; }
                var scene = OpenOne(dir);
                if (!doc.made && !scene.IsValid()) { why = $"открыта сцена «{SceneManager.GetActiveScene().name}», а правки для сцены «{doc.map}»"; continue; }
                looked[file] = stamp;
                if (!Claim(dir, doc.id) || Read(file).id != doc.id) { looked.Remove(file); continue; }   // withdrawn or sent anew this very moment
                try { Debug.Log("[BuildBible] Из Студии: " + (doc.made ? BuildMade(doc) : Apply(scene, null, doc) + " Сцена не сохранена: посмотрите и сохраните.")); }
                catch (Later ex) { File.Delete(TakenFile(dir, doc.id)); looked.Remove(file); why = ex.Message; }   // nothing has been touched yet: it waits until it may
                catch (Exception ex)
                {   // it is not tried again and again over the scene of the person: the Studio is told
                    Debug.LogException(ex);
                    stale = true;
                    var w = new Json();
                    w.Open('{').Key("format").Str("buildbible.world-apply").Key("version").Num(1).Key("request").Str(doc.id).Key("project").Str(Project).Key("applied_at").Str(DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", Inv))
                        .Key("scene").Str(scene.IsValid() ? scene.path : "").Key("error").Str(ex.Message).Key("results").Open('[').Close(']').Close('}');
                    Write(answer, w.ToString());
                }
            }
        }

        /// <summary>A map made in BuildBible gets a scene of its own, beside the scenes that are open; they are not touched.</summary>
        static string BuildMade(EditsDoc doc)
        {
            var path = MadePath(doc.map);
            var scene = SceneManager.GetSceneByPath(path);
            var open = scene.IsValid() && scene.isLoaded;
            var active = SceneManager.GetActiveScene();
            if (!open)
            {
                if (Enumerable.Range(0, SceneManager.sceneCount).Select(SceneManager.GetSceneAt).Any(s => string.IsNullOrEmpty(s.path))) throw new Later("в редакторе открыта новая сцена без имени: сохраните её или закройте");
                Directory.CreateDirectory(MapsFolder);
                var had = File.Exists(path);
                scene = had ? EditorSceneManager.OpenScene(path, OpenSceneMode.Additive) : EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
                if (!had)
                {
                    var sun = new GameObject("Солнце", typeof(Light));
                    if (sun.scene != scene) SceneManager.MoveGameObjectToScene(sun, scene);
                    sun.transform.rotation = Quaternion.Euler(50, -30, 0);
                    var light = sun.GetComponent<Light>(); light.type = LightType.Directional; light.shadows = LightShadows.Soft;
                    if (!EditorSceneManager.SaveScene(scene, path)) throw new IOException("сцена не сохранилась: " + path);   // from here on it has a name, and the map is found by it
                }
            }
            SceneManager.SetActiveScene(scene);   // what is made is made in it, the scene of the person does not become changed
            try { return Apply(scene, null, doc, !open || !scene.isDirty) + $" Сцена: {path}."; }
            finally
            {
                if (active.IsValid() && active.isLoaded) SceneManager.SetActiveScene(active);
                if (!open) EditorSceneManager.CloseScene(scene, true);
            }
        }

        static GameObject Seek(string id)
        {
            if (string.IsNullOrEmpty(id) || !GlobalObjectId.TryParse(id, out var gid)) return null;
            var obj = GlobalObjectId.GlobalObjectIdentifierToObjectSlow(gid);
            if (obj is GameObject go) return go;
            return obj is Component part ? part.gameObject : null;
        }

        static GameObject Find(string id)
        {
            var go = Seek(id);
            if (go == null) throw new Exception("объект не найден в сцене (сцена изменилась после выгрузки?)");
            return go;
        }

        /// <summary>How low a thing comes, whatever its own origin is.</summary>
        static float Bottom(GameObject go)
        {
            var all = go.GetComponentsInChildren<Renderer>();
            return all.Length == 0 ? go.transform.position.y : all.Min(r => r.bounds.min.y);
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
            Physics.SyncTransforms();   // what was moved a moment ago is not in the way any more
            var hits = Physics.RaycastAll(new Vector3(x, 1000, z), Vector3.down, 2000, ~0, QueryTriggerInteraction.Ignore)
                .Where(h => (!within.IsValid() || h.collider.gameObject.scene == within) && (self == null || !h.collider.transform.IsChildOf(self.transform)) && !h.collider.transform.name.StartsWith(Mark))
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
