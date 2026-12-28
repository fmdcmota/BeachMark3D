// The 3D view: parts, motion, forces, risk and broken parts. It knows nothing of the panels.

import * as T from "./vendor/three.js";
import { Arrow, Labels, Pen, Sweep, arc, arrowMaterial, explodeShifts, jointSymbol } from "./marks.js";
import { openAt, shiftAt, stagesOf } from "./explode.js";
import {
  ContactShadow, edgeColor, edgeMaterial, makeBackdrop, makeMaterial, makeStudio, raw, roughen,
  setSpots, toEdges, toGeometry,
} from "./material.js";
import { Features } from "./features.js";
import { paintNotes, playInto } from "./picture.js";
import { Average, CornerShade, SEATS } from "./shade.js";
import { quantity } from "./text.js";
import { STAGE, getTheme } from "./theme.js";
import { ViewCube } from "./viewcube.js";

const VIEWS = {
  iso: [0.8, -1, 0.66],
  front: [0, -1, 0],
  back: [0, 1, 0],
  right: [1, 0, 0],
  left: [-1, 0, 0],
  top: [0, -0.001, 1],
  bottom: [0, -0.001, -1],
};
const still = matchMedia("(prefers-reduced-motion: reduce)");
const FILL = 0.92; // how much of the free part of the view the whole design takes
const ARROW = 0.24; // the longest force arrow, in sizes of the design
const KEY = new T.Vector3(-0.42, -0.5, 0.86).normalize(); // where the key light comes from
const TURN_MS = 380;
const APART_MS = 520;
const SPIN = 0.22; // rad/s of the turntable
const LAMP = 0.075; // how wide the key light is, in shares of its distance: what makes a shadow soft
const REST_MS = 90; // after which a still view is drawn finer
const SLOW_MS = 13; // for one frame: the view is then drawn more plainly while it moves
const COARSE = [0.6, 0.8]; // share of the pixels each way while things move, without and with a graphics card
const PICTURE_PX = 2400; // width of a saved picture, at least
const DRAWN_PX = 20e6; // most pixels drawn for a picture, before it is scaled down
export const NOT_DRAWN = "The parts are not drawn yet";

export class Viewer {
  constructor(root) {
    this.root = root;
    // Without a graphics card, edges are smoothed only by the average of the still view.
    const plain = drawnByHand();
    this.renderer = new T.WebGLRenderer({ antialias: !plain, stencil: true, alpha: true });
    this.renderer.localClippingEnabled = true;
    this.renderer.toneMapping = T.NeutralToneMapping; // keeps the parts' own colours
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = T.PCFShadowMap;
    this.renderer.shadowMap.autoUpdate = false; // only when a part has moved
    this.canvas = this.renderer.domElement;
    this.canvas.setAttribute("aria-label", "3D view of the mechanism");
    root.prepend(this.canvas);
    this.#makeInk();

    this.scene = new T.Scene();
    this.camera = new T.PerspectiveCamera(24, 1, 0.5, 5000);
    this.camera.up.set(0, 0, 1);
    this.controls = new T.OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = !still.matches;
    // As in CAD: the middle button turns (with Ctrl it moves the view), and the wheel zooms to
    // where the pointer is.
    this.controls.zoomToCursor = true;
    this.controls.mouseButtons = { LEFT: 0, MIDDLE: 0, RIGHT: 2 }; // 0 turns, 2 moves
    this.controls.dampingFactor = 0.085;
    this.controls.addEventListener("change", () => this.invalidate());
    this.controls.addEventListener("start", () => {
      this.tween = this.framed = null;
      this.held = true;
    });
    this.controls.addEventListener("end", () => {
      this.held = false;
      if (this.spinning) this.invalidate();
    });
    this.#light(plain);
    this.#makeOutline();
    this.corners = new CornerShade();
    this.average = new Average();
    // 2: everything. 1: the shade in corners waits until the view is still. 0: so do most of the pixels.
    this.fine = this.finest = plain ? 0 : 2;
    this.timing = { at: 0, times: [], query: null };
    this.thick = 1; // px of a pixel of the drawing, for the edges

    this.world = new T.Group(); // everything that belongs to the design
    this.marks = new T.Group(); // everything drawn over it
    this.backdrop = makeBackdrop();
    this.ground = new T.Mesh(new T.PlaneGeometry(1, 1), new T.ShadowMaterial({ depthWrite: false }));
    this.ground.receiveShadow = true;
    this.ground.renderOrder = -1;
    this.contact = new ContactShadow();
    this.scene.add(this.backdrop, this.contact.mesh, this.ground, this.world, this.marks);
    this.step = 10; // mm between the lines of the grid
    this.#makeArrows();
    this.#makeGuides();

    const overlay = document.createElement("div");
    overlay.className = "labels";
    root.append(overlay);
    this.labels = new Labels(overlay);
    this.cube = new ViewCube(root, {
      lookFrom: (direction) => this.look(direction),
      orbit: (dx, dy) => this.orbit(dx, dy),
    });
    new MutationObserver(() => (this.cube.root.hidden = this.canvas.hidden))
      .observe(this.canvas, { attributeFilter: ["hidden"] });

    this.bodies = new Map();
    this.joints = new Map();
    this.options = {
      mode: "solid", forces: true, joints: true, paths: false, grid: true, explode: 0, section: null,
    };
    this.clip = new T.Plane(new T.Vector3(0, 1, 0), 0);
    this.cut = null; // the axis cut across, and which side was taken away
    this.hidden = new Set(); // names of parts
    this.size = 100;
    this.centre = new T.Vector3();
    this.box = null;
    this.points = []; // what a view of all of it must hold, and the same by part
    this.spread = new Map();
    this.apart = 0; // how far the parts are pulled apart now, from 0 to 1
    this.layout = null; // where each part goes when they are, see explodeShifts
    this.phase = 0;
    this.selected = [];
    // What lies over the view, in px: strips along its sides, and blocks in its corners.
    this.room = { top: 0, right: 0, bottom: 0, left: 0, corners: [] };
    this.frame = null; // the size of a picture being made, instead of that of the view
    this.handlers = {};
    this.tool = null; // {move, press, leave}: takes the pointer instead of choosing, as measuring does
    this.painters = new Set(); // paint(pen, onScreen) draws lines over the model, after the joints
    this.after = new Set(); // called when all is drawn, for what stands beside the model on the page
    this.prints = new Set(); // painters that are drawn into pictures as well
    this.pace = 0; // px a second that the model moves across the screen as the view turns
    this.#listen();
    this.setTheme();
    this.canvas.addEventListener("webglcontextrestored", () => this.#restore());
    new ResizeObserver(() => this.#resize()).observe(root);
    this.#resize();
  }

  on(name, fn) {
    this.handlers[name] = fn;
  }

  /** The size in px of what is being drawn on. */
  get view() {
    return this.frame ?? this.shown;
  }

  /** Say what lies over the view. A fitted design is moved out from under it. */
  setRoom(room) {
    const next = { top: 0, right: 0, bottom: 0, left: 0, corners: [], ...room };
    if (JSON.stringify(next) === JSON.stringify(this.room)) return;
    this.room = next;
    if (this.framed && this.box) this.look(this.framed);
  }

  /** A studio all round, one key light that casts the shadows, and a weak light from the
   *  camera so that no side of a part is ever in the dark. */
  #light(plain) {
    this.studio = makeStudio(this.renderer);
    this.scene.environment = this.studio;
    this.scene.environmentIntensity = 0.96;
    this.key = new T.DirectionalLight("white", 2.2);
    this.key.castShadow = true;
    this.key.shadow.mapSize.setScalar(plain ? 1024 : 2048);
    this.key.shadow.radius = 4;
    const fill = new T.DirectionalLight("white", 0.65);
    fill.position.set(0.5, 0.35, 1);
    fill.target = this.camera;
    this.camera.add(fill);
    this.scene.add(this.camera, this.key, this.key.target);
  }

  /** After the graphics context was lost, what was drawn into textures is gone: draw it again. */
  #restore() {
    this.studio.dispose();
    this.studio = makeStudio(this.renderer);
    this.scene.environment = this.studio;
    for (const { material } of this.bodies.values()) {
      if (!material.envMap) continue;
      material.envMap = this.studio;
      material.needsUpdate = true;
    }
    this.timing = { at: 0, times: [], query: null };
    this.stale = true;
    this.invalidate();
  }

  /** Force arrows and the torque arc are solids of their own, drawn over the model. */
  #makeArrows() {
    this.over = new T.Scene();
    this.inks = {
      full: arrowMaterial(), rim: arrowMaterial(true), faint: arrowMaterial(), faintRim: arrowMaterial(true),
      held: arrowMaterial(), heldRim: arrowMaterial(true), // forces at joints stand behind the loads
    };
    this.inks.held.uniforms.opacity.value = this.inks.heldRim.uniforms.opacity.value = 0.68;
    this.inks.faint.uniforms.opacity.value = this.inks.faintRim.uniforms.opacity.value = 0.28;
    this.sweep = new Sweep(this.inks.full, this.inks.rim);
    this.over.add(this.sweep.group);
  }

  /** Dashed lines from where each part belongs to where it has been taken. */
  #makeGuides() {
    this.guides = new T.LineSegments(
      new T.BufferGeometry(),
      new T.LineDashedMaterial({ transparent: true, opacity: 0.55, depthWrite: false, toneMapped: false }),
    );
    this.guides.frustumCulled = false;
    this.guides.visible = false;
    this.scene.add(this.guides);
  }

  /** The canvas over the model that the forces and joints are painted on. */
  #makeInk() {
    this.ink = document.createElement("canvas");
    this.ink.setAttribute("aria-hidden", "true");
    this.ink.style.cssText = "position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none";
    this.canvas.after(this.ink);
    this.pen = new Pen(this.ink.getContext("2d"));
    new MutationObserver(() => (this.ink.hidden = this.canvas.hidden))
      .observe(this.canvas, { attributeFilter: ["hidden"] });
  }

  /** To outline a part: draw its shape aside, then colour the pixels just outside the shape. */
  #makeOutline() {
    const mask = new T.WebGLRenderTarget(1, 1, { samples: 4 });
    const rim = new T.ShaderMaterial({
      transparent: true,
      depthTest: false,
      depthWrite: false,
      uniforms: {
        mask: { value: mask.texture }, pixel: { value: new T.Vector2() },
        width: { value: 2 }, colour: { value: new T.Color() },
      },
      vertexShader: "varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }",
      fragmentShader: `varying vec2 vUv; uniform sampler2D mask; uniform vec2 pixel;
        uniform float width; uniform vec3 colour;
        void main() {
          float near = 0.0;
          for (int i = 0; i < 16; i++) {
            float a = float(i) * 0.3926991;
            near = max(near, texture2D(mask, vUv + vec2(cos(a), sin(a)) * pixel * width).r);
          }
          gl_FragColor = vec4(colour, near * (1.0 - texture2D(mask, vUv).r));
        }`,
    });
    const scene = new T.Scene();
    scene.add(new T.Mesh(new T.PlaneGeometry(2, 2), rim));
    const flat = new T.MeshBasicMaterial({ color: "white", side: T.DoubleSide });
    this.outline = { mask, rim, scene, flat, camera: new T.OrthographicCamera() };
  }

  // ---------------------------------------------------------------- the design

  /** Show a design. `solids` maps body names to solids; missing ones are left out. */
  setDesign(design, solids, { keepView = false } = {}) {
    this.#clear();
    if (!keepView) this.hidden.clear();
    this.motion = null;
    this.layout = null;
    this.design = design;
    design.bodies.forEach((body, i) => {
      const group = new T.Group();
      group.name = body.name;
      const entry = { body, group, material: makeMaterial(body, i, this.corners.uniforms), rest: poseOf(body.placement) };
      // Metal has no colour but what it mirrors, so it is shown more of the studio.
      if (entry.material.metalness > 0.5) {
        entry.material.envMap = this.studio;
        entry.material.envMapIntensity = 1.35;
      }
      const solid = solids.get(body.name);
      if (solid) this.#dress(entry, solid);
      applyPose(group, entry.rest);
      group.visible = !this.hidden.has(body.name);
      this.world.add(group);
      this.bodies.set(body.name, entry);
    });
    this.#measure();
    for (const joint of design.joints) {
      if (joint.kind === "fixed") continue;
      const mark = new T.Object3D(); // where the joint is now
      const rest = poseOf(joint);
      const patch = this.#patch(joint);
      const halo = patch && makeHalo(joint.measured.d);
      if (patch) this.marks.add(patch, halo);
      this.joints.set(joint.name, { joint, mark, patch, halo, rest, symbol: jointSymbol(joint.kind) });
    }
    this.setMotion(design.motion ?? null);
    this.setOptions({});
    if (!keepView) this.home(false);
  }

  /** The surface inside a joint that carries the load. It shows through the parts. */
  #patch({ measured }) {
    if (!measured?.d || !measured.length) return null;
    const shape = new T.CylinderGeometry(measured.d / 2, measured.d / 2, measured.length, 40, 1, true);
    shape.rotateX(Math.PI / 2);
    const patch = new T.Mesh(
      shape,
      new T.MeshBasicMaterial({
        transparent: true, depthTest: false, depthWrite: false, side: T.DoubleSide, toneMapped: false,
      }),
    );
    patch.renderOrder = 11;
    patch.visible = false;
    return patch;
  }

  #dress(entry, solid) {
    this.#uncap(entry);
    free(entry.group, entry.material);
    entry.group.clear();
    entry.outer = entry.features = null;
    entry.solid = solid;
    // Metal is brushed along the longest side of the part.
    const spans = solid.bounds ? [0, 1, 2].map((i) => solid.bounds.max[i] - solid.bounds.min[i]) : [1, 0, 0];
    const long = spans.indexOf(Math.max(...spans));
    entry.material.userData.uniforms.uBrush.value.set(+(long === 0), +(long === 1), +(long === 2));
    entry.mesh = new T.Mesh(toGeometry(solid), entry.material);
    entry.mesh.userData.ref = { kind: "body", name: entry.body.name };
    entry.mesh.castShadow = entry.mesh.receiveShadow = true;
    entry.mesh.layers.enable(2); // seen by the contact shadow
    entry.pen = edgeMaterial();
    entry.lines = toEdges(solid, entry.pen);
    entry.group.add(entry.mesh, ...(entry.lines ? [entry.lines] : []));
  }

  /** New shapes for the same design, such as while a size is dragged. */
  setSolid(name, solid) {
    const entry = this.bodies.get(name);
    if (!entry) return;
    this.#dress(entry, solid);
    this.layout = null;
    this.setOptions({});
  }

  #clear() {
    free(this.world);
    free(this.marks);
    this.world.clear();
    this.marks.clear();
    this.labels.clear();
    this.bodies.clear();
    this.joints.clear();
    this.#dropArrows();
    this.loads = this.turn = this.paths = this.hovered = null;
    this.selected = [];
    this.broken = null;
    this.lastHit = null; // the last place pointed at on a part, in mm
    this.showAxis(null);
    this.pair = this.hatched = null;
  }

  /** Where the design is, and how large, over its whole motion. */
  #measure() {
    const box = new T.Box3();
    const part = new T.Box3();
    const motion = this.motion ?? this.design.motion;
    for (const [name, { mesh, rest }] of this.bodies) {
      const track = motion?.bodies[name];
      const step = Math.ceil((track?.pos.length ?? 1) / 12);
      const poses = track ? track.pos.map((pos, i) => ({ pos, quat: track.quat[i] })) : [rest];
      for (const pose of [rest, ...poses.filter((_, i) => i % step === 0)]) {
        if (mesh) box.union(part.copy(mesh.geometry.boundingBox).applyMatrix4(matrixOf(pose)));
        else box.expandByPoint(new T.Vector3(...pose.pos));
      }
    }
    for (const joint of this.design.joints) {
      for (const pos of motion?.joints[joint.name]?.pos ?? [joint.pos]) box.expandByPoint(part.min.set(...pos));
    }
    if (box.isEmpty()) box.expandByPoint(part.min.set(0, 0, 0));
    if (![...this.bodies.values()].some((b) => b.mesh)) box.expandByScalar(20); // nothing drawn but joints
    this.box = box;
    box.getCenter(this.centre);
    this.size = Math.max(box.getSize(new T.Vector3()).length(), 1);
    const s = this.size;
    this.camera.near = s / 100;
    this.camera.far = s * 40;
    this.controls.minDistance = s * 0.12;
    this.controls.maxDistance = s * 10;
    this.#outer(motion);
    this.step = round(Math.max(box.max.x - box.min.x, box.max.y - box.min.y, s * 0.4) / 16);
    this.#standOn();
  }

  /** The outermost points of each part over its motion: what a view of all of it must hold. */
  #outer(motion) {
    this.points = [];
    this.spread = new Map(); // by part, so that they go with it when it is taken away
    for (const [name, entry] of this.bodies) {
      if (!entry.mesh) continue;
      entry.outer ??= outermost(entry.solid.positions);
      const track = motion?.bodies[name];
      const step = Math.ceil((track?.pos.length ?? 1) / 12);
      const poses = track ? track.pos.map((pos, i) => ({ pos, quat: track.quat[i] })) : [entry.rest];
      const found = [];
      for (const pose of poses.filter((_, i) => i % step === 0)) {
        const matrix = matrixOf(pose);
        for (const p of entry.outer) found.push(p.clone().applyMatrix4(matrix));
      }
      this.spread.set(name, found);
    }
    for (const joint of this.design.joints) {
      for (const pos of motion?.joints[joint.name]?.pos ?? [joint.pos]) this.points.push(new T.Vector3(...pos));
    }
    if (!this.spread.size) {
      for (let i = 0; i < 8; i++) this.points.push(corner(this.box, i, new T.Vector3()));
    }
  }

  /** Every point to be framed, with the parts `apart` of the way out. */
  #framing(apart) {
    const out = [...this.points];
    for (const [name, points] of this.spread) {
      if (apart && this.layout?.has(name)) {
        const by = new T.Vector3(...shiftAt(this.stages, name, apart));
        for (const p of points) out.push(p.clone().add(by));
      }
      else out.push(...points);
    }
    if (!apart) out.push(...this.#arrowReach());
    return out;
  }

  /** Where the force arrows end over the cycle, so that a fitted view holds them. */
  #arrowReach() {
    const out = [];
    const [at, force] = [new T.Vector3(), new T.Vector3()];
    for (const a of this.arrows ?? []) {
      for (let i = 0; i < 24; i++) {
        sample(a.at, i / 24, at);
        sample(a.force, i / 24, force);
        const share = force.length() / this.most;
        if (share <= 0.01) continue;
        force.normalize().multiplyScalar(this.size * ARROW * (a.into ? 1 : 0.7) * share ** 0.75);
        out.push(a.into ? at.clone().sub(force) : at.clone().add(force));
      }
    }
    return out;
  }

  /** Lay the floor, its shadows and the key light under and over the design as it now stands. */
  #standOn() {
    const box = this.box.clone();
    if (this.apart && this.layout) {
      const part = new T.Box3();
      for (const [name, entry] of this.bodies) {
        if (entry.mesh && this.layout.has(name)) {
          part.setFromPoints(this.spread.get(name)).translate(this.#shift(name));
          box.union(part);
        }
      }
    }
    this.bounds = box;
    const s = this.size;
    const floor = box.min.z - s * 0.002;
    const middle = box.getCenter(new T.Vector3());
    const reach = Math.max(box.max.x - box.min.x, box.max.y - box.min.y) / 2 + s * 0.9;

    const { uniforms } = this.backdrop.material;
    uniforms.step.value = this.step;
    uniforms.middle.value.set(middle.x, middle.y, floor);
    uniforms.radius.value = reach;

    this.ground.position.set(middle.x, middle.y, floor + s * 0.0004);

    const radius = box.getSize(new T.Vector3()).length() / 2;
    this.lampAt = KEY.clone().multiplyScalar(radius * 3); // from the middle of the design
    this.key.position.copy(middle).add(this.lampAt);
    this.key.target.position.copy(middle);
    const { shadow } = this.key;
    const half = radius * 1.25;
    this.ground.scale.set((2 * half) / KEY.z, (2 * half) / KEY.z, 1); // no farther than shadows are drawn
    Object.assign(shadow.camera, { left: -half, right: half, top: half, bottom: -half, near: radius, far: radius * 5.5 });
    shadow.camera.updateProjectionMatrix();
    shadow.normalBias = half / 260;
    shadow.bias = -0.0002;
    this.floor = floor;
    this.stale = true; // the shadows
  }

  /** Take the colours of the theme, and from the page the colour of selection. */
  setTheme() {
    const styles = getComputedStyle(this.root);
    const colour = (name) => styles.getPropertyValue(name).trim();
    const stage = (this.stage = STAGE[getTheme()] ?? STAGE.light);
    this.colours = { accent: stage.ink };
    this.renderer.setClearColor(stage.bottom, 1);
    this.pen.rim = stage.rim;
    const back = this.backdrop.material.uniforms;
    for (const name of ["top", "bottom", "glow"]) back[name].value.copy(raw(stage[name]));
    back.colour.value.copy(raw(stage.grid));
    back.minor.value = stage.minor;
    back.major.value = stage.major;
    this.ground.material.opacity = stage.shadow;
    for (const [name, material] of Object.entries(this.inks)) {
      material.uniforms.colour.value.copy(raw(name.endsWith("im") ? stage.rim : stage.ink));
    }
    this.guides.material.color.set(stage.ink);
    for (const { material } of this.bodies.values()) material.userData.uniforms.uNeutral.value.set(stage.neutral);
    this.outline.rim.uniforms.colour.value.copy(raw(this.colours.accent));
    this.paths?.children.forEach((line) => line.material.color.set(stage.ink));
    this.#highlight();
    this.invalidate();
  }

  // ---------------------------------------------------------------- how it is shown

  setOptions(change) {
    const o = Object.assign(this.options, change);
    const xray = o.mode === "xray";
    for (const [name, { mesh, pen, material }] of this.bodies) {
      const { uniforms } = material.userData;
      const faded = !xray && this.loose?.has(name); // nothing moves it
      uniforms.uRisk.value = o.mode === "risk" ? 1 : 0;
      uniforms.uXray.value = xray ? 1 : 0;
      uniforms.uNeutral.value.set(this.stage.neutral);
      material.transparent = xray || faded;
      material.opacity = xray ? 0.17 : faded ? 0.3 : 1;
      material.depthWrite = !xray && !faded;
      material.side = xray ? T.FrontSide : T.DoubleSide;
      material.clippingPlanes = o.section ? [this.clip] : null;
      material.needsUpdate = true;
      if (!mesh) continue;
      mesh.castShadow = !xray && o.mode !== "wire";
      // Wireframe: the surface is not drawn, the edges are.
      material.visible = o.mode !== "wire";
      pen.clippingPlanes = material.clippingPlanes;
      pen.needsUpdate = true;
    }
    if (o.section) this.#cutAt(o.section);
    this.contact.cut(o.section ? [this.clip] : null); // what is taken away throws no shadow
    for (const entry of this.bodies.values()) this.#capped(entry, Boolean(o.section) && !xray && o.mode !== "wire");
    this.#highlight();
    this.#glow();
    if (this.paths) this.paths.visible = o.paths;
    this.backdrop.material.uniforms.grid.value = o.grid ? 1 : 0;
    this.contact.mesh.material.uniforms.strength.value = this.stage.contact * (xray ? 0.45 : 1);
    if ("explode" in change) this.#takeApart(change.explode);
    this.stale = true;
    this.setPhase(this.phase);
  }

  /** Have parts that are on their way apart or together arrive at once, as before a picture. */
  settle() {
    if (!this.slide) return;
    this.apart = this.slide.to;
    this.slide = null;
    this.setPhase(this.phase);
  }

  /** Draw these parts faded: nothing moves them. */
  setLoose(names) {
    const next = new Set(names);
    if (next.size === (this.loose?.size ?? 0) && names.every((n) => this.loose?.has(n))) return;
    this.loose = next;
    if (this.design) this.setOptions({});
  }

  /** A point of the model in the axes of a part as it is shown, for `pathOf`. */
  toPart(name, point) {
    return this.bodies.get(name).group.worldToLocal(point.clone());
  }

  /** A point [x, y, z] in mm on the screen, in px of the view, or null when it is behind the eye. */
  screenOf(point) {
    return this.#onScreen(P2.set(...point));
  }

  /** Where that point is seen at each step of the motion: [x, y] in px, or null behind the eye. */
  pathOf(name, local) {
    const track = this.motion.bodies[name];
    const [at, turn] = [new T.Vector3(), new T.Quaternion()];
    return track.pos.map((pos, i) => this.#onScreen(at.copy(local).applyQuaternion(turn.set(...track.quat[i])).add(P2.set(...pos))));
  }

  /** Ease the parts to `to` of the way apart. Small steps, as from the slider, come at once. */
  #takeApart(to) {
    if (to > 0 && !this.apart) this.layout = null; // from where the parts are now
    if (to > 0 && this.design) this.#layOut();
    const small = Math.abs(to - this.apart) < 0.12;
    this.slide = small || still.matches || !this.design ? null : { began: performance.now(), from: this.apart, to };
    if (!this.slide) this.apart = to;
    if (!this.design) return;
    this.#standOn();
    // The parts stay in view, seen from where they are seen now.
    const way = this.framed ?? this.camera.position.clone().sub(this.controls.target).toArray();
    this.look(way, !small, to);
  }

  /** Work out where each part goes, from the pose the design is in now. */
  #layOut() {
    if (this.layout) return;
    const boxes = new Map();
    for (const [name, { mesh }] of this.bodies) {
      if (!mesh) continue;
      const box = mesh.geometry.boundingBox.clone().applyMatrix4(this.#poseNow(name));
      boxes.set(name, { min: box.min.toArray(), max: box.max.toArray() });
    }
    const joints = this.design.joints.map((joint) => {
      const { point, axis } = this.#jointNow(joint);
      return { parent: joint.parent, child: joint.child, closure: joint.closure, pos: point.toArray(), axis: axis.toArray() };
    });
    const found = explodeShifts(boxes, joints, this.size * 0.055);
    this.layout = new Map([...found].map(([name, by]) => [name, new T.Vector3(...by)]));
    this.stages = stagesOf(found, joints);
  }

  /** Where a joint and its axis are now, carried by the part it holds, before any taking apart. */
  #jointNow(joint) {
    const entry = this.bodies.get(joint.child);
    const point = new T.Vector3(...joint.pos);
    const axis = new T.Vector3(0, 0, 1).applyQuaternion(new T.Quaternion(...joint.quat));
    if (!entry) return { point, axis };
    const back = matrixOf(entry.rest).invert();
    point.applyMatrix4(back);
    axis.transformDirection(back);
    const now = this.#poseNow(joint.child);
    return { point: point.applyMatrix4(now), axis: axis.transformDirection(now) };
  }

  /** The matrix of where a part is at this point of the motion, not taken apart. */
  #poseNow(name) {
    const track = this.motion?.bodies[name];
    if (track) between(track, this.phase, H);
    else applyPose(H, this.bodies.get(name).rest);
    H.updateMatrix();
    return H.matrix;
  }

  /** How far a part is from where it belongs, now. */
  #shift(name) {
    return this.layout ? new T.Vector3(...shiftAt(this.stages, name, this.apart)) : new T.Vector3();
  }

  #layGuides() {
    this.guides.visible = this.apart > 0 && Boolean(this.layout);
    if (!this.guides.visible) return;
    const ends = [];
    for (const joint of this.design.joints) {
      if (joint.parent === "world" || joint.closure) continue;
      const { point } = this.#jointNow(joint);
      const from = point.clone().add(this.#shift(joint.parent));
      const to = point.add(this.#shift(joint.child));
      if (from.distanceTo(to) > this.size * 0.01) ends.push(from, to);
    }
    this.guides.geometry.dispose();
    this.guides.geometry = new T.BufferGeometry().setFromPoints(ends);
    this.guides.computeLineDistances();
  }

  /** Section by a plane across x, y or z, `at` from 0 to 1 through the design. */
  #cutAt({ axis = "y", at = 0.5, flip = false }) {
    if (this.cut?.axis !== axis) {
      // What lies on the camera's side is removed, and stays so while the view turns.
      this.cut = { axis, ahead: this.camera.position[axis] > this.controls.target[axis] };
    }
    const back = this.cut.ahead !== flip;
    const normal = new T.Vector3(+(axis === "x"), +(axis === "y"), +(axis === "z"));
    const [from, to] = [this.box.min.dot(normal), this.box.max.dot(normal)];
    const offset = from + (to - from) * at;
    this.clip.normal.copy(normal).multiplyScalar(back ? -1 : 1);
    this.clip.constant = back ? offset : -offset;
  }

  /** Close the cut faces: count surfaces behind the plane, then fill where it is inside. */
  #capped(entry, on) {
    if (!entry.mesh) return;
    if (!on) {
      if (entry.cap) entry.cap.group.visible = false;
      return;
    }
    if (!entry.cap) {
      const order = 1 + 0.01 * [...this.bodies.values()].indexOf(entry);
      const group = new T.Group();
      // A broken part is counted as its two halves, each where it has come to.
      for (const mesh of this.#meshes(entry)) {
        for (const [side, change] of [[T.BackSide, T.IncrementWrapStencilOp], [T.FrontSide, T.DecrementWrapStencilOp]]) {
          const count = new T.Mesh(
            mesh.geometry,
            new T.MeshBasicMaterial({
              side, colorWrite: false, depthWrite: false, depthTest: false, clippingPlanes: [this.clip],
              stencilWrite: true, stencilFunc: T.AlwaysStencilFunc,
              stencilFail: change, stencilZFail: change, stencilZPass: change,
            }),
          );
          if (mesh !== entry.mesh) {
            count.position.copy(mesh.position);
            count.quaternion.copy(mesh.quaternion);
          }
          count.renderOrder = order;
          group.add(count);
        }
      }
      const material = makeMaterial(entry.body, [...this.bodies.keys()].indexOf(entry.body.name), this.corners.uniforms);
      Object.assign(material, {
        stencilWrite: true, stencilRef: 0, stencilFunc: T.NotEqualStencilFunc,
        stencilFail: T.ReplaceStencilOp, stencilZFail: T.ReplaceStencilOp, stencilZPass: T.ReplaceStencilOp,
        polygonOffset: false,
      });
      const { uniforms } = material.userData;
      Object.assign(uniforms, entry.material.userData.uniforms, { uHatch: { value: 7 } });
      // A cut face is flat to the eye: a little light of its own lifts it off the sides.
      material.emissive.copy(material.userData.color).multiplyScalar(0.16);
      const shape = new T.BufferGeometry();
      for (const name of ["position", "normal"]) shape.setAttribute(name, new T.BufferAttribute(new Float32Array(12), 3));
      shape.setAttribute("cut", new T.BufferAttribute(new Float32Array(4), 1));
      shape.setIndex([0, 1, 2, 0, 2, 3]);
      const face = new T.Mesh(shape, material);
      face.frustumCulled = false;
      face.receiveShadow = true;
      face.renderOrder = order + 0.005;
      face.onAfterRender = (renderer) => renderer.clearStencil();
      group.add(face);
      entry.group.add(group);
      entry.cap = { group, face, material };
    }
    entry.cap.group.visible = true;
  }

  /** The meshes that stand for a part now: itself, or the halves it broke into. */
  #meshes(entry) {
    return this.broken?.entry === entry ? this.broken.pieces : [entry.mesh];
  }

  #uncap(entry) {
    if (!entry.cap) return;
    const { group, face } = entry.cap;
    group.removeFromParent();
    face.geometry.dispose(); // the others are the part's own
    for (const child of group.children) child.material.dispose();
    entry.cap = null;
  }

  /** Lay each cut face in the plane, in the axes of its part, which may be moving. */
  #layCaps() {
    const across = new T.Vector3(this.clip.normal.y, this.clip.normal.z, this.clip.normal.x);
    const up = new T.Vector3().crossVectors(this.clip.normal, across);
    const middle = this.clip.projectPoint(this.centre, new T.Vector3());
    const [v, inverse] = [new T.Vector3(), new T.Matrix4()];
    for (const { cap, group } of this.bodies.values()) {
      if (!cap?.group.visible) continue;
      group.updateMatrixWorld();
      inverse.copy(group.matrixWorld).invert();
      const { position, normal } = cap.face.geometry.attributes;
      [[-1, -1], [1, -1], [1, 1], [-1, 1]].forEach(([a, b], i) => {
        v.copy(middle).addScaledVector(across, a * this.size * 2).addScaledVector(up, b * this.size * 2);
        v.applyMatrix4(inverse).toArray(position.array, 3 * i);
        v.copy(this.clip.normal).negate().transformDirection(inverse).toArray(normal.array, 3 * i);
      });
      position.needsUpdate = normal.needsUpdate = true;
    }
  }

  /** Show the loaded surfaces of the joints in the colour of their risk. */
  setGlow(byJoint) {
    this.glow = byJoint;
    this.#glow();
    this.invalidate();
  }

  #glow() {
    for (const [name, { patch, halo, mark }] of this.joints) {
      if (!patch) continue;
      const spot = this.glow?.[name];
      patch.visible = halo.visible = Boolean(spot) && this.options.mode !== "solid" && !this.#cutAway(mark.position);
      if (!spot) continue;
      patch.material.color.set(spot.css);
      patch.material.opacity = 0.1 + 0.5 * spot.value;
      halo.material.color.set(spot.css);
      halo.material.opacity = Math.max(0, spot.value - 0.55) * 0.9;
    }
  }

  // ---------------------------------------------------------------- for tools that ask what is where

  /** The faces, edges and corners of a part, in its own axes, or null when it has no shape. */
  features(name) {
    const entry = this.bodies.get(name);
    if (!entry?.mesh) return null;
    entry.features ??= new Features(entry.solid, entry.body.shape_complete === false ? null : entry.body.shape);
    return entry.features;
  }

  /** Where a part is now, as a matrix: as it is shown or, with `together`, not pulled apart. */
  placeOf(name, together = false) {
    if (together && this.apart) return this.#poseNow(name).clone();
    const { group } = this.bodies.get(name);
    group.updateMatrixWorld();
    return group.matrixWorld;
  }

  /** How far a part goes from where it stands when the design is wholly apart, [x, y, z]. */
  awayOf(name) {
    if (!this.apart) this.layout = null;
    this.#layOut();
    return shiftAt(this.stages, name, 1);
  }

  /** What the pointer meets at a place in px of the view: {name, point, distance, triangle}. */
  hit(x, y) {
    const { width, height } = this.view;
    RAY.setFromCamera(new T.Vector2((x / width) * 2 - 1, 1 - (y / height) * 2), this.camera);
    return this.#cast();
  }

  #cast() {
    const entries = [...this.bodies.values()].filter((b) => b.mesh && b.group.visible && !b.faded);
    const found = RAY.intersectObjects(entries.flatMap((b) => this.#meshes(b)), false)
      .find((h) => !this.options.section || this.clip.distanceToPoint(h.point) >= 0);
    if (!found) return null;
    const { ref } = found.object.userData;
    const whole = this.bodies.get(ref.name).mesh === found.object;
    return { name: ref.name, point: found.point, distance: found.distance, triangle: whole ? found.faceIndex : null };
  }

  /** Whether a point of the model can be seen, with nothing standing before it. */
  sees(point) {
    if (this.options.section && this.clip.distanceToPoint(point) < -this.size * 1e-4) return false;
    if (this.options.mode === "xray") return true;
    const far = point.distanceTo(this.camera.position);
    RAY.set(this.camera.position, P.copy(point).sub(this.camera.position).normalize());
    const before = this.#cast();
    return !before || before.distance > far - this.size * 2e-3;
  }

  /** Lay a veil of ink over some triangles of a part. Returns a function that takes it away. */
  veil(name, triangles, strength) {
    const { group, mesh } = this.bodies.get(name);
    const from = mesh.geometry.index.array;
    const index = new Uint32Array(triangles.length * 3);
    triangles.forEach((t, i) => index.set(from.subarray(3 * t, 3 * t + 3), 3 * i));
    const shape = new T.BufferGeometry();
    shape.setAttribute("position", mesh.geometry.attributes.position);
    shape.setIndex(new T.BufferAttribute(index, 1));
    const cover = new T.Mesh(shape, new T.MeshBasicMaterial({
      color: this.stage.ink, transparent: true, opacity: strength, depthWrite: false, side: T.DoubleSide, toneMapped: false,
      polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1,
      clippingPlanes: this.options.section ? [this.clip] : null,
    }));
    cover.renderOrder = 5;
    group.add(cover);
    this.invalidate();
    return () => {
      cover.removeFromParent();
      cover.material.dispose();
      shape.deleteAttribute("position"); // it is the part's own
      shape.dispose();
      this.invalidate();
    };
  }

  /** The outline of a part or joint on the screen, in px, going round, or [] when it is behind. */
  outlineOf(ref) {
    const entry = ref.kind === "body" ? this.bodies.get(ref.name) : this.joints.get(ref.name);
    if (!entry) return [];
    let points;
    if (entry.mesh) {
      entry.outer ??= outermost(entry.solid.positions);
      points = entry.outer.map((p) => p.clone().applyMatrix4(entry.group.matrixWorld));
    } else if (entry.mark) {
      const { d = 0, length = 0 } = entry.joint.measured ?? {};
      const way = new T.Vector3(0, 0, length / 2).applyQuaternion(entry.mark.quaternion);
      points = [entry.mark.position.clone().add(way), entry.mark.position.clone().sub(way)];
      const px = Math.max(10, d / 2 / this.#pixel(entry.mark.position));
      return hull(points.map((p) => this.#onScreen(p)).filter(Boolean)
        .flatMap(([x, y]) => [[x - px, y - px], [x + px, y - px], [x + px, y + px], [x - px, y + px]]));
    } else return [];
    return hull(points.map((p) => this.#onScreen(p)).filter(Boolean));
  }

  /** The outline of all that is shown, in px, going round. */
  get silhouette() {
    return hull([...this.bodies].filter(([, b]) => b.mesh && b.group.visible).flatMap(([name]) => this.outlineOf({ kind: "body", name })));
  }

  /** How fast the view turns or moves: how far the ends of the design go between two pictures. */
  #measurePace() {
    const now = performance.now();
    const at = this.box ? [0, 3, 5, 6].map((i) => this.#onScreen(corner(this.box, i, new T.Vector3()))) : [];
    const { last } = this;
    this.last = { now, at };
    const dt = now - (last?.now ?? 0);
    if (!last || dt > 200 || at.length !== last.at.length) return void (this.pace = 0);
    const far = Math.max(0, ...at.map((p, i) => (p && last.at[i] ? Math.hypot(p[0] - last.at[i][0], p[1] - last.at[i][1]) : 0)));
    this.pace = (far * 1000) / Math.max(dt, 4);
  }

  setVisible(name, visible) {
    if (visible) this.hidden.delete(name);
    else this.hidden.add(name);
    const entry = this.bodies.get(name);
    if (entry) entry.group.visible = visible;
    this.stale = true;
    this.invalidate();
  }

  /** Risk by place: [{on, at, axis, half, core, value}] with `at` in world mm at rest. */
  setRisk(places) {
    const byBody = new Map([...this.bodies.keys()].map((name) => [name, []]));
    for (const p of places) {
      for (const name of p.bodies) {
        const entry = this.bodies.get(name);
        if (!entry) continue;
        const inverse = matrixOf(this.firstPose(name)).invert();
        const at = new T.Vector3(...p.at).applyMatrix4(inverse);
        const axis = new T.Vector3(...p.axis).transformDirection(inverse).multiplyScalar(p.half);
        byBody.get(name).push({
          from: at.clone().sub(axis).toArray(),
          to: at.clone().add(axis).toArray(),
          core: p.core,
          ring: p.ring,
          reach: p.reach,
          value: p.value,
        });
      }
    }
    for (const [name, spots] of byBody) setSpots(this.bodies.get(name).material, spots);
    this.invalidate();
  }

  // ---------------------------------------------------------------- motion and forces

  setMotion(motion) {
    this.motion = motion;
    if (this.paths) {
      free(this.paths);
      this.marks.remove(this.paths);
      this.paths = null;
    }
    this.#measure();
    if (this.framed) this.look(this.framed, false); // until the user moves the view
    if (motion) {
      this.paths = new T.Group();
      for (const [name, track] of Object.entries(motion.joints)) {
        const points = track.pos.map((p) => new T.Vector3(...p));
        const reach = new T.Box3().setFromPoints(points).getSize(new T.Vector3()).length();
        if (reach < this.size * 0.01) continue;
        const line = new T.LineLoop(
          new T.BufferGeometry().setFromPoints(points),
          new T.LineBasicMaterial({
            color: this.stage.ink, transparent: true, opacity: 0.45, depthTest: false, toneMapped: false,
          }),
        );
        line.name = name;
        line.renderOrder = 15;
        this.paths.add(line);
      }
      this.paths.visible = this.options.paths;
      this.marks.add(this.paths);
    }
    this.setPhase(this.phase);
  }

  firstPose(name) {
    const track = this.motion?.bodies[name];
    return track ? { pos: track.pos[0], quat: track.quat[0] } : this.bodies.get(name).rest;
  }

  /** A world point (mm, at the first step) in the axes of a part. */
  toBody(name, at) {
    return new T.Vector3(...at).applyMatrix4(matrixOf(this.firstPose(name)).invert()).toArray();
  }

  setLoads(loads) {
    this.#dropArrows();
    this.loads = loads;
    this.turn = null;
    this.labels.clear("force");
    if (!loads) return this.invalidate();
    let most = 0;
    const seek = (rows) => rows.forEach((f) => (most = Math.max(most, Math.hypot(...f))));
    for (const load of loads.applied) if (load.force) seek(load.force);
    for (const joint of Object.values(loads.joints ?? {})) seek(joint.force);
    this.most = most || 1;
    const add = (kind, name, at, force, into, body) => {
      if (!force || !force.some((f) => Math.hypot(...f) > 0.01 * this.most)) return;
      const el = document.createElement("div");
      el.className = "tag force";
      const arrow = new Arrow(kind === "joint", this.inks.full, this.inks.rim);
      this.over.add(arrow.group);
      const entry = { kind, name, at, force, into, body, start: new T.Vector3(), tip: new T.Vector3(), el, arrow };
      // The label stands by the tail.
      entry.label = this.labels.add("force", el, (v) => v.copy(entry.start), { aside: true });
      this.arrows.push(entry);
    };
    for (const load of loads.applied) add("load", load.name, load.at, load.force, true, load.body);
    for (const [name, joint] of Object.entries(loads.joints ?? {})) {
      const track = this.motion?.joints[name];
      if (track) add("joint", name, track.pos, joint.force, false, this.joints.get(name)?.joint.child);
    }
    const drive = this.motion?.drive;
    const kind = this.joints.get(drive?.joint)?.joint.kind;
    if (drive && loads.effort && kind !== "prismatic") {
      const most = Math.max(...loads.effort.map(Math.abs), loads.available ?? 0) || 1;
      this.turn = { most, frame: new T.Object3D() };
    }
    if (this.framed) this.look(this.framed, false); // until the user moves the view
    this.setPhase(this.phase);
  }

  #dropArrows() {
    for (const { arrow } of this.arrows ?? []) this.over.remove(arrow.group);
    this.arrows = [];
    this.sweep.group.visible = false;
  }

  /** Put every part where it is at `phase`, from 0 to 1 through the cycle. */
  setPhase(phase) {
    if (this.filming) return; // a film sets its own steps
    this.#pose(phase);
  }

  #pose(phase) {
    this.phase = phase;
    if (this.apart && !this.layout && this.design) this.#layOut();
    for (const [name, entry] of this.bodies) {
      const track = this.motion?.bodies[name];
      if (track) between(track, phase, entry.group);
      else applyPose(entry.group, entry.rest);
      if (this.apart) entry.group.position.add(this.#shift(name));
    }
    for (const [name, { joint, mark, patch, halo, rest }] of this.joints) {
      const track = this.motion?.joints[name];
      if (track) between(track, phase, mark);
      else applyPose(mark, rest);
      if (this.apart) mark.position.add(this.#shift(joint.child));
      patch?.position.copy(mark.position);
      patch?.quaternion.copy(mark.quaternion);
      halo?.position.copy(mark.position);
    }
    if (this.pair) this.#swing();
    if (this.design) this.#layGuides();
    if (this.options.section) {
      this.#layCaps();
      this.#glow(); // what the section takes away does not glow
    }
    this.#placeForces();
    this.onPose?.(); // what is drawn between parts follows them
    this.stale = true;
    this.invalidate();
  }

  /** Where each arrow starts and ends now, and what its label says. */
  #placeForces() {
    const on = this.loads && this.options.forces && !this.apart;
    const [at, force] = [new T.Vector3(), new T.Vector3()];
    const eye = new T.Vector3();
    const said = []; // a push and the push back at one place are one figure
    for (const a of this.arrows ?? []) {
      a.label.shown = a.arrow.group.visible = false;
      if (!on) continue;
      sample(a.at, this.phase, at);
      sample(a.force, this.phase, force);
      const size = force.length();
      const share = size / this.most;
      if (share <= 0.01 || this.#cutAway(at)) continue;
      // In mm along the model, and never so short on screen that its head cannot be seen.
      const px = this.#pixel(at) * this.#inkScale();
      const reach = this.size * ARROW * (a.into ? 1 : 0.7);
      const length = Math.max(reach * share ** 0.75 * this.#nearness(), 22 * px);
      force.normalize().multiplyScalar(length);
      a.start.copy(at);
      a.tip.copy(at);
      if (a.into) a.start.sub(force);
      else a.tip.add(force);
      const picked = this.selected.some((ref) => ref.name === a.name || ref.name === a.body);
      const quiet = this.selected.length > 0 && !picked;
      const ink = quiet ? "faint" : a.into || picked ? "full" : "held";
      a.arrow.material(this.inks[ink], this.inks[ink === "full" ? "rim" : `${ink}Rim`]);
      a.arrow.set(a.start, a.tip, px, eye.copy(this.camera.position).sub(at).normalize());
      const text = quantity(Number(size.toPrecision(3)), "N");
      a.label.shown = share > 0.05 && (a.kind === "load" || picked)
        && !said.some((o) => o.text === text && o.at.distanceTo(at) < 90 * px);
      if (a.label.shown) said.push({ text, at: at.clone() });
      if (a.label.shown && a.el.textContent !== text) a.el.textContent = text;
    }
    this.#placeTorque();
  }

  #placeTorque() {
    this.sweep.group.visible = false;
    if (!this.turn || !this.options.forces || this.apart) return;
    const track = this.motion?.joints[this.motion.drive?.joint];
    const shape = track && this.loads?.effort && arc(sampleNumber(this.loads.effort, this.phase) / this.turn.most);
    if (!shape) return;
    const { frame } = this.turn;
    between(track, 0, frame);
    const centre = sample(track.pos, this.phase, new T.Vector3());
    const radius = this.size * 0.1 * this.#nearness();
    this.sweep.set(
      shape.map((v) => v.multiplyScalar(radius).applyQuaternion(frame.quaternion).add(centre)),
      this.#pixel(centre) * this.#inkScale(),
    );
  }

  /** How many mm one pixel covers at a point of the model. */
  #pixel(at) {
    const depth = at.distanceTo(this.camera.position);
    return (2 * depth * Math.tan(T.MathUtils.degToRad(this.camera.fov / 2))) / this.view.height;
  }

  /** Arrows are drawn a little finer in a small view, so that they do not bury the model. */
  #inkScale() {
    return T.MathUtils.clamp(Math.min(this.view.width, this.view.height) / 640, 0.65, 1);
  }

  /** Below 1 when the camera has come closer, so that arrows keep their size on screen. */
  #nearness() {
    const now = this.camera.position.distanceTo(this.controls.target);
    return Math.min(1, Math.max(0.2, now / (this.far || now)));
  }

  /** A world point on the screen, in px of the view, or null when it is behind the camera. */
  #onScreen(point) {
    const v = P.copy(point).project(this.camera);
    if (v.z >= 1) return null;
    return [((v.x + 1) / 2) * this.view.width, ((1 - v.y) / 2) * this.view.height];
  }

  /** Paint the joint symbols over the model. */
  #paintMarks() {
    const { ctx } = this.pen;
    // The lines are cheap, so they stay sharp when the model is drawn with fewer pixels.
    const ratio = this.frame ? this.renderer.getPixelRatio() : Math.min(devicePixelRatio, 2);
    const { width, height } = this.view;
    if (this.ink.width !== Math.round(width * ratio) || this.ink.height !== Math.round(height * ratio)) {
      this.ink.width = Math.round(width * ratio);
      this.ink.height = Math.round(height * ratio);
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (this.options.joints) this.#paintJoints();
    // A picture is of the model, not of what is being done to it.
    if (this.frame) return this.prints.forEach((paint) => paint(this.pen, (point) => this.#onScreen(point)));
    for (const paint of this.painters) paint(this.pen, (point) => this.#onScreen(point));
  }

  /** Whether a joint is in the half that a section takes away, where it is not shown. */
  #cutAway(point) {
    return Boolean(this.options.section) && this.clip.distanceToPoint(point) < -this.size * 0.01;
  }

  #paintJoints() {
    const { pen, colours, stage } = this;
    const { ctx } = pen;
    const is = (ref, name) => ref?.kind === "joint" && ref.name === name;
    const point = new T.Vector3();
    for (const [name, { mark, symbol }] of this.joints) {
      if (this.#cutAway(mark.position)) continue;
      const [picked, near] = [this.selected.some((ref) => is(ref, name)), is(this.hovered, name)];
      const width = picked ? 2.2 : near ? 1.6 : 0.9;
      pen.ink = picked ? colours.accent : stage.ink;
      ctx.globalAlpha = picked || near ? 1 : 0.62;
      const size = 7.5 * this.#pixel(mark.position);
      const screen = (v) => this.#onScreen(point.copy(v).multiplyScalar(size).applyQuaternion(mark.quaternion).add(mark.position));
      for (const line of symbol.lines) {
        const points = line.map(screen);
        // A straight line is an axis, drawn as a centre line.
        ctx.setLineDash(line.length === 2 && !symbol.heads.length ? [7, 3, 1.5, 3] : []);
        if (points.every(Boolean)) pen.line(points, width);
      }
      ctx.setLineDash([]);
      for (const head of symbol.heads) {
        const [from, to] = head.map(screen);
        if (from && to && Math.hypot(to[0] - from[0], to[1] - from[1]) > 8) pen.head(from, to, 6, { width });
      }
    }
    ctx.globalAlpha = 1;
  }

  // ---------------------------------------------------------------- labels on the model

  /** Numbered labels for failures: [{on, at, el}], `at` in world mm at the first step. */
  setTags(tags) {
    this.labels.clear("rank");
    tags.forEach((tag) => {
      const group = this.bodies.get(tag.on)?.group;
      const point = new T.Vector3(...tag.at);
      if (group) point.applyMatrix4(matrixOf(this.firstPose(tag.on)).invert());
      const where = (v) => (group ? v.copy(point).applyMatrix4(group.matrixWorld) : v.copy(point));
      this.labels.add("rank", tag.el, where, { lift: [6, -34], leader: true, clear: tag.clear });
    });
    this.invalidate();
  }

  // ---------------------------------------------------------------- selection

  /** Mark a part or joint, several of them such as the two gears of a pair, or nothing. */
  select(refs) {
    this.selected = [refs].flat().filter(Boolean);
    this.#highlight();
    this.#placeForces();
    this.invalidate();
  }

  hover(ref) {
    if (this.hovered?.name === ref?.name && this.hovered?.kind === ref?.kind) return;
    this.hovered = ref;
    this.#highlight();
    this.invalidate();
  }

  /** Light the edges of the picked and pointed-at parts. The surface keeps its colour,
   *  because every hue on it belongs to the risk scale. */
  #highlight() {
    const is = (ref, name) => ref?.kind === "body" && ref.name === name;
    const dark = getTheme() === "dark";
    const xray = this.options.mode === "xray";
    const risk = this.options.mode === "risk";
    for (const [name, { material, pen }] of this.bodies) {
      if (!pen) continue;
      const lit = this.selected.some((ref) => is(ref, name)) || is(this.hovered, name);
      if (lit) pen.color.set(this.colours.accent);
      else if (xray) pen.color.copy(material.userData.color).lerp(new T.Color(this.stage.ink), 0.3);
      else if (risk) pen.color.set(this.stage.neutral).multiplyScalar(0.28);
      else pen.color.copy(edgeColor(material, dark));
      pen.linewidth = (lit ? 1.8 : 1) * this.thick;
      pen.opacity = lit ? 1 : xray ? 0.55 : 0.72;
      const { uLine, uLift } = material.userData.uniforms;
      const line = raw(pen.color.getStyle());
      uLine.value.set(line.r, line.g, line.b, lit ? 0 : xray ? 0.3 : pen.opacity); // a chosen part has its outline
      uLift.value = is(this.hovered, name) && !xray ? (dark ? 0.05 : 0.12) : 0;
    }
    if (this.pair) this.#dressPair();
  }

  // ---------------------------------------------------------------- one joint of an imported design

  /**
   * Bring one or two parts forward and fade the rest, or with null put everything back.
   * `parts` are names and `colours` the colour of each. `moving` names what goes to and fro about
   * or along `axis` ({at in mm, axis}), `turn` or `slide` says how. `faces` is
   * {name, positions, index, ranges: [[first, count]]}, triangles to draw hatched.
   */
  showPair(spec) {
    const had = this.pair;
    if (!spec && !had) return;
    this.#dropPair();
    this.pair = spec ? { ...spec, began: performance.now() } : null;
    this.showAxis(spec?.axis ? { ...spec.axis, turn: spec.turn, slide: spec.slide, parts: spec.parts } : null);
    if (spec?.faces) this.#hatch(spec.faces);
    this.setOptions({}); // puts every material back, then dresses the pair
    if (!spec) return;
    if (spec.look) this.#lookAtParts(spec.parts);
    const pair = this.pair;
    if (!pair.moving?.length || still.matches || !(pair.turn || pair.slide)) return;
    let drawn = 0;
    const tick = (now) => {
      if (this.pair !== pair) return;
      requestAnimationFrame(tick);
      if (now - drawn < 30) return;
      drawn = now;
      const { stale } = this;
      this.#pose(this.phase);
      this.stale = stale; // the shadows do not follow so small a motion: they are dear to draw
    };
    requestAnimationFrame(tick);
  }

  /** Draw a joint axis as a centre line over the model: `at` in mm, or nothing with null. */
  showAxis(spec) {
    if (this.axisMark) {
      free(this.axisMark);
      this.over.remove(this.axisMark);
      this.axisMark = null;
    }
    if (!spec) return this.invalidate();
    const way = new T.Vector3(...spec.axis).normalize();
    const at = new T.Vector3(...spec.at);
    // Long enough to stand out of the parts that it joins.
    let [low, high] = [-this.size * 0.14, this.size * 0.14];
    const box = new T.Box3();
    for (const name of spec.parts ?? []) {
      const entry = this.bodies.get(name);
      if (!entry?.mesh) continue;
      box.copy(entry.mesh.geometry.boundingBox).applyMatrix4(this.#poseNow(name));
      for (let i = 0; i < 8; i++) {
        const along = corner(box, i, P).sub(at).dot(way);
        low = Math.min(low, along - this.size * 0.05);
        high = Math.max(high, along + this.size * 0.05);
      }
    }
    const r = this.size * 0.0026;
    const group = new T.Group();
    group.position.copy(at);
    group.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), way);
    const ink = new T.MeshBasicMaterial({ color: this.stage.ink, toneMapped: false, depthTest: false });
    const rim = new T.MeshBasicMaterial({ color: this.stage.rim, toneMapped: false, depthTest: false });
    const piece = (geometry, material, z, order) => {
      const mesh = new T.Mesh(geometry, material);
      mesh.position.z = z;
      mesh.renderOrder = order;
      group.add(mesh);
      return mesh;
    };
    const rod = (from, to, radius, material, order) => {
      const shape = new T.CylinderGeometry(radius, radius, to - from, 10);
      shape.rotateX(Math.PI / 2);
      piece(shape, material, (from + to) / 2, order);
    };
    // The centre line of a drawing: long dash, short dash.
    const step = this.size * 0.07;
    for (let z = low; z < high; z += step) {
      for (const [from, to] of [[0, 0.62], [0.74, 0.86]]) {
        const [a, b] = [z + from * step, Math.min(high, z + to * step)];
        if (b <= a) continue;
        rod(a - r, b + r, r * 2.1, rim, 30);
        rod(a, b, r, ink, 31);
      }
    }
    const head = (z, up) => {
      const shape = new T.ConeGeometry(r * 3.6, r * 11, 16);
      shape.rotateX(up ? Math.PI / 2 : -Math.PI / 2);
      piece(shape, ink, z, 32);
    };
    head(high + r * 5, true);
    if (spec.slide) head(low - r * 5, false);
    if (spec.turn) {
      const radius = this.size * 0.045;
      const arc = new T.TorusGeometry(radius, r * 1.2, 8, 48, Math.PI * 1.55);
      piece(arc, ink, high - this.size * 0.02, 32);
      const tip = new T.ConeGeometry(r * 3.4, r * 9, 14);
      const end = Math.PI * 1.55;
      const cone = piece(tip, ink, high - this.size * 0.02, 33);
      cone.position.x = radius * Math.cos(end);
      cone.position.y = radius * Math.sin(end);
      cone.rotation.z = end; // a cone points along +y, the way the arc runs at angle 0
    }
    this.axisMark = group;
    this.over.add(group);
    this.invalidate();
  }

  #dropPair() {
    const pair = this.pair;
    this.pair = null;
    if (this.hatched) {
      this.hatched.parent?.remove(this.hatched);
      free(this.hatched);
      this.hatched = null;
    }
    if (!pair) return;
    for (const entry of this.bodies.values()) {
      entry.faded = false;
      if (entry.plain) entry.material.color.copy(entry.plain);
      if (!entry.mesh) continue;
      entry.mesh.castShadow = this.options.mode !== "xray";
      entry.mesh.layers.enable(2);
    }
    this.#pose(this.phase);
  }

  #dressPair() {
    const { parts, colours = [], moving = [] } = this.pair;
    for (const [name, entry] of this.bodies) {
      if (!entry.pen) continue;
      entry.plain ??= entry.material.color.clone();
      const at = parts.indexOf(name);
      // What is carried along with the moving part takes its colour.
      const colour = colours[at] ?? (moving.includes(name) ? colours[1] : null);
      const faded = at < 0 && colour === null;
      entry.faded = faded;
      const { material, pen, mesh } = entry;
      material.color.copy(entry.plain);
      if (colour) material.color.set(colour);
      material.userData.uniforms.uXray.value = 0;
      material.transparent = faded;
      material.opacity = faded ? 0.09 : 1;
      material.depthWrite = !faded;
      material.needsUpdate = true;
      mesh.castShadow = !faded;
      // A faded part darkens neither the floor under it nor the corners of what is seen through it.
      if (faded) mesh.layers.disable(2);
      else mesh.layers.enable(2);
      pen.color.set(this.stage.ink);
      pen.opacity = faded ? 0.16 : 0.75;
      pen.linewidth = (faded ? 1 : 1.4) * this.thick;
    }
    if (this.hatched) this.hatched.material.clippingPlanes = this.options.section ? [this.clip] : null;
  }

  /** A small to and fro of the moving parts, on top of the pose they are in. */
  #swing() {
    const { axis, moving = [], turn, slide, began } = this.pair;
    if (!axis || !moving.length || still.matches) return;
    const s = Math.sin(((performance.now() - began) / 1800) * 2 * Math.PI);
    const way = new T.Vector3(...axis.axis).normalize();
    const at = new T.Vector3(...axis.at);
    const quat = new T.Quaternion().setFromAxisAngle(way, turn ? s * 0.16 : 0);
    const by = way.clone().multiplyScalar(slide ? s * this.size * 0.035 : 0);
    for (const name of moving) {
      const group = this.bodies.get(name)?.group;
      if (!group) continue;
      group.position.sub(at).applyQuaternion(quat).add(at).add(by);
      group.quaternion.premultiply(quat);
    }
  }

  #hatch({ name, positions, index, ranges }) {
    const entry = this.bodies.get(name);
    if (!entry) return;
    const out = [];
    for (const [first, count] of ranges) {
      for (let i = 3 * first; i < 3 * (first + count) && i < index.length; i++) {
        out.push(positions[3 * index[i]], positions[3 * index[i] + 1], positions[3 * index[i] + 2]);
      }
    }
    if (!out.length) return;
    const geometry = new T.BufferGeometry();
    geometry.setAttribute("position", new T.Float32BufferAttribute(out, 3));
    const material = new T.ShaderMaterial({
      side: T.DoubleSide,
      clipping: true,
      polygonOffset: true,
      polygonOffsetFactor: -2,
      polygonOffsetUnits: -2,
      uniforms: { ink: { value: new T.Color("#141517") }, paper: { value: new T.Color("#ffb627") } },
      vertexShader: `#include <clipping_planes_pars_vertex>
        void main() {
          vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
          gl_Position = projectionMatrix * mvPosition;
          #include <clipping_planes_vertex>
        }`,
      fragmentShader: `uniform vec3 ink; uniform vec3 paper;
        #include <clipping_planes_pars_fragment>
        void main() {
          #include <clipping_planes_fragment>
          gl_FragColor = vec4(mod(gl_FragCoord.x + gl_FragCoord.y, 9.0) < 3.0 ? ink : paper, 1.0); }`,
    });
    this.hatched = new T.Mesh(geometry, material);
    entry.group.add(this.hatched);
  }

  /** Turn to the parts if they are off screen or too small to make out. */
  #lookAtParts(names) {
    const box = new T.Box3();
    const one = new T.Box3();
    for (const name of names) {
      const entry = this.bodies.get(name);
      if (entry?.mesh) box.union(one.copy(entry.mesh.geometry.boundingBox).applyMatrix4(this.#poseNow(name)));
    }
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new T.Sphere());
    const seen = sphere.center.clone().project(this.camera);
    const half = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    const across = (sphere.radius * this.view.height) / (this.camera.position.distanceTo(sphere.center) * half);
    if (Math.max(Math.abs(seen.x), Math.abs(seen.y)) < 0.85 && across >= 40) return;
    const direction = this.camera.position.clone().sub(this.controls.target).normalize();
    this.framed = null;
    this.#fly(sphere.center, direction, this.#distance(Math.max(sphere.radius * 2.5, this.size * 0.4)), true);
  }

  #listen() {
    let down = null;
    const spot = (event) => {
      const box = this.canvas.getBoundingClientRect();
      return [event.clientX - box.left, event.clientY - box.top];
    };
    const pick = (event) => {
      const [x, y] = spot(event);
      this.lastHit = null;
      if (this.options.joints && this.wanted !== "body") {
        let [best, found] = [12, null]; // px
        for (const [name, { mark }] of this.joints) {
          const at = this.#cutAway(mark.position) ? null : this.#onScreen(mark.position);
          const off = at ? Math.hypot(at[0] - x, at[1] - y) : best;
          if (off < best) [best, found] = [off, name];
        }
        if (found) return { kind: "joint", name: found };
      }
      const found = this.hit(x, y);
      if (found) {
        // For whoever asked for a place on a part: where it is with the part as the design has it, and
        // not as the part has been carried by its motion or by the to and fro of a pair.
        const { group, rest } = this.bodies.get(found.name);
        this.lastHit = group.worldToLocal(found.point.clone()).applyMatrix4(matrixOf(rest));
      }
      return found && { kind: "body", name: found.name };
    };
    this.canvas.addEventListener("pointerdown", (e) => (down = [e.clientX, e.clientY]));
    this.canvas.addEventListener("pointerup", (e) => {
      const clicked = down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5;
      down = null;
      if (!clicked) return;
      if (!this.tool) this.handlers.pick?.(pick(e), e);
      else if (e.button === 0) this.tool.press(...spot(e));
    });
    let waiting = false;
    this.canvas.addEventListener("pointermove", (e) => {
      if (waiting || e.buttons) return;
      waiting = true;
      requestAnimationFrame(() => {
        waiting = false;
        if (this.tool) return this.tool.move(...spot(e));
        const ref = pick(e);
        this.canvas.style.cursor = ref ? "pointer" : "";
        this.handlers.hover?.(ref);
      });
    });
    this.canvas.addEventListener("pointerleave", () => (this.tool ? this.tool.leave() : this.handlers.hover?.(null)));
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute("aria-label", "The model. Arrow keys turn it, plus and minus zoom, F shows all of it.");
    this.canvas.addEventListener("keydown", (e) => {
      if (e.key === "Home") {
        e.preventDefault();
        return this.home();
      }
      const turn = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      const zoom = { "+": 0.85, "=": 0.85, "-": 1.18 }[e.key];
      if (!turn && !zoom) return;
      e.preventDefault();
      this.#nudge(turn ?? [0, 0], zoom ?? 1);
    });
    // Double click on the model puts that place in the middle. Beside it, or twice with the
    // middle button, all of it is shown.
    this.canvas.addEventListener("dblclick", (e) => {
      if (this.tool) return;
      const found = this.hit(...spot(e));
      if (found) this.centreOn(found.point);
      else this.fit();
    });
    let middle = 0;
    this.canvas.addEventListener("mousedown", (e) => {
      if (e.button !== 1) return;
      e.preventDefault(); // or the page would start to scroll with the pointer
      if (e.timeStamp - middle < 400) this.fit();
      middle = e.timeStamp;
    });
  }

  // ---------------------------------------------------------------- camera

  /** Bring a point of the model to the middle of the view, as near as it was. */
  centreOn(point) {
    const way = this.camera.position.clone().sub(this.controls.target);
    this.framed = null;
    this.#fly(point, way.clone().normalize(), way.length(), true);
  }

  /** Fill the view with a box drawn on it, [x0, y0, x1, y1] in px. */
  zoomTo([x0, y0, x1, y1]) {
    const { width, height } = this.view;
    const share = Math.max(Math.abs(x1 - x0) / width, Math.abs(y1 - y0) / height);
    RAY.setFromCamera(new T.Vector2((x0 + x1) / width - 1, 1 - (y0 + y1) / height), this.camera);
    const way = this.camera.position.clone().sub(this.controls.target);
    const ahead = way.clone().normalize().negate();
    const along = RAY.ray.direction.dot(ahead);
    if (!(share > 0) || along <= 0) return;
    const middle = RAY.ray.at(way.length() / along, new T.Vector3());
    this.framed = null;
    this.#fly(middle, ahead.negate(), Math.max(way.length() * share, this.controls.minDistance), true);
  }

  /** All of the design in view, from the direction it is seen from now. */
  fit(ease = true) {
    this.look(this.camera.position.clone().sub(this.controls.target).normalize().toArray(), ease);
  }

  /** All of the design in view, from where it was first seen. */
  home(ease = true) {
    this.look("iso", ease);
  }

  /** Whether less than a tenth of what the design takes up on the screen is inside the view. */
  lost() {
    if (!this.design) return false;
    this.camera.updateMatrixWorld();
    const points = this.#framing(this.options.explode).map((p) => p.clone().applyMatrix4(this.camera.matrixWorldInverse));
    const front = points.filter((p) => p.z < 0);
    if (front.length < points.length) return !front.length; // from inside the design it is all round
    const seen = front.map((p) => p.applyMatrix4(this.camera.projectionMatrix));
    let [whole, inside] = [1, 1];
    for (const axis of ["x", "y"]) {
      const low = Math.min(...seen.map((p) => p[axis]));
      const high = Math.max(...seen.map((p) => p[axis]));
      whole *= high - low;
      inside *= Math.max(0, Math.min(high, 1) - Math.max(low, -1));
    }
    return inside < whole / 10;
  }

  /** Look from a named side, or from any direction [x, y, z], with all of the design in view. */
  look(name, ease = true, apart = this.options.explode) {
    if (!this.design) return;
    const way = Array.isArray(name) ? [...name] : [...VIEWS[name]];
    if (!way[0] && !way[1]) way[1] = -0.001; // straight down has no up
    const direction = new T.Vector3(...way).normalize();
    this.framed = name;
    const { target, distance } = this.#fitting(direction, apart);
    this.far = distance;
    this.#fly(target, direction, distance, ease);
    this.#placeForces();
  }

  /** What to aim at, and from how far, so that the design fills what is free of the view. A
   *  block in a corner is kept clear only when the design would reach under it. */
  #fitting(direction, apart, room = this.room) {
    const right = new T.Vector3().crossVectors(this.camera.up, direction).normalize();
    const up = new T.Vector3().crossVectors(direction, right);
    const tall = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    const wide = tall * this.camera.aspect;
    const points = this.#framing(apart);
    const frame = { points, direction, right, up, wide, tall, size: this.size, centre: this.centre };
    const { width, height } = this.view;
    let insets = { top: room.top, right: room.right, bottom: room.bottom, left: room.left };
    let found = frameIn(frame, insets, width, height);
    for (const block of room.corners) {
      if (!covers(found.outline, block, width, height)) continue;
      // Make way along one side or the other, no further than it takes, whichever leaves it larger.
      const ways = [[block.y, block.height], [block.x, block.width]].map(([side, most]) => {
        const inset = (px) => {
          const next = { ...insets, [side]: px };
          return { next, fit: frameIn(frame, next, width, height) };
        };
        let low = insets[side];
        let best = inset(Math.max(low, most));
        for (let step = 0; step < 5 && !covers(best.fit.outline, block, width, height); step++) {
          const half = inset((low + best.next[side]) / 2);
          if (covers(half.fit.outline, block, width, height)) low = half.next[side];
          else best = half;
        }
        return best;
      });
      const [first] = ways.sort((a, b) => a.fit.distance - b.fit.distance);
      [insets, found] = [first.next, first.fit];
    }
    return found;
  }

  /** Bring a part or joint, or several, into sight without turning. A view that shows it large
   *  enough to make out is left alone, unless `always` asks to go there. */
  focus(refs, { always = false } = {}) {
    const all = new T.Sphere().makeEmpty();
    const one = new T.Sphere();
    let own = 0; // the size of what is drawn for it
    for (const ref of [refs].flat()) {
      // A part and a joint may have one name, and a part may have no shape to look at.
      const entry = ref.kind === "body" ? this.bodies.get(ref.name) : this.joints.get(ref.name);
      if (!entry || (ref.kind === "body" && !entry.mesh)) continue;
      if (entry.mesh) one.copy(entry.mesh.geometry.boundingSphere).applyMatrix4(entry.group.matrixWorld);
      else {
        entry.mark.getWorldPosition(one.center);
        one.radius = (entry.joint.measured?.d ?? this.size * 0.05) * (always ? 1.2 : 1);
      }
      own = Math.max(own, one.radius);
      all.union(one);
    }
    if (all.isEmpty()) return;
    const centre = all.center;
    const least = this.size * (always ? 0.05 : 0.2);
    const radius = Math.max(all.radius * 1.2, least);
    const seen = centre.clone().project(this.camera);
    const half = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    const across = (own * this.view.height) / (this.camera.position.distanceTo(centre) * half); // px
    if (!always && Math.max(Math.abs(seen.x), Math.abs(seen.y)) < 1 && seen.z < 1 && across >= 24) return;
    const direction = this.camera.position.clone().sub(this.controls.target).normalize();
    this.framed = null;
    // Near enough to see it, but no nearer than it needs, so that its place stays clear.
    const close = this.#distance(radius);
    const now = this.camera.position.distanceTo(this.controls.target);
    this.#fly(centre, direction, always ? 1.25 * close : Math.min(Math.max(now, close), 1.5 * close), true);
  }

  #distance(radius) {
    const half = T.MathUtils.degToRad(this.camera.fov / 2);
    const aspect = Math.min(this.camera.aspect, 1);
    return (radius * 1.02) / Math.sin(half) / Math.max(aspect, 0.4);
  }

  /** The camera as a place on a turntable: round, up, and how far. */
  #seat(target, position) {
    const v = position.clone().sub(target);
    const far = v.length() || 1;
    return { target: target.clone(), round: Math.atan2(v.y, v.x), up: Math.asin(T.MathUtils.clamp(v.z / far, -1, 1)), far };
  }

  #sit({ target, round: turn, up, far }) {
    this.controls.target.copy(target);
    this.camera.position
      .set(Math.cos(up) * Math.cos(turn), Math.cos(up) * Math.sin(turn), Math.sin(up))
      .multiplyScalar(far)
      .add(target);
    this.camera.lookAt(target);
  }

  #fly(target, direction, distance, ease) {
    const to = target.clone().addScaledVector(direction, distance);
    this.tween = null;
    if (!ease || still.matches) {
      this.controls.target.copy(target);
      this.camera.position.copy(to);
      this.controls.update();
      return this.invalidate();
    }
    const from = this.#seat(this.controls.target, this.camera.position);
    const end = this.#seat(target, to);
    end.round = from.round + Math.atan2(Math.sin(end.round - from.round), Math.cos(end.round - from.round));
    this.tween = { began: performance.now(), from, to: end };
    this.invalidate();
  }

  /** Turn the view as if the model were dragged by `dx`, `dy` px. */
  orbit(dx, dy) {
    const seat = this.#seat(this.controls.target, this.camera.position);
    seat.round -= dx * 0.012;
    seat.up = T.MathUtils.clamp(seat.up + dy * 0.012, -1.5705, 1.5705);
    this.framed = this.tween = null;
    this.#sit(seat);
    this.invalidate();
  }

  /** Turn the view a little about its target, or move it nearer. */
  #nudge([across, up], zoom) {
    const seat = this.#seat(this.controls.target, this.camera.position);
    seat.round += across * 0.14;
    seat.up = T.MathUtils.clamp(seat.up - up * 0.14, -1.5, 1.5);
    seat.far *= zoom;
    this.framed = this.tween = null;
    this.#sit(seat);
    this.invalidate();
  }

  /** Turn slowly round the design until told to stop. */
  turntable(on) {
    this.spinning = Boolean(on);
    this.spun = null;
    if (on && this.design) {
      const seat = this.#seat(this.controls.target, this.camera.position);
      const { target, distance } = this.#roundFit(seat.up);
      this.framed = null;
      this.far = distance;
      this.#fly(target, this.camera.position.clone().sub(this.controls.target).normalize(), distance, true);
    }
    this.invalidate();
  }

  /** A place to look from that holds the design from every side, at `up` rad above the floor. */
  #roundFit(up) {
    const fits = [];
    for (let i = 0; i < 24; i++) {
      const a = (i / 24) * 2 * Math.PI;
      const way = new T.Vector3(Math.cos(up) * Math.cos(a), Math.cos(up) * Math.sin(a), Math.sin(up));
      fits.push(this.#fitting(way, this.options.explode, { ...this.room, corners: [] }));
    }
    // One point for all sides, so that the design does not sway as it turns.
    const target = new T.Vector3(this.centre.x, this.centre.y, fits.reduce((sum, f) => sum + f.target.z, 0) / fits.length);
    const off = Math.max(...fits.map((f) => Math.hypot(f.target.x - target.x, f.target.y - target.y)));
    const distance = Math.max(...fits.map((f) => f.distance)) + off;
    return { target, distance };
  }

  #step(now) {
    if (this.spinning && !this.held && !this.tween) {
      const dt = Math.min(0.05, (now - (this.spun ?? now)) / 1000);
      this.spun = now;
      const seat = this.#seat(this.controls.target, this.camera.position);
      seat.round += SPIN * dt;
      this.#sit(seat);
      this.again = true;
    } else {
      this.spun = null;
    }
    if (this.slide) {
      const { began, from, to } = this.slide;
      const t = T.MathUtils.clamp((now - began) / APART_MS, 0, 1);
      this.apart = from + (to - from) * eased(t);
      if (t === 1) this.slide = null;
      this.#standOn();
      this.setPhase(this.phase);
    }
    if (this.tween) {
      const { began, from, to } = this.tween;
      const t = T.MathUtils.clamp((now - began) / TURN_MS, 0, 1);
      const k = eased(t);
      const mix = (a, b) => a + (b - a) * k;
      this.#sit({
        target: from.target.clone().lerp(to.target, k),
        round: mix(from.round, to.round), up: mix(from.up, to.up), far: mix(from.far, to.far),
      });
      if (t === 1) this.tween = null;
    }
    if (this.slide || this.tween) this.again = true;
  }

  // ---------------------------------------------------------------- broken parts

  /** Show a part in two halves, pushed `gap` mm apart along the crack's normal (body axes),
   *  with a rough fracture face, the smaller half hanging a little. */
  breakBody(name, halves, normal, crack, gap) {
    this.mend();
    const entry = this.bodies.get(name);
    if (!entry?.mesh) return;
    const { uCrack, uCrackSize } = entry.material.userData.uniforms;
    uCrack.value.set(...crack);
    let reach = 1;
    const { positions, cut } = halves[0];
    for (let i = 0; i < cut.length; i++) {
      if (!cut[i]) continue;
      const p = positions.subarray(3 * i, 3 * i + 3);
      reach = Math.max(reach, Math.hypot(p[0] - crack[0], p[1] - crack[1], p[2] - crack[2]));
    }
    uCrackSize.value = reach;
    const along = new T.Vector3(...normal);
    const about = new T.Vector3(0, 0, 1).cross(along);
    if (about.lengthSq() < 0.1) about.set(0, 1, 0).cross(along);
    about.normalize();
    const hinge = new T.Vector3(...crack);
    const loose = (halves[0].volume ?? 0) < (halves[1].volume ?? 0) ? 0 : 1;
    const rough = Math.min(gap * 0.28, reach * 0.16);
    const pieces = halves.map((solid, side) => {
      const shape = roughen(solid, normal, rough);
      const mesh = new T.Mesh(toGeometry(shape), entry.material);
      mesh.userData.ref = entry.mesh.userData.ref;
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.layers.enable(2);
      const lines = toEdges(solid, entry.pen);
      if (lines) mesh.add(lines);
      const away = along.clone().multiplyScalar((side ? -0.5 : 0.5) * gap * 1.5);
      if (side === loose) {
        mesh.quaternion.setFromAxisAngle(about, (side ? 1 : -1) * 0.085);
        away.add(hinge).sub(hinge.clone().applyQuaternion(mesh.quaternion));
      }
      mesh.position.copy(away);
      return mesh;
    });
    entry.mesh.visible = false;
    if (entry.lines) entry.lines.visible = false;
    entry.group.add(...pieces);
    this.broken = { entry, pieces };
    this.#recut(entry);
  }

  mend() {
    if (!this.broken) return;
    const { entry, pieces } = this.broken;
    for (const piece of pieces) {
      entry.group.remove(piece);
      free(piece, entry.material, entry.pen);
    }
    entry.mesh.visible = true;
    if (entry.lines) entry.lines.visible = true;
    this.broken = null;
    this.#recut(entry);
  }

  /** After a part broke or healed, its cut face is another. */
  #recut(entry) {
    this.#uncap(entry);
    if (this.options.section) {
      this.#capped(entry, this.options.mode !== "xray");
      this.#layCaps();
    }
    this.stale = true;
    this.invalidate();
  }

  // ---------------------------------------------------------------- drawing

  #resize() {
    const { clientWidth: w, clientHeight: h } = this.root;
    this.shown = { width: w, height: h || 600 }; // kept, as asking the page costs 2 ms a frame
    if (!w || !h || this.frame) return;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    if (this.framed && this.box) this.look(this.framed, false); // until the user moves the view
    this.invalidate();
  }

  /** Draw once, soon. Nothing is drawn while nothing changes. */
  invalidate() {
    if (this.waiting || this.filming) return;
    this.waiting = true;
    clearTimeout(this.rest);
    requestAnimationFrame((now) => {
      this.waiting = false;
      if (this.filming) return;
      this.#step(now);
      this.controls.update();
      this.moving = true;
      this.#sharpness(this.fine ? 1 : COARSE[this.finest ? 1 : 0]);
      this.#timed(now, () => this.draw());
      this.moving = false;
      if (this.again) {
        this.again = false;
        this.invalidate();
      } else if (!this.waiting) this.rest = setTimeout(() => this.#settle(0), REST_MS);
    });
  }

  /** Draw the model with a `share` of the pixels each way that the screen has. */
  #sharpness(share) {
    const wanted = Math.min(devicePixelRatio, this.fine ? 2 : 1) * share;
    if (Math.abs(this.renderer.getPixelRatio() - wanted) > 1e-3) this.renderer.setPixelRatio(wanted);
    if (this.thick === 1 / share) return;
    this.thick = 1 / share; // or the edges would break up into dashes
    this.#highlight();
  }

  /** The view is still: draw it again from slightly different places, and show the average of all. */
  #settle(n) {
    if (this.waiting || this.filming || this.canvas.hidden || !this.box) return;
    requestAnimationFrame(() => {
      if (this.waiting || this.filming || this.frame) return;
      this.#sharpness(1);
      this.#averaged(n);
      if (n + 1 < (this.fine ? SEATS.length : 8)) this.#settle(n + 1);
    });
  }

  /** Draw from the `n`th place, and show the average with those before it. */
  #averaged(n) {
    if (!n) this.average.taken = 0;
    this.#shoot(n);
    this.average.add(this.renderer);
  }

  /** Draw a frame of something that moves, and time it now and then: `fine` follows from how long the
   *  graphics chip takes or, where that cannot be asked, from the time between two frames. */
  #timed(now, draw) {
    const { timing, renderer } = this;
    const gl = renderer.getContext();
    const timer = (timing.timer ??= gl.getExtension("EXT_disjoint_timer_query_webgl2") ?? "none");
    const dt = now - timing.at;
    timing.at = now;
    if (timer === "none") {
      if (dt < 250) this.#judge(dt > 15 && dt < 18 ? 10 : dt - 8); // one frame of the screen says nothing
      return draw();
    }
    if (timing.query) {
      if (gl.getQueryParameter(timing.query, gl.QUERY_RESULT_AVAILABLE)) {
        if (!gl.getParameter(timer.GPU_DISJOINT_EXT)) this.#judge(gl.getQueryParameter(timing.query, gl.QUERY_RESULT) / 1e6);
        gl.deleteQuery(timing.query);
        timing.query = null;
      }
      return draw();
    }
    timing.query = gl.createQuery();
    gl.beginQuery(timer.TIME_ELAPSED_EXT, timing.query);
    draw();
    gl.endQuery(timer.TIME_ELAPSED_EXT);
  }

  /** One in four frames may be slow for the sake of something else, so the quicker ones decide. */
  #judge(ms) {
    const { timing } = this;
    timing.times.push(ms);
    if (timing.times.length < 24) return;
    const usual = timing.times.sort((a, b) => a - b)[8];
    timing.times = [];
    if (usual > SLOW_MS) this.fine = Math.max(0, this.fine - 1);
    else if (usual < SLOW_MS / 3) this.fine = Math.min(this.finest, this.fine + 1);
  }

  draw() {
    this.#render();
    const { width, height } = this.view;
    const arrows = (this.arrows ?? []).filter((a) => a.arrow.group.visible).map((a) => [a.start, a.tip]);
    this.labels.update(this.camera, width, height, this.#top(height), this.room, (at) => this.#cutAway(at), arrows);
    this.cube.update(this.camera.matrixWorldInverse.elements);
    this.#measurePace();
  }

  /** The model, the arrows over it, the outlines round it, then the marks on the canvas above. */
  #render() {
    this.#shoot(0);
    this.#paintMarks();
  }

  /** The middle of the lamp, or a place `n` on it. */
  #seatLamp(n) {
    const { lamp: [a, b] } = SEATS[n];
    const { position, target } = this.key;
    const middle = target.position;
    const far = this.lampAt.length();
    const side = new T.Vector3(0, 0, 1).cross(KEY).normalize();
    const up = new T.Vector3().crossVectors(KEY, side);
    position.copy(middle).add(this.lampAt).addScaledVector(side, a * far * LAMP).addScaledVector(up, b * far * LAMP);
  }

  /** Draw all that is not on the canvas of marks, from the `n`th of the places in shade.js. */
  #shoot(n) {
    const { renderer, camera, scene } = this;
    const { lens, turn } = SEATS[n];
    if (n) {
      const { x, y } = renderer.getDrawingBufferSize(new T.Vector2());
      camera.setViewOffset(x, y, lens[0], lens[1], x, y);
      this.stale = true;
    } else {
      camera.clearViewOffset();
      camera.updateProjectionMatrix();
    }
    if (this.lampAt) this.#seatLamp(n);
    camera.updateMatrixWorld();
    for (const { cap } of this.bodies.values()) {
      if (cap) cap.material.userData.uniforms.uHatch.value = 6 * renderer.getPixelRatio();
    }
    this.#placeForces(); // their size on screen follows the camera
    if (this.stale && this.box) {
      this.stale = false;
      this.guides.visible = false;
      if (!n) this.contact.update(renderer, scene, this.bounds, this.floor, this.size);
      this.guides.visible = this.apart > 0;
      renderer.shadowMap.needsUpdate = true;
    }
    const shaded = this.box && this.options.mode !== "xray" && (this.fine > 1 || !this.moving);
    if (shaded) this.corners.update(renderer, scene, camera, { middle: this.centre, size: this.size, planes: this.options.section ? [this.clip] : null, turn });
    else this.corners.off();
    const px = this.#pixel(this.controls.target);
    Object.assign(this.guides.material, { dashSize: 6 * px, gapSize: 4 * px });
    this.#lightBehind();
    renderer.render(scene, camera);
    renderer.autoClear = false;
    renderer.clearDepth();
    renderer.render(this.over, camera);
    renderer.autoClear = true;
    const same = this.selected.some((ref) => ref.name === this.hovered?.name);
    if (!same) this.#renderOutline([this.hovered], 1);
    this.#renderOutline(this.selected, 2);
    if (n) {
      camera.clearViewOffset();
      camera.updateProjectionMatrix();
    }
  }

  /** Put the lighter patch of the backdrop behind the middle of the design. */
  #lightBehind() {
    const { centre, aspect } = this.backdrop.material.uniforms;
    aspect.value = this.camera.aspect;
    const v = P.copy(this.centre).project(this.camera);
    centre.value.set((v.x + 1) / 2, (v.y + 1) / 2 + 0.04);
  }

  #renderOutline(refs, width) {
    const meshes = refs.flatMap((ref) => {
      const entry = ref?.kind === "body" && this.bodies.get(ref.name);
      return entry?.mesh && entry.group.visible ? this.#meshes(entry) : [];
    });
    if (!meshes.length) return;
    const { renderer, camera, scene, outline } = this;
    const size = renderer.getDrawingBufferSize(new T.Vector2());
    // Only the piece of the screen that the parts take is looked at.
    const ratio = renderer.getPixelRatio();
    // The shape is cleared and drawn a little wider than its rim is, which would else find what was
    // left outside from the last time.
    const { x: x0, y: y0, w, h } = this.#spanOf(refs, 2 * width + 4);
    if (!(w > 0 && h > 0)) return;
    const { width: wide, height: tall } = this.view;
    const less = width + 1;
    const [left, top] = [x0 && x0 + less, y0 && y0 + less];
    const [right, foot] = [x0 + w < wide ? x0 + w - less : wide, y0 + h < tall ? y0 + h - less : tall];
    outline.mask.setSize(size.x, size.y);
    outline.mask.scissor.set(x0 * ratio, (tall - y0 - h) * ratio, w * ratio, h * ratio);
    outline.mask.scissorTest = true;
    outline.rim.uniforms.pixel.value.set(1 / size.x, 1 / size.y);
    outline.rim.uniforms.width.value = width * renderer.getPixelRatio();
    outline.flat.clippingPlanes = this.options.section ? [this.clip] : null;
    const [clear, alpha] = [renderer.getClearColor(new T.Color()), renderer.getClearAlpha()];

    for (const mesh of meshes) mesh.layers.enable(1);
    camera.layers.set(1);
    scene.overrideMaterial = outline.flat;
    renderer.setClearColor("black", 1);
    renderer.setRenderTarget(outline.mask);
    renderer.render(scene, camera);
    renderer.setRenderTarget(null);
    renderer.setClearColor(clear, alpha);
    scene.overrideMaterial = null;
    camera.layers.set(0);
    for (const mesh of meshes) mesh.layers.disable(1);

    renderer.autoClear = false;
    renderer.setScissor(left, tall - foot, Math.max(0, right - left), Math.max(0, foot - top));
    renderer.setScissorTest(true);
    renderer.render(outline.scene, outline.camera);
    renderer.setScissorTest(false);
    renderer.autoClear = true;
  }

  /** The piece of the view, in whole px, that some parts take: all of it when one is broken or reaches
   *  behind the eye. */
  #spanOf(refs, more) {
    const { width, height } = this.view;
    const span = { x: 0, y: 0, w: width, h: height };
    const box = new T.Box2();
    for (const ref of refs) {
      const entry = ref && this.bodies.get(ref.name);
      if (!entry?.mesh) continue;
      if (this.broken) return span;
      entry.outer ??= outermost(entry.solid.positions);
      for (const p of entry.outer) {
        const at = this.#onScreen(P.copy(p).applyMatrix4(entry.group.matrixWorld));
        if (!at) return span;
        box.expandByPoint(new T.Vector2(...at));
      }
    }
    const [x, y] = [Math.max(0, Math.floor(box.min.x - more)), Math.max(0, Math.floor(box.min.y - more))];
    return { x, y, w: Math.min(width, Math.ceil(box.max.x + more)) - x, h: Math.min(height, Math.ceil(box.max.y + more)) - y };
  }

  /** The highest pixel that the design reaches. */
  #top(height) {
    if (!this.bounds) return 0;
    let y = -1;
    for (let i = 0; i < 8; i++) {
      y = Math.max(y, corner(this.bounds, i, P).project(this.camera).y);
    }
    return ((1 - y) / 2) * height;
  }

  // ---------------------------------------------------------------- pictures and films

  /** A picture as a PNG data address. Without a size, the view as it is, 2400 px wide or more.
   *  With `width` and `height`, the design is placed anew in that shape, up to 3840 px a side.
   *  `transparent` leaves out the backdrop and the floor and keeps the shadows, `labels` writes
   *  the callouts, the numbers and the key into the picture. */
  picture({ width, height, transparent = false, labels = false } = {}) {
    if (!this.design) throw new Error(NOT_DRAWN);
    const shot = this.#studioFor({ width, height, transparent, labels, fineness: 1 });
    try {
      shot.draw(this.fine ? 12 : 4);
      return shot.canvas.toDataURL("image/png");
    } finally {
      shot.close();
    }
  }

  /** Set the drawing up for a picture of another size. `draw` paints it on `canvas`, and
   *  `close` gives the view back. */
  #studioFor({ width, height, transparent = false, labels = false, fineness = 2 }) {
    const { renderer, camera, root } = this;
    const usual = renderer.getPixelRatio();
    const fitted = Boolean(width && height);
    if (!fitted) {
      width = Math.round(Math.max(PICTURE_PX, root.clientWidth * usual));
      height = Math.round((width * root.clientHeight) / root.clientWidth);
    }
    [width, height] = [width, height].map((x) => Math.round(T.MathUtils.clamp(x, 64, 3840)));
    // The picture is laid out like a view of a usual size, and drawn finer by `zoom`.
    const zoom = fitted ? Math.max(0.5, Math.min(width, height) / 760) : width / root.clientWidth;
    const most = renderer.capabilities.maxTextureSize;
    const over = Math.max(1, Math.min(fineness, Math.sqrt(DRAWN_PX / (width * height)), most / Math.max(width, height)));
    const before = { target: this.controls.target.clone(), position: camera.position.clone(), far: this.far, room: this.room };

    this.frame = { width: width / zoom, height: height / zoom };
    renderer.setPixelRatio(zoom * over);
    renderer.setSize(this.frame.width, this.frame.height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    const corners = labels && this.legend ? this.legend.room() : [];
    this.room = { top: 8, right: 8, bottom: 8, left: 8, corners };
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [width, height];
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingQuality = "high";
    if (transparent) {
      this.backdrop.visible = false;
      renderer.setClearColor("black", 0);
    }

    const studio = {
      canvas,
      width,
      height,
      /** Look at the design from the direction it is seen from now, to fill the picture. */
      fit: (way = before.position.clone().sub(before.target).normalize()) => {
        const { target, distance } = this.#fitting(way, this.options.explode);
        this.far = distance;
        this.#sit(this.#seat(target, target.clone().addScaledVector(way, distance)));
      },
      /** `count` frames are averaged, for soft shadows and smooth edges. */
      draw: (count = 1) => {
        for (let n = 0; n < count; n++) this.#averaged(n);
        this.#paintMarks();
        ctx.clearRect(0, 0, width, height);
        ctx.drawImage(this.canvas, 0, 0, width, height);
        ctx.drawImage(this.ink, 0, 0, width, height);
        if (!labels) return;
        ctx.save();
        ctx.scale(zoom, zoom);
        paintNotes(ctx, this);
        ctx.restore();
      },
      close: () => {
        this.frame = null;
        this.room = before.room;
        this.far = before.far;
        this.backdrop.visible = true;
        renderer.setClearColor(this.stage.bottom, 1);
        renderer.setPixelRatio(usual);
        renderer.setSize(root.clientWidth, root.clientHeight);
        camera.aspect = root.clientWidth / root.clientHeight;
        camera.updateProjectionMatrix();
        this.controls.target.copy(before.target);
        camera.position.copy(before.position);
        camera.lookAt(before.target);
        camera.updateMatrixWorld();
        this.stale = true;
        this.draw();
        this.invalidate(); // and finer once it is at rest
      },
    };
    if (fitted) studio.fit();
    return studio;
  }

  /** A film of the mechanism at work, as a video Blob (MP4 where the browser can write it, else
   *  WebM). The frames are drawn one by one at even steps and only then recorded, so that a
   *  slow computer makes the same film. Whole cycles, and a whole turn when the turntable is on
   *  and the film is 8 s or longer, so that it runs round without a jump.
   *  `progress` is told how far it has come, from 0 to 1. `signal` gives the film up. */
  async record({ seconds = 8, width = 1280, height = 720, fps = 30, speed = 1, labels = false,
    turn = this.spinning, apart = false, progress, signal } = {}) {
    if (!this.design) throw new Error(NOT_DRAWN);
    if (this.filming) throw new Error("A film is already being made");
    [width, height] = [width, height].map((x) => 2 * Math.round(x / 2)); // video needs even sizes
    const count = Math.max(2, Math.round(seconds * fps));
    const period = this.motion?.period;
    const cycles = period ? Math.max(1, Math.round((seconds * speed) / period)) : 0;
    const start = this.phase;
    this.filming = true;
    this.tween = this.slide = null;
    const wasApart = this.apart;
    if (apart) {
      // The mechanism stands still while it comes apart, and the view holds it wholly apart.
      if (!wasApart) this.layout = null;
      this.#layOut();
      this.apart = 1;
      this.#standOn();
    }
    const shot = this.#studioFor({ width, height, labels, fineness: 1.5 });
    // The frames are shown in the view as they are made, in their own shape.
    const screen = shot.canvas;
    screen.style.cssText = "position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:var(--view);z-index:2";
    this.root.append(screen);
    const frames = [];
    try {
      const way = this.camera.position.clone().sub(this.controls.target).normalize();
      let seat = null;
      if (turn && !apart) {
        const up = Math.asin(T.MathUtils.clamp(way.z, -1, 1));
        const { target, distance } = this.#roundFit(up);
        this.far = distance;
        seat = { target, up, far: distance, round: Math.atan2(way.y, way.x) };
      } else if (apart) {
        const { target, distance } = this.#fitting(way, 1);
        this.far = distance;
        this.#sit(this.#seat(target, target.clone().addScaledVector(way, distance)));
      } else {
        shot.fit(way);
      }
      const round = turn && !apart ? (seconds >= 8 ? 2 * Math.PI : SPIN * seconds) : 0;
      for (let i = 0; i < count; i++) {
        signal?.throwIfAborted();
        if (seat) this.#sit({ ...seat, round: seat.round + (round * i) / count });
        if (apart) this.apart = openAt(i / count);
        this.#pose(apart ? start : (start + (cycles * i) / count) % 1);
        shot.draw();
        frames.push(new Promise((done) => screen.toBlob(done, "image/jpeg", 0.95)));
        await frames[i - 3]; // a few are packed while the next is drawn
        await new Promise((done) => setTimeout(done)); // and the page stays awake
        progress?.((0.5 * (i + 1)) / count);
      }
      return await playInto(await Promise.all(frames), { width, height, fps, progress, signal });
    } finally {
      screen.remove();
      this.filming = false;
      if (apart) {
        this.apart = wasApart;
        this.#standOn();
      }
      this.#pose(start);
      shot.close();
    }
  }
}

/** Whether the graphics are worked out by the processor, for want of a graphics card. */
function drawnByHand() {
  const gl = document.createElement("canvas").getContext("webgl2");
  if (!gl) return false;
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  const name = info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : "";
  gl.getExtension("WEBGL_lose_context")?.loseContext();
  return /swiftshader|llvmpipe|softpipe|basic render|software/i.test(name);
}

/** A soft round patch of colour about a joint that runs hot. */
function makeHalo(d) {
  haloMap ??= (() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 128;
    const ctx = canvas.getContext("2d");
    const fade = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
    for (let i = 0; i <= 8; i++) fade.addColorStop(i / 8, `rgba(255,255,255,${Math.exp(-4.5 * (i / 8) ** 2) * (1 - i / 8)})`);
    ctx.fillStyle = fade;
    ctx.fillRect(0, 0, 128, 128);
    return new T.CanvasTexture(canvas);
  })();
  const halo = new T.Sprite(new T.SpriteMaterial({
    map: haloMap, transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
  }));
  halo.scale.setScalar(d * 5.5);
  halo.renderOrder = 10;
  halo.visible = false;
  return halo;
}
let haloMap;

/** Slow at both ends. */
const eased = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2);

/** The next of 1, 2, 5, 10, 20, 50 and so on at or above `x`. */
function round(x) {
  const ten = 10 ** Math.floor(Math.log10(x));
  return [1, 2, 5, 10].find((n) => n * ten >= x * 0.999) * ten;
}

/** The place to look from along `direction` at which the points lie inside what `insets` leave
 *  free of a view `width` by `height` px, and the outline they then make, in px. */
function frameIn({ points, direction, right, up, wide, tall, size, centre }, insets, width, height) {
  // The free part, in the units of the screen: -1 to 1 across and up.
  const [x0, x1] = [(2 * insets.left) / width - 1, 1 - (2 * insets.right) / width];
  const [y0, y1] = [(2 * insets.bottom) / height - 1, 1 - (2 * insets.top) / height];
  const [cx, cy, hx, hy] = [(x0 + x1) / 2, (y0 + y1) / 2, Math.max(0.1, (x1 - x0) / 2), Math.max(0.1, (y1 - y0) / 2)];
  const target = centre.clone();
  let distance = size * 3;
  const v = new T.Vector3();
  const seen = () => points.map((p) => {
    v.copy(p).sub(target);
    const depth = Math.max(distance - v.dot(direction), size * 0.05);
    return [v.dot(right) / (depth * wide), v.dot(up) / (depth * tall)];
  });
  // Perspective shifts the outline as the camera moves, so close in on the answer.
  for (let pass = 0; pass < 9; pass++) {
    let [left, rightmost, low, high] = [Infinity, -Infinity, Infinity, -Infinity];
    for (const [x, y] of seen()) {
      [left, rightmost] = [Math.min(left, x), Math.max(rightmost, x)];
      [low, high] = [Math.min(low, y), Math.max(high, y)];
    }
    target.addScaledVector(right, ((left + rightmost) / 2 - cx) * distance * wide);
    target.addScaledVector(up, ((low + high) / 2 - cy) * distance * tall);
    distance *= Math.max((rightmost - left) / (2 * hx), (high - low) / (2 * hy)) / FILL;
  }
  const outline = hull(seen().map(([x, y]) => [((x + 1) / 2) * width, ((1 - y) / 2) * height]));
  return { target, distance, outline };
}

/** The convex outline of points on the screen, going round. */
export function hull(points) {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const turn = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const half = (list) => {
    const out = [];
    for (const p of list) {
      while (out.length > 1 && turn(out.at(-2), out.at(-1), p) <= 0) out.pop();
      out.push(p);
    }
    return out.slice(0, -1);
  };
  return sorted.length < 3 ? sorted : [...half(sorted), ...half(sorted.reverse())];
}

/** Whether a convex outline reaches into a block in a corner of the view. */
export function covers(outline, { x, y, width: w, height: h }, width, height) {
  const [left, top] = [x === "left" ? 0 : width - w, y === "top" ? 0 : height - h];
  const block = [[left, top], [left + w, top], [left + w, top + h], [left, top + h]];
  // Two convex shapes are apart when a side of one of them has the other wholly beyond it.
  const apart = (a, b) => a.some((p, i) => {
    const q = a[(i + 1) % a.length];
    const side = ([u, v]) => (q[0] - p[0]) * (v - p[1]) - (q[1] - p[1]) * (u - p[0]);
    return b.every((c) => side(c) < 0);
  });
  return outline.length > 2 && !apart(outline, block) && !apart(block, outline);
}

function corner({ min, max }, i, out) {
  return out.set((i & 1 ? max : min).x, (i & 2 ? max : min).y, (i & 4 ? max : min).z);
}

/** The vertices that reach furthest in 26 directions: enough to frame a shape by. */
function outermost(positions) {
  const found = new Set();
  const range = [-1, 0, 1];
  for (const a of range) for (const b of range) for (const c of range) {
    if (!a && !b && !c) continue;
    let [best, at] = [-Infinity, 0];
    for (let i = 0; i < positions.length; i += 3) {
      const far = a * positions[i] + b * positions[i + 1] + c * positions[i + 2];
      if (far > best) [best, at] = [far, i];
    }
    found.add(at);
  }
  return [...found].map((i) => new T.Vector3().fromArray(positions, i));
}

/** Give back the memory of everything under `object`, except materials that live on. */
function free(object, ...keep) {
  object.traverse((o) => {
    if (!o.isSprite) o.geometry?.dispose(); // sprites share one
    for (const m of [o.material ?? []].flat()) if (!keep.includes(m)) m.dispose();
  });
}

function poseOf({ pos, quat }) {
  return { pos, quat };
}

function applyPose(object, { pos, quat }) {
  object.position.set(...pos);
  object.quaternion.set(...quat);
}

function matrixOf({ pos, quat }) {
  return new T.Matrix4().compose(
    new T.Vector3(...pos), new T.Quaternion(...quat), new T.Vector3(1, 1, 1),
  );
}

// Steps are the middles of equal time steps, and the cycle repeats.
function around(count, phase) {
  const x = (((phase % 1) + 1) % 1) * count - 0.5;
  const i = Math.floor(x);
  return [(i + count) % count, (i + 1) % count, x - i];
}

const P2 = new T.Vector3();
const [P, Q, H, RAY] = [new T.Vector3(), new T.Quaternion(), new T.Object3D(), new T.Raycaster()];

function between(track, phase, object) {
  const [i, j, t] = around(track.pos.length, phase);
  object.position.set(...track.pos[i]).lerp(P.set(...track.pos[j]), t);
  object.quaternion.set(...track.quat[i]).slerp(Q.set(...track.quat[j]), t);
}

function sample(rows, phase, out) {
  const [i, j, t] = around(rows.length, phase);
  return out.set(...rows[i]).lerp(P.set(...rows[j]), t);
}

function sampleNumber(rows, phase) {
  const [i, j, t] = around(rows.length, phase);
  return rows[i] + (rows[j] - rows[i]) * t;
}
