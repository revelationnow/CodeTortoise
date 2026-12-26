/** Where everything of a scene stands (spec 2026-12-25-animated-scenes §2): a scene names lanes, places and cells, and
 * this turns them into positions on a stage 400 wide and as high as it needs. A plan gives each thing, for as long as it
 * rests in a slot, room of its own there: two that rest in one slot at the same time stand under or beside each other, and
 * neither moves when the other comes or goes. So nothing at rest covers anything else, and words wrap, never shortened. */
import { type Act, type Layout, length, type Look, moves, NEAR, type Shown, type Slot, type Thing } from "./scene";
import { fit, type Fit, LINE } from "./words";

export const WIDTH = 400;
const EDGE = 2, GAP = 4, TOP = 14;

export interface Text { lines: string[]; size: number; x: number; y: number; middle: boolean; bold: boolean }     // y: of the first line's middle
interface Box { id: string; x: number; y: number; w: number; h: number; opacity: number; rest: boolean; look: Look; text?: Text }
export type Shape =
  | Box & { type: "thing"; kind: "box" | "dot" | "bar" | "label" }
  | Box & { type: "words" }                                    // a slot's name, a count, a label under its bar
  | Box & { type: "area" }                                     // a place or the panel: things rest inside it
  | { type: "line"; kind: "link" | "lane" | "present"; id: string; x1: number; y1: number; x2: number; y2: number;
      bend: number; opacity: number; rest: boolean; look: Look };     // bend: how far to the side its middle is pulled

// ------------------------------------------------------------------ who is where, and when
/** A thing's time in one slot, from one appearance: on its way since `begins`, at rest from `from` to `to`. */
interface Spell {
  thing: Thing; slot: string; begins: number; from: number; to: number; shown: boolean;
  born: number; until: number;                  // when it appeared, and when it has grown as long as it gets
  came: number; left: number;                   // the steps of the moves that brought it here and took it away
  size: Size;                                   // the room it needs, and where that begins: set by the plan
  x: number; y: number;
}
const UNSIZED: Size = { w: 0, h: 0, bar: 0, inside: true, fits: new Map() };

function spellsOf(act: Act): Map<string, Spell[]> {
  const out = new Map<string, Spell[]>();
  const spell = (thing: Thing, o: Partial<Spell>): Spell => ({
    thing, slot: thing.at ?? "", begins: 0, from: 0, to: Infinity, shown: true, born: 0, until: 0, came: -1, left: Infinity, size: UNSIZED, x: 0, y: 0, ...o });
  for (const thing of act.things) if (thing.kind !== "link") out.set(thing.id, [spell(thing, { shown: thing.shown ?? true })]);
  const gone = new Map<string, number>();       // when a thing that disappears is out of sight
  for (const m of moves(act)) {
    const all = out.get(m.thing), last = all?.at(-1), end = m.start + m.takes;
    if (!all || !last) continue;
    const { thing } = last;
    const leave = (moment: number) => { if (moment < last.to) { last.to = moment; last.left = m.step; } };
    if (m.do === "appear" && (!last.shown || gone.has(m.thing))) {
      leave(m.start);
      gone.delete(m.thing);
      all.push(spell(thing, { slot: last.slot, begins: m.start, from: Math.max(m.start, last.from), born: m.start, until: m.start, came: m.step }));
    } else if (m.do === "disappear" && last.shown && !gone.has(m.thing)) {
      leave(end);
      gone.set(m.thing, end);
    } else if (m.do === "go" && m.to !== last.slot) {
      const sight = gone.get(m.thing) ?? Infinity;
      leave(m.start);
      all.push(spell(thing, { ...last, slot: m.to ?? "", begins: m.start, from: end, to: sight, shown: last.shown && sight > m.start + NEAR,
        came: m.step, left: sight < Infinity ? m.step : Infinity }));
    } else if (m.do === "grow") last.until = Math.max(last.until, end);
  }
  for (const all of out.values()) for (const s of all)
    s.until = Math.max(...all.filter((o) => o.born === s.born).map((o) => o.until));
  return out;
}

/** Whether it is ever seen at rest there: for a while, or only in the still between the step that brings it and the next. */
const rests = (s: Spell) => s.shown && (s.to > s.from + NEAR || (s.to > s.from - NEAR && s.came >= 0 && s.came < s.left));

/** Whether two are at rest at the same moment, the ends of steps included: a still shows what a step brought together
 * with what the next one takes away at once. */
function together(a: Spell, b: Spell): boolean {
  const [first, second] = a.to < b.to ? [a, b] : [b, a];
  return second.from < first.to - NEAR || (second.from < first.to + NEAR && second.came < first.left);
}

/** Shares out rooms: each spell gets the first room where it is in nobody's way, for the whole of its time there. */
function rooms(spells: Spell[], inTheWay: (a: Spell, b: Spell) => boolean = together): Spell[][] {
  const out: Spell[][] = [];
  for (const s of spells.filter(rests).sort((a, b) => (Math.abs(a.from - b.from) < NEAR ? 0 : a.from - b.from))) {
    const free = out.find((room) => room.every((o) => !inTheWay(o, s)));
    if (free) free.push(s);
    else out.push([s]);
  }
  return out;
}

// ------------------------------------------------------------------ how large a thing is
/** The room a thing needs, for the longest of its labels, so that it keeps its size when they change. */
interface Size { w: number; h: number; bar: number; inside: boolean; fits: Map<string, Fit> }      // bar: how high a bar is without a label under it

/** At most `max` wide, which is at least 40; `wide` where the layout says how wide a box or bar is. */
function sizeOf(thing: Thing, labels: string[], max: number, wide: number | null): Size {
  const { kind } = thing, some = labels.some((l) => l.trim());
  const all = (room: number, sizes = [13, 11]) => {
    const fits = new Map(labels.map((l) => [l, fit(l, room, { sizes })]));
    return { fits, w: Math.max(...[...fits.values()].map((f) => f.w)), h: Math.max(...[...fits.values()].map((f) => f.h)) };
  };
  if (kind === "bar") {
    const w = wide ?? Math.min(max, 90), within = all(w - 6);
    if (!some) return { w, h: 12, bar: 12, inside: true, fits: within.fits };
    if ([...within.fits.values()].every((f) => f.lines.length < 2 && !f.torn)) return { w, h: 24, bar: 24, inside: true, fits: within.fits };
    const under = all(max);
    return { w: Math.max(w, under.w), h: 12 + 2 + under.h, bar: 12, inside: false, fits: under.fits };
  }
  if (kind === "label") {
    const said = all(max);
    return { w: said.w, h: Math.max(16, said.h), bar: 0, inside: true, fits: said.fits };
  }
  if (kind === "dot") {
    const said = all(max - 6, [13, 11, 10]);
    if (!some) return { w: 18, h: 18, bar: 0, inside: true, fits: said.fits };
    return { w: Math.max(28, Math.min(max, said.w + 8)), h: Math.max(28, said.h + 6), bar: 0, inside: true, fits: said.fits };
  }
  const said = all(max - 6);
  return { w: wide ?? (some ? Math.max(28, Math.min(max, said.w + 12)) : Math.min(max, 46)), h: Math.max(24, said.h + 8), bar: 0, inside: true, fits: said.fits };
}

// ------------------------------------------------------------------ the plan
export interface Plan {
  height: number;
  spells: Map<Act, Map<string, Spell[]>>;
  fixed: Shape[];                               // places, lanes, their names, the panel
  time: ((t: number) => number) | null;         // lanes: where a moment is, from left to right
  counts: { look: Look; name: string; x: number; y: number; w: number; h: number; size: number }[];
}

/** What a layout works with: the spells of each act outside the panel, and a way to size their things. */
interface Cast { acts: Spell[][]; measure: (max: (t: Thing) => number, wide?: (t: Thing, own: Spell[]) => number | null) => void }
interface Stage { fixed: Shape[]; bottom: number }

const area = (id: string, x: number, y: number, w: number, h: number): Shape =>
  ({ type: "area", id, x, y, w, h, opacity: 1, rest: true, look: "plain" });

/** A slot's name; `x` is its left end, or its middle. */
const name = (id: string, words: Fit, x: number, y: number, middle = false): Shape =>
  ({ type: "words", id: `name of ${id}`, x: middle ? x - words.w / 2 : x, y, w: words.w, h: words.h, opacity: 1, rest: true, look: "plain",
    text: { lines: words.lines, size: words.size, x, y: y + (words.size * LINE) / 2, middle, bold: true } });

const sum = (all: number[], gap = 0) => all.reduce((a, b) => a + b, 0) + gap * Math.max(0, all.length - 1);
function byKey<T>(all: T[], key: (item: T) => number): Map<number, T[]> {
  const out = new Map<number, T[]>();
  for (const item of all) out.set(key(item), [...out.get(key(item)) ?? [], item]);
  return out;
}
const most = (all: Iterable<number>, least = 0) => Math.max(least, ...all);
const width = (room: Spell[]) => most(room.map((s) => s.size.w));
const height = (room: Spell[]) => most(room.map((s) => s.size.h));

/** One plan for the acts given, so that what they share stands in the same place. */
export function planOf(layout: Layout, acts: Act[]): Plan {
  const spells = acts.map(spellsOf), all = spells.map((m) => [...m.values()].flat());
  const plan: Plan = { height: 0, spells: new Map(acts.map((a, n) => [a, spells[n]])), fixed: [], time: null, counts: [] };
  const labels = acts.map((act) => {
    const out = new Map(act.things.map((t) => [t.id, new Set([t.label ?? ""])]));
    for (const m of moves(act)) if (m.do === "label") out.get(m.thing)?.add(m.to ?? "");
    return out;
  });
  const cast: Cast = {
    acts: all.map((a) => a.filter((s) => s.slot !== "panel")),
    // a thing keeps its size wherever it goes; one that never leaves the panel has all its width
    measure: (max, wide = () => null) => spells.forEach((act, n) => act.forEach((own, id) => {
      const out = own.find((s) => s.slot !== "panel"), size = sizeOf(own[0].thing, [...labels[n].get(id)!], out ? max(out.thing) : PANEL, out ? wide(out.thing, own) : null);
      for (const s of own) s.size = size;
    })),
  };
  const slots = layout.slots ?? [];
  let stage: Stage;
  if (layout.kind === "lanes") {
    const names = slots.map((s) => fit(s.name, 80, { bold: true })), longest = most(acts.map(length)) || 1;
    const left = most(names.map((f) => f.w), 42) + 18, second = (WIDTH - 8 - left) / longest;
    plan.time = (t) => left + Math.min(t, longest) * second;
    stage = lanes(slots, names, cast, plan.time);
  } else if (layout.kind === "places") stage = places(slots, cast);
  else if (layout.kind === "graph") stage = graph(cast);
  else stage = grid(layout.cells ?? 1, cast);
  plan.fixed.push(...stage.fixed);
  let y = stage.bottom;
  if (layout.kind === "grid") y = counts(layout, plan, y);
  if (layout.panel) y = panel(layout.panel, all.map((a) => a.filter((s) => s.slot === "panel")), plan, y + 12);
  plan.height = Math.ceil(y + TOP);
  return plan;
}

// ------------------------------------------------------------------ graph and grid: a board of cells
interface Cell { col: number; row: number; acts: Spell[][][]; passing: Spell[] }        // acts: the rooms of each, from top to bottom

/** The cells that are used: a box or dot stands on its row's line, and labels and bars under it. */
function cellsOf(cast: Cast, where: (slot: string) => [number, number]): Cell[] {
  const out = new Map<string, Cell>();
  cast.acts.forEach((spells, n) => {
    for (const s of spells) {
      const [col, row] = where(s.slot);
      if (!out.has(s.slot)) out.set(s.slot, { col, row, acts: cast.acts.map(() => []), passing: [] });
      if (!rests(s)) out.get(s.slot)!.passing.push(s);
    }
    for (const [slot, cell] of out) {
      const here = spells.filter((s) => s.slot === slot), solid = (s: Spell) => s.thing.kind === "box" || s.thing.kind === "dot";
      cell.acts[n] = [...rooms(here.filter(solid)), ...rooms(here.filter((s) => !solid(s)))];
    }
  });
  return [...out.values()].filter((c) => Number.isFinite(c.col) && Number.isFinite(c.row));
}

/** Gives the cells their heights, row by row, and everything in them its corner. */
function stack(cells: Cell[], x: (col: number) => number, empty: number, gap: number): number {
  let y = TOP;
  const rows = cells.map((c) => c.row), first = Math.min(...rows), last = Math.max(...rows);
  for (let row = first; row <= last; row++) {
    const here = cells.filter((c) => c.row === row), stacks = here.flatMap((c) => c.acts.filter((a) => a.length));
    const above = most(stacks.map((s) => height(s[0]) / 2), empty / 2);
    const below = most(stacks.map((s) => sum(s.map(height), GAP) - height(s[0]) / 2), empty / 2);
    for (const cell of here) {
      const put = (s: Spell, middle: number) => {
        s.x = Math.max(EDGE, Math.min(WIDTH - EDGE - s.size.w, x(cell.col) - s.size.w / 2));      // one that only passes has no room kept
        s.y = middle - s.size.h / 2;
      };
      for (const s of cell.passing) put(s, y + above);
      for (const act of cell.acts) act.reduce((at, room, n) => {
        const mid = n ? at + height(room) / 2 : y + above;
        for (const s of room) put(s, mid);
        return mid + height(room) / 2 + GAP;
      }, 0);
    }
    y += above + below + gap;
  }
  return y - gap;
}

/** Where the columns from `first` on stand: spread evenly as far as the things in them allow. `rows` holds, for each row,
 * its columns with how wide each is, `max` at most. Null when they don't fit side by side. */
function columns(rows: Map<number, number>[], max: number, pitch: number): ((col: number) => number) | null {
  const [edge, gap] = max > 60 ? [12, 8] : [EDGE, GAP];
  const used = rows.flatMap((r) => [...r.keys()]), first = Math.min(...used), n = Math.max(...used) - first + 1;
  const apart: [number, number, number][] = Array.from({ length: n - 1 }, (_, c) => [c, c + 1, 20]);
  const half = new Array<number>(n).fill(0);
  for (const row of rows) {
    const cols = [...row.keys()].sort((a, b) => a - b);
    cols.forEach((c, i) => {
      half[c - first] = Math.max(half[c - first], row.get(c)! / 2);
      if (i) apart.push([cols[i - 1] - first, c - first, (row.get(cols[i - 1])! + row.get(c)!) / 2 + gap]);
    });
  }
  const low = half.map((h) => h + edge), high = half.map((h) => WIDTH - edge - h);
  for (let c = 0; c < n; c++) for (const [a, b, d] of apart) if (b === c) low[c] = Math.max(low[c], low[a] + d);
  for (let c = n - 1; c >= 0; c--) for (const [a, b, d] of apart) if (a === c) high[c] = Math.min(high[c], high[b] - d);
  if (low.some((l, c) => l > high[c] + NEAR)) return null;
  const step = Math.min(pitch, (high[n - 1] - low[0]) / Math.max(1, n - 1)), start = (low[0] + high[n - 1] - step * (n - 1)) / 2;
  const x: number[] = [];
  for (let c = 0; c < n; c++)
    x[c] = Math.min(high[c], Math.max(low[c], start + step * c, ...apart.filter(([, b]) => b === c).map(([a, , d]) => x[a] + d)));
  return (col) => x[col - first];
}

/** Tries the widths from the roomiest down; the last always fits, eight abreast. */
const ROOMY = [390, 240, 200, 160, 130, 110, 96, 84, 72, 64, 56, 50, 46];

function graph(cast: Cast): Stage {
  const cells = cellsOf(cast, (slot) => slot.split(",").map(Number) as [number, number]);
  if (!cells.length) { cast.measure(() => 390); return { fixed: [], bottom: 60 }; }      // all of it is in the panel
  for (const max of ROOMY) {
    cast.measure((t) => (t.kind === "label" ? Math.min(max, 150) : max));
    const rows = byKey(cells, (c) => c.row);
    const x = columns([...rows.values()].map((r) => new Map(r.map((c) => [c.col, most(c.acts.flat().map(width))]))), max, 84);
    if (x) return { fixed: [], bottom: stack(cells, x, 18, 10) };
  }
  throw new Error("a graph has at most 8 columns");
}

function grid(count: number, cast: Cast): Stage {
  let best: { cost: number; draw: () => number } | undefined;
  for (let across = Math.min(10, count); across >= Math.min(4, count); across--) {
    const pitch = Math.min(120, (WIDTH - 40) / across), room = pitch - 5, left = (WIDTH - pitch * across) / 2;
    const draw = () => {
      cast.measure(() => room, (t) => (t.kind === "box" ? room : null));
      const cells = cellsOf(cast, (slot) => [Number(slot) % across, Math.floor(Number(slot) / across)]);
      const corners: Cell[] = [0, Math.ceil(count / across) - 1].map((row) => ({ col: 0, row, acts: [], passing: [] }));
      return stack([...cells, ...corners], (col) => left + (col + 0.5) * pitch, 29, 7);
    };
    const high = draw(), torn = sum(cast.acts.flat().map((s) => most([...s.size.fits.values()].map((f) => (f.torn ? f.lines.length - 1 : 0)))));
    const cost = high + torn * 15;                // a taller grid is better than words broken anywhere
    if (!best || cost < best.cost) best = { cost, draw };
  }
  return { fixed: [], bottom: best!.draw() };
}

function counts(layout: Layout, plan: Plan, bottom: number): number {
  let x = 20, y = bottom + 14, line = 0;
  for (const [look, said] of Object.entries(layout.counts ?? {}) as [Look, string][]) {
    const { w, h, size } = fit(`${said}: 00`, 170, { bold: true });
    if (x > 20 && x + w > WIDTH - 20) { x = 20; y += line + 6; line = 0; }
    plan.counts.push({ look, name: said, x, y, w, h, size });
    x += w + 24;
    line = Math.max(line, h);
  }
  return line ? y + line : bottom;
}

// ------------------------------------------------------------------ places and the panel: areas that hold things
/** The rooms of an area within `room`: a label or a bar has a line of its own, boxes and dots stand side by side. */
function flow(spells: Spell[], room: number): { w: number; h: number; put: (x: number, y: number, middle: boolean) => void } {
  const alone = (s: Spell) => s.thing.kind === "label" || s.thing.kind === "bar";
  const lines: Spell[][][] = rooms(spells.filter(alone)).map((r) => [r]);
  let row: Spell[][] | undefined;
  for (const r of rooms(spells.filter((s) => !alone(s)))) {
    if (row && sum([...row, r].map(width), 6) <= room) row.push(r);
    else lines.push(row = [r]);
  }
  const w = lines.map((l) => sum(l.map(width), 6)), h = lines.map((l) => most(l.map(height)));
  return { w: most(w), h: sum(h, GAP), put: (x, y, middle) => {
    for (const s of spells) { s.x = middle ? x + (room - s.size.w) / 2 : x; s.y = y; }          // those that only pass
    lines.forEach((line, n) => {
      let left = middle ? x + (room - w[n]) / 2 : x;
      for (const r of line) {
        for (const s of r) { s.x = middle ? left + (width(r) - s.size.w) / 2 : left; s.y = y + (h[n] - s.size.h) / 2; }
        left += width(r) + 6;
      }
      y += h[n] + GAP;
    });
  } };
}

function places(slots: Slot[], cast: Cast): Stage {
  const within = slots.map((slot) => cast.acts.map((spells) => spells.filter((s) => s.slot === slot.id)));
  for (const max of ROOMY) {
    const pad = max > 60 ? 6 : 3, room = max - 2 * pad;
    cast.measure(() => room);
    const names = slots.map((s) => fit(s.name, room, { bold: true })), flows = within.map((acts) => acts.map((a) => flow(a, room)));
    const wide = slots.map((_, i) => Math.min(room, most([names[i].w, ...flows[i].map((f) => f.w)], 68)));
    const rows = byKey(slots.map((_, i) => i), (i) => slots[i].row ?? 0), order = [...rows.keys()].sort((a, b) => a - b);
    const x = columns(order.map((r) => new Map(rows.get(r)!.map((i) => [slots[i].col ?? 0, wide[i] + 2 * pad]))), max, 140);
    if (!x) continue;
    const fixed: Shape[] = [];
    let y = TOP;
    order.forEach((r, n) => {
      if (n) y += 14 + 10 * Math.min(2, r - order[n - 1] - 1);
      const here = rows.get(r)!, inner = here.map((i) => within[i].map((a) => flow(a, wide[i])));
      const h = most(here.map((i, k) => names[i].h + 6 + most(inner[k].map((f) => f.h), 28))) + 2 * pad;
      here.forEach((i, k) => {
        const { id, col = 0 } = slots[i], middle = x(col);
        fixed.push(area(id, middle - wide[i] / 2 - pad, y, wide[i] + 2 * pad, h), name(id, names[i], middle, y + pad, true));
        for (const f of inner[k]) f.put(middle - wide[i] / 2, y + pad + names[i].h + 6, true);
      });
      y += h;
    });
    return { fixed, bottom: y };
  }
  throw new Error("a board has at most 8 places side by side");
}

const PANEL = WIDTH - 24 - 24;

function panel(title: string, acts: Spell[][], plan: Plan, y: number): number {
  const words = fit(title, PANEL, { bold: true }), flows = acts.map((a) => flow(a, PANEL));
  const h = 10 + words.h + 6 + most(flows.map((f) => f.h), 16) + 10;
  plan.fixed.push(area("panel", 12, y, WIDTH - 24, h), name("panel", words, 24, y + 10));
  for (const f of flows) f.put(24, y + 10 + words.h + 6, false);
  return y + h;
}

// ------------------------------------------------------------------ lanes: time from left to right
function lanes(slots: Slot[], names: Fit[], cast: Cast, time: (t: number) => number): Stage {
  const long = (s: Spell) => Math.max(3, time(s.until) - time(s.born));
  cast.measure((t) => (t.kind === "box" ? 120 : 200), (t, own) => (t.kind === "bar" ? most(own.map(long)) : null));
  const end = WIDTH - 8;
  for (const s of cast.acts.flat()) s.x = Math.min(time(s.born), end - s.size.w);
  const sides = (s: Spell) => [s.x, Math.max(s.x + s.size.w, s.thing.kind === "bar" ? time(s.born) + long(s) : 0)];
  const inTheWay = (a: Spell, b: Spell) => {
    const [a0, a1] = sides(a), [b0, b1] = sides(b);
    return together(a, b) && a0 < b1 + 1 && b0 < a1 + 1;
  };
  const fixed: Shape[] = [];
  let y = 8;
  slots.forEach((slot, i) => {
    const acts = cast.acts.map((spells) => ({ all: spells.filter((s) => s.slot === slot.id), rooms: rooms(spells.filter((s) => s.slot === slot.id), inTheWay) }));
    const h = most([names[i].h, ...acts.map((a) => sum(a.rooms.map(height), GAP))], 26) + 12;
    fixed.push(name(slot.id, names[i], 8, y + (h - names[i].h) / 2),
      { type: "line", kind: "lane", id: `lane ${slot.id}`, x1: time(0), x2: end, y1: y + h, y2: y + h, bend: 0, opacity: 1, rest: true, look: "plain" });
    for (const act of acts) {
      let top = y + (h - sum(act.rooms.map(height), GAP)) / 2;
      for (const s of act.all) s.y = y + (h - s.size.h) / 2;
      for (const room of act.rooms) {
        for (const s of room) s.y = top + (height(room) - s.size.h) / 2;
        top += height(room) + GAP;
      }
    }
    y += h + 8;
  });
  return { fixed, bottom: y - 8 };
}

// ------------------------------------------------------------------ a moment
const last = <T,>(all: T[], test: (item: T) => boolean): T | undefined => all.filter(test).at(-1);

type Placed = Extract<Shape, { type: "thing" }>;

/** Everything on the stage at a moment, from back to front. `plan`: that of all the acts shown, so that they agree. */
export function place(layout: Layout, act: Act, shown: Map<string, Shown>, t: number, plan: Plan = planOf(layout, [act])): Shape[] {
  const spells = plan.spells.get(act)!, things: Placed[] = [], under: Shape[] = [];
  for (const s of shown.values()) {
    const own = spells.get(s.id);
    if (!own || !s.opacity) continue;
    const here = last(own, (o) => o.slot === s.at && o.begins <= t + NEAR);
    if (!here) continue;
    const was = s.from === undefined ? here : last(own.slice(0, own.indexOf(here)), (o) => o.slot === s.from) ?? here;
    const { size } = here, look = s.look, rest = s.from === undefined, k = s.along;
    const x = was.x + (here.x - was.x) * k, y = was.y + (here.y - was.y) * k, fits = size.fits.get(s.label);
    const base = { id: s.id, opacity: s.opacity, rest, look };
    const text = (left: number, w: number, top: number, h: number, middle = true): Text | undefined => fits?.lines.length
      ? { lines: fits.lines, size: fits.size, x: middle ? left + w / 2 : left, y: top + (h - fits.h) / 2 + (fits.size * LINE) / 2, middle, bold: false } : undefined;
    if (s.kind === "bar") {
      const lane = plan.time && s.at !== "panel", whole = here.until - here.born;
      const left = lane ? plan.time!(s.born) : x, full = Math.min(size.w, 90);
      const w = Math.max(lane ? 3 : 2, lane ? plan.time!(s.born + s.grown) - left : whole > NEAR ? full * Math.min(1, s.grown / whole) : full);
      const x0 = lane ? Math.min(left, WIDTH - 8 - w) : left, inside = size.inside && fits && fits.w + 4 <= w;
      things.push({ ...base, type: "thing", kind: "bar", x: x0, y, w, h: size.bar, text: inside ? text(x0, w, y, size.bar) : undefined });
      if (!size.inside && fits?.lines.length)
        under.push({ ...base, type: "words", id: `label of ${s.id}`, x, y: y + size.bar + 2, w: fits.w, h: fits.h, text: text(x, 0, y + size.bar + 2, fits.h, false) });
    } else if (s.kind !== "link")
      things.push({ ...base, type: "thing", kind: s.kind, x, y, w: size.w, h: size.h, text: text(x, size.w, y, size.h, s.kind !== "label" || s.at !== "panel" && !plan.time) });
  }
  const areas = plan.fixed.filter((f) => f.type === "area"), rest = plan.fixed.filter((f) => f.type !== "area");
  const lines: Shape[] = act.things.flatMap((l) => {
    const s = shown.get(l.id), [a, b] = (l.ends ?? []).map((id) => things.find((o) => o.id === id));
    return s?.opacity && a && b ? link(s, a, b, things) : [];
  });
  if (plan.time) lines.push({ type: "line", kind: "present", id: "present", x1: plan.time(t), x2: plan.time(t), y1: 4, y2: Math.max(...rest.map((r) => (r.type === "line" ? r.y1 : 0))) + 4,
    bend: 0, opacity: 1, rest: false, look: "plain" });
  const count = plan.counts.map(({ look, name: said, x, y, w, h, size }): Shape => {
    const n = things.filter((o) => o.look === look && (o.kind === "box" || o.kind === "dot") && shown.get(o.id)!.at !== "panel").length;
    return { type: "words", id: `count of ${look}`, x, y, w, h, opacity: 1, rest: true, look,
      text: { ...fit(`${said}: ${n}`, 170, { bold: true, sizes: [size] }), x, y: y + (size * LINE) / 2, middle: false, bold: true } };
  });
  return [...areas, ...lines, ...rest, ...count, ...things, ...under];
}

/** From the edge of one thing to that of the other, and round whatever rests between them. */
function link(s: Shown, a: Placed, b: Placed, things: Placed[]): Shape[] {
  const ax = a.x + a.w / 2, ay = a.y + a.h / 2, dx = b.x + b.w / 2 - ax, dy = b.y + b.h / 2 - ay, l = Math.hypot(dx, dy);
  if (l < 1) return [];
  const nx = -dy / l, ny = dx / l;
  const edge = (o: Placed) => (o.kind === "dot" && o.w === o.h ? o.w / 2 : Math.min(o.w / 2 / Math.abs(dx / l), o.h / 2 / Math.abs(dy / l))) + 2;
  const from = edge(a), to = l - edge(b);
  if (to - from < 2) return [];
  const others = things.filter((o) => o !== a && o !== b && o.rest && o.opacity >= 0.5);
  const x1 = ax + (dx / l) * from, y1 = ay + (dy / l) * from, x2 = ax + (dx / l) * to, y2 = ay + (dy / l) * to;
  /** How far the middle has to be pulled to that side for the curve to clear what is in the way of the straight line. */
  const pull = (side: 1 | -1) => most(others.map((o) => {
    const ox = o.x + o.w / 2 - ax, oy = o.y + o.h / 2 - ay, u = ((ox * dx + oy * dy) / l - from) / (to - from), off = (ox * nx + oy * ny) * side;
    const reach = (Math.abs(nx) * o.w + Math.abs(ny) * o.h) / 2 + 5;
    return u <= 0.05 || u >= 0.95 || Math.abs(off) >= reach ? 0 : Math.min(90, (reach + off) / (2 * u * (1 - u)));
  }));
  /** How much of the curve lies on other things or off the top. */
  const hidden = (bend: number) => sum([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9].map((u) => {
    const x = x1 + (x2 - x1) * u + nx * bend * 2 * u * (1 - u), y = y1 + (y2 - y1) * u + ny * bend * 2 * u * (1 - u);
    return y < 0 || x < 0 || x > WIDTH || others.some((o) => x > o.x && x < o.x + o.w && y > o.y && y < o.y + o.h) ? 1 : 0;
  }));
  const [one, other] = [pull(1), -pull(-1)], worse = hidden(one) - hidden(other) || Math.abs(one) - Math.abs(other);
  const bend = worse > 0 ? other : one;
  return [{ type: "line", kind: "link", id: s.id, x1, y1, x2, y2,
    bend, opacity: s.opacity * Math.min(a.opacity, b.opacity), rest: s.opacity === 1 && a.rest && b.rest, look: s.look }];
}
