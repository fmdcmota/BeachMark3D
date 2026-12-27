// The 3D view: parts, motion, forces, risk and broken parts. It knows nothing of the panels.

import * as T from "./vendor/three.js";
import { Arrow, Labels, Turn, jointMark } from "./marks.js";
import { makeMaterial, setSpots, toEdges, toGeometry } from "./material.js";
import { FORCE, getTheme } from "./theme.js";

const VIEWS = {
  iso: [1, -1.25, 0.85],
  front: [0, -1, 0],
  right: [1, 0, 0],
  top: [0, -0.001, 1],
};
const still = matchMedia("(prefers-reduced-motion: reduce)");

export class Viewer {
  constructor(root) {
    this.root = root;
    this.renderer = new T.WebGLRenderer({ antialias: true, alpha: true, stencil: true });
    this.renderer.toneMapping = T.NeutralToneMapping;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = T.PCFShadowMap;
    this.renderer.localClippingEnabled = true;
    this.canvas = this.renderer.domElement;
    this.canvas.setAttribute("aria-label", "3D view of the mechanism");
    root.prepend(this.canvas);

    this.scene = new T.Scene();
    this.camera = new T.PerspectiveCamera(32, 1, 0.5, 5000);
    this.camera.up.set(0, 0, 1);
    this.controls = new T.OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = !still.matches;
    this.controls.dampingFactor = 0.12;
    this.controls.addEventListener("change", () => this.invalidate());
    this.controls.addEventListener("start", () => (this.tween = this.framed = null));

    const maker = new T.PMREMGenerator(this.renderer);
    this.scene.environment = maker.fromScene(new T.RoomEnvironment(), 0.04).texture;
    this.scene.environmentRotation.set(Math.PI / 2, 0, 0);
    this.key = new T.DirectionalLight("#fff6ea", 1.75);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.radius = 4;
    this.rim = new T.DirectionalLight("#bcd4ff", 0.7);
    this.scene.add(this.key, this.key.target, this.rim);

    this.world = new T.Group(); // everything that belongs to the design
    this.marks = new T.Group(); // everything drawn over it
    this.scene.add(this.world, this.marks);
    this.floor = this.#makeFloor();
    this.scene.add(this.floor.grid, this.floor.shadow);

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
      const mark = jointMark(joint.kind, this.size * 0.045);
      mark.userData.ref = { kind: "joint", name: joint.name };
      const rest = poseOf(joint);
      const patch = this.#patch(joint);
      this.marks.add(mark);
      if (patch) this.marks.add(patch);
      this.joints.set(joint.name, { joint, mark, patch, rest });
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
    entry.mesh.castShadow = entry.mesh.receiveShadow = true;
    entry.mesh.userData.ref = { kind: "body", name: entry.body.name };
    entry.lines = new T.LineSegments(
      toEdges(solid),
      new T.LineBasicMaterial({ color: "#0b0d0f", transparent: true, opacity: 0.55 }),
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
    this.loads = this.arrows = this.turn = this.paths = null;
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
    this.key.position.copy(this.centre).add(new T.Vector3(0.5, -0.75, 1.35).multiplyScalar(s * 1.4));
    this.key.target.position.copy(this.centre);
    this.rim.position.copy(this.centre).add(new T.Vector3(-1, 1, 0.4).multiplyScalar(s));
    const cam = this.key.shadow.camera;
    cam.left = cam.bottom = -s * 0.8;
    cam.right = cam.top = s * 0.8;
    cam.near = s * 0.3;
    cam.far = s * 4;
    cam.updateProjectionMatrix();
    this.key.shadow.normalBias = s * 0.0012;
    this.camera.near = s / 200;
    this.camera.far = s * 30;
    this.controls.minDistance = s * 0.08;
    this.controls.maxDistance = s * 8;
    const z = box.min.z - s * 0.012;
    this.floor.shadow.position.set(this.centre.x, this.centre.y, z);
    this.floor.grid.position.set(this.centre.x, this.centre.y, z - s * 0.001);
    for (const m of [this.floor.shadow, this.floor.grid]) m.scale.setScalar(s * 8);
    const step = 10 ** Math.floor(Math.log10(s / 4));
    this.floor.grid.material.uniforms.step.value = step;
    this.floor.grid.material.uniforms.reach.value = s * 2.2;
  }

  #makeFloor() {
    const plane = new T.PlaneGeometry(1, 1);
    const shadow = new T.Mesh(plane, new T.ShadowMaterial({ opacity: 0.3 }));
    shadow.receiveShadow = true;
    const grid = new T.Mesh(
      plane,
      new T.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        side: T.DoubleSide,
        uniforms: {
          step: { value: 10 }, reach: { value: 200 }, ink: { value: new T.Color("#8f98a3") },
          strength: { value: 0.2 },
        },
        vertexShader: `varying vec3 vAt; varying vec2 vOut;
          void main() { vec4 w = modelMatrix * vec4(position, 1.0); vAt = w.xyz;
            vOut = (modelMatrix * vec4(position.xy, 0.0, 0.0)).xy;
            gl_Position = projectionMatrix * viewMatrix * w; }`,
        fragmentShader: `varying vec3 vAt; varying vec2 vOut; uniform float step; uniform float reach;
          uniform vec3 ink; uniform float strength;
          float lines(vec2 p) { vec2 w = max(fwidth(p), 1e-5); vec2 d = abs(fract(p - 0.5) - 0.5) / w;
            return (1.0 - min(min(d.x, d.y), 1.0)) * (1.0 - smoothstep(0.2, 0.6, max(w.x, w.y))); }
          void main() { float fade = 1.0 - smoothstep(0.25, 1.0, length(vOut) / reach);
            float a = max(lines(vAt.xy / step) * 0.45, lines(vAt.xy / (step * 10.0)));
            gl_FragColor = vec4(ink, a * fade * strength); }`,
      }),
    );
    grid.renderOrder = -2;
    shadow.renderOrder = -1;
    return { shadow, grid };
  }

  setTheme() {
    const light = getTheme() === "light";
    this.floor.grid.material.uniforms.ink.value.set(light ? "#3c4650" : "#9aa5b1");
    this.floor.grid.material.uniforms.strength.value = light ? 0.24 : 0.2;
    this.floor.shadow.material.opacity = light ? 0.2 : 0.42;
    this.scene.environmentIntensity = light ? 0.66 : 0.4;
    this.renderer.toneMappingExposure = light ? 1.05 : 1.0;
    this.invalidate();
  }

  // ---------------------------------------------------------------- how it is shown

  setOptions(change) {
    const o = Object.assign(this.options, change);
    const xray = o.mode === "xray";
    for (const { mesh, lines, material } of this.bodies.values()) {
      material.userData.uniforms.uRisk.value = o.mode === "risk" ? 1 : 0;
      material.transparent = xray;
      material.opacity = xray ? 0.16 : 1;
      material.depthWrite = !xray;
      material.clippingPlanes = o.section ? [this.clip] : null;
      material.clipShadows = Boolean(o.section);
      material.needsUpdate = true;
      if (!mesh) continue;
      mesh.castShadow = !xray;
      lines.material.clippingPlanes = material.clippingPlanes;
    }
    if (o.section) this.#cutAt(o.section);
    for (const entry of this.bodies.values()) this.#capped(entry, Boolean(o.section) && !xray);
    for (const { mark } of this.joints.values()) mark.visible = o.joints;
    this.#highlight();
    this.#glow();
    if (this.forces) this.forces.visible = o.forces;
    if (this.paths) this.paths.visible = o.paths;
    this.floor.grid.visible = o.grid;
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
      Object.assign(uniforms, entry.material.userData.uniforms, { uHatch: { value: 9 }, uLayer: { value: 0 } });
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
          new T.LineBasicMaterial({ color: "#62a8ff", transparent: true, opacity: 0.75, depthTest: false }),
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
    if (this.forces) {
      free(this.forces);
      this.marks.remove(this.forces);
    }
    this.loads = loads;
    this.forces = null;
    this.labels.clear("force");
    if (!loads) return this.invalidate();
    this.forces = new T.Group();
    this.arrows = [];
    let most = 0;
    const seek = (rows) => rows.forEach((f) => (most = Math.max(most, Math.hypot(...f))));
    for (const load of loads.applied) if (load.force) seek(load.force);
    for (const joint of Object.values(loads.joints ?? {})) seek(joint.force);
    this.most = most || 1;
    const add = (kind, name, at, force, into, body) => {
      if (!force || !force.some((f) => Math.hypot(...f) > 0.01 * this.most)) return;
      const arrow = new Arrow(FORCE[kind]);
      this.forces.add(arrow);
      const el = document.createElement("div");
      el.className = "tag force";
      el.style.color = FORCE[kind];
      const entry = { kind, name, arrow, at, force, into, body, end: new T.Vector3(), el };
      entry.label = this.labels.add("force", el, (v) => v.copy(entry.end), { lift: [8, 0] });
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
      this.turn = new Turn(FORCE.drive, this.size * 0.11);
      this.turn.userData.most = Math.max(...loads.effort.map(Math.abs), loads.available ?? 0) || 1;
      this.forces.add(this.turn);
    } else {
      this.turn = null;
    }
    this.forces.visible = this.options.forces;
    this.marks.add(this.forces);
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
    this.#drawForces();
    this.invalidate();
  }

  #drawForces() {
    if (!this.loads || !this.forces?.visible) {
      for (const a of this.arrows ?? []) a.label.shown = false;
      return;
    }
    const [at, force] = [new T.Vector3(), new T.Vector3()];
    const whole = this.options.explode === 0;
    for (const a of this.arrows) {
      sample(a.at, this.phase, at);
      sample(a.force, this.phase, force);
      const size = force.length();
      const share = size / this.most;
      const near = this.#nearness();
      const length = this.size * 0.3 * share ** 0.75 * near;
      a.arrow.point(at, force.normalize(), whole ? length : 0, this.size * 0.0042 * near, a.into);
      const picked = this.selected && [a.name, a.body].includes(this.selected.name);
      const quiet = this.selected && !picked;
      a.arrow.shaft.material.opacity = a.arrow.tip.material.opacity = quiet ? 0.25 : 0.95;
      a.end.copy(at).addScaledVector(force, a.into ? -length : length);
      a.label.shown = whole && share > 0.05 && (a.kind === "load" || picked);
      const text = `${size >= 100 ? size.toFixed(0) : size.toPrecision(size < 1 ? 1 : 3)} N`;
      if (a.label.shown && a.el.textContent !== text) a.el.textContent = text;
    }
    if (this.turn) {
      const { drive } = this.motion;
      const track = this.motion.joints[drive.joint];
      between(track, 0, this.turn);
      sample(track.pos, this.phase, this.turn.position);
      this.turn.scale.setScalar(this.#nearness());
      this.turn.set(sampleNumber(this.loads.effort, this.phase) / this.turn.userData.most);
      if (!whole) this.turn.visible = false;
    }
  }

  /** Below 1 when the camera has come closer, so that arrows keep their size on screen. */
  #nearness() {
    const now = this.camera.position.distanceTo(this.controls.target);
    return Math.min(1, Math.max(0.2, now / (this.far || now)));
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
    this.#drawForces();
    this.invalidate();
  }

  hover(ref) {
    if (this.hovered?.name === ref?.name && this.hovered?.kind === ref?.kind) return;
    this.hovered = ref;
    this.#highlight();
    this.invalidate();
  }

  #highlight() {
    const is = (ref, kind, name) => ref?.kind === kind && ref.name === name;
    for (const [name, { material, lines }] of this.bodies) {
      const [picked, near] = [is(this.selected, "body", name), is(this.hovered, "body", name)];
      material.emissive.set(picked ? "#1c5fb8" : near ? "#8fb8e8" : "#000000");
      // A tint would change what the risk colours say, so there only the edges are lit.
      const tint = this.options.mode === "solid" ? 1 : 0;
      material.emissiveIntensity = tint * (picked ? 0.5 : near ? 0.12 : 0);
      if (!lines) continue;
      const xray = this.options.mode === "xray";
      const plain = xray ? (getTheme() === "light" ? "#3a4652" : "#93a1b0") : "#0b0d0f";
      lines.material.color.set(picked || near ? "#4f9bff" : plain);
      lines.material.opacity = picked ? 1 : near || xray ? 0.8 : 0.55;
    }
    for (const [name, { mark, color }] of this.joints) {
      const active = is(this.selected, "joint", name) || is(this.hovered, "joint", name);
      const scale = active ? 1.35 : 1;
      mark.scale.setScalar(scale);
      for (const child of mark.children) {
        if (child !== mark.userData.target) child.material.color.set(active ? "#62a8ff" : (color ?? "#dfe5ea"));
      }
    }
  }

  setJointColors(colors) {
    for (const [name, entry] of this.joints) entry.color = colors[name];
    this.#highlight();
    this.invalidate();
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
        const targets = [...this.joints.values()].map((j) => j.mark.userData.target);
        const hit = ray.intersectObjects(targets, false)[0];
        if (hit) return hit.object.parent.userData.ref;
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
    this.far = this.#fitting(direction);
    this.#fly(this.centre, direction, this.far, ease);
  }

  /** How far away the whole design just fits, seen along `direction`. */
  #fitting(direction) {
    const out = direction.clone().normalize();
    const right = new T.Vector3().crossVectors(this.camera.up, out).normalize();
    const up = new T.Vector3().crossVectors(out, right);
    const tall = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2));
    const wide = tall * this.camera.aspect;
    const v = new T.Vector3();
    let far = 0;
    for (let i = 0; i < 8; i++) {
      v.set(this.box[i & 1 ? "max" : "min"].x, this.box[i & 2 ? "max" : "min"].y, this.box[i & 4 ? "max" : "min"].z);
      v.sub(this.centre);
      const reach = Math.max(Math.abs(v.dot(right)) / wide, Math.abs(v.dot(up)) / tall);
      far = Math.max(far, v.dot(out) + reach * 1.16);
    }
    return far;
  }

  /** Fly to a part or joint, keeping the present direction of view. */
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
    const t = Math.min(1, (now - this.tween.began) / 420);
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
      mesh.castShadow = mesh.receiveShadow = true;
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
      const near = this.#nearness();
      if (near !== this.near) {
        this.near = near;
        this.#drawForces();
      }
      this.draw();
    });
  }

  draw() {
    this.camera.updateProjectionMatrix();
    this.renderer.render(this.scene, this.camera);
    const { clientWidth, clientHeight } = this.root;
    this.labels.update(this.camera, clientWidth, clientHeight, this.#top(clientHeight));
  }

  /** The highest pixel that the design reaches. */
  #top(height) {
    if (!this.box) return 0;
    let y = -1;
    for (let i = 0; i < 8; i++) {
      P.set(this.box[i & 1 ? "max" : "min"].x, this.box[i & 2 ? "max" : "min"].y, this.box[i & 4 ? "max" : "min"].z);
      y = Math.max(y, P.project(this.camera).y);
    }
    return ((1 - y) / 2) * height;
  }

  /** A picture of the view as a PNG data address. */
  picture() {
    this.renderer.render(this.scene, this.camera);
    return this.canvas.toDataURL("image/png");
  }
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
