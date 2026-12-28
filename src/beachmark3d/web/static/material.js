// How the 3D view looks: the surfaces of the parts, with risk contours, cut and fracture faces,
// and what they stand in: studio light, backdrop, floor grid and contact shadow.

import * as T from "./vendor/three.js";
import { CORNER_SHADE } from "./shade.js";
import { ramp } from "./theme.js";

export const SPOTS = 6; // risk spots a single part can show

// The colour of a part that states none, roughness and metalness, how strongly bands of light
// cross its faces, and how much brushed grain it has. Steel is dark and polished, aluminium pale
// and brushed, brass and its kin warm; plastic and rubber are matt and even.
const KINDS = [
  ["steel", /steel|iron/i, "#868f9d", 0.24, 1, 0.34, 0.07],
  ["aluminium", /alumin/i, "#dcdedf", 0.46, 1, 0.09, 0.11],
  ["brass", /brass/i, "#e6b857", 0.24, 1, 0.3, 0.05],
  ["bronze", /bronze/i, "#b07c48", 0.38, 1, 0.22, 0.1],
  ["copper", /copper/i, "#cf7a50", 0.3, 1, 0.28, 0.07],
  ["rubber", /rubber|silicone|neoprene|nitrile|epdm|\btpu\b|\btpe\b/i, "#303236", 0.92, 0, 0, 0],
];
const PLASTICS = ["#d6d2c6", "#76869a", "#a2998a", "#5f7182", "#8fa899", "#8e839d"];

/** What a part looks like, from the name of its material. A colour in the design wins. */
export function finishOf(body, index = 0) {
  const kind = KINDS.find(([, pattern]) => pattern.test(body.material ?? ""));
  const [name, , color, roughness, metalness, sheen, grain] =
    kind ?? ["plastic", null, PLASTICS[index % PLASTICS.length], 0.6, 0, 0, 0];
  return { name, color: body.color ?? color, roughness, metalness, sheen, grain };
}

// The stops of theme.js, so that the model and the key show one scale.
const RAMP = [0, 0.35, 0.6, 0.8, 1].map((x) => new T.Vector3(...ramp(x)).divideScalar(255));

/** Edges are a darker shade of the part, and a lighter one on parts too dark for that. */
export function edgeColor(material, dark) {
  const { color } = material.userData;
  const light = 0.2126 * color.r + 0.7152 * color.g + 0.0722 * color.b; // linear luminance
  if (light < 0.05) return color.clone().lerp(new T.Color(1, 1, 1), dark ? 0.18 : 0.12);
  return color.clone().multiplyScalar(dark ? 0.22 : 0.3);
}

const HEAD = /* glsl */ `
varying vec3 vBody;
varying float vCut;
uniform vec4 uFrom[${SPOTS}];
uniform vec4 uTo[${SPOTS}];
uniform vec2 uSpot[${SPOTS}]; // radius of the core, and of the ring if it is one
uniform float uRisk;
uniform float uHatch;
uniform float uXray;
uniform vec3 uNeutral;
uniform vec3 uRamp[5];
uniform vec3 uCrack;
uniform float uCrackSize;
uniform float uSheen;
uniform float uGrain;
uniform vec3 uBrush; // the way the grain runs, in the part
uniform vec4 uLine; // colour and strength of the line where a round face turns away
uniform float uLift; // the part is pointed at
${CORNER_SHADE}

vec3 rampAt(float x) {
  vec3 c = mix(uRamp[0], uRamp[1], clamp(x / 0.35, 0.0, 1.0));
  c = mix(c, uRamp[2], clamp((x - 0.35) / 0.25, 0.0, 1.0));
  c = mix(c, uRamp[3], clamp((x - 0.6) / 0.2, 0.0, 1.0));
  return mix(c, uRamp[4], clamp((x - 0.8) / 0.2, 0.0, 1.0));
}

float grain(vec3 p) {
  return fract(sin(dot(floor(p), vec3(12.9898, 78.233, 37.719))) * 43758.5453);
}

// Noise that changes smoothly, from 0 to 1.
float smoothGrain(vec3 p) {
  vec3 f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  float a = mix(mix(grain(p), grain(p + vec3(1, 0, 0)), f.x), mix(grain(p + vec3(0, 1, 0)), grain(p + vec3(1, 1, 0)), f.x), f.y);
  float b = mix(mix(grain(p + vec3(0, 0, 1)), grain(p + vec3(1, 0, 1)), f.x), mix(grain(p + vec3(0, 1, 1)), grain(p + vec3(1)), f.x), f.y);
  return mix(a, b, f.z);
}

// Streaks along the brushing, gone where they would be finer than the pixels.
float brushed(vec3 p, vec3 way) {
  vec3 q = p * 1.1 - way * dot(p, way) * 1.06;
  vec3 step = fwidth(q);
  float fine = 1.0 - smoothstep(0.5, 1.2, max(step.x, max(step.y, step.z)));
  return (smoothGrain(q) - 0.5) * fine + (smoothGrain(q * 0.27) - 0.5) * 0.6;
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
float paint = smoothstep(0.12, 0.42, seen) * uRisk;
diffuseColor.rgb = mix(diffuseColor.rgb, uNeutral, uRisk);
float brush = uGrain > 0.0 ? brushed(vBody, uBrush) * uGrain * (1.0 - uRisk) : 0.0;
diffuseColor.rgb *= 1.0 + brush;
if (uHatch > 0.0) {
  float stripe = abs(fract((gl_FragCoord.x + gl_FragCoord.y) / uHatch) - 0.5) * uHatch;
  diffuseColor.rgb *= mix(0.55, 1.0, smoothstep(0.3, 1.3, stripe));
}
if (vCut > 0.5) {
  // A fresh fracture: bright grain, and beach marks that spread from where the crack began.
  float r = length(vBody - uCrack) / uCrackSize;
  float marks = sin(40.0 * pow(r, 0.8)) * 0.5 + 0.5;
  float slow = 1.0 - smoothstep(0.62, 0.7, r);
  float speck = grain(vBody * 5.0);
  vec3 tone = vec3(0.64, 0.62, 0.59) * (0.88 + 0.24 * speck) * (1.0 - 0.6 * slow * smoothstep(0.3, 0.7, marks));
  diffuseColor.rgb = mix(tone, vec3(0.6, 0.12, 0.06), 0.3 * exp(-7.0 * r));
  paint = 0.0;
}
`;

// Hot places are laid on after the light, so that they show the colour of the key exactly.
// A flat face of polished metal mirrors one place only, and would be one flat tone. Soft bands
// are laid across it, which move as reflections do when the view turns.
const FINISH = /* glsl */ `
if (uSheen > 0.0 && vCut < 0.5) {
  vec2 across = vViewPosition.xy / vViewPosition.z;
  float turn = dot(across, vec2(9.0, 15.0)) + dot(normal.xy, vec2(2.6, 1.7));
  float band = sin(turn) + 0.35 * sin(2.3 * turn + 1.0);
  gl_FragColor.rgb *= 1.0 + uSheen * (1.0 - uRisk) * band;
}
if (paint > 0.0) {
  float facing = clamp(dot(normal, normalize(vec3(-0.35, 0.6, 0.72))), 0.0, 1.0);
  vec3 hot = rampAt(heat) * (0.78 + 0.3 * facing);
  gl_FragColor.rgb = mix(gl_FragColor.rgb, hot * mix(1.0, shade, 0.4), paint);
}
gl_FragColor.rgb = mix(gl_FragColor.rgb, vec3(1.0), uLift);
if (uLine.a > 0.0) {
  // As thin as the edge lines, however round the face is.
  float facing = abs(dot(normal, normalize(vViewPosition)));
  float px = facing / max(fwidth(facing), 1e-6);
  gl_FragColor.rgb = mix(gl_FragColor.rgb, uLine.rgb, uLine.a * (1.0 - smoothstep(0.7, 1.7, px)));
}
if (uXray > 0.0) {
  float rim = 1.0 - abs(dot(normal, normalize(vViewPosition)));
  gl_FragColor.a *= 0.45 + 3.2 * rim * rim;
}
`;

/** `shared` are uniforms that all parts have in common: the shade in corners. */
export function makeMaterial(body, index, shared = {}) {
  const finish = finishOf(body, index);
  const material = new T.MeshStandardMaterial({
    color: finish.color,
    roughness: finish.roughness,
    metalness: finish.metalness,
    side: T.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: 1,
    polygonOffsetUnits: 1,
  });
  material.clipShadows = true;
  const vectors = () => Array.from({ length: SPOTS }, () => new T.Vector4(0, 0, 0, 0));
  const uniforms = {
    uFrom: { value: vectors() },
    uTo: { value: vectors() },
    uSpot: { value: Array.from({ length: SPOTS }, () => new T.Vector2()) },
    uRisk: { value: 0 },
    uHatch: { value: 0 },
    uXray: { value: 0 },
    uNeutral: { value: new T.Color("#808388") },
    uRamp: { value: RAMP },
    uCrack: { value: new T.Vector3() },
    uCrackSize: { value: 1 },
    uSheen: { value: finish.sheen },
    uGrain: { value: finish.grain },
    uBrush: { value: new T.Vector3(1, 0, 0) },
    uLine: { value: new T.Vector4(0, 0, 0, 0) },
    uLift: { value: 0 },
    uShade: { value: null },
    uShadeAt: { value: new T.Vector4(0, 0, 1, 1) },
    ...shared,
  };
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
        attribute float cut;
        varying vec3 vBody;
        varying float vCut;`,
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        vBody = position;
        vCut = cut;`,
      );
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\n${HEAD}`)
      .replace("#include <color_fragment>", `#include <color_fragment>\n${SURFACE}`)
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        roughnessFactor = clamp(roughnessFactor + brush * 0.5, 0.05, 1.0);
        roughnessFactor = mix(roughnessFactor, 0.56, uRisk);
        if (vCut > 0.5) roughnessFactor = 0.5;`,
      )
      .replace(
        "#include <metalnessmap_fragment>",
        `#include <metalnessmap_fragment>
        metalnessFactor *= 1.0 - uRisk;
        if (vCut > 0.5) metalnessFactor = 0.2;`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        totalEmissiveRadiance = mix(totalEmissiveRadiance, uNeutral * step(0.001, uHatch) * 0.16, uRisk);`,
      )
      .replace(
        "#include <aomap_fragment>",
        `#include <aomap_fragment>
        float shade = cornerShade(vViewPosition.z);
        reflectedLight.indirectDiffuse *= shade;
        reflectedLight.indirectSpecular *= shade;
        reflectedLight.directDiffuse *= mix(1.0, shade, 0.5);
        reflectedLight.directSpecular *= mix(1.0, shade, 0.5);`,
      )
      .replace("#include <dithering_fragment>", `#include <dithering_fragment>\n${FINISH}`);
  };
  material.customProgramCacheKey = () => "body";
  material.userData = { uniforms, color: new T.Color(finish.color), finish };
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

/** The edge lines of a solid, `width` px wide on screen, or null when it has none. */
export function toEdges(solid, material) {
  if (!solid.edges.length) return null;
  const g = new T.LineSegmentsGeometry().setPositions(solid.edges);
  return new T.LineSegments2(g, material);
}

export function edgeMaterial() {
  // Drawn a little towards the eye, so that the face beside an edge does not cut it into dashes.
  return new T.LineMaterial({
    linewidth: 1, transparent: true, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -3,
  });
}

// ------------------------------------------------------------------ fracture

function noise(x, y, z) {
  const hash = (i, j, k) => {
    const s = Math.sin(i * 127.1 + j * 311.7 + k * 74.7) * 43758.5453;
    return s - Math.floor(s);
  };
  const [i, j, k] = [Math.floor(x), Math.floor(y), Math.floor(z)];
  const [u, v, w] = [x - i, y - j, z - k].map((t) => t * t * (3 - 2 * t));
  const mix = (a, b, t) => a + (b - a) * t;
  const face = (kk) => mix(
    mix(hash(i, j, kk), hash(i + 1, j, kk), u),
    mix(hash(i, j + 1, kk), hash(i + 1, j + 1, kk), u),
    v,
  );
  return mix(face(k), face(k + 1), w) * 2 - 1;
}

/** A copy of a solid whose cut face is rough: split fine and moved up to `depth` mm along
 *  `normal`. The outline stays, and both halves of a break get the same surface. */
export function roughen(solid, normal, depth) {
  const { positions, normals, index, cut } = solid;
  if (!cut?.some(Boolean)) return solid;
  const at = (i) => [positions[3 * i], positions[3 * i + 1], positions[3 * i + 2]];
  const key = (p) => p.map((x) => Math.round(x * 1000)).join();
  const faces = [];
  const out = { positions: [], normals: [], cut: [] };
  const push = (p, n, flag) => {
    out.positions.push(...p);
    out.normals.push(...n);
    out.cut.push(flag);
  };
  for (let t = 0; t < index.length; t += 3) {
    const corners = [index[t], index[t + 1], index[t + 2]];
    if (corners.every((i) => cut[i])) faces.push(corners.map(at));
    else for (const i of corners) push(at(i), [normals[3 * i], normals[3 * i + 1], normals[3 * i + 2]], cut[i]);
  }
  // An edge of the face that only one triangle has is its outline, and must not move.
  const used = new Map();
  const edgeKey = (a, b) => [key(a), key(b)].sort().join(" ");
  let longest = 0;
  for (const f of faces) {
    for (let k = 0; k < 3; k++) {
      const [a, b] = [f[k], f[(k + 1) % 3]];
      used.set(edgeKey(a, b), (used.get(edgeKey(a, b)) ?? 0) + 1);
      longest = Math.max(longest, Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]));
    }
  }
  const outline = new Set();
  for (const f of faces) {
    for (let k = 0; k < 3; k++) {
      const [a, b] = [f[k], f[(k + 1) % 3]];
      if (used.get(edgeKey(a, b)) === 1) outline.add(key(a)).add(key(b));
    }
  }
  const fine = Math.max(1, Math.min(28, Math.ceil(longest / (depth * 0.9))));
  for (const [a, b, c] of faces) {
    const border = [[b, c], [c, a], [a, b]].map(([p, q]) => used.get(edgeKey(p, q)) === 1);
    const point = (i, j) => {
      const share = [(fine - i - j) / fine, i / fine, j / fine];
      const p = [0, 1, 2].map((k) => share[0] * a[k] + share[1] * b[k] + share[2] * c[k]);
      const held = outline.has(key(p)) || share.some((s, k) => s < 1e-9 && border[k]);
      const scale = 1.3 / depth;
      const rise = held ? 0 : depth * (0.7 * noise(p[0] * scale * 0.45, p[1] * scale * 0.45, p[2] * scale * 0.45)
        + 0.3 * noise(p[0] * scale * 1.3, p[1] * scale * 1.3, p[2] * scale * 1.3));
      return p.map((x, k) => x + normal[k] * rise);
    };
    const small = (p, q, r) => {
      const [u, v] = [q.map((x, k) => x - p[k]), r.map((x, k) => x - p[k])];
      const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
      const long = Math.hypot(...n) || 1;
      for (const corner of [p, q, r]) push(corner, n.map((x) => x / long), 1);
    };
    for (let i = 0; i < fine; i++) {
      for (let j = 0; i + j < fine; j++) {
        small(point(i, j), point(i + 1, j), point(i, j + 1));
        if (i + j < fine - 1) small(point(i + 1, j), point(i + 1, j + 1), point(i, j + 1));
      }
    }
  }
  return {
    ...solid,
    positions: Float32Array.from(out.positions),
    normals: Float32Array.from(out.normals),
    cut: Float32Array.from(out.cut),
    index: Uint32Array.from({ length: out.cut.length }, (_, i) => i),
  };
}

// ------------------------------------------------------------------ the studio

/** Soft light from all round, as in a photo studio, made from a few bright panels. */
export function makeStudio(renderer) {
  const scene = new T.Scene();
  const dome = new T.SphereGeometry(20, 32, 16);
  const { position } = dome.attributes;
  const shades = [];
  for (let i = 0; i < position.count; i++) {
    const up = position.getZ(i) / 20;
    // A dim horizon under a bright sky and over a lighter floor: what polished metal mirrors.
    const v = up > 0 ? 0.16 + 0.7 * Math.sqrt(up) : 0.16 + 0.3 * Math.sqrt(-up);
    shades.push(v, v, v * 1.02);
  }
  dome.setAttribute("color", new T.Float32BufferAttribute(shades, 3));
  scene.add(new T.Mesh(dome, new T.MeshBasicMaterial({ vertexColors: true, side: T.BackSide })));
  const panel = (strength, wide, tall, at, tint = [1, 1, 1]) => {
    const material = new T.MeshBasicMaterial({ side: T.DoubleSide });
    material.color.setRGB(...tint).multiplyScalar(strength);
    const mesh = new T.Mesh(new T.PlaneGeometry(wide, tall), material);
    mesh.position.set(...at);
    mesh.lookAt(0, 0, 0);
    scene.add(mesh);
  };
  panel(3.2, 9, 9, [1, -3, 10]); // the soft box overhead
  panel(2.4, 3, 11, [-10, -4, 3], [1, 0.98, 0.95]);
  panel(1.3, 2, 11, [10, 3, 2], [0.93, 0.96, 1]);
  panel(1.6, 10, 2, [3, 10, 5]);
  panel(0.7, 8, 3, [6, -9, -1]);
  const generator = new T.PMREMGenerator(renderer);
  const { texture } = generator.fromScene(scene, 0.035);
  generator.dispose();
  scene.traverse((o) => {
    o.geometry?.dispose();
    o.material?.dispose();
  });
  return texture;
}

/** A colour that a shader of our own writes to the screen as it stands. */
export const raw = (css) => new T.Color().setStyle(css, T.LinearSRGBColorSpace);

const FULL = "varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }";

/** What stands behind everything: a quiet gradient, a little lighter behind the model, and thin lines
 *  on the floor, every tenth a little stronger, gone towards the edge and where they would crowd. The
 *  floor is worked out for each pixel here, so that nothing has to be laid over the whole view. */
export function makeBackdrop() {
  const mesh = new T.Mesh(
    new T.PlaneGeometry(2, 2),
    new T.ShaderMaterial({
      depthTest: false,
      depthWrite: false,
      uniforms: {
        top: { value: new T.Color() }, bottom: { value: new T.Color() }, glow: { value: new T.Color() },
        centre: { value: new T.Vector2(0.5, 0.5) }, aspect: { value: 1 },
        grid: { value: 1 }, step: { value: 10 }, middle: { value: new T.Vector3() }, radius: { value: 100 },
        colour: { value: new T.Color() }, minor: { value: 0.1 }, major: { value: 0.2 },
      },
      vertexShader: `varying vec2 vUv; varying vec3 vRay;
        void main() {
          vUv = uv;
          vec4 far = inverse(projectionMatrix) * vec4(position.xy, 1.0, 1.0);
          vRay = transpose(mat3(viewMatrix)) * (far.xyz / far.w);
          gl_Position = vec4(position.xy, 0.0, 1.0);
        }`,
      fragmentShader: `varying vec2 vUv; varying vec3 vRay;
        uniform vec3 top; uniform vec3 bottom; uniform vec3 glow; uniform vec2 centre; uniform float aspect;
        uniform float grid; uniform float step; uniform vec3 middle; uniform float radius;
        uniform vec3 colour; uniform float minor; uniform float major;
        // Cover of a line one pixel wide at each whole number, gone when they are a few pixels apart.
        // "w" is how much of the way to the next line a pixel takes, across and along.
        float lines(vec2 x, vec2 w) {
          vec2 d = abs(fract(x - 0.5) - 0.5) / w;
          vec2 on = clamp(1.1 - d, 0.0, 1.0) * (1.0 - smoothstep(0.1, 0.34, w));
          return max(on.x, on.y);
        }
        void main() {
          vec3 shown = mix(bottom, top, smoothstep(0.0, 1.0, vUv.y));
          vec2 d = (vUv - centre) * vec2(aspect, 1.0) / max(aspect, 1.0);
          shown = mix(shown, glow, 0.85 * exp(-5.5 * dot(d, d)));
          float far = (middle.z - cameraPosition.z) / vRay.z;
          vec2 at = cameraPosition.xy + vRay.xy * far - middle.xy;
          vec2 x = (at + middle.xy) / step;
          vec2 w = max(fwidth(x), 1e-6);
          float fade = far > 0.0 ? grid * (1.0 - smoothstep(0.25, 1.0, length(at) / radius)) : 0.0;
          if (fade > 0.0) shown = mix(shown, colour, max(lines(x, w) * minor, lines(x * 0.1, w * 0.1) * major) * fade);
          float speck = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
          gl_FragColor = vec4(shown + (speck - 0.5) / 255.0, 1.0);
        }`,
    }),
  );
  mesh.renderOrder = -10;
  mesh.frustumCulled = false;
  return mesh;
}

const SIDE = 256; // px of the contact shadow's picture

/** The soft dark patch where parts come close to the floor: their shapes seen from below,
 *  darker the lower they are, blurred and laid on the floor. */
export class ContactShadow {
  constructor() {
    const target = () => new T.WebGLRenderTarget(SIDE, SIDE, { depthBuffer: true });
    this.targets = [target(), target()];
    this.camera = new T.OrthographicCamera();
    this.camera.layers.set(2);
    this.height = new T.ShaderMaterial({
      side: T.DoubleSide,
      clipping: true,
      uniforms: { floor: { value: 0 }, reach: { value: 1 } },
      vertexShader: `varying float vUp; uniform float floor; uniform float reach;
        #include <clipping_planes_pars_vertex>
        void main() { vec4 w = modelMatrix * vec4(position, 1.0);
          vUp = clamp((w.z - floor) / reach, 0.0, 1.0);
          vec4 mvPosition = viewMatrix * w;
          gl_Position = projectionMatrix * mvPosition;
          #include <clipping_planes_vertex>
        }`,
      fragmentShader: `varying float vUp;
        #include <clipping_planes_pars_fragment>
        void main() {
          #include <clipping_planes_fragment>
          float a = 1.0 - vUp; gl_FragColor = vec4(0.0, 0.0, 0.0, a * a); }`,
    });
    this.blur = new T.ShaderMaterial({
      depthTest: false,
      depthWrite: false,
      blending: T.NoBlending,
      uniforms: { map: { value: null }, step: { value: new T.Vector2() } },
      vertexShader: FULL,
      fragmentShader: `varying vec2 vUv; uniform sampler2D map; uniform vec2 step;
        void main() {
          float sum = 0.0;
          float total = 0.0;
          for (int i = -6; i <= 6; i++) {
            float w = exp(-float(i * i) / 16.0);
            sum += w * texture2D(map, vUv + step * float(i)).a;
            total += w;
          }
          gl_FragColor = vec4(0.0, 0.0, 0.0, sum / total);
        }`,
    });
    this.quad = new T.Scene();
    this.quad.add(new T.Mesh(new T.PlaneGeometry(2, 2), this.blur));
    this.flat = new T.OrthographicCamera();
    this.mesh = new T.Mesh(
      new T.PlaneGeometry(1, 1),
      new T.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        uniforms: { map: { value: this.targets[0].texture }, strength: { value: 0.5 } },
        vertexShader: `varying vec2 vUv;
          void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
        // The camera below sees the floor mirrored.
        fragmentShader: `varying vec2 vUv; uniform sampler2D map; uniform float strength;
          void main() { gl_FragColor = vec4(0.0, 0.0, 0.0, texture2D(map, vec2(1.0 - vUv.x, vUv.y)).a * strength); }`,
      }),
    );
    this.mesh.renderOrder = -2;
  }

  /** Leave out of the shadow what a section takes away, or nothing when `planes` is null. */
  cut(planes) {
    if (Boolean(planes) !== Boolean(this.height.clippingPlanes)) this.height.needsUpdate = true;
    this.height.clippingPlanes = planes;
  }

  /** Draw the patch anew for the parts of `scene` (those on layer 2), over `box` at height `floor`. */
  update(renderer, scene, box, floor, size) {
    const wide = Math.max(box.max.x - box.min.x, box.max.y - box.min.y) + size * 0.4;
    const reach = size * 0.16;
    const { camera } = this;
    const [x, y] = [(box.min.x + box.max.x) / 2, (box.min.y + box.max.y) / 2];
    Object.assign(camera, { left: -wide / 2, right: wide / 2, top: wide / 2, bottom: -wide / 2, near: 0, far: reach * 2 });
    camera.position.set(x, y, floor - reach * 0.01);
    camera.up.set(0, 1, 0);
    camera.lookAt(x, y, floor + reach);
    camera.updateProjectionMatrix();
    this.mesh.position.set(x, y, floor + size * 0.0008);
    this.mesh.scale.set(wide, wide, 1);
    this.height.uniforms.floor.value = floor;
    this.height.uniforms.reach.value = reach;

    const [a, b] = this.targets;
    const colour = renderer.getClearColor(new T.Color());
    const alpha = renderer.getClearAlpha();
    renderer.setClearColor("black", 0);
    scene.overrideMaterial = this.height;
    renderer.setRenderTarget(a);
    renderer.render(scene, camera);
    scene.overrideMaterial = null;
    const pass = (from, to, dx, dy) => {
      this.blur.uniforms.map.value = from.texture;
      this.blur.uniforms.step.value.set(dx / SIDE, dy / SIDE);
      renderer.setRenderTarget(to);
      renderer.render(this.quad, this.flat);
    };
    const spread = (size * 0.0045 * SIDE) / wide; // px of the patch between taps
    for (const s of [spread, spread * 0.45]) {
      pass(a, b, s, 0);
      pass(b, a, 0, s);
    }
    renderer.setRenderTarget(null);
    renderer.setClearColor(colour, alpha);
  }
}
