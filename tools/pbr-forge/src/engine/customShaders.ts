import * as THREE from 'three';
import type { ShaderPreviewMode } from '../types/studio';

export interface CustomShaderUniformTextures {
  baseColorMap: THREE.Texture;
  normalMap: THREE.Texture;
  roughnessMap: THREE.Texture;
  metallicMap: THREE.Texture;
  aoMap: THREE.Texture;
  curvatureMap: THREE.Texture;
  uncertaintyMap: THREE.Texture;
  anomalyMap?: THREE.Texture;
  checkerScale?: number;
}

const COMMON_VERT = /* glsl */ `
  varying vec2 vUv;
  varying vec3 vNormalWorld;
  varying vec3 vNormalView;
  varying vec3 vWorldPos;
  varying vec3 vViewDir;

  void main() {
    vUv = uv;
    vec4 worldPos = modelMatrix * vec4(position, 1.0);
    vWorldPos = worldPos.xyz;
    vNormalWorld = normalize(mat3(modelMatrix) * normal);
    vNormalView = normalize(normalMatrix * normal);
    vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
    vViewDir = normalize(-mvPos.xyz);
    gl_Position = projectionMatrix * mvPos;
  }
`;

/**
 * Creates a custom GLSL THREE.ShaderMaterial for real-time material channel & geometry inspection.
 */
export function createInspectionShaderMaterial(
  mode: Exclude<ShaderPreviewMode, 'pbr'>,
  textures: CustomShaderUniformTextures,
): THREE.ShaderMaterial {
  let fragmentShader = '';

  switch (mode) {
    case 'baseColor':
      fragmentShader = /* glsl */ `
        uniform sampler2D uBaseColor;
        varying vec2 vUv;
        void main() {
          vec4 c = texture2D(uBaseColor, vUv);
          gl_FragColor = vec4(c.rgb, 1.0);
        }
      `;
      break;

    case 'normal':
      fragmentShader = /* glsl */ `
        uniform sampler2D uNormal;
        varying vec2 vUv;
        void main() {
          vec3 n = texture2D(uNormal, vUv).rgb;
          gl_FragColor = vec4(n, 1.0);
        }
      `;
      break;

    case 'roughness':
      fragmentShader = /* glsl */ `
        uniform sampler2D uRoughness;
        varying vec2 vUv;
        void main() {
          float r = texture2D(uRoughness, vUv).r;
          gl_FragColor = vec4(vec3(r), 1.0);
        }
      `;
      break;

    case 'metallic':
      fragmentShader = /* glsl */ `
        uniform sampler2D uMetallic;
        varying vec2 vUv;
        void main() {
          float m = texture2D(uMetallic, vUv).r;
          gl_FragColor = vec4(mix(vec3(0.08, 0.10, 0.14), vec3(0.95, 0.78, 0.38), m), 1.0);
        }
      `;
      break;

    case 'ao':
      fragmentShader = /* glsl */ `
        uniform sampler2D uAo;
        varying vec2 vUv;
        void main() {
          float ao = texture2D(uAo, vUv).r;
          gl_FragColor = vec4(vec3(ao), 1.0);
        }
      `;
      break;

    case 'curvature':
      fragmentShader = /* glsl */ `
        uniform sampler2D uCurvature;
        varying vec2 vUv;
        void main() {
          float c = texture2D(uCurvature, vUv).r * 2.0 - 1.0;
          vec3 concave = vec3(0.18, 0.36, 0.88);
          vec3 flatCol = vec3(0.24, 0.26, 0.31);
          vec3 convex  = vec3(0.95, 0.64, 0.12);
          vec3 col = c >= 0.0 ? mix(flatCol, convex, clamp(c * 1.4, 0.0, 1.0))
                              : mix(flatCol, concave, clamp(-c * 1.4, 0.0, 1.0));
          gl_FragColor = vec4(col, 1.0);
        }
      `;
      break;

    case 'uvChecker':
      fragmentShader = /* glsl */ `
        uniform float uCheckerScale;
        varying vec2 vUv;
        varying vec3 vNormalView;
        void main() {
          float scale = max(16.0, uCheckerScale);
          vec2 uvS = vUv * scale;
          vec2 cell = floor(uvS);
          vec2 local = fract(uvS);

          // Primary fine checkerboard
          float chk = mod(cell.x + cell.y, 2.0);

          // 4x4 micro sub-grid inside every cell for fine stretch & texel-density inspection
          vec2 subUv = fract(uvS * 4.0);
          float subLine = step(0.90, max(subUv.x, subUv.y));

          // Crisp primary cell border + subtle crosshair center
          float cellBorder = step(0.94, max(local.x, local.y));
          float crossH = step(abs(local.y - 0.5), 0.03) * step(abs(local.x - 0.5), 0.16);
          float crossV = step(abs(local.x - 0.5), 0.03) * step(abs(local.y - 0.5), 0.16);
          float crossMark = max(crossH, crossV);

          // Directional chevron in bottom-left of each cell to spot mirrored/flipped UVs immediately
          float chevX = step(0.14, local.x) * step(local.x, 0.34) * step(abs(local.y - 0.18), 0.035);
          float chevY = step(0.14, local.y) * step(local.y, 0.34) * step(abs(local.x - 0.18), 0.035);
          float orientTick = max(chevX, chevY);

          // Macro 8x8 quadrant hue coding (helps locate any 3D surface directly on the 2D UV atlas)
          vec2 macroCell = floor(vUv * 8.0) / 8.0;
          vec3 zoneTint = vec3(
            0.22 + macroCell.x * 0.55,
            0.28 + (1.0 - macroCell.y) * 0.45,
            0.38 + (1.0 - macroCell.x) * 0.42
          );

          vec3 darkTile = mix(vec3(0.11, 0.13, 0.17), zoneTint * 0.42, 0.65);
          vec3 lightTile = mix(vec3(0.76, 0.79, 0.84), zoneTint * 0.92 + vec3(0.18), 0.38);
          vec3 col = mix(darkTile, lightTile, chk);

          // Layer micro sub-grid, cell border, orientation L-tick (cyan), and macro 8x8 seam lines (amber)
          col = mix(col, col * 0.78 + vec3(0.08), subLine * 0.38);
          col = mix(col, vec3(0.18, 0.22, 0.28), cellBorder * 0.55);
          col = mix(col, vec3(0.95, 0.70, 0.16), crossMark * 0.60);
          col = mix(col, vec3(0.25, 0.88, 0.95), orientTick * 0.72);

          vec2 macroFrac = fract(vUv * 8.0);
          float macroBorder = step(0.985, max(macroFrac.x, macroFrac.y));
          col = mix(col, vec3(0.98, 0.62, 0.12), macroBorder * 0.85);

          float ndl = 0.74 + 0.26 * max(0.0, dot(normalize(vNormalView), normalize(vec3(0.35, 0.65, 0.65))));
          gl_FragColor = vec4(col * ndl, 1.0);
        }
      `;
      break;

    case 'uqUncertainty':
      fragmentShader = /* glsl */ `
        uniform sampler2D uUncertainty;
        varying vec2 vUv;
        varying vec3 vNormalView;
        void main() {
          vec3 uq = texture2D(uUncertainty, vUv).rgb;
          float ndl = 0.76 + 0.24 * max(0.0, dot(normalize(vNormalView), normalize(vec3(0.3, 0.6, 0.7))));
          gl_FragColor = vec4(uq * ndl, 1.0);
        }
      `;
      break;

    case 'surfaceAnomaly':
      fragmentShader = /* glsl */ `
        uniform sampler2D uAnomaly;
        varying vec2 vUv;
        varying vec3 vNormalView;
        varying vec3 vViewDir;
        void main() {
          vec3 col = texture2D(uAnomaly, vUv).rgb;
          vec3 n = normalize(vNormalView);
          vec3 v = normalize(vViewDir);
          float key = max(0.0, dot(n, normalize(vec3(0.42, 0.68, 0.60))));
          float fill = max(0.0, dot(n, normalize(vec3(-0.62, 0.25, 0.45))));
          float rim = pow(1.0 - max(0.0, dot(n, v)), 2.4) * 0.22;
          // Preserve vivid saturated anomaly highlights while giving clean surface areas readable studio clay shading
          float sat = max(col.r, max(col.g, col.b)) - min(col.r, min(col.g, col.b));
          float isAnomaly = smoothstep(0.14, 0.36, sat);
          float clayShade = 0.72 + 0.56 * key + 0.24 * fill;
          float anomShade = 0.88 + 0.16 * key;
          vec3 shaded = col * mix(clayShade, anomShade, isAnomaly) + vec3(0.55, 0.62, 0.75) * rim * (1.0 - isAnomaly * 0.7);
          gl_FragColor = vec4(clamp(shaded, 0.0, 1.0), 1.0);
        }
      `;
      break;

    case 'clayGuide':
      fragmentShader = /* glsl */ `
        uniform sampler2D uAo;
        uniform sampler2D uCurvature;
        varying vec2 vUv;
        varying vec3 vNormalView;
        void main() {
          vec3 n = normalize(vNormalView);
          float key  = max(0.0, dot(n, normalize(vec3(0.52, 0.65, 0.55))));
          float fill = max(0.0, dot(n, normalize(vec3(-0.70, 0.25, 0.45))));
          float bot  = max(0.0, dot(n, normalize(vec3(0.0, -0.85, 0.35))));
          float ao   = texture2D(uAo, vUv).r;
          float curv = texture2D(uCurvature, vUv).r * 2.0 - 1.0;
          float sh   = (0.36 + 0.48 * key + 0.22 * fill + 0.12 * bot) * (0.48 + 0.52 * ao);
          float val  = clamp(0.62 * sh + (curv >= 0.0 ? curv * 0.16 : curv * 0.24), 0.08, 0.96);
          gl_FragColor = vec4(vec3(val * 0.98, val * 0.97, val * 0.95), 1.0);
        }
      `;
      break;

    case 'matcapRim':
      fragmentShader = /* glsl */ `
        uniform sampler2D uBaseColor;
        uniform sampler2D uAo;
        varying vec2 vUv;
        varying vec3 vNormalView;
        varying vec3 vViewDir;
        void main() {
          vec3 n = normalize(vNormalView);
          vec3 v = normalize(vViewDir);
          float fresnel = pow(1.0 - max(0.0, dot(n, v)), 2.8);
          vec3 r = reflect(-v, n);
          float spec = pow(max(0.0, dot(r, normalize(vec3(0.45, 0.75, 0.48)))), 28.0);
          float hemi = 0.5 + 0.5 * n.y;
          float ao = texture2D(uAo, vUv).r;
          vec3 studioBase = mix(vec3(0.14, 0.16, 0.21), vec3(0.64, 0.68, 0.74), hemi) * ao;
          vec3 col = studioBase + vec3(0.95, 0.66, 0.18) * fresnel * 0.55 + vec3(0.96, 0.98, 1.0) * spec * 0.65;
          gl_FragColor = vec4(col, 1.0);
        }
      `;
      break;
  }

  return new THREE.ShaderMaterial({
    uniforms: {
      uBaseColor: { value: textures.baseColorMap },
      uNormal: { value: textures.normalMap },
      uRoughness: { value: textures.roughnessMap },
      uMetallic: { value: textures.metallicMap },
      uAo: { value: textures.aoMap },
      uCurvature: { value: textures.curvatureMap },
      uUncertainty: { value: textures.uncertaintyMap },
      uAnomaly: { value: textures.anomalyMap ?? textures.uncertaintyMap },
      uCheckerScale: { value: textures.checkerScale ?? 64.0 },
    },
    vertexShader: COMMON_VERT,
    fragmentShader,
    side: THREE.DoubleSide,
  });
}
