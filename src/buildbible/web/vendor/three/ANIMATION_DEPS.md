# Animation preview loader dependencies

Added for GLB/FBX animation review, 2026-09-27 (ADR-043).
Existing core: Three.js r169. New files are pinned to the same upstream tag:

- https://github.com/mrdoob/three.js/blob/r169/examples/jsm/loaders/FBXLoader.js
- https://github.com/mrdoob/three.js/blob/r169/examples/jsm/curves/NURBSCurve.js
- https://github.com/mrdoob/three.js/blob/r169/examples/jsm/curves/NURBSUtils.js
- https://github.com/mrdoob/three.js/blob/r169/examples/jsm/libs/fflate.module.js
- https://github.com/mrdoob/three.js/blob/r169/examples/jsm/controls/TransformControls.js (the animation bench, 2026-12-22)

Local adaptation: `from 'three'` becomes `from '../three.module.js'`.

FBXLoader.js also carries later fixes of the same project (2026-12-22), because r169 lost the keys of a turn whose
axes have different numbers of keys — a thigh with 15 keys on X and 2 on Y and Z hardly moved:

- https://github.com/mrdoob/three.js/pull/33323 (rotation keys), https://github.com/mrdoob/three.js/pull/33350 (morph
  deltas), https://github.com/mrdoob/three.js/pull/33327 (curve nodes without a model);
- our own: left-out keys of a shift or a scale are taken from the line between their neighbours, not held.

Three.js MIT notice: `THREE_LICENSE.txt`. fflate includes its MIT notice inline.
All files are local; no runtime CDN or external viewer service.
