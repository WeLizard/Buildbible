import * as THREE from 'three';
import type { BuiltinModelId, MeshBundle, MeshPartData } from '../types/studio';
import { computeTopologyHash } from './uvValidator';
import { packChartsIntoAtlas, unwrapMeshBundle } from './uvUnwrapper';

interface RawPartSpec {
  id: string;
  name: string;
  geometry: THREE.BufferGeometry;
  defaultColor: string;
  defaultRoughness: number;
  defaultMetalness: number;
  defaultEmission?: string;
}

function toIndexedPart(spec: RawPartSpec, partIndex: number): MeshPartData {
  let geo = spec.geometry.clone();
  if (!geo.index) {
    const count = geo.attributes.position.count;
    const indices = new Uint32Array(count);
    for (let i = 0; i < count; i++) indices[i] = i;
    geo.setIndex(new THREE.BufferAttribute(indices, 1));
  }
  geo.computeVertexNormals();

  const posAttr = geo.attributes.position;
  const nrmAttr = geo.attributes.normal;
  let uvAttr = geo.attributes.uv;

  const vCount = posAttr.count;
  const positions = new Float32Array(vCount * 3);
  const normals = new Float32Array(vCount * 3);
  const uvs = new Float32Array(vCount * 2);

  for (let i = 0; i < vCount; i++) {
    positions[i * 3] = posAttr.getX(i);
    positions[i * 3 + 1] = posAttr.getY(i);
    positions[i * 3 + 2] = posAttr.getZ(i);

    normals[i * 3] = nrmAttr.getX(i);
    normals[i * 3 + 1] = nrmAttr.getY(i);
    normals[i * 3 + 2] = nrmAttr.getZ(i);

    if (uvAttr) {
      uvs[i * 2] = uvAttr.getX(i);
      uvs[i * 2 + 1] = uvAttr.getY(i);
    } else {
      uvs[i * 2] = (positions[i * 3] + 1) * 0.5;
      uvs[i * 2 + 1] = (positions[i * 3 + 1] + 1) * 0.5;
    }
  }

  const idxAttr = geo.index!;
  const indices = new Uint32Array(idxAttr.count);
  for (let i = 0; i < idxAttr.count; i++) {
    indices[i] = idxAttr.getX(i);
  }

  geo.dispose();

  return {
    id: spec.id,
    name: spec.name,
    partIndex,
    positions,
    normals,
    uvs,
    originalUvs: new Float32Array(uvs),
    indices,
    defaultColor: spec.defaultColor,
    defaultRoughness: spec.defaultRoughness,
    defaultMetalness: spec.defaultMetalness,
    defaultEmission: spec.defaultEmission,
  };
}

function finalizeBundle(
  id: string,
  name: string,
  source: 'procedural' | 'uploaded',
  rawParts: RawPartSpec[],
  packIntoSingleAtlas = true,
): MeshBundle {
  const parts = rawParts.map((spec, i) => toIndexedPart(spec, i));

  // Normalize scale to ~1.6m max dimension and ground bottom-center at y = 0
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  for (const part of parts) {
    const p = part.positions;
    for (let i = 0; i < p.length; i += 3) {
      if (p[i] < minX) minX = p[i];
      if (p[i] > maxX) maxX = p[i];
      if (p[i + 1] < minY) minY = p[i + 1];
      if (p[i + 1] > maxY) maxY = p[i + 1];
      if (p[i + 2] < minZ) minZ = p[i + 2];
      if (p[i + 2] > maxZ) maxZ = p[i + 2];
    }
  }

  const cx = (minX + maxX) * 0.5;
  const cz = (minZ + maxZ) * 0.5;
  const maxDim = Math.max(1e-4, maxX - minX, maxY - minY, maxZ - minZ);
  const scale = 1.65 / maxDim;

  for (const part of parts) {
    const p = part.positions;
    for (let i = 0; i < p.length; i += 3) {
      p[i] = (p[i] - cx) * scale;
      p[i + 1] = (p[i + 1] - minY) * scale;
      p[i + 2] = (p[i + 2] - cz) * scale;
    }
  }

  const bMin: [number, number, number] = [
    (minX - cx) * scale,
    0,
    (minZ - cz) * scale,
  ];
  const bMax: [number, number, number] = [
    (maxX - cx) * scale,
    (maxY - minY) * scale,
    (maxZ - cz) * scale,
  ];

  let totalVertices = 0;
  let totalTriangles = 0;
  for (const p of parts) {
    totalVertices += p.positions.length / 3;
    totalTriangles += p.indices.length / 3;
  }

  let bundle: MeshBundle = {
    id,
    name,
    source,
    parts,
    totalVertices,
    totalTriangles,
    boundsMin: bMin,
    boundsMax: bMax,
    topologyHash: computeTopologyHash(parts),
  };

  if (packIntoSingleAtlas) {
    bundle = unwrapMeshBundle(bundle, {
      method: 'smart-angle',
      angleLimitDeg: 50,
      islandPaddingPx: 8,
      islandMarginPx: 8,
      paddingAtlasRes: 1024,
      lockOrientation: true,
      normalizeTexelDensity: true,
      canonicalMode: false,
    });
    for (const p of bundle.parts) {
      p.originalUvs = new Float32Array(p.uvs);
    }
    bundle = {
      ...bundle,
      originalPartsSnapshot: undefined,
      topologyHash: computeTopologyHash(bundle.parts),
    };
  }

  void packChartsIntoAtlas;
  return bundle;
}

/**
 * Hero Asset 1: Street Tech High-Top Sneaker (10 distinct sculpted parts, inspired by
 * a high-top design with beveled cross-straps,
 * concave tongue channel, midsole, outsole tread, toe cap, heel counter & metallic lace buckles).
 */
function buildStreetSneakerParts(): RawPartSpec[] {
  const parts: RawPartSpec[] = [];

  // 1. Sculpted Outsole Profile (ExtrudeGeometry with bevel)
  const soleShape = new THREE.Shape();
  soleShape.moveTo(-0.42, -0.92);
  soleShape.bezierCurveTo(-0.52, -0.4, -0.54, 0.35, -0.38, 0.88);
  soleShape.bezierCurveTo(-0.22, 1.08, 0.22, 1.08, 0.38, 0.88);
  soleShape.bezierCurveTo(0.54, 0.35, 0.52, -0.4, 0.42, -0.92);
  soleShape.bezierCurveTo(0.28, -1.06, -0.28, -1.06, -0.42, -0.92);

  const outsoleGeo = new THREE.ExtrudeGeometry(soleShape, {
    depth: 0.08,
    bevelEnabled: true,
    bevelThickness: 0.02,
    bevelSize: 0.02,
    bevelSegments: 2,
    curveSegments: 16,
  });
  outsoleGeo.rotateX(Math.PI / 2);
  outsoleGeo.translate(0, 0.1, 0);
  parts.push({
    id: 'outsole',
    name: 'Rubber Outsole',
    geometry: outsoleGeo,
    defaultColor: '#252830',
    defaultRoughness: 0.84,
    defaultMetalness: 0.02,
  });

  // 2. Sculpted Chunky Midsole
  const midsoleGeo = new THREE.ExtrudeGeometry(soleShape, {
    depth: 0.17,
    bevelEnabled: true,
    bevelThickness: 0.035,
    bevelSize: 0.03,
    bevelSegments: 3,
    curveSegments: 16,
  });
  midsoleGeo.rotateX(Math.PI / 2);
  midsoleGeo.scale(0.97, 1, 0.98);
  midsoleGeo.translate(0, 0.29, 0);
  parts.push({
    id: 'midsole',
    name: 'EVA Midsole',
    geometry: midsoleGeo,
    defaultColor: '#E4E7EC',
    defaultRoughness: 0.68,
    defaultMetalness: 0.0,
  });

  // 3. Reinforced Toe Cap (Sculpted Hemisphere Dome)
  const toeGeo = new THREE.SphereGeometry(0.42, 22, 14, 0, Math.PI * 2, 0, Math.PI * 0.52);
  toeGeo.scale(0.95, 0.72, 1.25);
  toeGeo.translate(0, 0.25, 0.5);
  parts.push({
    id: 'toe-cap',
    name: 'Toe Cap Shield',
    geometry: toeGeo,
    defaultColor: '#D9DCE2',
    defaultRoughness: 0.46,
    defaultMetalness: 0.05,
  });

  // 4. Main Vamp & Quarter Upper Shell
  const upperShape = new THREE.Shape();
  upperShape.moveTo(-0.38, -0.82);
  upperShape.bezierCurveTo(-0.46, -0.3, -0.45, 0.28, -0.34, 0.68);
  upperShape.lineTo(0.34, 0.68);
  upperShape.bezierCurveTo(0.45, 0.28, 0.46, -0.3, 0.38, -0.82);
  upperShape.bezierCurveTo(0.24, -0.94, -0.24, -0.94, -0.38, -0.82);
  const upperGeo = new THREE.ExtrudeGeometry(upperShape, {
    depth: 0.42,
    bevelEnabled: true,
    bevelThickness: 0.05,
    bevelSize: 0.04,
    bevelSegments: 3,
    curveSegments: 14,
  });
  upperGeo.rotateX(Math.PI / 2);
  upperGeo.translate(0, 0.74, -0.04);
  parts.push({
    id: 'upper-shell',
    name: 'Quarter Upper Leather',
    geometry: upperGeo,
    defaultColor: '#2A2E38',
    defaultRoughness: 0.54,
    defaultMetalness: 0.04,
  });

  // 5. Recessed Dark Padded Tongue (creates concave groove behind straps!)
  const tongueGeo = new THREE.BoxGeometry(0.46, 0.62, 0.22, 6, 8, 3);
  const tPos = tongueGeo.attributes.position;
  for (let i = 0; i < tPos.count; i++) {
    const x = tPos.getX(i);
    const y = tPos.getY(i);
    const z = tPos.getZ(i);
    const arch = Math.cos((x / 0.25) * 1.1) * 0.06;
    const lean = (y + 0.31) * 0.32;
    tPos.setXYZ(i, x, y + 0.78, z + 0.14 - lean + arch);
  }
  tongueGeo.computeVertexNormals();
  parts.push({
    id: 'tongue',
    name: 'Inner Mesh Tongue',
    geometry: tongueGeo,
    defaultColor: '#1B1E26',
    defaultRoughness: 0.82,
    defaultMetalness: 0.0,
  });

  // 6. High-Top Ankle Collar (LatheGeometry sculpted cuff)
  const collarPts = [
    new THREE.Vector2(0.32, 0.65),
    new THREE.Vector2(0.38, 0.72),
    new THREE.Vector2(0.36, 1.06),
    new THREE.Vector2(0.30, 1.12),
    new THREE.Vector2(0.24, 1.04),
    new THREE.Vector2(0.24, 0.68),
  ];
  const collarGeo = new THREE.LatheGeometry(collarPts, 24);
  collarGeo.scale(1.04, 1.0, 1.18);
  collarGeo.translate(0, 0.0, -0.44);
  parts.push({
    id: 'ankle-collar',
    name: 'Padded Ankle Collar',
    geometry: collarGeo,
    defaultColor: '#343946',
    defaultRoughness: 0.66,
    defaultMetalness: 0.02,
  });

  // 7. Armored Heel Counter Stabilizer
  const heelGeo = new THREE.CylinderGeometry(0.42, 0.45, 0.48, 20, 4, true, Math.PI * 0.62, Math.PI * 0.76);
  heelGeo.scale(0.95, 1, 1.05);
  heelGeo.translate(0, 0.52, -0.46);
  // Give thickness via radial extrude box wrap
  const heelBox = new THREE.ExtrudeGeometry(
    (() => {
      const s = new THREE.Shape();
      s.absarc(0, 0, 0.45, Math.PI * 0.62, Math.PI * 1.38, false);
      s.absarc(0, 0, 0.37, Math.PI * 1.38, Math.PI * 0.62, true);
      s.closePath();
      return s;
    })(),
    { depth: 0.44, bevelEnabled: true, bevelThickness: 0.025, bevelSize: 0.02, bevelSegments: 2, curveSegments: 16 },
  );
  heelBox.rotateX(Math.PI / 2);
  heelBox.rotateY(Math.PI / 2);
  heelBox.translate(0, 0.74, -0.44);
  heelGeo.dispose();
  parts.push({
    id: 'heel-counter',
    name: 'Heel Counter Armor',
    geometry: heelBox,
    defaultColor: '#1E222B',
    defaultRoughness: 0.42,
    defaultMetalness: 0.14,
  });

  // 8. Upper Cross-Strap with Crisp Upward Bevel Rim (specifically exercises ProPBRPainter v3.4 Bevel Cleaner!)
  const strapShape = new THREE.Shape();
  strapShape.moveTo(-0.46, -0.11);
  strapShape.lineTo(0.46, -0.11);
  strapShape.quadraticCurveTo(0.51, 0, 0.46, 0.11);
  strapShape.lineTo(-0.46, 0.11);
  strapShape.quadraticCurveTo(-0.51, 0, -0.46, -0.11);

  const strapUpperGeo = new THREE.ExtrudeGeometry(strapShape, {
    depth: 0.16,
    bevelEnabled: true,
    bevelThickness: 0.03,
    bevelSize: 0.025,
    bevelSegments: 2,
    curveSegments: 10,
  });
  // Curve strap around the front instep
  const suPos = strapUpperGeo.attributes.position;
  for (let i = 0; i < suPos.count; i++) {
    const x = suPos.getX(i);
    const y = suPos.getY(i);
    const z = suPos.getZ(i);
    const bendZ = -Math.pow(x * 1.5, 2) * 0.34;
    suPos.setXYZ(i, x, y + 0.84, z + 0.24 + bendZ);
  }
  strapUpperGeo.computeVertexNormals();
  parts.push({
    id: 'upper-strap',
    name: 'Upper Tactical Strap',
    geometry: strapUpperGeo,
    defaultColor: '#EDEFF4',
    defaultRoughness: 0.48,
    defaultMetalness: 0.02,
  });

  // 9. Lower Forefoot Cross-Strap
  const strapLowerGeo = new THREE.ExtrudeGeometry(strapShape, {
    depth: 0.13,
    bevelEnabled: true,
    bevelThickness: 0.025,
    bevelSize: 0.02,
    bevelSegments: 2,
    curveSegments: 10,
  });
  const slPos = strapLowerGeo.attributes.position;
  for (let i = 0; i < slPos.count; i++) {
    const x = slPos.getX(i) * 0.94;
    const y = slPos.getY(i) * 0.85;
    const z = slPos.getZ(i);
    const bendZ = -Math.pow(x * 1.5, 2) * 0.28;
    slPos.setXYZ(i, x, y + 0.56, z + 0.44 + bendZ);
  }
  strapLowerGeo.computeVertexNormals();
  parts.push({
    id: 'lower-strap',
    name: 'Forefoot Lock Strap',
    geometry: strapLowerGeo,
    defaultColor: '#E2E6EE',
    defaultRoughness: 0.50,
    defaultMetalness: 0.02,
  });

  // 10. Brushed Titanium Strap Buckle + Lace Clip Accent
  const buckleShape = new THREE.Shape();
  buckleShape.moveTo(-0.14, -0.09);
  buckleShape.lineTo(0.14, -0.09);
  buckleShape.lineTo(0.14, 0.09);
  buckleShape.lineTo(-0.14, 0.09);
  buckleShape.closePath();
  const hole = new THREE.Path();
  hole.moveTo(-0.07, -0.04);
  hole.lineTo(0.07, -0.04);
  hole.lineTo(0.07, 0.04);
  hole.lineTo(-0.07, 0.04);
  hole.closePath();
  buckleShape.holes.push(hole);

  const buckleGeo = new THREE.ExtrudeGeometry(buckleShape, {
    depth: 0.055,
    bevelEnabled: true,
    bevelThickness: 0.012,
    bevelSize: 0.012,
    bevelSegments: 2,
  });
  buckleGeo.translate(0.16, 0.84, 0.39);
  parts.push({
    id: 'metal-buckle',
    name: 'Titanium Strap Buckle',
    geometry: buckleGeo,
    defaultColor: '#B8C0CE',
    defaultRoughness: 0.22,
    defaultMetalness: 0.92,
  });

  return parts;
}

/**
 * Hero Asset 2: CyberCat Armored Headset & Visor Bust (8 distinct parts, inspired by
 * a lime-coloured visor).
 */
function buildCyberCatVisorParts(): RawPartSpec[] {
  const parts: RawPartSpec[] = [];

  // 1. Armored Neck Collar Base (LatheGeometry)
  const collarPts = [
    new THREE.Vector2(0.56, 0.0),
    new THREE.Vector2(0.62, 0.08),
    new THREE.Vector2(0.52, 0.24),
    new THREE.Vector2(0.36, 0.34),
    new THREE.Vector2(0.32, 0.28),
    new THREE.Vector2(0.44, 0.04),
  ];
  const collarGeo = new THREE.LatheGeometry(collarPts, 28);
  parts.push({
    id: 'collar-armor',
    name: 'Armored Collar Base',
    geometry: collarGeo,
    defaultColor: '#252932',
    defaultRoughness: 0.45,
    defaultMetalness: 0.35,
  });

  // 2. Main Sculpted Helmet Shell
  const shellGeo = new THREE.SphereGeometry(0.56, 28, 20);
  shellGeo.scale(0.92, 1.06, 1.04);
  shellGeo.translate(0, 0.86, -0.02);
  parts.push({
    id: 'helmet-shell',
    name: 'Matte Helmet Shell',
    geometry: shellGeo,
    defaultColor: '#2E3440',
    defaultRoughness: 0.52,
    defaultMetalness: 0.12,
  });

  // 3. Curved Optical Visor Shield
  const visorGeo = new THREE.SphereGeometry(0.575, 24, 16, -Math.PI * 0.36, Math.PI * 0.72, Math.PI * 0.34, Math.PI * 0.30);
  visorGeo.scale(0.94, 1.02, 1.07);
  visorGeo.translate(0, 0.87, 0.02);
  parts.push({
    id: 'optical-visor',
    name: 'Optical Visor Glass',
    geometry: visorGeo,
    defaultColor: '#161B24',
    defaultRoughness: 0.10,
    defaultMetalness: 0.85,
  });

  // 4. Lower Chin & Jaw Guard (Beveled Extrude)
  const jawShape = new THREE.Shape();
  jawShape.moveTo(-0.36, 0);
  jawShape.quadraticCurveTo(0, -0.18, 0.36, 0);
  jawShape.lineTo(0.28, 0.22);
  jawShape.quadraticCurveTo(0, 0.14, -0.28, 0.22);
  jawShape.closePath();
  const jawGeo = new THREE.ExtrudeGeometry(jawShape, {
    depth: 0.24,
    bevelEnabled: true,
    bevelThickness: 0.03,
    bevelSize: 0.025,
    bevelSegments: 2,
  });
  jawGeo.translate(0, 0.44, 0.34);
  parts.push({
    id: 'jaw-guard',
    name: 'Chin Guard Plate',
    geometry: jawGeo,
    defaultColor: '#D8DEE9',
    defaultRoughness: 0.38,
    defaultMetalness: 0.18,
  });

  // 5 & 6. Left & Right CyberCat Geometric Audio Ears
  const makeEar = (side: -1 | 1) => {
    const earShape = new THREE.Shape();
    earShape.moveTo(-0.14, 0);
    earShape.lineTo(0.02, 0.44);
    earShape.lineTo(0.18, 0.02);
    earShape.closePath();
    const earGeo = new THREE.ExtrudeGeometry(earShape, {
      depth: 0.12,
      bevelEnabled: true,
      bevelThickness: 0.025,
      bevelSize: 0.02,
      bevelSegments: 2,
    });
    earGeo.rotateZ(side * -0.32);
    earGeo.rotateY(side * 0.18);
    earGeo.translate(side * 0.30, 1.32, -0.02);
    return earGeo;
  };

  parts.push({
    id: 'ear-left',
    name: 'Left Cat-Ear Pod',
    geometry: makeEar(-1),
    defaultColor: '#222630',
    defaultRoughness: 0.34,
    defaultMetalness: 0.42,
  });
  parts.push({
    id: 'ear-right',
    name: 'Right Cat-Ear Pod',
    geometry: makeEar(1),
    defaultColor: '#222630',
    defaultRoughness: 0.34,
    defaultMetalness: 0.42,
  });

  // 7. Side Acoustic Headband Arc (TubeGeometry)
  const arcCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.56, 0.84, -0.02),
    new THREE.Vector3(-0.48, 1.32, -0.04),
    new THREE.Vector3(0, 1.49, -0.05),
    new THREE.Vector3(0.48, 1.32, -0.04),
    new THREE.Vector3(0.56, 0.84, -0.02),
  ]);
  const bandGeo = new THREE.TubeGeometry(arcCurve, 28, 0.055, 12, false);
  parts.push({
    id: 'headband-arch',
    name: 'Titanium Headband Arch',
    geometry: bandGeo,
    defaultColor: '#A9B4C6',
    defaultRoughness: 0.24,
    defaultMetalness: 0.88,
  });

  // 8. Emissive LimePounce Visor Trim Ring
  const trimCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.49, 0.88, 0.34),
    new THREE.Vector3(-0.28, 0.96, 0.56),
    new THREE.Vector3(0, 0.99, 0.63),
    new THREE.Vector3(0.28, 0.96, 0.56),
    new THREE.Vector3(0.49, 0.88, 0.34),
  ]);
  const trimGeo = new THREE.TubeGeometry(trimCurve, 24, 0.022, 10, false);
  parts.push({
    id: 'lime-trim',
    name: 'Emissive Visor Trim',
    geometry: trimGeo,
    defaultColor: '#B8F22C',
    defaultRoughness: 0.25,
    defaultMetalness: 0.1,
    defaultEmission: '#9FE81E',
  });

  return parts;
}

/**
 * Hero Asset 3: Precision Mechanical Valve Assembly (7 hard-surface CAD-inspired parts)
 */
function buildMechValveParts(): RawPartSpec[] {
  const parts: RawPartSpec[] = [];

  // 1. Octagonal Beveled Base Flange
  const oct = new THREE.Shape();
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2 + Math.PI / 8;
    const x = Math.cos(a) * 0.72;
    const y = Math.sin(a) * 0.72;
    if (i === 0) oct.moveTo(x, y);
    else oct.lineTo(x, y);
  }
  oct.closePath();
  const baseGeo = new THREE.ExtrudeGeometry(oct, {
    depth: 0.14,
    bevelEnabled: true,
    bevelThickness: 0.025,
    bevelSize: 0.025,
    bevelSegments: 2,
  });
  baseGeo.rotateX(Math.PI / 2);
  baseGeo.translate(0, 0.16, 0);
  parts.push({
    id: 'base-flange',
    name: 'Base Flange Plate',
    geometry: baseGeo,
    defaultColor: '#3B4250',
    defaultRoughness: 0.46,
    defaultMetalness: 0.78,
  });

  // 2. Lathe-Turned Pressure Chamber Housing
  const chamberPts = [
    new THREE.Vector2(0.48, 0.15),
    new THREE.Vector2(0.48, 0.32),
    new THREE.Vector2(0.38, 0.42),
    new THREE.Vector2(0.42, 0.78),
    new THREE.Vector2(0.50, 0.86),
    new THREE.Vector2(0.50, 0.96),
    new THREE.Vector2(0.32, 0.98),
    new THREE.Vector2(0.28, 1.18),
    new THREE.Vector2(0.14, 1.22),
  ];
  const chamberGeo = new THREE.LatheGeometry(chamberPts, 28);
  parts.push({
    id: 'pressure-chamber',
    name: 'Cast Steel Chamber',
    geometry: chamberGeo,
    defaultColor: '#525B6B',
    defaultRoughness: 0.52,
    defaultMetalness: 0.72,
  });

  // 3. Curved Intake Manifold Pipe (TubeGeometry)
  const pipeCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.36, 0.58, 0),
    new THREE.Vector3(-0.68, 0.58, 0.04),
    new THREE.Vector3(-0.82, 0.40, 0.14),
    new THREE.Vector3(-0.82, 0.18, 0.18),
  ]);
  const pipeGeo = new THREE.TubeGeometry(pipeCurve, 22, 0.13, 14, false);
  parts.push({
    id: 'intake-pipe',
    name: 'Copper Intake Pipe',
    geometry: pipeGeo,
    defaultColor: '#C27D52',
    defaultRoughness: 0.32,
    defaultMetalness: 0.90,
  });

  // 4. Exhaust Outlet Collar
  const exhaustGeo = new THREE.CylinderGeometry(0.18, 0.21, 0.52, 20);
  exhaustGeo.rotateZ(-Math.PI / 2);
  exhaustGeo.translate(0.56, 0.60, 0);
  parts.push({
    id: 'exhaust-collar',
    name: 'Machined Outlet Port',
    geometry: exhaustGeo,
    defaultColor: '#9DA7B8',
    defaultRoughness: 0.26,
    defaultMetalness: 0.92,
  });

  // 5. Valve Handwheel Torus Rim
  const wheelGeo = new THREE.TorusGeometry(0.42, 0.055, 14, 30);
  wheelGeo.rotateX(Math.PI / 2);
  wheelGeo.translate(0, 1.32, 0);
  parts.push({
    id: 'valve-wheel',
    name: 'Painted Valve Handwheel',
    geometry: wheelGeo,
    defaultColor: '#C9442D',
    defaultRoughness: 0.36,
    defaultMetalness: 0.16,
  });

  // 6. Handwheel Cross-Spokes & Stem
  const spokeA = new THREE.CylinderGeometry(0.032, 0.032, 0.80, 10);
  spokeA.rotateZ(Math.PI / 2);
  spokeA.translate(0, 1.32, 0);
  parts.push({
    id: 'valve-spokes',
    name: 'Forged Cross-Bar',
    geometry: spokeA,
    defaultColor: '#2B303B',
    defaultRoughness: 0.42,
    defaultMetalness: 0.85,
  });

  // 7. Brass Pressure Gauge Dial Housing
  const gaugeGeo = new THREE.CylinderGeometry(0.17, 0.17, 0.10, 22);
  gaugeGeo.rotateX(Math.PI / 2);
  gaugeGeo.translate(0, 0.62, 0.46);
  parts.push({
    id: 'brass-gauge',
    name: 'Brass Pressure Gauge',
    geometry: gaugeGeo,
    defaultColor: '#D4A84B',
    defaultRoughness: 0.24,
    defaultMetalness: 0.94,
  });

  return parts;
}

export function createBuiltinModel(modelId: BuiltinModelId): MeshBundle {
  switch (modelId) {
    case 'street-sneaker':
      return finalizeBundle('street-sneaker', 'Street Tech Sneaker (10 parts)', 'procedural', buildStreetSneakerParts(), true);
    case 'cybercat-visor':
      return finalizeBundle('cybercat-visor', 'CyberCat Visor (8 parts)', 'procedural', buildCyberCatVisorParts(), true);
    case 'mech-valve':
      return finalizeBundle('mech-valve', 'Industrial Valve Assembly (7 parts)', 'procedural', buildMechValveParts(), true);
  }
}

/**
 * Extracts a clean multi-part MeshBundle from any loaded Three.js Object3D (GLB/GLTF/OBJ).
 */
export function extractMeshBundleFromObject3D(root: THREE.Object3D, fileName: string): MeshBundle {
  root.updateMatrixWorld(true);
  const rawParts: RawPartSpec[] = [];
  let partIdx = 0;

  root.traverse((obj) => {
    if ((obj as THREE.Mesh).isMesh) {
      const mesh = obj as THREE.Mesh;
      const geo = mesh.geometry.clone();
      geo.applyMatrix4(mesh.matrixWorld);
      const mat = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
      let defaultColor = '#C8CED9';
      let defaultRoughness = 0.55;
      let defaultMetalness = 0.1;

      if (mat && 'color' in mat && mat.color instanceof THREE.Color) {
        defaultColor = `#${mat.color.getHexString()}`;
      }
      if (mat && 'roughness' in mat && typeof mat.roughness === 'number') {
        defaultRoughness = mat.roughness;
      }
      if (mat && 'metalness' in mat && typeof mat.metalness === 'number') {
        defaultMetalness = mat.metalness;
      }

      rawParts.push({
        id: `mesh-${partIdx}`,
        name: mesh.name || `Mesh Part ${partIdx + 1}`,
        geometry: geo,
        defaultColor,
        defaultRoughness,
        defaultMetalness,
      });
      partIdx++;
    }
  });

  if (rawParts.length === 0) {
    throw new Error('В загруженном файле не найдено ни одного полигонального меша.');
  }

  // Check whether uploaded mesh already has valid non-empty UVs across all parts
  const hasExistingUvs = rawParts.every((p) => Boolean(p.geometry.attributes.uv));
  return finalizeBundle(`upload-${Date.now()}`, fileName, 'uploaded', rawParts, !hasExistingUvs);
}
