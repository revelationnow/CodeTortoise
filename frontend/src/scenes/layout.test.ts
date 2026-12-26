import { describe, expect, it, test } from "vitest";
import { place, planOf, type Shape, WIDTH } from "./layout";
import type { Sample } from "./samples";
import { type Act, at, length, type Layout, type Move, type Scene, type Step, type Thing, upTo } from "./scene";

const samples = Object.entries(import.meta.glob<Sample>("./samples/*.json", { eager: true, import: "default" }))
  .map(([path, s]) => [path.replace(/.*\/|\.json/g, ""), s.scene] as [string, Scene]);

type Solid = Exclude<Shape, { type: "line" }>;
type Box = { x: number; y: number; w: number; h: number };
const NEAR = 0.01;
const apart = (a: Box, b: Box) =>
  a.x + a.w <= b.x + NEAR || b.x + b.w <= a.x + NEAR || a.y + a.h <= b.y + NEAR || b.y + b.h <= a.y + NEAR;
const inside = (a: Box, b: Box) =>
  a.x >= b.x - NEAR && a.y >= b.y - NEAR && a.x + a.w <= b.x + b.w + NEAR && a.y + a.h <= b.y + b.h + NEAR;

/** Lines may be crossed; everything else that is there and at rest is apart, or inside a place or the panel. */
function faults(shapes: Shape[], height: number, when: string): string[] {
  const out: string[] = [], solid = shapes.filter((s): s is Solid => s.type !== "line"), resting = solid.filter((s) => s.rest && s.opacity > 0);
  for (const s of resting) {
    if (![s.x, s.y, s.w, s.h].every(Number.isFinite)) out.push(`${when}: ${s.id} is nowhere`);
    if (!inside(s, { x: 0, y: 0, w: WIDTH, h: height })) out.push(`${when}: ${s.id} leaves the stage`);
  }
  resting.forEach((a, i) => resting.slice(i + 1).forEach((b) => {
    if (!apart(a, b) && !(a.type === "area" && inside(b, a)) && !(b.type === "area" && inside(a, b)))
      out.push(`${when}: ${a.id} and ${b.id} overlap`);
  }));
  for (const s of solid) if (!inside(s, { x: 0, y: -1e9, w: WIDTH, h: 2e9 })) out.push(`${when}: ${s.id} leaves the sides`);
  return out;
}

/** Every quarter of a second, and the end of each step as a still draws it. */
function look(layout: Layout, acts: Act[]): string[] {
  const plan = planOf(layout, acts), out: string[] = [];
  for (const act of acts) {
    for (let t = 0; t <= length(act); t += 0.25) out.push(...faults(place(layout, act, at(act, t), t, plan), plan.height, `${t} s`));
    act.steps.forEach((_, n) => {
      const end = upTo(act, n), t = length(end);
      out.push(...faults(place(layout, act, at(end, t), t, plan), plan.height, `end of step ${n + 1}`));
    });
  }
  return [...new Set(out)];
}
const actsOf = (s: Scene) => [s.before, s.now].filter((a): a is Act => !!a);
const words = (shapes: Shape[]) => shapes.flatMap((s) => "text" in s && s.text ? s.text.lines : []).join("").replace(/\s/g, "");

test.each(samples)("nothing at rest covers anything else, and nothing leaves the 400 wide stage: %s", (_, s) => {
  expect(look(s.layout, actsOf(s))).toEqual([]);
  for (const act of actsOf(s)) expect(look(s.layout, [act])).toEqual([]);
});

test.each(samples)("both acts share one stage, so that what stays stands still: %s", (_, s) => {
  if (s.layout.kind !== "places") return;
  const plan = planOf(s.layout, actsOf(s));
  const areas = (act: Act) => place(s.layout, act, at(act, 0), 0, plan).filter((x) => x.type === "area");
  expect(areas(s.before!)).toEqual(areas(s.now));
});

test("a place is given without a plan too", () => {
  const s = samples[0][1];
  expect(place(s.layout, s.now, at(s.now, 1), 1)).toEqual(place(s.layout, s.now, at(s.now, 1), 1, planOf(s.layout, [s.now])));
});

describe("lanes", () => {
  const scene = samples.find(([n]) => n === "radio-lanes")![1], act = scene.before!;
  const bar = (t: number, id: string) => place(scene.layout, act, at(act, t), t).find((s): s is Solid => s.id === id)!;

  it("a bar begins at the moment it appears and ends at the present one as it grows", () => {
    const early = bar(1.2, "a-data-1"), later = bar(2.2, "a-data-1");
    expect(later.x).toBe(early.x);
    expect(later.w).toBeGreaterThan(early.w);
    const now = place(scene.layout, act, at(act, 2.2), 2.2).find((s) => s.type === "line" && s.kind === "present");
    expect(now).toMatchObject({ x1: expect.closeTo(later.x + later.w) });
  });

  it("two bars at one moment stand at one place from left to right", () => {
    expect(bar(2, "a-data-1").x).toBe(bar(2, "b-data-1").x);
  });
});

// ------------------------------------------------------------------ made scenes at the limits
const step = (moves: Move[] = [], takes = 3): Step => ({ text: "It moves.", takes, source: "field", moves });
const nothing = () => [step(), step(), step()];
const WIDE = "WWWWWWWWWWWWWW", LONG = "configuration_", SAID = "a label that says forty characters, yes!";
const slots = (n: number, name: string) => Array.from({ length: n }, (_, i) => ({ id: `s${i}`, name: `${name}${i}`, col: i % 8, row: Math.floor(i / 8) }));
const many = (n: number, one: (i: number) => Omit<Thing, "id">): Thing[] => Array.from({ length: n }, (_, i) => ({ id: `t${i}`, ...one(i) }));
const cell = (i: number) => `${i % 8},${Math.floor(i / 8)}`;

const LIMITS: [string, Layout, Act][] = [
  ["a graph full of the longest boxes", { kind: "graph" }, { things: many(40, (i) => ({ kind: "box", label: i % 2 ? WIDE : LONG, at: cell(i) })), steps: nothing() }],
  ["a graph full of the widest dots", { kind: "graph" }, { things: many(40, (i) => ({ kind: "dot", label: "WWWW", at: cell(i) })), steps: nothing() }],
  ["labels and bars on occupied cells", { kind: "graph" }, { things: many(60, (i) =>
    ({ kind: i < 20 ? "box" : i < 40 ? "label" : "bar", label: i < 20 ? LONG : i < 40 ? SAID : "half done", at: cell(i % 20) })), steps: nothing() }],
  ["two boxes in one cell in the middle of a step", { kind: "graph" }, { things: many(2, (i) => ({ kind: "box", label: LONG, at: `${i},0` })), steps: [
    step([{ thing: "t0", after: 0.2, takes: 0.4, do: "go", to: "1,0" }, { thing: "t0", after: 2, takes: 0.4, do: "go", to: "2,0" }]), step(), step()] }],
  ["ten labels in one lane at one moment", { kind: "lanes", slots: slots(1, "Reader ") }, { things: many(10, () =>
    ({ kind: "label", label: SAID, at: "s0", shown: false })), steps: [step(many(10, () => ({ kind: "label" })).map((t) => ({ thing: t.id, after: 2.4, do: "appear" }))), step(), step()] }],
  ["bars too short for their labels", { kind: "lanes", slots: slots(8, "A lane with a rather long name, number ") }, { things: many(30, (i) =>
    ({ kind: "bar", label: SAID, at: `s${i % 8}`, shown: false })), steps: [0, 1, 2].map((n) => step(many(10, () => ({ kind: "bar" })).flatMap((_t, i): Move[] => {
      const thing = `t${n * 10 + i}`, after = i * 0.25;
      return [{ thing, after, takes: 0, do: "appear" }, { thing, after, takes: 0.4, do: "grow" }];
    }), 10)) }],
  ["eight places side by side, each full, with long names", { kind: "places", slots: slots(8, "configuration_of_the_receiver/queue"), panel: "What it prints" },
    { things: many(40, (i) => ({ kind: i < 16 ? "box" : i < 24 ? "dot" : i < 32 ? "label" : "bar", label: i < 16 ? WIDE : i < 24 ? "WWWW" : SAID, at: `s${i % 8}` })), steps: nothing() }],
  ["forty places", { kind: "places", slots: slots(40, "Place ") }, { things: many(60, (i) => ({ kind: "box", label: LONG, at: `s${i % 40}` })), steps: nothing() }],
  ["a grid of a hundred cells with labels", { kind: "grid", cells: 100, counts: { plain: "x".repeat(40), good: SAID, bad: SAID, waiting: SAID } },
    { things: many(60, (i) => ({ kind: i < 50 ? "box" : "label", label: i < 50 ? LONG : SAID, at: `${(i % 50) + 50}` })), steps: nothing() }],
  ["a grid of two cells", { kind: "grid", cells: 2 }, { things: many(2, (i) => ({ kind: "box", label: WIDE, at: `${i}` })), steps: nothing() }],
  ["a full panel", { kind: "graph", panel: SAID }, { things: many(8, (i) => ({ kind: i % 2 ? "label" : "box", label: i % 2 ? SAID : LONG, at: "panel" })), steps: nothing() }],
  ["words without spaces, in wide letters", { kind: "places", slots: [{ id: "s0", name: "図".repeat(40) }] }, { things: many(2, (i) =>
    ({ kind: i ? "box" : "label", label: "🐢".repeat(i ? 7 : 20), at: "s0" })), steps: nothing() }],
];

test.each(LIMITS)("%s: all of it is drawn, and nothing covers anything", (_, layout, act) => {
  expect(look(layout, [act])).toEqual([]);
  const end = length(act), drawn = words(place(layout, act, at(act, end), end));
  for (const t of act.things) expect(drawn).toContain((t.label ?? "").replace(/\s/g, ""));
  for (const s of layout.slots ?? []) expect(drawn).toContain(s.name.replace(/\s/g, ""));
});

test("one that arrives as a step ends and leaves as the next begins has room in the still between", () => {
  const act: Act = { things: many(2, (i) => ({ kind: "box", label: LONG, at: `s${i}` })), steps: [
    step([{ thing: "t0", after: 2.4, takes: 0.6, do: "go", to: "s1" }]), step([{ thing: "t0", do: "go", to: "s2" }]), step()] };
  expect(look({ kind: "places", slots: slots(3, "Place ") }, [act])).toEqual([]);
});

test("a link goes round a thing that stands between its ends", () => {
  const act: Act = { things: [...many(3, (i) => ({ kind: "dot", label: "A", at: `${i},0` })), { id: "l", kind: "link", ends: ["t0", "t2"] }], steps: nothing() };
  const line = (a: Act) => place({ kind: "graph" }, a, at(a, 0), 0).find((s) => s.id === "l") as Extract<Shape, { type: "line" }>;
  expect(line(act).bend).not.toBe(0);
  expect(line({ ...act, things: act.things.filter((t) => t.id !== "t1") }).bend).toBe(0);
});

/** Numbers that look random and are the same in every run. */
function dice(seed: number) {
  let s = seed;
  return (n: number) => { s = (s * 1103515245 + 12345) % 2147483648; return Math.floor((s / 2147483648) * n); };
}

test("no made scene is drawn with one thing on another", () => {
  for (let seed = 1; seed <= 120; seed++) {
    const roll = dice(seed * 7919), kind = (["lanes", "graph", "places", "grid"] as const)[seed % 4], cells = 1 + roll(100);
    const layout: Layout = { kind, slots: kind === "lanes" || kind === "places" ? slots(1 + roll(8), "Some slot ") : [], cells, panel: roll(2) ? "Panel" : "" };
    const slot = () => layout.panel && !roll(6) ? "panel" : kind === "graph" ? `${roll(8)},${roll(5)}` : kind === "grid" ? `${roll(cells)}` : `s${roll(layout.slots!.length)}`;
    const things = many(2 + roll(25), () => {
      const k = (["box", "dot", "bar", "label"] as const)[roll(4)];
      return { kind: k, label: k === "dot" ? "Ab′" : [LONG, "X", "", "Power fails"][roll(4)], at: slot(), shown: roll(2) > 0 };
    });
    const steps = [0, 1, 2].map(() => step(things.flatMap((t): Move[] => {
      const after = [0, 0.4, 1, 1.8, 2.5][roll(5)], thing = t.id;
      if (!roll(3)) return [{ thing, after, takes: 0.5, do: "go", to: slot() }];
      if (!roll(3)) return [{ thing, after, takes: 0.3, do: roll(2) ? "appear" : "disappear" }, { thing, after, takes: 0.5, do: "go", to: slot() }];
      return t.kind === "bar" ? [{ thing, after, takes: 0, do: "appear" }, { thing, after, takes: 0.5, do: "grow" }] : [];
    })));
    expect(look(layout, [{ things, steps }]), `seed ${seed}`).toEqual([]);
  }
});
