import { describe, expect, it, test } from "vitest";
import limits from "./limits.json";
import { CLEAR, place, planOf, planWide, roomFor, type Shape, WIDTH } from "./layout";
import { fit } from "./words";
import type { Sample } from "./samples";
import { type Act, at, length, type Layout, type Move, type Scene, type Step, type Thing, upTo } from "./scene";

const samples = Object.entries(import.meta.glob<Sample>("./samples/*.json", { eager: true, import: "default" }))
  .map(([path, s]) => [path.replace(/.*\/|\.json/g, ""), s.scene] as [string, Scene]);

type Solid = Exclude<Shape, { type: "line" }>;
type Box = { x: number; y: number; w: number; h: number };
const NEAR = 0.01;
const apart = (a: Box, b: Box) =>
  a.x + a.w <= b.x + NEAR || b.x + b.w <= a.x + NEAR || a.y + a.h <= b.y + NEAR || b.y + b.h <= a.y + NEAR;
type Line = Extract<Shape, { type: "line" }>;
/** Points of a line as it is drawn: a curve whose control point is its middle, pulled `bend` to the side. */
const points = ({ x1, y1, x2, y2, bend }: Line) => {
  const l = Math.hypot(x2 - x1, y2 - y1) || 1, cx = (x1 + x2) / 2 - ((y2 - y1) / l) * bend, cy = (y1 + y2) / 2 + ((x2 - x1) / l) * bend;
  return Array.from({ length: 21 }, (_, i) => i / 20).map((u) => ({ x: (1 - u) ** 2 * x1 + 2 * u * (1 - u) * cx + u * u * x2, y: (1 - u) ** 2 * y1 + 2 * u * (1 - u) * cy + u * u * y2 }));
};
const long = (line: Line) => points(line).reduce((sum, b, i, all) => sum + (i ? Math.hypot(b.x - all[i - 1].x, b.y - all[i - 1].y) : 0), 0);
const inside = (a: Box, b: Box) =>
  a.x >= b.x - NEAR && a.y >= b.y - NEAR && a.x + a.w <= b.x + b.w + NEAR && a.y + a.h <= b.y + b.h + NEAR;

/** Lines may be crossed, but stay on the stage; everything else that is there and at rest is apart, or inside a place or the panel. */
function faults(shapes: Shape[], height: number, when: string): string[] {
  const out: string[] = [], solid = shapes.filter((s): s is Solid => s.type !== "line"), resting = solid.filter((s) => s.rest && s.opacity > 0);
  for (const s of resting) {
    if (![s.x, s.y, s.w, s.h].every(Number.isFinite)) out.push(`${when}: ${s.id} is nowhere`);
    if (!inside(s, { x: 0, y: 0, w: WIDTH, h: height })) out.push(`${when}: ${s.id} leaves the stage`);
  }
  for (const s of shapes) if (s.type === "line" && !points(s).every((p) => inside({ ...p, w: 0, h: 0 }, { x: 0, y: 0, w: WIDTH, h: height }))) out.push(`${when}: the line ${s.id} leaves the stage`);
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

test.each(samples.filter(([, s]) => s.layout.kind === "places"))("both acts share one stage, so that what stays stands still: %s", (_, s) => {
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

  it("the present moment's line leaves out the words it passes", () => {
    const layout: Layout = { kind: "lanes", slots: [{ id: "a", name: "Link" }, { id: "b", name: "Run" }] };
    const act: Act = { things: [{ id: "x", kind: "bar", label: "2nd start, /LTCG", at: "a", shown: false }, { id: "y", kind: "label", label: "restarted", at: "b", shown: false }],
      steps: [step([{ thing: "y", do: "appear", after: 2.5, takes: 0.2 }, { thing: "x", do: "appear", after: 2.7, takes: 0.1 }, { thing: "x", do: "grow", after: 2.8, takes: 0.2 }]), step()] };
    const shapes = place(layout, act, at(act, 3.05), 3.05), now = shapes.filter((s): s is Line => s.type === "line" && s.kind === "present"), said = shapes.filter((s): s is Solid => s.type !== "line" && !!s.text && !s.id.startsWith("name"));
    expect(said).toHaveLength(2);
    expect(now.length).toBeGreaterThan(1);
    for (const l of now) for (const w of said) expect(apart({ x: l.x1, y: l.y1, w: 0, h: l.y2 - l.y1 }, w), `${w.id}, ${l.y1} to ${l.y2}`).toBe(true);
    expect(said.some((w) => w.x < now[0].x1 && w.x + w.w > now[0].x1)).toBe(true);
  });

  it("two bars at one moment stand at one place from left to right", () => {
    expect(bar(2, "a-data-1").x).toBe(bar(2, "b-data-1").x);
  });
});

// ------------------------------------------------------------------ made scenes at the limits
const step = (moves: Move[] = [], takes = 3): Step => ({ text: "It moves.", takes, source: "field", moves });
const nothing = () => [step(), step(), step()];
const WIDE = "WWWWWWWWWWWWWW", LONG = "configuration_", SAID = "a label that says forty characters, yes!";
const SIGNED = [".gitconfig", "--force", "/etc", "_start", "home/.bashrc", ".gitconfig"];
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
  const line = (a: Act) => place({ kind: "graph" }, a, at(a, 0), 0).find((s): s is Line => s.id === "l")!;
  expect(line(act).bend).not.toBe(0);
  expect(line({ ...act, things: act.things.filter((t) => t.id !== "t1") }).bend).toBe(0);
});

/** Numbers that look random and are the same in every run. */
function dice(seed: number) {
  let s = seed;
  return (n: number) => { s = (s * 1103515245 + 12345) % 2147483648; return Math.floor((s / 2147483648) * n); };
}

const TENS = Array.from({ length: 8 }, (_, i) => [10 * i + 1, 10 * i + 10]);          // so that no test takes long on a busy machine

test.each(TENS)("no made scene is drawn with one thing on another: seeds %i to %i", (first, last) => {
  for (let seed = first; seed <= last; seed++) {
    const roll = dice(seed * 7919), kind = (["lanes", "graph", "places", "grid"] as const)[seed % 4], cells = 1 + roll(100);
    const layout: Layout = { kind, slots: kind === "lanes" || kind === "places" ? slots(1 + roll(8), "Some slot ") : [], cells, panel: roll(2) ? "Panel" : "" };
    const slot = () => layout.panel && !roll(6) ? "panel" : kind === "graph" ? `${roll(8)},${roll(5)}` : kind === "grid" ? `${roll(cells)}` : `s${roll(layout.slots!.length)}`;
    const things = many(3 + roll(24), () => {
      const k = (["box", "dot", "bar", "label"] as const)[roll(4)];
      return { kind: k, label: k === "dot" ? "Ab′" : [LONG, "X", "", "Power fails"][roll(4)], at: slot(), shown: roll(2) > 0 };
    });
    const steps = [0, 1, 2].map(() => step(things.flatMap((t): Move[] => {
      const after = [0, 0.4, 1, 1.8, 2.5][roll(5)], thing = t.id;
      if (!roll(3)) return [{ thing, after, takes: 0.5, do: "go", to: slot() }];
      if (!roll(3)) return [{ thing, after, takes: 0.3, do: roll(2) ? "appear" : "disappear" }, { thing, after, takes: 0.5, do: "go", to: slot() }];
      return t.kind === "bar" ? [{ thing, after, takes: 0, do: "appear" }, { thing, after, takes: 0.5, do: "grow" }] : [];
    })));
    for (let i = 0; i < roll(5); i++) things.push({ id: `l${i}`, kind: "link", ends: [`t${roll(4) % things.length}`, `t${1 + roll(2)}`] });
    expect(look(layout, [{ things, steps }]), `seed ${seed}`).toEqual([]);
    const act = { things, steps }, begun = place(layout, act, at(act, 0), 0), stands = (id: string) => begun.some((s) => s.id === id && s.rest && s.opacity === 1);
    for (const { id, ends } of things) if (ends && ends[0] !== ends[1] && ends.every(stands))
      expect(long(begun.find((s): s is Line => s.id === id)!), `seed ${seed}, ${id}`).toBeGreaterThan(17);
  }
});

/** Things in the slots given, linked one to the next, or the first to the last. */
const chain = (kind: Thing["kind"], label: string, slots: string[], ends = slots.slice(1).map((_, i) => [i, i + 1])): Act => ({ things: [
  ...many(slots.length, (i) => ({ kind, label, at: slots[i] })), ...ends.map(([a, b]): Thing => ({ id: `l${a}-${b}`, kind: "link", ends: [`t${a}`, `t${b}`] }))], steps: nothing() });
const across = (n: number, row = 0) => Array.from({ length: n }, (_, i) => `${i},${row}`);

test.each<[string, Layout, Act]>([
  ["three boxes in a row", { kind: "graph" }, chain("box", "send_packet()", across(3))],
  ["eight boxes in a row", { kind: "graph" }, chain("box", "node", across(8))],
  ["eight dots in a row", { kind: "graph" }, chain("dot", "C12", across(8))],
  ["boxes under each other", { kind: "graph" }, chain("box", "send_packet()", ["0,0", "0,1", "0,2"])],
  ["wide boxes at a slant", { kind: "graph" }, chain("box", LONG, ["0,0", "1,1", "2,2"])],
  ["neighbouring cells of a grid", { kind: "grid", cells: 40 }, chain("box", "", ["0", "1", "2", "12", "22"])],
  ["the first of six to the last", { kind: "graph" }, chain("dot", "A", across(6), [[0, 5]])],
  ["the first of six in a column of five to the last", { kind: "graph" }, chain("dot", "A", ["0,0", "0,1", "0,2", "0,3", "0,4"], [[0, 4]])],
  ["cell 0 of a grid to cell 6", { kind: "grid", cells: 20 }, chain("box", "", ["0", "1", "2", "3", "4", "5", "6"], [[0, 6]])],
  ["neighbouring places", { kind: "places", slots: slots(8, "Q") }, chain("box", "job", slots(8, "Q").map((s) => s.id))],
  ["bars one after the other", { kind: "lanes", slots: slots(1, "Core ") }, chain("label", "a word", ["s0", "s0"])],
])("a link is long enough to be seen, and all of it is on the stage: %s", (_, layout, act) => {
  expect(look(layout, [act])).toEqual([]);
  const lines = place(layout, act, at(act, 0), 0).filter((s): s is Line => s.type === "line" && s.kind === "link");
  expect(lines).toHaveLength(act.things.filter((t) => t.kind === "link").length);
  for (const l of lines) expect(long(l), l.id).toBeGreaterThan(17);
});

test.each<[string, Layout, Thing[], string[]]>([
  ["names of eight places", { kind: "places", slots: many(8, () => ({ kind: "box" })).map((t, i) => ({ id: t.id, name: ["Driver", "Socket buffer", "Queue", "Ring"][i % 4], col: i })) }, [], ["Driver", "Socket", "buffer", "Queue"]],
  ["boxes in five columns", { kind: "graph" }, many(5, (i) => ({ kind: "box", label: LONG, at: `${i},0` })), [LONG]],
  ["one long word among eight", { kind: "graph" }, many(8, (i) => ({ kind: "box", label: i ? "node" : "scheduler", at: `${i},0` })), ["scheduler", "node"]],
  ["a grid", { kind: "grid", cells: 60 }, many(60, (i) => ({ kind: "box", label: "scheduler", at: `${i}` })), ["scheduler"]],
  ["names that start with a sign", { kind: "graph" }, SIGNED.map((label, i) => ({ id: `t${i}`, kind: "box", label, at: `${i},0` })), [".gitconfig", "--force", "/etc", "_start", ".bashrc"]],
])("words that fit are not broken in the middle: %s", (_, layout, things, whole) => {
  const act: Act = { things, steps: nothing() }, lines = place(layout, act, at(act, 0), 0).flatMap((s) => (s.type !== "line" && s.text ? s.text.lines : []));
  for (const word of whole) expect(lines.some((l) => l.includes(word)), `${word} in ${lines}`).toBe(true);
});

test("a name that starts with signs stays whole in smaller letters, and breaks after its signs where it has no room at all", () => {
  expect(fit("--force", 40)).toMatchObject({ lines: ["--force"], torn: false });
  expect(fit("--force", 40).size).toBeLessThan(13);
  expect(fit("__init__", 30)).toMatchObject({ lines: ["__", "init__"], torn: false });
  expect(fit("home/.gitconfig", 45)).toMatchObject({ lines: ["home/.", "gitconfig"], torn: false });
  expect(fit("__initialised", 30).torn).toBe(true);
  const act: Act = { things: [...many(2, (i) => ({ kind: "box", label: "configuration", at: `${i},0` })), { id: "x", kind: "box", label: "--force", at: "2,0" }], steps: nothing() };
  expect(place({ kind: "graph" }, act, at(act, 0), 0).flatMap((s) => (s.type !== "line" && s.text ? s.text.lines : []))).toContain("--force");
});

test("a growing bar is named from the moment it appears", () => {
  for (const [name, s] of samples) for (const act of actsOf(s)) {
    const plan = planOf(s.layout, [act]);
    for (let t = 0; t <= length(act); t += 0.1) {
      const shapes = place(s.layout, act, at(act, t), t, plan), drawn = words(shapes);
      for (const b of shapes) if (b.type === "thing" && b.kind === "bar") expect(drawn, `${name}, ${t}`).toContain(at(act, t).get(b.id)!.label.replace(/\s/g, ""));
    }
  }
  const shapes = place(samples.find(([n]) => n === "radio-lanes")![1].layout, samples.find(([n]) => n === "radio-lanes")![1].before!, at(samples.find(([n]) => n === "radio-lanes")![1].before!, 1), 1);
  expect(shapes.filter((x) => x.type === "words" && x.text?.lines[0] === "data")).toHaveLength(2);
});

test.each((limits as unknown as { name: string; torn: boolean; layout: Layout; things: Thing[] }[]).map((c) => [c.name, c] as const))("the check of a scene refuses just the words that are torn here: %s", (_, { torn, layout, things }) => {
  const act: Act = { things, steps: nothing() }, plan = planOf(layout, [act]);
  const of = [...[...plan.spells.get(act)!.values()].flat().flatMap((s) => [...s.size.fits.values()].map((f) => f.torn)),
    ...(layout.slots ?? []).map(({ id, name }) => { const drawn = plan.fixed.find((s) => s.id === `name of ${id}`) as Solid; return !name.split(" ").every((w) => drawn.text!.lines.some((l) => l.includes(w))); })];
  expect(of.includes(true)).toBe(torn);
  expect(look(layout, [act])).toEqual([]);
});

test("things in one cell can be linked too", () => {
  const act: Act = { things: [...many(3, (i) => ({ kind: i ? "label" : "box", label: `word ${i}`, at: "0,0" })), { id: "l", kind: "link", ends: ["t0", "t1"] }, { id: "m", kind: "link", ends: ["t0", "t2"] }], steps: nothing() };
  expect(look({ kind: "graph" }, [act])).toEqual([]);
  for (const l of place({ kind: "graph" }, act, at(act, 0), 0)) if (l.type === "line") expect(long(l)).toBeGreaterThan(17);
});

test("in a low, wide room a board of places gets fewer rows, in the order they are read, where its words come out larger", () => {
  const board = (n: number, across: number): Layout => ({ kind: "places", slots: Array.from({ length: n }, (_, i) => ({ id: `p${i}`, name: `Place ${i}`, col: i % across, row: Math.floor(i / across) })) });
  const act = (n: number): Act => ({ things: many(n, (i) => ({ kind: "box", label: `word ${i}`, at: `p${i}` })), steps: nothing() });
  const names = (plan: ReturnType<typeof planOf>) => plan.fixed.filter((s): s is Solid => s.type === "words").map((s) => ({ x: s.x, y: s.y }));
  const six = act(6), wide = planWide(board(6, 2), [six], 2), at = names(wide);
  expect(wide.height).toBeLessThan(planOf(board(6, 2), [six]).height);
  const rows = [...new Set(at.map((p) => p.y))];
  expect(rows.length).toBeLessThan(3);
  expect(rows).toEqual([...rows].sort((a, b) => a - b));
  for (const y of rows) expect(at.filter((p) => p.y === y).map((p) => p.x)).toEqual(at.filter((p) => p.y === y).map((p) => p.x).sort((a, b) => a - b));
  const two = act(2);
  expect(planWide(board(2, 2), [two], 2).height).toBe(planOf(board(2, 2), [two]).height);
  for (const [, s] of samples) {
    const acts = [s.before, s.now].filter((a): a is Act => !!a);
    expect(planWide(s.layout, acts, 2).height).toBeLessThanOrEqual(planOf(s.layout, acts).height);
  }
});

test("a picture is as high as its words need, and no higher; one that needs more than there is says how small they get", () => {
  for (const [name, s] of samples) {
    const acts = [s.before, s.now].filter((a): a is Act => !!a), room = roomFor(s.layout, acts, 460, 226, 290);
    expect(room.size, name).toBeGreaterThanOrEqual(CLEAR);
    if (room.height > 226) expect(roomFor(s.layout, acts, 460, 226, room.height - 2).size, name).toBeLessThan(CLEAR);
  }
  const [, layout, act] = LIMITS.find(([n]) => n === "forty places")!, full = roomFor(layout, [act], 460, 226, 290);
  expect(full.height).toBe(290);
  expect(full.size).toBeLessThan(CLEAR);
});
