using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using Object = UnityEngine.Object;

namespace BuildBible.Effects.Editor
{
    /// <summary>
    /// Frames of an effect as it is drawn by this engine, to be laid beside those of the Studio (tests/effects_unity/frames.py writes ``shots.json``
    /// and compares). A place of its own is made for it, the open scene is not touched.
    /// </summary>
    public static class EffectShots
    {
        /// <summary>``make`` puts the effect under the given object, its middle where the object is, and says how to show a second of it; ``units`` — how large one unit of the stage is.</summary>
        public static int Take(string name, string shots, string to, float units, Func<Transform, Action<double>> make)
        {
            var told = (Dictionary<string, object>)EffectReader.Json(File.ReadAllText(shots)); int size = (int)EffectReader.Number(told, "size", 640), made = 0; float high = (float)EffectReader.Number(told, "high", 9) * units; ColorUtility.TryParseHtmlString(EffectReader.Text(told, "ground", "#2b323c"), out var ground); Directory.CreateDirectory(to);
            var scene = EditorSceneManager.NewPreviewScene(); var target = new RenderTexture(size, size, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB) { antiAliasing = 1 }; var image = new Texture2D(size, size, TextureFormat.RGB24, false); var old = RenderTexture.active;
            try
            {
                var root = new GameObject(name); Put(root, scene); var show = make(root.transform);
                var eye = new GameObject("Eye"); Put(eye, scene); var camera = eye.AddComponent<Camera>(); camera.enabled = false; camera.scene = scene; camera.orthographic = true; camera.orthographicSize = high / 2; camera.nearClipPlane = .01f; camera.farClipPlane = 100 * units; camera.clearFlags = CameraClearFlags.SolidColor; camera.backgroundColor = ground; camera.allowHDR = true;
                var more = eye.AddComponent<UniversalAdditionalCameraData>(); more.renderPostProcessing = false; more.renderShadows = false; more.antialiasing = AntialiasingMode.None;
                foreach (var one in (List<object>)told["effects"])
                {
                    var effect = (Dictionary<string, object>)one; if (EffectReader.Text(effect, "name", "") != name) continue;
                    foreach (var v in (List<object>)told["views"])
                    {
                        var view = (Dictionary<string, object>)v; var from = (List<object>)view["from"]; var at = new Vector3((float)(double)from[0], (float)(double)from[1], -(float)(double)from[2]); var middle = new Vector3(0, (float)EffectReader.Number(told, "middle", 0) * units); eye.transform.position = middle + at.normalized * (50 * units); eye.transform.LookAt(middle);
                        foreach (var t in (List<object>)effect["at"])
                        {
                            show((double)t); RenderPipeline.SubmitRenderRequest(camera, new UniversalRenderPipeline.SingleCameraRequest { destination = target });
                            RenderTexture.active = target; image.ReadPixels(new Rect(0, 0, size, size), 0, 0); image.Apply(); File.WriteAllBytes(Path.Combine(to, name + "_" + EffectReader.Text(view, "name", "") + "_" + ((double)t).ToString("0.000", CultureInfo.InvariantCulture) + ".png"), image.EncodeToPNG()); made++;
                        }
                    }
                }
                return made;
            }
            finally { RenderTexture.active = old; EditorSceneManager.ClosePreviewScene(scene); Object.DestroyImmediate(image); target.Release(); Object.DestroyImmediate(target); }
        }
        private static void Put(GameObject one, UnityEngine.SceneManagement.Scene scene) => UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(one, scene);

        /// <summary>The same for the particles alone, without the player of a game.</summary>
        public static int Take(EffectAsset asset, string shots, string to) => Take(asset.name.Replace(".clouds", ""), shots, to, 1, root => { var view = root.gameObject.AddComponent<EffectView>(); view.Take(asset); return t => view.Show(t); });
    }
}
