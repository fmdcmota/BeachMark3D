// The springs, on the page of loads: the [spring.NAME] tables of the setup.

import { getPath, joinPath } from "./setup-fields.js";
import { cap, esc, nice } from "./text.js";

const WIRES = [["music", "Music wire"], ["hard_drawn", "Hard-drawn steel"], ["oil_tempered", "Oil-tempered steel"],
  ["chrome_vanadium", "Chrome-vanadium steel"], ["stainless", "Stainless 302"]];
const KINDS = [["push", "Push"], ["pull", "Pull"], ["twist", "Twist"]];
// What goes with one kind only, and is dropped when the kind changes.
const ENDS = ["a", "a_at", "b", "b_at", "free_length", "preload", "initial_tension", "ends", "support", "rate"];
const TWIST = ["joint", "free_angle", "rate"];

export function springFields(form, app) {
  const lc = () => app.state.loadcase ?? {};
  const springs = () => lc().spring ?? {};
  const bodies = () => app.state.design?.bodies ?? [];
  const turning = () => (app.state.design?.joints ?? []).filter((j) => ["revolute", "cylindrical"].includes(j.kind));
  const title = (name) => cap(nice(name));

  function end(base, held, side, words) {
    const at = held[`${side}_at`];
    const chosen = Array.isArray(at) ? "point" : at ?? "";
    const body = bodies().find((b) => b.name === held[side]);
    const places = [...(body?.frames ?? []).map((f) => [f.name, `At ${nice(f.name)}`]), ["point", "A point"]];
    return `${form.select(`${base}.${side}`, words, [["world", "The ground"], ...bodies().map((b) => [b.name, title(b.name)])],
      { blank: "Choose a part", attrs: `data-act="spring-end" data-spring="${esc(base)}" data-side="${side}"` })}
      ${held[side] ? form.select(`${base}.${side}_at`, "Where", places,
    { value: chosen, attrs: `data-act="spring-at" data-spring="${esc(base)}" data-side="${side}"` }) : ""}
      ${chosen === "point" ? form.triple(`${base}.${side}_at`, "Point", at, "mm") : ""}`;
  }

  function one(name) {
    const base = joinPath(["spring", name]);
    const held = springs()[name] ?? {};
    const kind = held.kind ?? "push";
    const twist = kind === "twist";
    const q = (key, words, unit) => form.quantity(`${base}.${key}`, words, unit);
    const where = twist
      ? `${form.select(`${base}.joint`, "On joint", turning().map((j) => [j.name, title(j.name)]), { blank: "Choose a joint" })}
        ${q("free_angle", "No torque at", "deg")}`
      : `${end(base, held, "a", "One end on")}${end(base, held, "b", "Other end on")}
        ${q("free_length", "Free length", "mm")}${q("preload", "Or force as drawn", "N")}
        ${kind === "pull" ? q("initial_tension", "Initial tension", "N") : ""}`;
    const choose = (key, words, options, blank) => form.select(`${base}.${key}`, words, options, { blank });
    const body = `${form.fault(base)}${form.select(`${base}.kind`, "Kind", KINDS,
      { blank: null, value: kind, attrs: `data-act="spring-kind" data-spring="${esc(base)}"` })}
      ${where}
      ${choose("wire", "Wire", WIRES, "not given")}${q("wire_d", "Wire diameter", "mm")}${q("coil_d", "Coil diameter, mean", "mm")}
      ${q("coils", "Active coils", "")}${q("rate", "Rate, if known", twist ? "N*mm/deg" : "N/mm")}
      ${kind === "push" ? `${choose("ends", "Ends", [["squared", "Closed"], ["ground", "Closed and ground"]], "Closed")}
        ${choose("support", "Seated", [["pivoted", "Free to tilt"], ["flat", "Flat on both faces"]], "Free to tilt")}` : ""}
      <div class="pf-add last" data-key="remove"><button type="button" class="btn plain" data-act="remove-spring" data-value="${esc(name)}">Take this spring out</button></div>`;
    return form.group(`spring:${name}`, title(name), `${kind} spring`, body,
      { open: Object.keys(held).length < 4, paths: ["kind", "a", "b", "joint", "rate"].map((k) => `${base}.${k}`) });
  }

  const list = () => `${Object.keys(springs()).map(one).join("")}
    <div class="pf-add" data-key="add-spring"><button type="button" class="btn plain" data-act="add-spring">Add a spring</button></div>`;

  // The free length and the force as drawn say the same thing, so one of them takes the other's place.
  function write(path, value) {
    const [, base, key] = /^(spring\..+)\.(free_length|preload)$/.exec(path) ?? [];
    if (!base || value === undefined) return false;
    const other = key === "preload" ? "free_length" : "preload";
    const next = { ...getPath(lc(), base), [key]: value };
    delete next[other];
    app.setLoadcase(base, next);
    return true;
  }

  const clicks = {
    "add-spring": () => {
      let n = 1;
      while (springs()[`spring_${n}`]) n += 1;
      app.setLoadcase(`spring.spring_${n}`, { kind: "push", wire: "music" });
    },
    "remove-spring": (el) => {
      const { [el.dataset.value]: gone, ...rest } = springs();
      app.setLoadcase("spring", Object.keys(rest).length ? rest : undefined);
    },
  };

  const changes = {
    "spring-kind": (el) => {
      const held = getPath(lc(), el.dataset.spring) ?? {};
      const gone = el.value === "twist" ? ENDS : held.kind === "twist" ? TWIST : ["initial_tension", "ends", "support"];
      const kept = Object.fromEntries(Object.entries(held).filter(([k]) => !gone.includes(k)));
      app.setLoadcase(el.dataset.spring, { ...kept, kind: el.value });
    },
    // A frame belongs to one part, so a new part starts without a place.
    "spring-end": (el) => {
      const { [`${el.dataset.side}_at`]: gone, ...rest } = getPath(lc(), el.dataset.spring) ?? {};
      app.setLoadcase(el.dataset.spring, { ...rest, [el.dataset.side]: el.value || undefined });
    },
    "spring-at": (el) => app.setLoadcase(`${el.dataset.spring}.${el.dataset.side}_at`,
      el.value === "point" ? ["0 mm", "0 mm", "0 mm"] : el.value || undefined),
  };

  return { list, write, clicks, changes };
}
