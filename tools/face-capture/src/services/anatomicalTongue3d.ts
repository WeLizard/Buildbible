/**
 * Anatomically Sculpted, Spline-Deformed 5-DOF 3D Tongue for Three.js Studio Head
 *
 * Replaces primitive stacked spheres with a single continuous, seamless high-resolution
 * procedural mucosal mesh featuring:
 *  - Natural wide muscular root, curved dorsum, continuous median sulcus (central groove),
 *    softly beveled lateral borders, and a rounded anatomical apex (tip)
 *  - Procedural 512x512 mucosal albedo (root-to-tip vascular gradient + filiform papillae),
 *    papillae micro-bump map, and wetness roughness map (matte velvety dorsum -> glossy tip)
 *  - Zero-GC continuous spine-curve vertex deformation driven by 5-DOF OpenXR tongue weights
 *    (out, left, right, up, down) + jawDrop, with muscular hydrostat volume conservation
 */

import * as THREE from 'three';

export interface TonguePoseInput {
  jawDrop: number;
  out: number;
  left: number;
  right: number;
  up: number;
  down: number;
}

export interface AnatomicalTongueRig {
  root: THREE.Group;
  mesh: THREE.Mesh;
  material: THREE.MeshPhysicalMaterial;
  textures: THREE.Texture[];
  updatePose: (pose: TonguePoseInput, anchorPos: THREE.Vector3, baseScale: number, forceVisible: boolean) => void;
  dispose: () => void;
}

const SEG_U = 28; // Around cross-section
const SEG_V = 26; // Along length (root v=0 -> apex v=1)

function hash2(x: number, y: number): number {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453123;
  return s - Math.floor(s);
}

/**
 * Generates seamless procedural mucosal textures (Albedo sRGB, Papillae Bump Linear, Wetness Roughness Linear).
 * UV convention:
 *   u in [0..1]: radial angle around cross-section (u=0.25 is top dorsal center, u=0.75 is ventral center)
 *   v in [0..1]: 0 = pharyngeal root (back), 1 = apex tip (front)
 */
function createTongueMucosalTextures(maxAnisotropy: number): {
  albedoMap: THREE.CanvasTexture;
  bumpMap: THREE.CanvasTexture;
  roughnessMap: THREE.CanvasTexture;
} {
  const size = 256;

  const albedoCanvas = document.createElement('canvas');
  albedoCanvas.width = size;
  albedoCanvas.height = size;
  const aCtx = albedoCanvas.getContext('2d')!;
  const aImg = aCtx.createImageData(size, size);

  const bumpCanvas = document.createElement('canvas');
  bumpCanvas.width = size;
  bumpCanvas.height = size;
  const bCtx = bumpCanvas.getContext('2d')!;
  const bImg = bCtx.createImageData(size, size);

  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = size;
  roughCanvas.height = size;
  const rCtx = roughCanvas.getContext('2d')!;
  const rImg = rCtx.createImageData(size, size);

  for (let y = 0; y < size; y++) {
    const v = y / (size - 1); // 0 = root, 1 = tip
    for (let x = 0; x < size; x++) {
      const u = x / (size - 1);
      const theta = u * Math.PI * 2;
      const sinT = Math.sin(theta); // +1 = top dorsal center, -1 = bottom ventral center
      const cosT = Math.cos(theta); // ±1 = lateral margins

      const isDorsal = Math.max(0, sinT);
      const isVentral = Math.max(0, -sinT);

      // Central dorsal sulcus groove mask (peaks at top midline u=0.25 where cosT=0 & sinT=1)
      const sulcusMask =
        isDorsal *
        Math.exp(-(cosT * cosT) / 0.045) *
        Math.sin(Math.min(1, Math.max(0, (v - 0.08) / 0.82)) * Math.PI);

      // Multi-scale papillae micro-texture (strongest on mid-dorsum, fades cleanly at tip & underside)
      const nFine = hash2(x * 0.72, y * 0.72);
      const nMed = hash2(Math.floor(x * 0.28), Math.floor(y * 0.28));
      const nCoarse = hash2(Math.floor(x * 0.12), Math.floor(y * 0.12));
      const papillaStrength = isDorsal * (1.0 - v * 0.55) * (0.35 + 0.65 * Math.min(1, v * 3.0));
      const papillaBump = (nFine * 0.55 + nMed * 0.3 + nCoarse * 0.15) * papillaStrength;

      // Subtle fungiform dots (slightly redder tiny speckles near anterior dorsum)
      const isFungiform = nMed > 0.86 && isDorsal > 0.45 && v > 0.35 && v < 0.92 ? 1.0 : 0.0;

      // Base mucosal RGB (0..255)
      // Root is deeper crimson-rose; mid-dorsum has natural velvety soft pink coating;
      // lateral borders & tip are warm healthy vascular coral-pink; underside is slightly deeper rose-violet
      const rootDarken = 0.62 + 0.38 * Math.min(1, v * 2.2);
      let r = (188 + v * 28) * rootDarken;
      let g = (84 + v * 22) * rootDarken;
      let b = (98 + v * 20) * rootDarken;

      // Soft pale filiform mucosal coating on central dorsum
      const coat = Math.pow(isDorsal, 1.4) * (1.0 - v * 0.62) * (0.55 + 0.45 * nMed);
      r += coat * 28;
      g += coat * 34;
      b += coat * 32;

      // Richer rosy-red margins & apex tip
      const marginTip = Math.max(Math.abs(cosT) * 0.6, Math.pow(v, 2.2) * 0.85);
      r += marginTip * 18;
      g -= marginTip * 12;
      b -= marginTip * 8;

      // Underside subtle darker vascular shade
      r -= isVentral * 24;
      g -= isVentral * 22;
      b -= isVentral * 10;

      // Median sulcus subtle shadow darkening
      r *= 1.0 - sulcusMask * 0.26;
      g *= 1.0 - sulcusMask * 0.32;
      b *= 1.0 - sulcusMask * 0.28;

      // Fungiform papilla tiny reddish micro-dots
      if (isFungiform > 0) {
        r += 16;
        g -= 14;
        b -= 10;
      }

      // Fine organic brightness modulation
      const microVar = (papillaBump - 0.25) * 18;
      const p4 = (y * size + x) * 4;
      aImg.data[p4] = Math.max(0, Math.min(255, Math.round(r + microVar)));
      aImg.data[p4 + 1] = Math.max(0, Math.min(255, Math.round(g + microVar * 0.85)));
      aImg.data[p4 + 2] = Math.max(0, Math.min(255, Math.round(b + microVar * 0.85)));
      aImg.data[p4 + 3] = 255;

      // Bump height (0..255)
      const bumpVal = Math.max(
        0,
        Math.min(255, Math.round(128 + (papillaBump - 0.22) * 145 - sulcusMask * 85))
      );
      bImg.data[p4] = bumpVal;
      bImg.data[p4 + 1] = bumpVal;
      bImg.data[p4 + 2] = bumpVal;
      bImg.data[p4 + 3] = 255;

      // Roughness (velvety matte ~0.52 on coated dorsum -> wetter gloss ~0.24 on tip, margins & sulcus)
      const roughFloat = Math.max(
        0.18,
        Math.min(0.68, 0.30 + coat * 0.24 - Math.pow(v, 1.8) * 0.1 - sulcusMask * 0.08 + (nFine - 0.5) * 0.06)
      );
      const roughByte = Math.round(roughFloat * 255);
      rImg.data[p4] = roughByte;
      rImg.data[p4 + 1] = roughByte;
      rImg.data[p4 + 2] = roughByte;
      rImg.data[p4 + 3] = 255;
    }
  }

  aCtx.putImageData(aImg, 0, 0);
  bCtx.putImageData(bImg, 0, 0);
  rCtx.putImageData(rImg, 0, 0);

  const albedoMap = new THREE.CanvasTexture(albedoCanvas);
  albedoMap.colorSpace = THREE.SRGBColorSpace;
  albedoMap.wrapS = THREE.RepeatWrapping;
  albedoMap.wrapT = THREE.ClampToEdgeWrapping;
  albedoMap.anisotropy = maxAnisotropy;
  albedoMap.needsUpdate = true;

  const bumpMap = new THREE.CanvasTexture(bumpCanvas);
  bumpMap.colorSpace = THREE.NoColorSpace;
  bumpMap.wrapS = THREE.RepeatWrapping;
  bumpMap.wrapT = THREE.ClampToEdgeWrapping;
  bumpMap.anisotropy = maxAnisotropy;
  bumpMap.needsUpdate = true;

  const roughnessMap = new THREE.CanvasTexture(roughCanvas);
  roughnessMap.colorSpace = THREE.NoColorSpace;
  roughnessMap.wrapS = THREE.RepeatWrapping;
  roughnessMap.wrapT = THREE.ClampToEdgeWrapping;
  roughnessMap.anisotropy = maxAnisotropy;
  roughnessMap.needsUpdate = true;

  return { albedoMap, bumpMap, roughnessMap };
}

/**
 * Generates a single continuous closed anatomical tongue mesh in canonical units:
 *   Length along +Z: 0.0 (root) -> 1.0 (apex tip)
 *   Width along ±X: ~[-0.32 .. +0.32]
 *   Thickness along ±Y: ~[-0.12 .. +0.16]
 */
function buildSculptedTongueGeometry(): {
  geometry: THREE.BufferGeometry;
  restLocal: Float32Array; // [rx, ry, v] per vertex for fast zero-GC spine skinning
} {
  const cols = SEG_U + 1;
  const rows = SEG_V + 1;
  const vertCount = cols * rows;

  const positions = new Float32Array(vertCount * 3);
  const restLocal = new Float32Array(vertCount * 3); // stores [localX, localY, paramV]
  const uvs = new Float32Array(vertCount * 2);
  const indices: number[] = [];

  for (let iv = 0; iv <= SEG_V; iv++) {
    const v = iv / SEG_V; // 0 = root, 1 = tip

    // Closed anatomical cap envelope at root (v=0) and rounded apex tip (v=1)
    const rootTaper = v < 0.08 ? Math.sin((v / 0.08) * (Math.PI * 0.5)) : 1.0;
    const tipTaper =
      v > 0.62
        ? Math.pow(Math.max(0, 1.0 - Math.pow((v - 0.62) / 0.38, 2.05)), 0.56)
        : 1.0;

    // Anatomical width profile (broad posterior base, slight gentle taper along blade, rounded tip)
    const halfWidth = (0.315 - v * 0.065) * rootTaper * tipTaper;

    // Anatomical thickness profile (thick muscular dorsum at back, thinner flexible blade & apex)
    const dorsalHeight = (0.165 - v * 0.078) * rootTaper * Math.pow(tipTaper, 0.72);
    const ventralDepth = (0.115 - v * 0.058) * rootTaper * Math.pow(tipTaper, 0.78);

    // Subtle natural dorsal arch along rest length (slightly domed mid-dorsum)
    const restCenterY = Math.sin(v * Math.PI) * 0.025 - Math.pow(v, 2.0) * 0.02;

    for (let iu = 0; iu <= SEG_U; iu++) {
      const u = iu / SEG_U;
      const theta = u * Math.PI * 2;
      const cosT = Math.cos(theta);
      const sinT = Math.sin(theta);

      // Softly squared-oval cross-section (slightly fuller fleshy lateral borders)
      const signX = cosT >= 0 ? 1 : -1;
      const shapedX = signX * Math.pow(Math.abs(cosT), 0.9);
      let x = shapedX * halfWidth;

      let y = 0;
      if (sinT >= 0) {
        // Dorsal (upper) surface with continuous median sulcus (central groove)
        const dome = Math.pow(sinT, 0.85);
        y = dome * dorsalHeight;

        const sulcusProfile = Math.sin(Math.min(1, Math.max(0, (v - 0.06) / 0.84)) * Math.PI);
        const sulcusGroove = Math.exp(-(cosT * cosT) / 0.07) * sulcusProfile * 0.036;
        y -= sulcusGroove * sinT;
      } else {
        // Ventral (underside) surface — slightly flatter with subtle medial frenulum ridge near base
        const under = Math.pow(-sinT, 0.92);
        y = -under * ventralDepth;
        if (v > 0.15 && v < 0.72) {
          const frenulum = Math.exp(-(cosT * cosT) / 0.05) * Math.sin(((v - 0.15) / 0.57) * Math.PI) * 0.015;
          y -= frenulum * (-sinT);
        }
      }

      y += restCenterY;

      // Push root & tip endcaps slightly along Z for smooth organic rounding
      const z = v;

      const vi = iv * cols + iu;
      positions[vi * 3] = x;
      positions[vi * 3 + 1] = y;
      positions[vi * 3 + 2] = z;

      restLocal[vi * 3] = x;
      restLocal[vi * 3 + 1] = y;
      restLocal[vi * 3 + 2] = v;

      uvs[vi * 2] = u;
      uvs[vi * 2 + 1] = v;
    }
  }

  for (let iv = 0; iv < SEG_V; iv++) {
    for (let iu = 0; iu < SEG_U; iu++) {
      const a = iv * cols + iu;
      const b = (iv + 1) * cols + iu;
      const c = (iv + 1) * cols + (iu + 1);
      const d = iv * cols + (iu + 1);
      // Outward-facing winding
      indices.push(a, d, b);
      indices.push(b, d, c);
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return { geometry, restLocal };
}

/**
 * Builds the complete articulated anatomical 3D tongue rig ready to mount inside facecap.glb.
 */
export function createAnatomicalTongueRig(maxAnisotropy: number = 4): AnatomicalTongueRig {
  const { albedoMap, bumpMap, roughnessMap } = createTongueMucosalTextures(maxAnisotropy);
  const { geometry, restLocal } = buildSculptedTongueGeometry();

  const material = new THREE.MeshPhysicalMaterial({
    color: '#ffffff',
    map: albedoMap,
    bumpMap,
    bumpScale: 0.008,
    roughnessMap,
    roughness: 1.0, // Driven per-pixel by roughnessMap (0.18..0.68)
    metalness: 0.0,
    clearcoat: 0.58,
    clearcoatRoughness: 0.24,
    sheen: 0.42,
    sheenColor: new THREE.Color('#fda4af'),
    sheenRoughness: 0.55,
    emissive: new THREE.Color('#3b0c18'),
    emissiveIntensity: 0.16,
    envMapIntensity: 0.65,
  });

  const mesh = new THREE.Mesh(geometry, material);
  mesh.frustumCulled = false;

  const root = new THREE.Group();
  root.add(mesh);

  // Pre-allocated spline state for zero-GC updates
  const spineX = new Float32Array(SEG_V + 1);
  const spineY = new Float32Array(SEG_V + 1);
  const spineZ = new Float32Array(SEG_V + 1);
  const tangX = new Float32Array(SEG_V + 1);
  const tangY = new Float32Array(SEG_V + 1);
  const tangZ = new Float32Array(SEG_V + 1);

  const smoothState = { jawDrop: 0, out: 0, left: 0, right: 0, up: 0, down: 0 };
  let lastDeformHash = -999;

  const updatePose = (
    pose: TonguePoseInput,
    anchorPos: THREE.Vector3,
    baseScale: number,
    forceVisible: boolean
  ) => {
    // Smooth organic muscular damping
    const a = 0.28;
    smoothState.jawDrop += (pose.jawDrop - smoothState.jawDrop) * a;
    smoothState.out += (pose.out - smoothState.out) * a;
    smoothState.left += (pose.left - smoothState.left) * a;
    smoothState.right += (pose.right - smoothState.right) * a;
    smoothState.up += (pose.up - smoothState.up) * a;
    smoothState.down += (pose.down - smoothState.down) * a;

    const { jawDrop, out, left, right, up, down } = smoothState;

    // Hide cleanly behind sealed lips/teeth unless active or X-Ray mode is on
    const tongueVisible =
      forceVisible ||
      out > 0.045 ||
      jawDrop > 0.14 ||
      left > 0.06 ||
      right > 0.06 ||
      up > 0.06 ||
      down > 0.06;

    root.visible = tongueVisible;
    if (!tongueVisible) return;

    // Anchor tongue root deep inside the lower jaw / floor of mouth, gliding forward on extension
    const lengthScale = baseScale * (0.95 + out * 0.42);
    const widthScale = baseScale * (1.0 - out * 0.12); // Muscular hydrostat: elongating narrows slightly!
    const thickScale = baseScale * (1.0 - out * 0.08);

    root.position.set(
      anchorPos.x,
      anchorPos.y - jawDrop * baseScale * 0.26 - down * baseScale * 0.04 + up * baseScale * 0.04,
      anchorPos.z - baseScale * 0.44 + out * baseScale * 0.48
    );

    // Skip vertex rebuild if pose hasn't changed measurably
    const poseHash =
      Math.round(jawDrop * 200) * 1.1 +
      Math.round(out * 300) * 3.7 +
      Math.round((left - right) * 300) * 7.3 +
      Math.round((up - down) * 300) * 13.1 +
      Math.round(baseScale * 1000) * 17.9;
    if (Math.abs(poseHash - lastDeformHash) < 0.001) return;
    lastDeformHash = poseHash;

    // 1. Evaluate smooth anatomical centerline spine along v in [0..1]
    // Lateral bend: +X = subject's left on screen right (matching avatar mirror/head coordinate frame)
    const latCtrl = (left - right) * 0.62;
    // Vertical bend: natural slight downward drape over lower lip when extended, modulated by up/down
    const naturalDrape = -out * 0.26 - jawDrop * 0.14;
    const vertCtrl = naturalDrape + up * 0.68 - down * 0.56;

    for (let iv = 0; iv <= SEG_V; iv++) {
      const v = iv / SEG_V;
      // Progressive curvature: root stays anchored, mid-body & apex bend smoothly!
      const bend = Math.pow(v, 1.72);
      const tipCurl = Math.pow(Math.max(0, (v - 0.35) / 0.65), 1.9);

      const sx = (latCtrl * bend + latCtrl * 0.18 * tipCurl) * lengthScale;
      // Slight dorsal arch near root/mid + smooth vertical sweep toward tip
      const sy = (Math.sin(v * Math.PI) * 0.06 * (1 - out * 0.35) + vertCtrl * bend + (up * 0.22 - down * 0.18) * tipCurl) * lengthScale;
      // Preserve approximate arc length when bending sharply so the tongue doesn't stretch unnaturally
      const bendShrink = 1.0 - Math.min(0.24, (latCtrl * latCtrl + vertCtrl * vertCtrl) * 0.18 * bend);
      const sz = v * lengthScale * bendShrink;

      spineX[iv] = sx;
      spineY[iv] = sy;
      spineZ[iv] = sz;
    }

    // 2. Compute smooth unit tangents along the spine
    for (let iv = 0; iv <= SEG_V; iv++) {
      const i0 = Math.max(0, iv - 1);
      const i1 = Math.min(SEG_V, iv + 1);
      const dx = spineX[i1] - spineX[i0];
      const dy = spineY[i1] - spineY[i0];
      const dz = spineZ[i1] - spineZ[i0];
      const inv = 1.0 / (Math.hypot(dx, dy, dz) || 1e-6);
      tangX[iv] = dx * inv;
      tangY[iv] = dy * inv;
      tangZ[iv] = dz * inv;
    }

    // 3. Skin every vertex around its spine cross-section frame (parallel transport / stable Frenet frame)
    const posAttr = geometry.attributes.position as THREE.BufferAttribute;
    const arr = posAttr.array as Float32Array;
    const cols = SEG_U + 1;

    for (let iv = 0; iv <= SEG_V; iv++) {
      const v = iv / SEG_V;
      const sx = spineX[iv];
      const sy = spineY[iv];
      const sz = spineZ[iv];

      const tx = tangX[iv];
      const ty = tangY[iv];
      const tz = tangZ[iv];

      // Construct orthonormal Right (rx, ry, rz) and Up (ux, uy, uz) vectors from tangent + world up (0,1,0)
      // Right = normalize(Up_world x Tangent) -> Wait: for +Z tangent, +X right is (0,1,0) x (0,0,1) = (1,0,0)!
      let rx = tz;
      let ry = 0;
      let rz = -tx;
      const rLen = Math.hypot(rx, ry, rz) || 1e-6;
      rx /= rLen;
      rz /= rLen;

      // Up = Tangent x Right -> for (0,0,1) x (1,0,0) = (0,1,0)!
      const ux = ty * rz - tz * ry;
      const uy = tz * rx - tx * rz;
      const uz = tx * ry - ty * rx;

      // Subtle muscular cupping / lateral roll when curving sideways or extending
      const cupStrength = out * 0.045 * Math.sin(v * Math.PI);

      for (let iu = 0; iu <= SEG_U; iu++) {
        const vi = iv * cols + iu;
        const lx = restLocal[vi * 3] * widthScale;
        const lyBase = restLocal[vi * 3 + 1] * thickScale;
        // Slight upward curl of lateral borders when tongue protrudes (organic "U" trough)
        const ly = lyBase + (lx * lx) * cupStrength * 14.0;

        arr[vi * 3] = sx + rx * lx + ux * ly;
        arr[vi * 3 + 1] = sy + ry * lx + uy * ly;
        arr[vi * 3 + 2] = sz + rz * lx + uz * ly;
      }
    }

    posAttr.needsUpdate = true;
    geometry.computeVertexNormals();
  };

  const dispose = () => {
    geometry.dispose();
    material.dispose();
    albedoMap.dispose();
    bumpMap.dispose();
    roughnessMap.dispose();
  };

  return {
    root,
    mesh,
    material,
    textures: [albedoMap, bumpMap, roughnessMap],
    updatePose,
    dispose,
  };
}
