// The 3D view: parts, motion, forces, risk and broken parts. It knows nothing of the panels.

import * as T from "./vendor/three.js";
import { Arrow, Labels, Pen, Sweep, arc, arrowMaterial, explodeShifts, jointSymbol } from "./marks.js";
import {
  ContactShadow, edgeColor, edgeMaterial, makeBackdrop, makeGrid, makeMaterial, makeStudio, raw, roughen,
  setSpots, toEdges, toGeometry,
} from "./material.js";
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
const FILL = 0.86; // how much of the view the whole design takes
const ARROW = 0.24; // the longest force arrow, in sizes of the design
const KEY = new T.Vector3(0.05, -0.55, 0.83).normalize(); // where the key light comes from
const TURN_MS = 380;
const APART_MS = 520;
const PICTURE_PX = 2400; // width of a saved picture, at least

export class Viewer {
  constructor(root) {
    this.root = root;
    this.renderer = new T.WebGLRenderer({ antialias: true, stencil: true, alpha: true });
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
    this.controls.dampingFactor = 0.085;
    this.controls.addEventListener("change", () => this.invalidate());
    this.controls.addEventListener("start", () => (this.tween = this.framed = null));
    this.#light();
    this.#makeOutline();

    this.world = new T.Group(); // everything that belongs to the design
    this.marks = new T.Group(); // everything drawn over it
    this.backdrop = makeBackdrop();
    this.grid = makeGrid();
    this.ground = new T.Mesh(new T.PlaneGeometry(1, 1), new T.ShadowMaterial({ depthWrite: false }));
    this.ground.receiveShadow = true;
    this.ground.renderOrder = -1;
    this.contact = new ContactShadow();
    this.scene.add(this.backdrop, this.grid, this.contact.mesh, this.ground, this.world, this.marks);
    this.step = 10; // mm between the lines of the grid
    this.#makeArrows();
    this.#makeGuides();

    const overlay = document.createElement("div");
    overlay.className = "labels";
    root.append(overlay);
    this.labels = new Labels(overlay);
    this.cube = new ViewCube(root, {
      lookFrom: (direction) => this.look(direction),
      home: () => this.fit(),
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
    this.apart = 0; // how far the parts are pulled apart now, from 0 to 1
    this.layout = null; // where each part goes when they are, see explodeShifts
    this.phase = 0;
    this.handlers = {};
    this.#listen();
    this.setTheme();
    new ResizeObserver(() => this.#resize()).observe(root);
    this.#resize();
  }

  on(name, fn) {
    this.handlers[name] = fn;
  }

  /** A studio all round, one key light that casts the shadows, and a weak light from the
   *  camera so that no side of a part is ever in the dark. */
  #light() {
    this.studio = makeStudio(this.renderer);
    this.scene.environment = this.studio;
    this.scene.environmentIntensity = 0.88;
    this.key = new T.DirectionalLight("white", 1.7);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.radius = 4;
    const fill = new T.DirectionalLight("white", 0.65);
    fill.position.set(0.5, 0.35, 1);
    fill.target = this.camera;
    this.camera.add(fill);
    this.scene.add(this.camera, this.key, this.key.target);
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
      const entry = { body, group, material: makeMaterial(body, i), rest: poseOf(body.placement) };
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
    if (!keepView) this.fit(false);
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
    free(entry.group, entry.material);
    entry.group.clear();
    entry.cap = null;
    entry.outer = null;
    entry.solid = solid;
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
    this.loads = this.turn = this.paths = this.selected = this.hovered = null;
    this.broken = null;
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
      const by = this.layout?.get(name);
      if (apart && by) for (const p of points) out.push(p.clone().addScaledVector(by, apart));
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
        const by = this.layout.get(name);
        if (entry.mesh && by) {
          part.setFromPoints(this.spread.get(name)).translate(P.copy(by).multiplyScalar(this.apart));
          box.union(part);
        }
      }
    }
    this.bounds = box;
    const s = this.size;
    const floor = box.min.z - s * 0.002;
    const middle = box.getCenter(new T.Vector3());
    const reach = Math.max(box.max.x - box.min.x, box.max.y - box.min.y) / 2 + s * 0.9;

    this.grid.position.set(middle.x, middle.y, floor);
    this.grid.scale.set(reach * 2, reach * 2, 1);
    const { uniforms } = this.grid.material;
    uniforms.step.value = this.step;
    uniforms.centre.value.set(middle.x, middle.y);
    uniforms.radius.value = reach;

    this.ground.position.set(middle.x, middle.y, floor + s * 0.0004);
    this.ground.scale.set(reach * 3, reach * 3, 1);

    const radius = box.getSize(new T.Vector3()).length() / 2;
    this.key.position.copy(middle).addScaledVector(KEY, radius * 3);
    this.key.target.position.copy(middle);
    const { shadow } = this.key;
    const half = radius * 1.25;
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
    this.colours = { accent: colour("--accent") || stage.ink };
    this.renderer.setClearColor(stage.bottom, 1);
    this.pen.rim = stage.rim;
    const back = this.backdrop.material.uniforms;
    for (const name of ["top", "bottom", "glow"]) back[name].value.copy(raw(stage[name]));
    const grid = this.grid.material.uniforms;
    grid.colour.value.copy(raw(stage.grid));
    grid.minor.value = stage.minor;
    grid.major.value = stage.major;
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
    for (const { mesh, pen, material } of this.bodies.values()) {
      const { uniforms } = material.userData;
      uniforms.uRisk.value = o.mode === "risk" ? 1 : 0;
      uniforms.uXray.value = xray ? 1 : 0;
      uniforms.uNeutral.value.set(this.stage.neutral);
      material.transparent = xray;
      material.opacity = xray ? 0.17 : 1;
      material.depthWrite = !xray;
      material.side = xray ? T.FrontSide : T.DoubleSide;
      material.clippingPlanes = o.section ? [this.clip] : null;
      material.needsUpdate = true;
      if (!mesh) continue;
      mesh.castShadow = !xray;
      pen.clippingPlanes = material.clippingPlanes;
      pen.needsUpdate = true;
    }
    if (o.section) this.#cutAt(o.section);
    for (const entry of this.bodies.values()) this.#capped(entry, Boolean(o.section) && !xray);
    this.#highlight();
    this.#glow();
    if (this.paths) this.paths.visible = o.paths;
    this.grid.visible = o.grid;
    this.contact.mesh.material.uniforms.strength.value = this.stage.contact * (xray ? 0.45 : 1);
    if ("explode" in change) this.#takeApart(change.explode);
    this.stale = true;
    this.setPhase(this.phase);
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
    if (this.framed) this.look(this.framed, !small, to);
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
    const by = this.layout?.get(name);
    return by ? by.clone().multiplyScalar(this.apart) : new T.Vector3();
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
      for (const [side, change] of [[T.BackSide, T.IncrementWrapStencilOp], [T.FrontSide, T.DecrementWrapStencilOp]]) {
        const count = new T.Mesh(
          entry.mesh.geometry,
          new T.MeshBasicMaterial({
            side, colorWrite: false, depthWrite: false, depthTest: false, clippingPlanes: [this.clip],
            stencilWrite: true, stencilFunc: T.AlwaysStencilFunc,
            stencilFail: change, stencilZFail: change, stencilZPass: change,
          }),
        );
        count.renderOrder = order;
        group.add(count);
      }
      const material = makeMaterial(entry.body, [...this.bodies.keys()].indexOf(entry.body.name));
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
    for (const [name, { patch, halo }] of this.joints) {
      if (!patch) continue;
      const spot = this.glow?.[name];
      patch.visible = halo.visible = Boolean(spot) && this.options.mode !== "solid";
      if (!spot) continue;
      patch.material.color.set(spot.css);
      patch.material.opacity = 0.1 + 0.5 * spot.value;
      halo.material.color.set(spot.css);
      halo.material.opacity = Math.max(0, spot.value - 0.55) * 0.9;
    }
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
    if (this.design) this.#layGuides();
    if (this.options.section) this.#layCaps();
    this.#placeForces();
    this.stale = true;
    this.invalidate();
  }

  /** Where each arrow starts and ends now, and what its label says. */
  #placeForces() {
    const on = this.loads && this.options.forces && !this.apart;
    const [at, force] = [new T.Vector3(), new T.Vector3()];
    const eye = new T.Vector3();
    for (const a of this.arrows ?? []) {
      a.label.shown = a.arrow.group.visible = false;
      if (!on) continue;
      sample(a.at, this.phase, at);
      sample(a.force, this.phase, force);
      const size = force.length();
      const share = size / this.most;
      if (share <= 0.01) continue;
      // In mm along the model, and never so short on screen that its head cannot be seen.
      const px = this.#pixel(at) * this.#inkScale();
      const reach = this.size * ARROW * (a.into ? 1 : 0.7);
      const length = Math.max(reach * share ** 0.75 * this.#nearness(), 22 * px);
      force.normalize().multiplyScalar(length);
      a.start.copy(at);
      a.tip.copy(at);
      if (a.into) a.start.sub(force);
      else a.tip.add(force);
      const picked = this.selected && [a.name, a.body].includes(this.selected.name);
      const quiet = Boolean(this.selected) && !picked;
      const ink = quiet ? "faint" : a.into || picked ? "full" : "held";
      a.arrow.material(this.inks[ink], this.inks[ink === "full" ? "rim" : `${ink}Rim`]);
      a.arrow.set(a.start, a.tip, px, eye.copy(this.camera.position).sub(at).normalize());
      a.label.shown = share > 0.05 && (a.kind === "load" || Boolean(picked));
      const text = quantity(Number(size.toPrecision(3)), "N");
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
    return (2 * depth * Math.tan(T.MathUtils.degToRad(this.camera.fov / 2))) / (this.root.clientHeight || 600);
  }

  /** Arrows are drawn a little finer in a small view, so that they do not bury the model. */
  #inkScale() {
    return T.MathUtils.clamp(Math.min(this.root.clientWidth, this.root.clientHeight) / 640, 0.65, 1);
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
    return [((v.x + 1) / 2) * this.root.clientWidth, ((1 - v.y) / 2) * this.root.clientHeight];
  }

  /** Paint the joint symbols over the model. */
  #paintMarks() {
    const { ctx } = this.pen;
    const ratio = this.renderer.getPixelRatio();
    const [width, height] = [this.root.clientWidth, this.root.clientHeight];
    if (this.ink.width !== Math.round(width * ratio) || this.ink.height !== Math.round(height * ratio)) {
      this.ink.width = Math.round(width * ratio);
      this.ink.height = Math.round(height * ratio);
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (this.options.joints) this.#paintJoints();
  }

  #paintJoints() {
    const { pen, colours, stage } = this;
    const { ctx } = pen;
    const is = (ref, name) => ref?.kind === "joint" && ref.name === name;
    const point = new T.Vector3();
    for (const [name, { mark, symbol }] of this.joints) {
      // A joint in the half that a section takes away is not shown.
      if (this.options.section && this.clip.distanceToPoint(mark.position) < -this.size * 0.01) continue;
      const [picked, near] = [is(this.selected, name), is(this.hovered, name)];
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

  select(ref) {
    this.selected = ref;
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
      const lit = is(this.selected, name) || is(this.hovered, name);
      if (lit) pen.color.set(this.colours.accent);
      else if (xray) pen.color.copy(material.userData.color).lerp(new T.Color(this.stage.ink), 0.3);
      else if (risk) pen.color.set(this.stage.neutral).multiplyScalar(0.28);
      else pen.color.copy(edgeColor(material, dark));
      pen.linewidth = lit ? 1.8 : 1;
      pen.opacity = lit ? 1 : xray ? 0.55 : 0.72;
    }
  }

  #listen() {
    const ray = new T.Raycaster();
    const at = new T.Vector2();
    let down = null;
    const pick = (event) => {
      const box = this.canvas.getBoundingClientRect();
      at.set(((event.clientX - box.left) / box.width) * 2 - 1, 1 - ((event.clientY - box.top) / box.height) * 2);
      ray.setFromCamera(at, this.camera);
      if (this.options.joints) {
        let [best, found] = [12, null]; // px
        for (const [name, { mark }] of this.joints) {
          const spot = this.#onScreen(mark.position);
          const off = spot ? Math.hypot(spot[0] - (event.clientX - box.left), spot[1] - (event.clientY - box.top)) : best;
          if (off < best) [best, found] = [off, name];
        }
        if (found) return { kind: "joint", name: found };
      }
      const meshes = [...this.bodies.values()].filter((b) => b.mesh && b.group.visible).map((b) => b.mesh);
      const hit = ray.intersectObjects(meshes, false).find((h) => {
        return !this.options.section || this.clip.distanceToPoint(h.point) >= 0;
      });
      return hit?.object.userData.ref ?? null;
    };
    this.canvas.addEventListener("pointerdown", (e) => (down = [e.clientX, e.clientY]));
    this.canvas.addEventListener("pointerup", (e) => {
      if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5) this.handlers.pick?.(pick(e));
      down = null;
    });
    let waiting = false;
    this.canvas.addEventListener("pointermove", (e) => {
      if (waiting || e.buttons) return;
      waiting = true;
      requestAnimationFrame(() => {
        waiting = false;
        const ref = pick(e);
        this.canvas.style.cursor = ref ? "pointer" : "";
        this.handlers.hover?.(ref);
      });
    });
    this.canvas.addEventListener("pointerleave", () => this.handlers.hover?.(null));
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute("aria-label", "The model. Arrow keys turn it, plus and minus zoom, F shows all of it.");
    this.canvas.addEventListener("keydown", (e) => {
      const turn = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      const zoom = { "+": 0.85, "=": 0.85, "-": 1.18 }[e.key];
      if (!turn && !zoom) return;
      e.preventDefault();
      this.#nudge(turn ?? [0, 0], zoom ?? 1);
    });
    this.canvas.addEventListener("dblclick", (e) => {
      const ref = pick(e);
      if (ref) this.focus(ref);
      else this.fit();
    });
  }

  // ---------------------------------------------------------------- camera

  fit(ease = true) {
    this.look("iso", ease);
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

  /** What to aim at, and from how far, so that the whole design fills the view along `direction`. */
  #fitting(direction, apart) {
    const right = new T.Vector3().crossVectors(this.camera.up, direction).normalize();
    const up = new T.Vector3().crossVectors(direction, right);
    const tall = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    const wide = tall * this.camera.aspect;
    const target = this.centre.clone();
    const points = this.#framing(apart);
    let distance = this.size * 3;
    const v = new T.Vector3();
    // Perspective shifts the outline as the camera moves, so close in on the answer.
    for (let pass = 0; pass < 7; pass++) {
      let [left, rightmost, low, high] = [Infinity, -Infinity, Infinity, -Infinity];
      for (const p of points) {
        v.copy(p).sub(target);
        const depth = Math.max(distance - v.dot(direction), this.size * 0.05);
        const [x, y] = [v.dot(right) / (depth * wide), v.dot(up) / (depth * tall)];
        [left, rightmost] = [Math.min(left, x), Math.max(rightmost, x)];
        [low, high] = [Math.min(low, y), Math.max(high, y)];
      }
      target.addScaledVector(right, ((left + rightmost) / 2) * distance * wide);
      target.addScaledVector(up, ((low + high) / 2) * distance * tall);
      distance *= Math.max(rightmost - left, high - low) / (2 * FILL);
    }
    return { target, distance };
  }

  /** Bring a part or joint into sight. A view that shows it already is left alone. */
  focus(ref) {
    const entry = this.bodies.get(ref.name) ?? this.joints.get(ref.name);
    if (!entry) return;
    const centre = new T.Vector3();
    let radius = this.size * 0.26;
    if (entry.mesh) {
      const sphere = entry.mesh.geometry.boundingSphere;
      centre.copy(sphere.center).applyMatrix4(entry.group.matrixWorld);
      radius = Math.max(sphere.radius * 1.2, this.size * 0.2);
    } else {
      entry.mark.getWorldPosition(centre);
    }
    const seen = centre.clone().project(this.camera);
    if (Math.max(Math.abs(seen.x), Math.abs(seen.y)) < 0.85) return;
    const direction = this.camera.position.clone().sub(this.controls.target).normalize();
    this.framed = null;
    // Near enough to see it, but no nearer than it needs, so that its place stays clear.
    const close = this.#distance(radius);
    const now = this.camera.position.distanceTo(this.controls.target);
    this.#fly(centre, direction, Math.min(Math.max(now, close), 1.5 * close), true);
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

  #step(now) {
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
    this.stale = true;
    this.invalidate();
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
    this.stale = true;
    this.invalidate();
  }

  // ---------------------------------------------------------------- drawing

  #resize() {
    const { clientWidth: w, clientHeight: h } = this.root;
    if (!w || !h) return;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    if (this.framed && this.box) this.look(this.framed, false); // until the user moves the view
    this.invalidate();
  }

  /** Draw once, soon. Nothing is drawn while nothing changes. */
  invalidate() {
    if (this.waiting) return;
    this.waiting = true;
    requestAnimationFrame((now) => {
      this.waiting = false;
      this.#step(now);
      this.controls.update();
      this.draw();
      if (this.again) {
        this.again = false;
        this.invalidate();
      }
    });
  }

  draw() {
    this.#render();
    const { clientWidth, clientHeight } = this.root;
    this.labels.update(this.camera, clientWidth, clientHeight, this.#top(clientHeight));
    this.cube.update(this.camera.matrixWorldInverse.elements);
  }

  /** The model, the arrows over it, the outlines round it, then the marks on the canvas above. */
  #render() {
    const { renderer, camera, scene } = this;
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
    for (const { cap } of this.bodies.values()) {
      if (cap) cap.material.userData.uniforms.uHatch.value = 6 * renderer.getPixelRatio();
    }
    this.#placeForces(); // their size on screen follows the camera
    if (this.stale && this.box) {
      this.stale = false;
      this.guides.visible = false;
      this.contact.update(renderer, scene, this.bounds, this.floor, this.size);
      this.guides.visible = this.apart > 0;
      renderer.shadowMap.needsUpdate = true;
    }
    const px = this.#pixel(this.controls.target);
    Object.assign(this.guides.material, { dashSize: 6 * px, gapSize: 4 * px });
    this.#lightBehind();
    renderer.render(scene, camera);
    renderer.autoClear = false;
    renderer.clearDepth();
    renderer.render(this.over, camera);
    renderer.autoClear = true;
    const same = this.selected?.name === this.hovered?.name;
    if (!same) this.#renderOutline(this.hovered, 1);
    this.#renderOutline(this.selected, 2);
    this.#paintMarks();
  }

  /** Put the lighter patch of the backdrop behind the middle of the design. */
  #lightBehind() {
    const { centre, aspect } = this.backdrop.material.uniforms;
    aspect.value = this.camera.aspect;
    const v = P.copy(this.centre).project(this.camera);
    centre.value.set((v.x + 1) / 2, (v.y + 1) / 2 + 0.04);
  }

  #renderOutline(ref, width) {
    const entry = ref?.kind === "body" && this.bodies.get(ref.name);
    if (!entry?.mesh || !entry.group.visible) return;
    const meshes = this.broken?.entry === entry ? this.broken.pieces : [entry.mesh];
    const { renderer, camera, scene, outline } = this;
    const size = renderer.getDrawingBufferSize(new T.Vector2());
    outline.mask.setSize(size.x, size.y);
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
    renderer.render(outline.scene, outline.camera);
    renderer.autoClear = true;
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

  /** A picture of the view, 2400 px wide or more, as a PNG data address. `transparent` leaves
   *  out the backdrop and the floor, and keeps the shadows. */
  picture({ transparent = false } = {}) {
    const { renderer } = this;
    const usual = renderer.getPixelRatio();
    renderer.setPixelRatio(Math.max(usual, PICTURE_PX / this.root.clientWidth));
    if (transparent) {
      this.backdrop.visible = this.grid.visible = false;
      renderer.setClearColor("black", 0);
    }
    this.#render();
    const whole = document.createElement("canvas");
    [whole.width, whole.height] = [this.canvas.width, this.canvas.height];
    const ctx = whole.getContext("2d");
    ctx.drawImage(this.canvas, 0, 0);
    ctx.drawImage(this.ink, 0, 0, whole.width, whole.height);
    const data = whole.toDataURL("image/png");
    this.backdrop.visible = true;
    this.grid.visible = this.options.grid;
    renderer.setClearColor(this.stage.bottom, 1);
    renderer.setPixelRatio(usual);
    this.draw();
    return data;
  }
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

const [P, Q, H] = [new T.Vector3(), new T.Quaternion(), new T.Object3D()];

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
