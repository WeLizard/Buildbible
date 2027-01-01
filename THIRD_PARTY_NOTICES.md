# Third-party notices

BuildBible itself is licensed under the AGPL-3.0-or-later ([LICENSE](LICENSE)); commercial licenses —
[COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md). The following third-party code is included in this repository
and remains under its own license.

## Bundled in the Studio (`src/buildbible/web/vendor/`)

| Component | Version | License | Notice |
|---|---|---|---|
| three.js (core, OrbitControls, GLTFLoader, FBXLoader, NURBS curves) | r169 | MIT | `src/buildbible/web/vendor/three/THREE_LICENSE.txt`; provenance in `ANIMATION_DEPS.md` |
| fflate (from the three.js r169 examples) | as in three.js r169 | MIT | inline header in `vendor/three/libs/fflate.module.js` |
| marked | 15.0.12 | MIT | inline header in `vendor/marked.min.js` |
| [Mermaid](https://github.com/mermaid-js/mermaid) | 10.9.1 | MIT | `src/buildbible/web/vendor/MERMAID_LICENSE.txt`; the file is the official `dist/mermaid.min.js`, unchanged |
| [SnapDOM](https://github.com/zumerlab/snapdom) | 3.10.2 | MIT | `src/buildbible/web/vendor/SNAPDOM_LICENSE.txt`; `vendor/snapdom.js` is the official `dist/snapdom.mjs`, unchanged but for the name |

## Bundled in the editors and tools (`src/buildbible/extensions/`)

| Component | License | Where and notice |
|---|---|---|
| [xatlas](https://github.com/jpcy/xatlas) with parts of thekla_atlas and Fast-BVH | MIT | `editor_studio/unwrapper/`, text in `LICENSE` beside the code; `xatlas_cli.exe` is built from these sources |
| TileForge | MIT, by the author of BuildBible | `tileforge/LICENSE` |
| [Gait Motion](https://github.com/na-bey/gait-motion): the tables of hip, knee and foot angles of a walk and a run | MIT | `motion_studio/gait.py`, text in `gait.LICENSE.txt` beside it |
| React, React DOM, Lucide, Motion | MIT, ISC, MIT | `face_capture/ui/assets/`, `texture_workbench/ui/forge/assets/` (built from `tools/face-capture`, `tools/pbr-forge`) |
| three.js, React Three Fiber | MIT | the same two builds |
| ComfyUI workflows by [PixelArtistry](https://pixel-artistry.com): [Watertight Meshes](https://github.com/pixelartistry/PixelArtistry-Watertight-Meshes), [UltraTex](https://github.com/pixelartistry/PixelArtistry-UltraTex); based on the [templates](https://github.com/Comfy-Org/workflow_templates) of Comfy Org | MIT | `comfy_workflow/pack/schemes/`, text in `LICENSE.txt`; the files are as published, commits and sha256 in `sources.json`. The extensions and models they use are not included |
| MediaPipe Tasks Vision, LiteRT | Apache-2.0 | `face_capture/ui/assets/`; the wasm files and the models are downloaded by the user from their authors |
| [TinyASR](https://github.com/dkaraush/tinyasr) by dkaraush: the WebAssembly build `tinyasr.wasm`, the speech model `en-ru-uk.tzf` and the paragraph model `tinypar.tpar`; [Silero VAD](https://github.com/snakers4/silero-vad) from the same repository | Apache-2.0 (TinyASR with its models, trained on YODAS v3 of ESPnet, CC BY 3.0); MIT (Silero VAD) | Not included. The owner downloads them with the button of «Речь в текст» from the commit named in `media_workbench/pack/engines/speech-tinyasr.json`, each file checked by its git hash; the text of the license (`LICENSE`) is downloaded beside them |

The figures in `motion_studio/ui/figures/` (a man, a woman, animals, a wyvern) were made by the author of BuildBible in
Tripo for this program. They come with it under the license of BuildBible.

The sample project in `samples/lighthouse/` holds nothing of others and comes under the same license. Its heroes are those
figures; the island, the tower and the objects were built by scripts with three.js; the textures were made in TileForge; the
sounds and the melody were computed by a script, with no recordings; the pictures and films were rendered from these models.

The signs of the tools (`web/tools/`), the pictures of future tools (`web/stubs/`), the sheets of sprites of the common set of effects
(`catalog/effects/pictures/`) and the card of the project were drawn for BuildBible with image generation models. The pictures of screens in `docs/images/` show BuildBible itself.

## Python dependencies (installed, not bundled)

Installed from PyPI under their own licenses: FastAPI (MIT), Uvicorn (BSD-3-Clause), Pydantic (MIT),
websockets (BSD-3-Clause), Requests (Apache-2.0), MCP Python SDK (MIT), qrcode (BSD), http-ece (MIT),
py-vapid (MPL-2.0), tomli (MIT); optional Pillow (MIT-CMU / HPND), wasmtime (Apache-2.0 with the LLVM exception; it runs TinyASR);
test tools such as pytest (MIT) and httpx (BSD-3-Clause) listed in `pyproject.toml`.

## Inside the Windows installer

The installer carries its own Python and the packages of `installer/requirements.lock`, all unchanged. Each keeps its license
text on the disk after the installation: `python/LICENSE.txt` and `python/Lib/site-packages/<package>.dist-info`.

| License | What |
|---|---|
| PSF-2.0 | Python 3.12 in the build of [python-build-standalone](https://github.com/astral-sh/python-build-standalone) (its libraries under their own licenses, listed in the same file), pywin32, typing_extensions |
| MIT / MIT-0 | annotated-doc, annotated-types, anyio, attrs, cffi, charset-normalizer, FastAPI, h11, http-ece, httptools, jsonschema, jsonschema-specifications, MCP Python SDK, pip, Pydantic, pydantic-core, PyJWT, pypng, PyYAML, referencing, rpds-py, truststore, typing-inspection, urllib3, watchfiles |
| BSD (2 or 3 clauses) | click, colorama, httpcore, httpcore2, httpx, httpx2, idna, ImageIO, lazy-loader, networkx, NumPy, pycparser, python-dotenv, qrcode, scikit-image, SciPy, sse-starlette, Starlette, tifffile, Uvicorn, websockets |
| Apache-2.0 | cryptography (or BSD-3-Clause), OpenCV (opencv-python-headless, with its own list of libraries), opentelemetry-api, packaging (or BSD-2-Clause), python-multipart, Requests |
| MPL-2.0 | certifi, py-vapid (sources: their pages on PyPI) |
| MIT-CMU | Pillow |
| GPL-3.0 | [FFmpeg](https://ffmpeg.org/) 9.1 (`ffmpeg.exe`, `ffprobe.exe`) in the "essentials" build of [gyan.dev](https://www.gyan.dev/ffmpeg/builds/), unchanged, in `app/programs/ffmpeg` with its license. BuildBible starts it as a separate program. Its source: [FFmpeg 9.1](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz); the libraries inside and their versions are listed in `README.txt` beside it and on the [page of the build](https://github.com/GyanD/codexffmpeg/releases/tag/9.1) |

The installer itself is built with [Inno Setup](https://jrsoftware.org/isinfo.php) (Inno Setup License).

## Programs, models and services BuildBible connects to

They are **not part of BuildBible** and are not distributed with it. BuildBible only suggests them. The catalog
(`catalog/starter.json`, in readable form — [docs/PROGRAMS.md](docs/PROGRAMS.md)) lists each candidate with its source,
pinned version and license. Users decide what to install, accept its license themselves and answer for the way they use it.
All names and trademarks belong to their owners; mentioning them does not mean that they endorse BuildBible. Results made with third-party models record the model and its license in the job receipt.

## Code taken from other projects

| Where | From | License | What was taken and changed |
|---|---|---|---|
| `src/buildbible/extensions/motion_studio/ui/bench/draft.mjs` | [prompt2rig](https://github.com/blendi-remade/prompt2rig) at `fe3d3ee`, `public/retarget.js`. Copyright 2026 blendi-remade | Apache-2.0, text in `draft.LICENSE.txt` beside the file | How the points of a body become turns of bones. Written anew for any skeleton, with own hinges, hands, the floor and the depth from a second view |

When code from another project is added (for example MIT-licensed parts of other open-source tools), its license
and copyright notice are added to this file and kept next to the code.

## UV and PBR editor

The painting viewport uses the Studio three.js r169 runtime and the matching GLTFExporter.
See [PBR Forge notices](tools/pbr-forge/NOTICE.txt) for the included React, React Three Fiber,
three.js, Lucide and supporting packages.

## Live face capture

See [Face capture notices](tools/face-capture/NOTICE.txt) for the included React, Motion, Lucide, three.js,
MediaPipe Tasks Vision and LiteRT. Both files are made by `node tools/notices.mjs <folder>`.
