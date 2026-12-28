// What gives the picture depth: soft shade in corners and between parts, and, once the view is still,
// the average of a few frames taken from slightly different places. That smooths every edge and
// softens the shadows as a wide lamp would, and costs nothing while the view moves.

import * as T from "./vendor/three.js";

const FULL = "varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }";

/** Fills a target with what a shader says. */
class Pass {
  constructor(fragmentShader, uniforms, more = {}) {
    this.material = new T.ShaderMaterial({
      vertexShader: FULL, fragmentShader, uniforms, depthTest: false, depthWrite: false, blending: T.NoBlending, ...more,
    });
    this.scene = new T.Scene();
    const mesh = new T.Mesh(new T.PlaneGeometry(2, 2), this.material);
    mesh.frustumCulled = false;
    this.scene.add(mesh);
    this.camera = new T.OrthographicCamera();
  }

  get uniforms() {
    return this.material.uniforms;
  }

  draw(renderer, target) {
    renderer.setRenderTarget(target);
    renderer.render(this.scene, this.camera);
  }
}

// ------------------------------------------------------------------ shade in corners

const TAPS = 6; // at each of the two reaches

/**
 * How much of the light from all round reaches each place, worked out at half size from the depth of
 * the parts alone (after McGuire's scalable ambient obscurance): once close by, for the lines where
 * parts meet, and once farther out, for the shade inside a housing.
 */
export class CornerShade {
  constructor() {
    const target = (more) => new T.WebGLRenderTarget(1, 1, { minFilter: T.NearestFilter, magFilter: T.NearestFilter, generateMipmaps: false, ...more });
    this.depth = target({ depthTexture: new T.DepthTexture(1, 1, T.UnsignedIntType) });
    this.shade = [target({ depthBuffer: false }), target({ depthBuffer: false })];
    this.normals = new T.ShaderMaterial({
      side: T.DoubleSide,
      clipping: true,
      vertexShader: `varying vec3 vWay;
        #include <clipping_planes_pars_vertex>
        void main() { vWay = normalMatrix * normal;
          vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
          gl_Position = projectionMatrix * mvPosition;
          #include <clipping_planes_vertex>
        }`,
      fragmentShader: `varying vec3 vWay;
        #include <clipping_planes_pars_fragment>
        void main() {
          #include <clipping_planes_fragment>
          gl_FragColor = vec4(normalize(gl_FrontFacing ? vWay : -vWay) * 0.5 + 0.5, 1.0); }`,
    });
    this.look = new Pass(/* glsl */ `
      varying vec2 vUv;
      uniform sampler2D depth; uniform sampler2D ways;
      uniform vec2 size; uniform vec2 wide; uniform vec2 range; // px; tangents of half the view; near and far
      uniform vec3 key; // depth of the middle, 1 / depth of the whole, turn of the pattern
      uniform vec2 reach; uniform vec2 strength; // near by and farther out, mm
      float away(vec2 at) {
        float d = textureLod(depth, at, 0.0).r;
        return range.x * range.y / (range.y - d * (range.y - range.x));
      }
      vec3 place(vec2 at) { float z = away(at); return vec3((at * 2.0 - 1.0) * wide * z, -z); }
      float open(vec3 p, vec3 n, float r, float turn, float most) {
        float disk = min(r * size.y / (2.0 * wide.y * -p.z), most);
        if (disk < 1.0) return 0.0;
        float sum = 0.0;
        for (int i = 0; i < ${TAPS}; i++) {
          float a = (float(i) + 0.5) / float(${TAPS});
          float t = turn + float(i) * 2.399963;
          vec3 v = (place(vUv + vec2(cos(t), sin(t)) * a * disk / size) - p) / r;
          float vv = dot(v, v);
          float f = max(1.0 - vv, 0.0);
          sum += f * f * f * max((dot(v, n) - 0.02) / (0.02 + vv), 0.0);
        }
        return sum / float(${TAPS});
      }
      void main() {
        float d = textureLod(depth, vUv, 0.0).r;
        if (d >= 1.0) { gl_FragColor = vec4(1.0); return; }
        vec3 p = place(vUv);
        vec3 n = normalize(textureLod(ways, vUv, 0.0).xyz * 2.0 - 1.0);
        float turn = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))) + key.z) * 6.2831853;
        float dark = strength.x * open(p, n, reach.x, turn, 48.0);
        float deep = strength.y * open(p, n, reach.y, turn + 1.7, 140.0);
        float shade = max(1.0 - dark, 0.0) * max(1.0 - deep, 0.0);
        float k = clamp((-p.z - key.x) * key.y + 0.5, 0.0, 1.0) * 255.0;
        gl_FragColor = vec4(shade, floor(k) / 255.0, fract(k), 1.0);
      }`, {
      depth: { value: this.depth.depthTexture }, ways: { value: this.depth.texture },
      size: { value: new T.Vector2() }, wide: { value: new T.Vector2() }, range: { value: new T.Vector2() },
      key: { value: new T.Vector3() }, reach: { value: new T.Vector2() }, strength: { value: new T.Vector2(2.3, 2.1) },
    });
    this.blur = new Pass(/* glsl */ `
      varying vec2 vUv; uniform sampler2D map; uniform vec2 step; uniform float sharp;
      void main() {
        vec4 here = textureLod(map, vUv, 0.0);
        if (here.g + here.b > 1.99) { gl_FragColor = here; return; } // nothing there
        float k = here.g + here.b / 255.0;
        float sum = here.r; float total = 1.0;
        for (int i = -3; i <= 3; i++) {
          if (i == 0) continue;
          vec4 s = textureLod(map, vUv + step * float(i), 0.0);
          float w = exp(-0.12 * float(i * i) - abs(s.g + s.b / 255.0 - k) * sharp);
          sum += s.r * w; total += w;
        }
        gl_FragColor = vec4(sum / total, here.gba);
      }`, { map: { value: null }, step: { value: new T.Vector2() }, sharp: { value: 1 } });
    /** Shared by the material of every part, see material.js. */
    this.uniforms = {
      uShade: { value: this.shade[0].texture }, // light that is left, and the depth it belongs to
      uShadeAt: { value: new T.Vector4(0, 0, 1, 1) }, // strength, depth of the middle, 1 / depth of the whole, sharpness
    };
  }

  /** Work it out for the parts of `scene`, those on layer 2. `middle` and `size` are of the design. */
  update(renderer, scene, camera, { middle, size, planes, turn = 0 }) {
    const full = renderer.getDrawingBufferSize(new T.Vector2());
    const [w, h] = [Math.ceil(full.x / 2), Math.ceil(full.y / 2)];
    for (const t of [this.depth, ...this.shade]) if (t.width !== w || t.height !== h) t.setSize(w, h);
    if (Boolean(planes) !== Boolean(this.normals.clippingPlanes)) this.normals.needsUpdate = true;
    this.normals.clippingPlanes = planes;

    const [colour, alpha, layers] = [renderer.getClearColor(new T.Color()), renderer.getClearAlpha(), camera.layers.mask];
    renderer.setClearColor("black", 0);
    camera.layers.set(2);
    scene.overrideMaterial = this.normals;
    renderer.setRenderTarget(this.depth);
    renderer.render(scene, camera);
    scene.overrideMaterial = null;
    camera.layers.mask = layers;

    const deep = 1 / (size * 4);
    const from = -middle.clone().applyMatrix4(camera.matrixWorldInverse).z;
    const tall = Math.tan(T.MathUtils.degToRad(camera.fov / 2));
    const { uniforms } = this.look;
    uniforms.size.value.set(w, h);
    uniforms.wide.value.set(tall * camera.aspect, tall);
    uniforms.range.value.set(camera.near, camera.far);
    uniforms.key.value.set(from, deep, turn);
    uniforms.reach.value.set(size * 0.022, size * 0.11);
    this.look.draw(renderer, this.shade[0]);
    this.blur.uniforms.sharp.value = 1 / (0.012 * size * deep);
    for (const [i, x, y] of [[0, 1 / w, 0], [1, 0, 1 / h]]) {
      this.blur.uniforms.map.value = this.shade[i].texture;
      this.blur.uniforms.step.value.set(x, y);
      this.blur.draw(renderer, this.shade[1 - i]);
    }
    renderer.setRenderTarget(null);
    renderer.setClearColor(colour, alpha);
    this.uniforms.uShadeAt.value.set(1, from, deep, 1 / (0.008 * size * deep));
  }

  off() {
    this.uniforms.uShadeAt.value.x = 0;
  }
}

/** For the fragment shader of a part: `cornerShade(z)` is the light that is left at depth `z`. The four
 *  nearest places are weighed by whether they belong to the same surface, so nothing bleeds over. */
export const CORNER_SHADE = /* glsl */ `
uniform sampler2D uShade;
uniform vec4 uShadeAt;
float cornerShade(float z) {
  if (uShadeAt.x <= 0.0) return 1.0;
  vec2 at = gl_FragCoord.xy * 0.5 - 0.5;
  ivec2 low = ivec2(floor(at));
  vec2 f = at - vec2(low);
  ivec2 most = textureSize(uShade, 0) - 1;
  float key = (z - uShadeAt.y) * uShadeAt.z + 0.5;
  float sum = 0.0;
  float total = 0.0;
  for (int i = 0; i < 4; i++) {
    ivec2 o = ivec2(i & 1, i >> 1);
    vec4 s = texelFetch(uShade, clamp(low + o, ivec2(0), most), 0);
    float w = (o.x == 1 ? f.x : 1.0 - f.x) * (o.y == 1 ? f.y : 1.0 - f.y) + 0.03;
    w *= exp(-abs(s.g + s.b / 255.0 - key) * uShadeAt.w);
    sum += s.r * w;
    total += w;
  }
  return total > 1e-4 ? mix(1.0, sum / total, uShadeAt.x) : 1.0;
}
`;

// ------------------------------------------------------------------ the average of a few frames

/** Where the frames are taken from: `lens` as a share of a pixel, `lamp` on a disk of radius 1. The
 *  first is the middle of both, which is what is drawn while the view moves. */
export const SEATS = Array.from({ length: 16 }, (_, i) => {
  if (!i) return { lens: [0, 0], lamp: [0, 0], turn: 0 };
  const [x, y] = [(i * 0.7548776662) % 1, (i * 0.5698402910) % 1];
  const [r, a] = [Math.sqrt(i / 15), i * 2.399963];
  return { lens: [x - 0.5, y - 0.5], lamp: [r * Math.cos(a), r * Math.sin(a)], turn: (i * 0.618034) % 1 };
});

/** Adds up what is on the canvas, and shows the average. */
export class Average {
  constructor() {
    this.sum = new T.WebGLRenderTarget(1, 1, { type: T.HalfFloatType, depthBuffer: false, minFilter: T.NearestFilter, magFilter: T.NearestFilter });
    this.frame = null; // a copy of the canvas
    this.taken = 0;
    this.mix = new Pass("varying vec2 vUv; uniform sampler2D map; void main() { gl_FragColor = textureLod(map, vUv, 0.0); }",
      { map: { value: null } },
      { transparent: true, blending: T.CustomBlending, blendSrc: T.ConstantAlphaFactor, blendDst: T.OneMinusConstantAlphaFactor });
    this.show = new Pass(`varying vec2 vUv; uniform sampler2D map;
      void main() { float speck = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
        vec4 mean = textureLod(map, vUv, 0.0);
        gl_FragColor = vec4(mean.rgb + (speck - 0.5) / 255.0 * mean.a, mean.a); }`, { map: { value: this.sum.texture } });
  }

  /** Take in the frame that was just drawn on the canvas, and put the average so far in its place. */
  add(renderer) {
    const size = renderer.getDrawingBufferSize(new T.Vector2());
    if (this.sum.width !== size.x || this.sum.height !== size.y) {
      this.sum.setSize(size.x, size.y);
      this.taken = 0;
    }
    if (this.frame?.image.width !== size.x || this.frame?.image.height !== size.y) {
      this.frame?.dispose();
      this.frame = new T.FramebufferTexture(size.x, size.y);
      this.taken = 0;
    }
    renderer.copyFramebufferToTexture(this.frame);
    this.taken++;
    this.mix.uniforms.map.value = this.frame;
    this.mix.material.blendAlpha = 1 / this.taken;
    const auto = renderer.autoClear;
    renderer.autoClear = false;
    this.mix.draw(renderer, this.sum);
    this.show.draw(renderer, null);
    renderer.autoClear = auto;
  }
}
