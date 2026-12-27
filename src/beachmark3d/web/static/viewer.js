// The 3D view: parts, motion, forces, risk and broken parts. It knows nothing of the panels.

import * as T from "./vendor/three.js";
import { Labels, Pen, arc, jointSymbol } from "./marks.js";
import { edgeColor, makeMaterial, setSpots, toEdges, toGeometry } from "./material.js";
import { quantity } from "./text.js";
import { getTheme } from "./theme.js";

const VIEWS = {
  iso: [1, -1.25, 0.85],
  front: [0, -1, 0],
  right: [1, 0, 0],
  top: [0, -0.001, 1],
};
const still = matchMedia("(prefers-reduced-motion: reduce)");
const FILL = 0.82; // how much of the view the whole design takes

export class Viewer {
  constructor(root) {
    this.root = root;
    this.renderer = new T.WebGLRenderer({ antialias: true, stencil: true });
    this.renderer.localClippingEnabled = true;
    this.canvas = this.renderer.domElement;
    this.canvas.setAttribute("aria-label", "3D view of the mechanism");
    root.prepend(this.canvas);
    this.#makeInk();

    this.scene = new T.Scene();
    this.camera = new T.PerspectiveCamera(32, 1, 0.5, 5000);
    this.camera.up.set(0, 0, 1);
    this.controls = new T.OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = !still.matches;
    this.controls.dampingFactor = 0.12;
    this.controls.addEventListener("change", () => this.invalidate());
    this.controls.addEventListener("start", () => (this.tween = this.framed = null));
    this.#light();
    this.#makeOutline();

    this.world = new T.Group(); // everything that belongs to the design
    this.marks = new T.Group(); // everything drawn over it
    this.scene.add(this.world, this.marks);
    this.grid = makeGrid();
    this.scene.add(this.grid);
    this.step = 10; // mm between the lines of the grid

    const overlay = document.createElement("div");
    overlay.className = "labels";
    root.append(overlay);
    this.labels = new Labels(overlay);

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

  /** Even light that turns with the camera, so that no side of a part is ever in the dark.
   *  A surface that faces the camera gets its own colour, as the legend shows it. */
  #light() {
    const lamp = (strength, x, y, z) => {
      const light = new T.DirectionalLight("white", strength * Math.PI);
      light.position.set(x, y, z);
      light.target = this.camera;
      this.camera.add(light);
    };
    lamp(0.6, -0.5, 0.65, 0.57);
    lamp(0.24, 0.7, 0, 0.7);
    this.scene.add(this.camera, new T.AmbientLight("white", 0.49 * Math.PI));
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
    this.design = design;
    design.bodies.forEach((body, i) => {
      const group = new T.Group();
      group.name = body.name;
      const entry = { body, group, material: makeMaterial(body, i), rest: poseOf(body.placement) };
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
      if (patch) this.marks.add(patch);
      this.joints.set(joint.name, { joint, mark, patch, rest, symbol: jointSymbol(joint.kind) });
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
      new T.MeshBasicMaterial({ transparent: true, depthTest: false, depthWrite: false, side: T.DoubleSide }),
    );
    patch.renderOrder = 11;
    patch.visible = false;
    return patch;
  }

  #dress(entry, solid) {
    free(entry.group, entry.material);
    entry.group.clear();
    entry.cap = null;
    entry.solid = solid;
    entry.mesh = new T.Mesh(toGeometry(solid), entry.material);
    entry.mesh.userData.ref = { kind: "body", name: entry.body.name };
    entry.lines = new T.LineSegments(
      toEdges(solid),
      new T.LineBasicMaterial({ transparent: true }),
    );
    entry.group.add(entry.mesh, entry.lines);
  }

  /** New shapes for the same design, such as while a size is dragged. */
  setSolid(name, solid) {
    const entry = this.bodies.get(name);
    if (!entry) return;
    this.#dress(entry, solid);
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
    this.loads = this.arrows = this.turn = this.paths = this.selected = this.hovered = null;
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
    this.camera.near = s / 200;
    this.camera.far = s * 30;
    this.controls.minDistance = s * 0.08;
    this.controls.maxDistance = s * 8;
    this.#outer(motion);
    this.#layGrid();
  }

  /** The outermost points of the design over its motion: what a view of all of it must hold. */
  #outer(motion) {
    this.points = [];
    for (const [name, entry] of this.bodies) {
      if (!entry.mesh) continue;
      entry.outer ??= outermost(entry.solid.positions);
      const track = motion?.bodies[name];
      const step = Math.ceil((track?.pos.length ?? 1) / 12);
      const poses = track ? track.pos.map((pos, i) => ({ pos, quat: track.quat[i] })) : [entry.rest];
      for (const pose of poses.filter((_, i) => i % step === 0)) {
        const matrix = matrixOf(pose);
        for (const p of entry.outer) this.points.push(p.clone().applyMatrix4(matrix));
      }
    }
    for (const joint of this.design.joints) {
      for (const pos of motion?.joints[joint.name]?.pos ?? [joint.pos]) this.points.push(new T.Vector3(...pos));
    }
    if (this.points.length < 2) {
      for (let i = 0; i < 8; i++) this.points.push(corner(this.box, i, new T.Vector3()));
    }
  }

  /** A sheet of squares under the design, a little larger than it, edged on a line. */
  #layGrid() {
    const { min, max } = this.box;
    const span = Math.max(max.x - min.x, max.y - min.y, this.size * 0.4);
    this.step = round(span / 16);
    const margin = span * 0.1;
    const { low, high } = this.grid.material.uniforms;
    low.value.set(min.x - margin, min.y - margin).divideScalar(this.step).floor().multiplyScalar(this.step);
    high.value.set(max.x + margin, max.y + margin).divideScalar(this.step).ceil().multiplyScalar(this.step);
    this.grid.material.uniforms.step.value = this.step;
    this.grid.position.set((low.value.x + high.value.x) / 2, (low.value.y + high.value.y) / 2, min.z - this.size * 0.002);
    this.grid.scale.set(high.value.x - low.value.x + this.step, high.value.y - low.value.y + this.step, 1);
  }

  /** Take the colours of the page: the view, the text on it and the colour of selection. */
  setTheme() {
    const styles = getComputedStyle(this.root);
    const colour = (name) => styles.getPropertyValue(name).trim();
    this.colours = { view: colour("--view"), text: colour("--text"), accent: colour("--accent"), quiet: colour("--text-2") };
    const { view, text, accent } = this.colours;
    this.renderer.setClearColor(view);
    this.pen.rim = view;
    // These shaders write colours as they stand, so they take them unconverted.
    const raw = (css) => new T.Color().setStyle(css, T.LinearSRGBColorSpace);
    const { minor, major } = this.grid.material.uniforms;
    minor.value.copy(raw(view)).lerp(raw(text), 0.1);
    major.value.copy(raw(view)).lerp(raw(text), 0.21);
    this.outline.rim.uniforms.colour.value.copy(raw(accent));
    this.paths?.children.forEach((line) => line.material.color.set(this.colours.quiet));
    this.#highlight();
    this.invalidate();
  }

  // ---------------------------------------------------------------- how it is shown

  setOptions(change) {
    const o = Object.assign(this.options, change);
    const xray = o.mode === "xray";
    for (const { mesh, lines, material } of this.bodies.values()) {
      material.userData.uniforms.uRisk.value = o.mode === "risk" ? 1 : 0;
      material.transparent = xray;
      material.opacity = xray ? 0.14 : 1;
      material.depthWrite = !xray;
      material.side = xray ? T.FrontSide : T.DoubleSide;
      material.clippingPlanes = o.section ? [this.clip] : null;
      material.needsUpdate = true;
      if (!mesh) continue;
      lines.material.clippingPlanes = material.clippingPlanes;
    }
    if (o.section) this.#cutAt(o.section);
    for (const entry of this.bodies.values()) this.#capped(entry, Boolean(o.section) && !xray);
    this.#highlight();
    this.#glow();
    if (this.paths) this.paths.visible = o.paths;
    this.grid.visible = o.grid;
    this.setPhase(this.phase);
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
      const shape = new T.BufferGeometry();
      for (const name of ["position", "normal"]) shape.setAttribute(name, new T.BufferAttribute(new Float32Array(12), 3));
      shape.setAttribute("cut", new T.BufferAttribute(new Float32Array(4), 1));
      shape.setIndex([0, 1, 2, 0, 2, 3]);
      const face = new T.Mesh(shape, material);
      face.frustumCulled = false;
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
    for (const [name, { patch }] of this.joints) {
      if (!patch) continue;
      const spot = this.glow?.[name];
      patch.visible = Boolean(spot) && this.options.mode !== "solid";
      if (!spot) continue;
      patch.material.color.set(spot.css);
      patch.material.opacity = 0.12 + 0.5 * spot.value;
    }
  }

  setVisible(name, visible) {
    if (visible) this.hidden.delete(name);
    else this.hidden.add(name);
    const entry = this.bodies.get(name);
    if (entry) entry.group.visible = visible;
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
          new T.LineBasicMaterial({ color: this.colours.quiet, transparent: true, depthTest: false }),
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
    this.loads = loads;
    this.arrows = [];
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
      const entry = { kind, name, at, force, into, body, start: new T.Vector3(), tip: new T.Vector3(), el };
      const far = into ? entry.start : entry.tip;
      entry.label = this.labels.add("force", el, (v) => v.copy(far), { lift: [8, 0] });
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
    this.setPhase(this.phase);
  }

  /** Put every part where it is at `phase`, from 0 to 1 through the cycle. */
  setPhase(phase) {
    this.phase = phase;
    const out = new T.Vector3();
    for (const [name, entry] of this.bodies) {
      const track = this.motion?.bodies[name];
      if (track) between(track, phase, entry.group);
      else applyPose(entry.group, entry.rest);
      entry.shift = null;
      if (this.options.explode > 0) {
        entry.group.updateMatrix();
        const sphere = entry.mesh?.geometry.boundingSphere;
        out.copy(sphere ? sphere.center : new T.Vector3()).applyMatrix4(entry.group.matrix);
        entry.shift = out.clone().sub(this.centre).multiplyScalar(this.options.explode * 0.9);
        entry.group.position.add(entry.shift);
      }
    }
    for (const [name, { joint, mark, patch, rest }] of this.joints) {
      const track = this.motion?.joints[name];
      if (track) between(track, phase, mark);
      else applyPose(mark, rest);
      const shift = this.bodies.get(joint.child)?.shift;
      if (shift) mark.position.add(shift);
      patch?.position.copy(mark.position);
      patch?.quaternion.copy(mark.quaternion);
    }
    if (this.options.section) this.#layCaps();
    this.#placeForces();
    this.invalidate();
  }

  /** Where each arrow starts and ends now, and what its label says. */
  #placeForces() {
    const whole = this.options.explode === 0;
    const on = this.loads && this.options.forces && whole;
    const [at, force] = [new T.Vector3(), new T.Vector3()];
    for (const a of this.arrows ?? []) {
      a.label.shown = a.shown = false;
      if (!on) continue;
      sample(a.at, this.phase, at);
      sample(a.force, this.phase, force);
      const size = force.length();
      const share = size / this.most;
      if (share <= 0.01) continue;
      // In mm along the model, and never so short on screen that its head cannot be seen.
      const length = Math.max(this.size * 0.3 * share ** 0.75 * this.#nearness(), 16 * this.#pixel(at));
      force.normalize().multiplyScalar(length);
      a.start.copy(at);
      a.tip.copy(at);
      if (a.into) a.start.sub(force);
      else a.tip.add(force);
      a.shown = true;
      const picked = this.selected && [a.name, a.body].includes(this.selected.name);
      a.quiet = Boolean(this.selected) && !picked;
      a.label.shown = share > 0.05 && (a.kind === "load" || Boolean(picked));
      const text = quantity(Number(size.toPrecision(3)), "N");
      if (a.label.shown && a.el.textContent !== text) a.el.textContent = text;
    }
  }

  /** How many mm one pixel covers at a point of the model. */
  #pixel(at) {
    const depth = at.distanceTo(this.camera.position);
    return (2 * depth * Math.tan(T.MathUtils.degToRad(this.camera.fov / 2))) / (this.root.clientHeight || 600);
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

  /** Paint the joints, the forces and the torque of the drive over the model. */
  #paintMarks() {
    const { pen, colours } = this;
    const { ctx } = pen;
    const ratio = this.renderer.getPixelRatio();
    const [width, height] = [this.root.clientWidth, this.root.clientHeight];
    if (this.ink.width !== Math.round(width * ratio) || this.ink.height !== Math.round(height * ratio)) {
      this.ink.width = Math.round(width * ratio);
      this.ink.height = Math.round(height * ratio);
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (this.options.joints) this.#paintJoints();
    pen.ink = colours.text;
    if (this.loads && this.options.forces && this.options.explode === 0) {
      for (const a of this.arrows) {
        const [from, to] = [a.shown && this.#onScreen(a.start), a.shown && this.#onScreen(a.tip)];
        if (!from || !to) continue;
        ctx.globalAlpha = a.quiet ? 0.3 : 1;
        pen.arrow(from, to, { open: a.kind === "joint" });
      }
      ctx.globalAlpha = 1;
      this.#paintTorque();
    }
  }

  #paintJoints() {
    const { pen, colours } = this;
    const is = (ref, name) => ref?.kind === "joint" && ref.name === name;
    const point = new T.Vector3();
    for (const [name, { mark, symbol }] of this.joints) {
      const [picked, near] = [is(this.selected, name), is(this.hovered, name)];
      const width = picked ? 3 : near ? 2 : 1.1;
      pen.ink = picked ? colours.accent : colours.text;
      const size = 9 * this.#pixel(mark.position);
      const screen = (v) => this.#onScreen(point.copy(v).multiplyScalar(size).applyQuaternion(mark.quaternion).add(mark.position));
      for (const line of symbol.lines) {
        const points = line.map(screen);
        if (points.every(Boolean)) pen.line(points, width);
      }
      for (const head of symbol.heads) {
        const [from, to] = head.map(screen);
        if (from && to && Math.hypot(to[0] - from[0], to[1] - from[1]) > 8) pen.head(from, to, 7, { width });
      }
    }
  }

  #paintTorque() {
    if (!this.turn) return;
    const { drive } = this.motion;
    const track = this.motion.joints[drive.joint];
    const shape = arc(sampleNumber(this.loads.effort, this.phase) / this.turn.most);
    if (!shape) return;
    const { frame } = this.turn;
    between(track, 0, frame);
    const centre = sample(track.pos, this.phase, new T.Vector3());
    const radius = this.size * 0.11 * this.#nearness();
    const points = shape.map((v) => this.#onScreen(v.multiplyScalar(radius).applyQuaternion(frame.quaternion).add(centre)));
    if (!points.every(Boolean)) return;
    this.pen.line(points, 2);
    // The head runs on along the arc from a point a few pixels back.
    const tip = points.at(-1);
    const back = points.findLast((p) => Math.hypot(p[0] - tip[0], p[1] - tip[1]) > 6) ?? points[0];
    this.pen.head(back, tip, 11);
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
    for (const [name, { material, lines }] of this.bodies) {
      if (!lines) continue;
      const lit = is(this.selected, name) || is(this.hovered, name);
      if (lit) lines.material.color.set(this.colours.accent);
      else if (xray) lines.material.color.set(this.colours.text);
      else lines.material.color.copy(edgeColor(material, dark));
      lines.material.opacity = lit ? 1 : xray ? 0.45 : 0.9;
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

  look(name, ease = true) {
    const direction = new T.Vector3(...VIEWS[name]).normalize();
    this.framed = name;
    const { target, distance } = this.#fitting(direction);
    this.far = distance;
    this.#fly(target, direction, distance, ease);
    this.#placeForces();
  }

  /** What to aim at, and from how far, so that the whole design fills the view along `direction`. */
  #fitting(direction) {
    const right = new T.Vector3().crossVectors(this.camera.up, direction).normalize();
    const up = new T.Vector3().crossVectors(direction, right);
    const tall = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    const wide = tall * this.camera.aspect;
    const target = this.centre.clone();
    let distance = this.size * 2;
    const v = new T.Vector3();
    // Perspective shifts the outline as the camera moves, so close in on the answer.
    for (let pass = 0; pass < 6; pass++) {
      let [left, rightmost, low, high] = [Infinity, -Infinity, Infinity, -Infinity];
      for (const p of this.points) {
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

  #fly(target, direction, distance, ease) {
    const to = target.clone().addScaledVector(direction, distance);
    if (!ease || still.matches) {
      this.controls.target.copy(target);
      this.camera.position.copy(to);
      this.controls.update();
      return this.invalidate();
    }
    this.tween = {
      began: performance.now(),
      from: [this.controls.target.clone(), this.camera.position.clone()],
      to: [target.clone(), to],
    };
    this.invalidate();
  }

  /** Turn the view a little about its target, or move it nearer. */
  #nudge([across, up], zoom) {
    const offset = this.camera.position.clone().sub(this.controls.target);
    const right = new T.Vector3().crossVectors(this.camera.up, offset).normalize();
    offset.applyAxisAngle(this.camera.up, across * 0.14);
    const tilted = offset.clone().applyAxisAngle(right, up * 0.14);
    if (Math.abs(tilted.angleTo(this.camera.up) - Math.PI / 2) < 1.5) offset.copy(tilted);
    this.framed = null;
    this.tween = null;
    this.camera.position.copy(this.controls.target).addScaledVector(offset, zoom);
    this.invalidate();
  }

  #step(now) {
    if (!this.tween) return;
    const t = Math.min(1, (now - this.tween.began) / 200);
    const k = 1 - (1 - t) ** 3;
    const { from, to } = this.tween;
    this.controls.target.lerpVectors(from[0], to[0], k);
    this.camera.position.lerpVectors(from[1], to[1], k);
    if (t === 1) this.tween = null;
    else this.invalidate();
  }

  // ---------------------------------------------------------------- broken parts

  /** Show a part in two halves, pushed `gap` mm apart along the crack's normal (body axes). */
  breakBody(name, halves, normal, crack, gap) {
    this.mend();
    const entry = this.bodies.get(name);
    if (!entry?.mesh) return;
    const { uCrack, uCrackSize } = entry.material.userData.uniforms;
    uCrack.value.set(...crack);
    const pieces = halves.map((solid, side) => {
      const mesh = new T.Mesh(toGeometry(solid), entry.material);
      mesh.userData.ref = entry.mesh.userData.ref;
      const lines = new T.LineSegments(toEdges(solid), entry.lines.material);
      mesh.add(lines);
      mesh.position.set(...normal).multiplyScalar((side ? -0.5 : 0.5) * gap);
      return mesh;
    });
    let reach = 1;
    const { positions, cut } = halves[0];
    for (let i = 0; i < cut.length; i++) {
      if (!cut[i]) continue;
      const p = positions.subarray(3 * i, 3 * i + 3);
      reach = Math.max(reach, Math.hypot(p[0] - crack[0], p[1] - crack[1], p[2] - crack[2]));
    }
    uCrackSize.value = reach;
    entry.mesh.visible = entry.lines.visible = false;
    entry.group.add(...pieces);
    this.broken = { entry, pieces };
    this.invalidate();
  }

  mend() {
    if (!this.broken) return;
    const { entry, pieces } = this.broken;
    for (const piece of pieces) {
      entry.group.remove(piece);
      free(piece, entry.material, entry.lines.material);
    }
    entry.mesh.visible = entry.lines.visible = true;
    this.broken = null;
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
    });
  }

  draw() {
    this.#render();
    const { clientWidth, clientHeight } = this.root;
    this.labels.update(this.camera, clientWidth, clientHeight, this.#top(clientHeight));
  }

  /** The model, then the outlines round it, then the marks on the canvas above. */
  #render() {
    const { renderer, camera } = this;
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
    for (const { cap } of this.bodies.values()) {
      if (cap) cap.material.userData.uniforms.uHatch.value = 6 * renderer.getPixelRatio();
    }
    this.#placeForces(); // their size on screen follows the camera
    renderer.render(this.scene, camera);
    const same = this.selected?.name === this.hovered?.name;
    if (!same) this.#renderOutline(this.hovered, 1);
    this.#renderOutline(this.selected, 2);
    this.#paintMarks();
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

    for (const mesh of meshes) mesh.layers.enable(1);
    camera.layers.set(1);
    scene.overrideMaterial = outline.flat;
    renderer.setClearColor("black");
    renderer.setRenderTarget(outline.mask);
    renderer.render(scene, camera);
    renderer.setRenderTarget(null);
    renderer.setClearColor(this.colours.view);
    scene.overrideMaterial = null;
    camera.layers.set(0);
    for (const mesh of meshes) mesh.layers.disable(1);

    renderer.autoClear = false;
    renderer.render(outline.scene, outline.camera);
    renderer.autoClear = true;
  }

  /** The highest pixel that the design reaches. */
  #top(height) {
    if (!this.box) return 0;
    let y = -1;
    for (let i = 0; i < 8; i++) {
      y = Math.max(y, corner(this.box, i, P).project(this.camera).y);
    }
    return ((1 - y) / 2) * height;
  }

  /** A picture of the view, 1600 px wide or more, as a PNG data address. */
  picture() {
    const usual = this.renderer.getPixelRatio();
    this.renderer.setPixelRatio(Math.max(usual, 1600 / this.root.clientWidth));
    this.#render();
    const whole = document.createElement("canvas");
    [whole.width, whole.height] = [this.canvas.width, this.canvas.height];
    const ctx = whole.getContext("2d");
    ctx.drawImage(this.canvas, 0, 0);
    ctx.drawImage(this.ink, 0, 0, whole.width, whole.height);
    this.renderer.setPixelRatio(usual);
    this.draw();
    return whole.toDataURL("image/png");
  }
}

/** A sheet of thin lines, every tenth a little stronger, that fade where they would crowd. */
function makeGrid() {
  const grid = new T.Mesh(
    new T.PlaneGeometry(1, 1),
    new T.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: {
        step: { value: 10 }, low: { value: new T.Vector2() }, high: { value: new T.Vector2() },
        minor: { value: new T.Color() }, major: { value: new T.Color() },
      },
      vertexShader: `varying vec2 vAt;
        void main() { vec4 w = modelMatrix * vec4(position, 1.0); vAt = w.xy;
          gl_Position = projectionMatrix * viewMatrix * w; }`,
      fragmentShader: `varying vec2 vAt; uniform float step; uniform vec2 low; uniform vec2 high;
        uniform vec3 minor; uniform vec3 major;
        // Cover of a line one pixel wide at each whole number, gone when they are a few pixels apart.
        float lines(float x) {
          float w = max(fwidth(x), 1e-6);
          float d = abs(fract(x - 0.5) - 0.5) / w;
          return clamp(1.25 - d, 0.0, 1.0) * (1.0 - smoothstep(0.12, 0.3, w));
        }
        float edge(float x, float a, float b) {
          float w = max(fwidth(x), 1e-6);
          return clamp(1.25 - min(abs(x - a), abs(x - b)) / w, 0.0, 1.0);
        }
        void main() {
          vec2 w = fwidth(vAt);
          if (any(lessThan(vAt, low - w)) || any(greaterThan(vAt, high + w))) discard;
          float fine = max(lines(vAt.x / step), lines(vAt.y / step));
          float tenth = max(lines(vAt.x / step / 10.0), lines(vAt.y / step / 10.0));
          tenth = max(tenth, max(edge(vAt.x, low.x, high.x), edge(vAt.y, low.y, high.y)));
          gl_FragColor = vec4(mix(minor, major, tenth), max(fine, tenth));
        }`,
    }),
  );
  grid.renderOrder = -2;
  return grid;
}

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
    o.geometry?.dispose();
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

const [P, Q] = [new T.Vector3(), new T.Quaternion()];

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
