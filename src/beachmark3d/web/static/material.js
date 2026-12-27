// How a part's surface looks: its material, printed layers, risk contours and fracture faces.

import * as T from "./vendor/three.js";
import { ramp } from "./theme.js";

export const SPOTS = 6; // risk spots a single part can show

const METALS = [
  [/steel|iron/i, "#b4bbc2", 0.32],
  [/alumin/i, "#ccd2d7", 0.38],
  [/bronze|brass|copper/i, "#c99f5a", 0.34],
];
const RUBBER = /tpu|rubber|silicone/i;
const PLASTICS = ["#cfd3d6", "#7d8b99", "#b9ad97", "#56636f", "#9fb0a5", "#8c8397"];

const RAMP = [0, 0.35, 0.6, 0.8, 1].map((x) => {
  const [r, g, b] = ramp(x);
  return new T.Color().setRGB(r / 255, g / 255, b / 255, T.SRGBColorSpace);
});

/** Colour, metalness and roughness for a body. A colour stated in the design wins. */
function look(body, index) {
  const name = body.material ?? "";
  const metal = METALS.find(([pattern]) => pattern.test(name));
  if (metal) return { color: body.color ?? metal[1], metalness: 0.92, roughness: metal[2] };
  const roughness = RUBBER.test(name) ? 0.86 : 0.52;
  return { color: body.color ?? PLASTICS[index % PLASTICS.length], metalness: 0, roughness };
}

const HEAD = /* glsl */ `
varying vec3 vBody;
varying vec3 vBuild;
varying float vCut;
uniform vec4 uFrom[${SPOTS}];
uniform vec4 uTo[${SPOTS}];
uniform vec2 uSpot[${SPOTS}]; // radius of the core, and of the ring if it is one
uniform float uRisk;
uniform float uHatch;
uniform float uLayer;
uniform vec3 uBuild;
uniform vec3 uRamp[5];
uniform vec3 uCrack;
uniform float uCrackSize;

vec3 rampAt(float x) {
  vec3 c = mix(uRamp[0], uRamp[1], smoothstep(0.0, 0.35, x));
  c = mix(c, uRamp[2], smoothstep(0.35, 0.6, x));
  c = mix(c, uRamp[3], smoothstep(0.6, 0.8, x));
  return mix(c, uRamp[4], smoothstep(0.8, 1.0, x));
}

// Steps with edges one pixel wide, like the contours of a stress plot.
float banded(float x, float n) {
  float b = x * n;
  float w = max(fwidth(b), 1e-4);
  return (floor(b) + smoothstep(1.0 - 1.5 * w, 1.0, fract(b))) / n;
}
`;

const SURFACE = /* glsl */ `
float heat = 0.0;
float seen = 0.0;
for (int i = 0; i < ${SPOTS}; i++) {
  if (uTo[i].w <= 0.0) continue;
  vec3 along = uTo[i].xyz - uFrom[i].xyz;
  float t = dot(vBody - uFrom[i].xyz, along) / max(dot(along, along), 1e-9);
  float ring = uSpot[i].y;
  float off = length(vBody - uFrom[i].xyz - along * (ring > 0.0 ? t : clamp(t, 0.0, 1.0)));
  float d = (ring > 0.0 ? abs(off - ring) : max(off - uSpot[i].x, 0.0)) / uFrom[i].w;
  float near = exp(-1.4 * d * d);
  heat = max(heat, uTo[i].w * near);
  seen = max(seen, near);
}
if (uRisk > 0.0) {
  float grey = dot(diffuseColor.rgb, vec3(0.3, 0.6, 0.1));
  vec3 plain = mix(diffuseColor.rgb, vec3(mix(0.42, grey, 0.25)), 0.86);
  float level = banded(heat, 10.0);
  vec3 painted = mix(plain, rampAt(level), smoothstep(0.12, 0.42, seen));
  diffuseColor.rgb = mix(diffuseColor.rgb, painted, uRisk);
}
if (uHatch > 0.0) {
  float stripe = abs(fract((gl_FragCoord.x + gl_FragCoord.y) / uHatch) - 0.5) * uHatch;
  diffuseColor.rgb *= mix(0.62, 1.0, smoothstep(0.4, 1.4, stripe));
}
if (vCut > 0.5) {
  // Beach marks: rings that spread from where the crack began.
  float r = length(vBody - uCrack) / uCrackSize;
  float ring = sin(46.0 * pow(r, 0.8)) * 0.5 + 0.5;
  float smoothZone = 1.0 - smoothstep(0.62, 0.7, r);
  vec3 tone = mix(vec3(0.2, 0.17, 0.15), vec3(0.62, 0.5, 0.4), mix(0.55, ring, smoothZone));
  diffuseColor.rgb = mix(tone, vec3(0.75, 0.2, 0.1), 0.25 * exp(-9.0 * r));
}
`;

const LAYERS = /* glsl */ `
if (uLayer > 0.0) {
  float turn = dot(vBody, uBuild) / uLayer;
  float fine = 1.0 - smoothstep(0.12, 0.45, fwidth(turn));
  normal = normalize(normal + vBuild * cos(6.28318 * turn) * 0.2 * fine);
}
`;

export function makeMaterial(body, index) {
  const { color, metalness, roughness } = look(body, index);
  const printed = metalness === 0 && !/bought|mill|turn|cut/i.test(body.made_by ?? "");
  const material = new T.MeshPhysicalMaterial({
    color,
    metalness,
    roughness,
    clearcoat: printed ? 0.12 : 0,
    clearcoatRoughness: 0.6,
    side: T.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: 1,
    polygonOffsetUnits: 1,
  });
  const vectors = () => Array.from({ length: SPOTS }, () => new T.Vector4(0, 0, 0, 0));
  const uniforms = {
    uFrom: { value: vectors() },
    uTo: { value: vectors() },
    uSpot: { value: Array.from({ length: SPOTS }, () => new T.Vector2()) },
    uRisk: { value: 0 },
    uHatch: { value: 0 },
    uLayer: { value: printed ? 0.24 : 0 },
    uBuild: { value: new T.Vector3(...(body.build_dir ?? [0, 0, 1])).normalize() },
    uRamp: { value: RAMP },
    uCrack: { value: new T.Vector3() },
    uCrackSize: { value: 1 },
  };
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
        attribute float cut;
        uniform vec3 uBuild;
        varying vec3 vBody;
        varying vec3 vBuild;
        varying float vCut;`,
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        vBody = position;
        vCut = cut;
        vBuild = normalize(normalMatrix * uBuild);`,
      );
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\n${HEAD}`)
      .replace("#include <color_fragment>", `#include <color_fragment>\n${SURFACE}`)
      .replace("#include <normal_fragment_maps>", `#include <normal_fragment_maps>\n${LAYERS}`);
  };
  material.customProgramCacheKey = () => "body";
  material.userData = { uniforms, color: new T.Color(color) };
  return material;
}

/** Paint risk on a part. Each spot is {from, to, core, reach, value}, in body axes and mm.
 *  One with a `ring` lies that far from the line instead of along it. */
export function setSpots(material, spots) {
  const { uFrom, uTo, uSpot } = material.userData.uniforms;
  // Where more spots meet than fit, the worst are kept.
  const worst = [...spots].sort((a, b) => b.value - a.value).slice(0, SPOTS);
  for (let i = 0; i < SPOTS; i++) {
    const s = worst[i];
    if (!s) {
      uTo.value[i].w = 0;
      continue;
    }
    uFrom.value[i].set(...s.from, s.reach);
    uTo.value[i].set(...s.to, Math.max(s.value, 0.001)); // 0 means that there is no spot
    uSpot.value[i].set(s.core, s.ring ?? 0);
  }
}

export function toGeometry(solid) {
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.BufferAttribute(solid.positions, 3));
  g.setAttribute("normal", new T.BufferAttribute(solid.normals, 3));
  const cut = solid.cut ?? new Float32Array(solid.positions.length / 3);
  g.setAttribute("cut", new T.BufferAttribute(cut, 1));
  g.setIndex(new T.BufferAttribute(solid.index, 1));
  g.computeBoundingSphere();
  g.computeBoundingBox();
  return g;
}

export function toEdges(solid) {
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.BufferAttribute(solid.edges, 3));
  return g;
}
