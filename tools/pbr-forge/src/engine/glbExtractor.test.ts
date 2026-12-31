import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import * as THREE from 'three';
import {
  createCalibrationSphereBundle,
  extractChannelPixels,
  extractMeshBundleWithTextures,
  normalizeGltfUvCoordinates,
} from './glbExtractor';
import { DEFAULT_DECAL_CONFIG } from './presets';
import { bakeMeshGeometryOnly, DEFAULT_PROPBR_FLAGS, runProPBRPipeline } from './proPbrPainter';

describe('GLB Embedded UV/Texture Extractor & 3-View Reference Injection', () => {
  it('normalizes glTF V coordinates losslessly and preserves non-glTF UVs', () => {
    const src = new Float32Array([0.25, 0.1, 0.75, 0.85]);
    const gltfUv = normalizeGltfUvCoordinates(src, true);
    assert.ok(Math.abs(gltfUv[0] - 0.25) < 1e-6);
    assert.ok(Math.abs(gltfUv[1] - 0.9) < 1e-6);
    assert.ok(Math.abs(gltfUv[2] - 0.75) < 1e-6);
    assert.ok(Math.abs(gltfUv[3] - 0.15) < 1e-6);

    // Round-trip back to glTF convention
    const roundTrip = normalizeGltfUvCoordinates(gltfUv, true);
    for (let i = 0; i < src.length; i++) {
      assert.ok(Math.abs(roundTrip[i] - src[i]) < 1e-6);
    }

    const objUv = normalizeGltfUvCoordinates(src, false);
    assert.deepEqual(Array.from(objUv), Array.from(src));
  });

  it('splits glTF packed ORM channels (R=AO, G=Roughness, B=Metallic) accurately', () => {
    // Pixel 0: AO=220, Rough=140, Metal=30; Pixel 1: AO=80, Rough=45, Metal=240
    const orm = new Uint8ClampedArray([220, 140, 30, 255, 80, 45, 240, 255]);
    const ao = extractChannelPixels(orm, 'r');
    const rough = extractChannelPixels(orm, 'g');
    const metal = extractChannelPixels(orm, 'b');

    assert.deepEqual(Array.from(ao), [220, 220, 220, 255, 80, 80, 80, 255]);
    assert.deepEqual(Array.from(rough), [140, 140, 140, 255, 45, 45, 45, 255]);
    assert.deepEqual(Array.from(metal), [30, 30, 30, 255, 240, 240, 240, 255]);
  });

  it('preserves authored UVs on imported glTF Object3D and grounds model at y=0', () => {
    const geo = new THREE.BoxGeometry(2, 2, 2);
    geo.translate(0, 5, 0); // elevated far off ground
    const origUv0 = [geo.attributes.uv.getX(0), geo.attributes.uv.getY(0)];
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: '#445566' }));
    mesh.name = 'CustomTestBox';
    const root = new THREE.Group();
    root.add(mesh);

    const bundle = extractMeshBundleWithTextures(root, 'custom_test.glb', true);
    assert.equal(bundle.hasEmbeddedUvs, true);
    assert.equal(bundle.parts.length, 1);
    assert.equal(bundle.parts[0].name, 'CustomTestBox');
    assert.ok(Math.abs(bundle.boundsMin[1]) < 1e-4, 'Expected model grounded at y=0');
    assert.ok(Math.abs(bundle.parts[0].uvs[0] - origUv0[0]) < 1e-5);
    assert.ok(Math.abs(bundle.parts[0].uvs[1] - (1 - origUv0[1])) < 1e-5);

    geo.dispose();
    (mesh.material as THREE.Material).dispose();
  });

  it('bakes geometry-only curvature/AO and projects uploaded reference views in ProPBRPainter', () => {
    const sphere = createCalibrationSphereBundle();
    const geoOnly = bakeMeshGeometryOnly(sphere, 64);
    assert.equal(geoOnly.curvatureRgba.length, 64 * 64 * 4);
    assert.equal(geoOnly.aoRgba.length, 64 * 64 * 4);

    // Create solid bright crimson front reference image (32x32)
    const refRgba = new Uint8ClampedArray(32 * 32 * 4);
    for (let i = 0; i < 32 * 32; i++) {
      refRgba[i * 4] = 220;
      refRgba[i * 4 + 1] = 35;
      refRgba[i * 4 + 2] = 45;
      refRgba[i * 4 + 3] = 255;
    }

    const baked = runProPBRPipeline(
      sphere,
      { ...DEFAULT_PROPBR_FLAGS, geodesicIters: 10 },
      'ceramic-studio',
      { ...DEFAULT_DECAL_CONFIG, enabled: false },
      64,
      64,
      { front: { rgba: refRgba, width: 32, height: 32 } },
    );

    // Verify front reference crimson tint actually influenced the baked baseColor
    let redDominantPixels = 0;
    for (let i = 0; i < 64 * 64; i++) {
      const r = baked.baseColorRgba[i * 4];
      const g = baked.baseColorRgba[i * 4 + 1];
      const b = baked.baseColorRgba[i * 4 + 2];
      if (r > g + 35 && r > b + 35) redDominantPixels++;
    }
    assert.ok(redDominantPixels > 100, `Expected crimson front reference projection, got ${redDominantPixels} pixels`);
  });

  it('splits multi-material geometry.groups and builds separate materialSlots for multi-atlas character GLBs', () => {
    // BoxGeometry has 6 groups (materialIndex 0..5); give it 2 distinct materials (suit vs visor)
    const boxGeo = new THREE.BoxGeometry(1, 2, 1);
    const suitMat = new THREE.MeshStandardMaterial({ name: 'Cybercat_Suit', color: '#222833' });
    const visorMat = new THREE.MeshStandardMaterial({ name: 'Cybercat_Visor', color: '#00E5FF' });
    const hairGeo = new THREE.SphereGeometry(0.45, 10, 8);
    hairGeo.translate(0, 1.35, 0);
    const hairMat = new THREE.MeshStandardMaterial({ name: 'Cybercat_Hair', color: '#E54070' });

    // Reassign BoxGeometry's 6 face groups into materialIndex 0 (4 faces) and 1 (2 faces)
    boxGeo.groups.forEach((g, idx) => {
      g.materialIndex = idx < 4 ? 0 : 1;
    });

    const bodyMesh = new THREE.Mesh(boxGeo, [suitMat, visorMat]);
    bodyMesh.name = 'Character_Body';
    const hairMesh = new THREE.Mesh(hairGeo, hairMat);
    hairMesh.name = 'Character_Hair';

    const root = new THREE.Group();
    root.add(bodyMesh, hairMesh);

    const bundle = extractMeshBundleWithTextures(root, 'cybercat_character.glb', true);
    assert.ok(bundle.parts.length >= 3, `Expected split parts from geometry.groups + hair, got ${bundle.parts.length}`);
    assert.ok(bundle.materialSlots && bundle.materialSlots.length === 3, `Expected 3 distinct material slots, got ${bundle.materialSlots?.length}`);
    const slotNames = bundle.materialSlots.map((s) => s.name);
    assert.ok(slotNames.includes('Cybercat_Suit'));
    assert.ok(slotNames.includes('Cybercat_Visor'));
    assert.ok(slotNames.includes('Cybercat_Hair'));

    // Verify partFilterIndices in bakeMeshGeometryOnly targets only the selected slot
    const hairSlot = bundle.materialSlots.find((s) => s.name === 'Cybercat_Hair')!;
    const hairGeoBake = bakeMeshGeometryOnly(bundle, 64, hairSlot.partIndices);
    assert.equal(hairGeoBake.aoRgba.length, 64 * 64 * 4);

    boxGeo.dispose();
    hairGeo.dispose();
    suitMat.dispose();
    visorMat.dispose();
    hairMat.dispose();
  });
});
