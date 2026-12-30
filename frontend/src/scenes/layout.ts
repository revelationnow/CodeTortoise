/** Where everything of a scene stands (spec 2026-12-25-animated-scenes §2): a scene names lanes, places and cells, and
 * this turns them into positions on a stage 400 wide and as high as it needs. A plan gives each thing, for as long as it
 * rests in a slot, room of its own there: two that rest in one slot at the same time stand under or beside each other, and
 * neither moves when the other comes or goes. So nothing at rest covers anything else. Words wrap and are never shortened;
 * they are torn only where nothing else helps, which backend scenes/room.py refuses. */
import { type Act, at, type Layout, length, type Look, moves, NEAR, type Shown, type Slot, type Thing, upTo } from "./scene";
import { fit, type Fit, LINE, whole } from "./words";

export const WIDTH = 400;
const EDGE = 2, GAP = 4, TOP = 14;
const LINKED = 22;                              // between two things that a link joins, so that it is long enough to be seen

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
const UNSIZED: Size = { w: 0, h: 0, bar: 0, inside: true, said: 0, fits: new Map() };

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
/** The room a thing needs, for the longest of its labels, so that it keeps its size when they change. Of a bar: `bar` is its
 * own height, and `inside` whether its label stands in it, once it is long enough, or always under it. */
interface Size { w: number; h: number; bar: number; inside: boolean; said: number; fits: Map<string, Fit> }      // said: how wide its label is

/** What a layout says of a thing: how wide a box or bar is, and how wide a label can be to stand beside a bar that is still
 * too short for it (Infinity for a bar that doesn't grow). */
interface Wide { w?: number; beside?: number }
const PAD = 2;                                 // round words, at the least

/** At most `max` wide, which is at least 28. */
function sizeOf({ kind }: Thing, labels: string[], max: number, { w: given, beside = Infinity }: Wide): Size {
  const some = labels.some((l) => l.trim());
  const all = (room: number) => {
    const fits = new Map(labels.map((l) => [l, fit(l, room)]));
    return { fits, said: most([...fits.values()].map((f) => f.w)), h: most([...fits.values()].map((f) => f.h)) };
  };
  if (kind === "bar") {
    const w = given ?? Math.min(max, 90), { fits, said } = all(w - 6);
    if (!some) return { w, h: 12, bar: 12, inside: true, said, fits };
    if (said <= beside && [...fits.values()].every((f) => f.lines.length < 2 && !f.torn && f.size > 10)) return { w, h: 24, bar: 24, inside: true, said, fits };
    const under = all(max);
    return { w: Math.max(w, under.said), h: 12 + 2 + under.h, bar: 12, inside: false, said: under.said, fits: under.fits };
  }
  const { fits, said, h } = all(kind === "label" ? max : max - 2 * PAD), rest = { bar: 0, inside: true, said, fits };
  if (kind === "label") return { w: said, h: Math.max(16, h), ...rest };
  if (kind === "dot") return some ? { w: Math.max(28, Math.min(max, said + 8)), h: Math.max(28, h + 6), ...rest } : { w: 18, h: 18, ...rest };
  return { w: given ?? (some ? Math.max(28, Math.min(max, said + 12)) : Math.min(max, 46)), h: Math.max(24, h + 8), ...rest };
}

// ------------------------------------------------------------------ the plan
export interface Plan {
  height: number;
  spells: Map<Act, Map<string, Spell[]>>;
  fixed: Shape[];                               // places, lanes, their names, the panel
  time: ((t: number) => number) | null;         // lanes: where a moment is, from left to right
  counts: { look: Look; name: string; x: number; y: number; w: number; h: number; size: number }[];
}

/** What a layout works with: the spells of each act outside the panel, those of them that a link joins, and a way to size
 * their things. That gives each thing `max`, or more, up to `keep`, where one of its words needs it. */
interface Cast { acts: Spell[][]; joined: [Spell, Spell][]; measure: (max: number, keep: number, wide?: (t: Thing, own: Spell[]) => Wide, apart?: boolean) => void }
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

/** For a thing that only passes, for which no room is kept. */
const onStage = (x: number, s: Spell) => Math.max(EDGE, Math.min(WIDTH - EDGE - s.size.w, x));

/** One plan for the acts given, so that what they share stands in the same place. */
export function planOf(layout: Layout, acts: Act[]): Plan {
  const spells = acts.map(spellsOf), all = spells.map((m) => [...m.values()].flat());
  const plan: Plan = { height: 0, spells: new Map(acts.map((a, n) => [a, spells[n]])), fixed: [], time: null, counts: [] };
  const labels = acts.map((act) => {
    const out = new Map(act.things.map((t) => [t.id, new Set([t.label ?? ""])]));
    for (const m of moves(act)) if (m.do === "label") out.get(m.thing)?.add(m.to ?? "");
    return out;
  });
  const grows = (own: Spell[]) => own.some((s) => s.until > s.born + NEAR);
  const cast: Cast = {
    acts: all.map((a) => a.filter((s) => s.slot !== "panel")),
    joined: acts.flatMap((act, n) => act.things.flatMap(({ ends }) => {
      const [a, b] = (ends ?? []).map((id) => (spells[n].get(id) ?? []).filter(rests));
      return a && b ? a.flatMap((x) => b.filter((y) => together(x, y)).map((y): [Spell, Spell] => [x, y])) : [];
    })),
    measure: (max, keep, wide, apart = false) => spells.forEach((act, n) => act.forEach((own, id) => {
      const { thing } = own[0], said = [...labels[n].get(id)!], out = own.some((s) => s.slot !== "panel");
      const room = thing.kind === "label" ? Math.min(max, layout.kind === "lanes" ? 200 : 150) : max;
      const needs = Math.min(keep, most(said.map((l) => whole(l, false, apart))) + (thing.kind === "label" || thing.kind === "bar" ? 0 : 2 * PAD));
      // a thing keeps its size wherever it goes; one that never leaves the panel has all its width
      const size = sizeOf(thing, said, out ? Math.max(room, needs) : PANEL, { beside: grows(own) ? 0 : Infinity, ...(out ? wide?.(thing, own) : {}) });
      for (const s of own) s.size = size;
    })),
  };
  const slots = layout.slots ?? [];
  let stage: Stage;
  if (layout.kind === "lanes") {
    const names = slots.map((s) => fit(s.name, Math.max(80, Math.min(130, whole(s.name, true))), { bold: true })), longest = most(acts.map(length)) || 1;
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
  if (cast.joined.length) makeRoomForLinks(layout, plan, acts);
  return plan;
}

const fitsOf = (plan: Plan): Fit[] => [...plan.spells.values()].flatMap((m) => [...m.values()].flatMap((own) => [...own[0].size.fits.values()]));
/** The size of a plan's smallest letters on its own stage. */
const smallest = (plan: Plan): number => Math.min(...fitsOf(plan).filter((f) => f.lines.length).map((f) => f.size),
  ...plan.fixed.flatMap((s) => ("text" in s && s.text ? [s.text.size] : [])), ...plan.counts.map((c) => c.size), 13);
/** How much larger than on its own stage a plan comes out in a room. */
const scale = (plan: Plan, width: number, height: number) => Math.min(width / WIDTH, height / plan.height);

/** The plan of a board as it is, and those with fewer rows, left to right in the order the places are read. */
function plansOf(layout: Layout, acts: Act[]): Plan[] {
  const slots = layout.slots ?? [], rows = new Set(slots.map((s) => s.row ?? 0)).size, out = [planOf(layout, acts)];
  if (layout.kind !== "places") return out;
  const read = [...slots].sort((a, b) => (a.row ?? 0) - (b.row ?? 0) || (a.col ?? 0) - (b.col ?? 0));
  for (let n = 1; n < rows; n++) {
    const across = Math.ceil(read.length / n), at = new Map(read.map((s, i) => [s.id, { col: i % across, row: Math.floor(i / across) }]));
    if (across <= 8) out.push(planOf({ ...layout, slots: slots.map((s) => ({ ...s, ...at.get(s.id) })) }, acts));
  }
  return out;
}
/** The first of these plans, unless the words of another come out clearly larger, by `size`; one that tears a word is the last to be taken. */
function clearest(plans: Plan[], size: (plan: Plan) => number): Plan {
  const of = (plan: Plan) => (fitsOf(plan).some((f) => f.torn) ? 0 : size(plan));
  return plans.slice(1).reduce((best, p) => (of(p) > of(best) * (best === plans[0] ? 1.1 : 1) ? p : best), plans[0]);
}

/** The plan for a room that is low and wide, `aspect` times as wide as it is high. */
export const planWide = (layout: Layout, acts: Act[], aspect: number): Plan =>
  clearest(plansOf(layout, acts), (p) => Math.min(1, scale(p, WIDTH, WIDTH / aspect)) * Math.min(12, smallest(p)));

/** Letters that are easy to read, in pixels of the screen. */
export const CLEAR = 11.5;
/** The height that a picture `width` wide gets, `least` to `most`: the smallest that makes all its words `CLEAR`, with its plan. `size`: how
 * large the smallest letters then are, which is less than that where even `most` isn't enough. */
export function roomFor(layout: Layout, acts: Act[], width: number, least: number, most: number): { plan: Plan; height: number; size: number } {
  const plans = plansOf(layout, acts);
  for (let height = least; ; height = Math.min(most, height + 2)) {
    const size = (p: Plan) => scale(p, width, height) * smallest(p), plan = clearest(plans, (p) => Math.min(CLEAR, size(p)));
    if (size(plan) >= CLEAR || height >= most) return { plan, height, size: size(plan) };
  }
}

/** A link that goes round something may leave the stage above or below: moves everything down, or the end of it, for that. */
function makeRoomForLinks(layout: Layout, plan: Plan, acts: Act[]) {
  let top = Infinity, bottom = plan.height;
  for (const act of acts) {
    const look = (told: Act, t: number) => {
      for (const s of place(layout, act, at(told, t), t, { ...plan, height: Infinity })) if (s.type === "line" && s.kind === "link" && s.rest)
        for (const p of curve(s)) { top = Math.min(top, p.y); bottom = Math.max(bottom, p.y); }
    };
    act.steps.forEach((_, n) => { const told = upTo(act, n); look(told, length(told)); });
    for (const t of new Set([0, ...moves(act).flatMap((m) => [m.start, m.start + m.takes])])) look(act, t);
  }
  const down = Math.max(0, Math.ceil(4 - top));
  for (const s of [...plan.fixed, ...plan.counts, ...[...plan.spells.values()].flatMap((all) => [...all.values()].flat())]) {
    if ("y" in s) s.y += down;
    else { s.y1 += down; s.y2 += down; }
    if ("text" in s && s.text) s.text.y += down;
  }
  plan.height = Math.ceil(Math.max(plan.height, bottom + 4) + down);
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

/** The cells of a pair of joined spells, in the order of their columns or rows. */
const cellsJoined = (cast: Cast, cells: Cell[], by: "col" | "row"): [Cell, Cell][] => cast.joined.flatMap((pair) => {
  const [a, b] = pair.map((s) => cells.find((c) => c.acts.some((rooms) => rooms.some((r) => r.includes(s)))));
  return a && b ? [a[by] < b[by] ? [a, b] : [b, a]] : [];
});

/** Gives the cells their heights, row by row, and everything in them its corner. `empty`: the height of a row with nothing in it. */
function stack(cast: Cast, cells: Cell[], x: (col: number) => number, empty: number, gap: number): number {
  let y = TOP;
  const joined = new Set(cellsJoined(cast, cells, "row").filter(([a, b]) => b.row === a.row + 1).map(([a]) => a.row));
  const rows = cells.map((c) => c.row), first = Math.min(...rows), last = Math.max(...rows);
  for (let row = first; row <= last; row++) {
    const here = cells.filter((c) => c.row === row), stacks = here.flatMap((c) => c.acts.filter((a) => a.length));
    const above = most(stacks.map((s) => height(s[0]) / 2), empty / 2);
    const below = most(stacks.map((s) => sum(s.map(height), GAP) - height(s[0]) / 2), empty / 2);
    for (const cell of here) {
      const put = (s: Spell, middle: number) => {
        s.x = onStage(x(cell.col) - s.size.w / 2, s);
        s.y = middle - s.size.h / 2;
      };
      for (const s of cell.passing) put(s, y + above);
      for (const act of cell.acts) act.reduce((at, room, n) => {
        const mid = n ? at + height(room) / 2 : y + above;
        for (const s of room) put(s, mid);
        return mid + height(room) / 2 + GAP;
      }, 0);
    }
    y += above + below + (row === last ? 0 : joined.has(row) ? LINKED : gap);
  }
  return y;
}

/** Where the columns stand: spread evenly as far as the things in them allow. `rows` holds, for each row, its columns with
 * how wide each is; `joined` pairs of columns in a row that a link joins. Null when they don't fit side by side. The last
 * resort (`tight`) is what backend scenes/room.py reckons with. */
function columns(rows: Map<number, number>[], tight: boolean, pitch: number, joined: (row: number, a: number, b: number) => boolean = () => false): ((col: number) => number) | null {
  const [edge, gap] = tight ? [EDGE, GAP] : [12, 8];
  const used = rows.flatMap((r) => [...r.keys()]), first = Math.min(...used), n = Math.max(...used) - first + 1;
  const apart: [number, number, number][] = Array.from({ length: n - 1 }, (_, c) => [c, c + 1, 8]);
  const half = new Array<number>(n).fill(0);
  rows.forEach((row, r) => {
    const cols = [...row.keys()].sort((a, b) => a - b);
    cols.forEach((c, i) => {
      half[c - first] = Math.max(half[c - first], row.get(c)! / 2);
      if (i) apart.push([cols[i - 1] - first, c - first, (row.get(cols[i - 1])! + row.get(c)!) / 2 + (joined(r, cols[i - 1], c) ? LINKED : gap)]);
    });
  });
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

/** The widths to try, from the roomiest down: first those that keep every word whole, then those that take the signs from the start of a name, then any. The last always fits, eight
 * abreast and all joined. */
const TRIES = ([[WIDTH - 2 * EDGE, false], [WIDTH - 2 * EDGE, true], [0, true]] as const).flatMap(([keep, apart]) => [390, 240, 200, 160, 130, 110, 96, 84, 72, 64, 56, 50, 46, 40, 34, 28].map((max) => ({ max, keep, apart, tight: max <= 60 })));

function graph(cast: Cast): Stage {
  const cells = cellsOf(cast, (slot) => slot.split(",").map(Number) as [number, number]);
  if (!cells.length) { cast.measure(390, 390); return { fixed: [], bottom: 60 }; }      // all of it is in the panel
  const rows = byKey(cells, (c) => c.row), order = [...rows.keys()], pairs = cellsJoined(cast, cells, "col");
  const joined = (r: number, a: number, b: number) => pairs.some(([p, q]) => p.row === order[r] && q.row === p.row && p.col === a && q.col === b);
  for (const { max, keep, apart, tight } of TRIES) {
    cast.measure(max, keep, undefined, apart);
    const x = columns(order.map((r) => new Map(rows.get(r)!.map((c) => [c.col, most(c.acts.flat().map(width))]))), tight, 84, joined);
    if (x) return { fixed: [], bottom: stack(cast, cells, x, 18, 10) };
  }
  throw new Error("a graph has at most 8 columns");
}

function grid(count: number, cast: Cast): Stage {
  let best: { cost: number; draw: () => number } | undefined;
  const linked = cast.joined.some((pair) => pair.every((s) => s.slot !== "panel")), gap = linked ? LINKED : 7;
  for (let across = Math.min(linked ? 7 : 10, count); across >= Math.min(4, count); across--) {
    const pitch = Math.min(120, (WIDTH - 40) / across), room = pitch - (linked ? LINKED : 5), left = (WIDTH - pitch * across) / 2;
    const draw = () => {
      cast.measure(room, 0, (t) => (t.kind === "box" ? { w: room } : {}));
      const cells = cellsOf(cast, (slot) => [Number(slot) % across, Math.floor(Number(slot) / across)]);
      const corners: Cell[] = [0, Math.ceil(count / across) - 1].map((row) => ({ col: 0, row, acts: [], passing: [] }));
      return stack(cast, [...cells, ...corners], (col) => left + (col + 0.5) * pitch, 29, gap);
    };
    const high = draw(), torn = cast.acts.flat().filter((s) => [...s.size.fits.values()].some((f) => f.torn)).length;
    const cost = high + torn * 1e5;              // a taller grid is better than a word that is torn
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
    for (const s of spells) { s.x = onStage(middle ? x + (room - s.size.w) / 2 : x, s); s.y = y; }          // those that only pass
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
  for (const { max, keep, apart, tight } of TRIES) {
    const pad = tight ? 3 : 6, room = max - 2 * pad;
    if (room < 28) continue;
    cast.measure(room, keep, undefined, apart);
    const names = slots.map((s) => fit(s.name, keep ? Math.max(room, whole(s.name, true, apart)) : room, { bold: true })), flows = within.map((acts) => acts.map((a) => flow(a, room)));
    const wide = slots.map((_, i) => most([names[i].w, ...flows[i].map((f) => f.w)], Math.min(room, 68)));
    const rows = byKey(slots.map((_, i) => i), (i) => slots[i].row ?? 0), order = [...rows.keys()].sort((a, b) => a - b);
    const x = columns(order.map((r) => new Map(rows.get(r)!.map((i) => [slots[i].col ?? 0, wide[i] + 2 * pad]))), tight, 140);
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
  const end = WIDTH - 8;
  /** How wide the label beside a bar can be to stay on the stage until the bar is long enough to hold it, or has grown. */
  const beside = (s: Spell) => Math.max((WIDTH - EDGE - time(s.born) - 8) / 2, WIDTH - EDGE - time(s.until) - 4);
  cast.measure(200, end - time(0), (t, own) => (t.kind === "bar" ? { w: most(own.map(long)), beside: Math.min(...own.map(beside)) } : {}));
  for (const s of cast.acts.flat()) s.x = Math.min(time(s.born), end - s.size.w);
  const right = (s: Spell, other: Spell) => s.thing.kind !== "bar" ? s.x + s.size.w
    : Math.max(s.x + s.size.w, time(s.born) + long(s)) + (s.size.inside && other.born < s.until ? s.size.said + 3 : 0);       // its label is beside it until then
  const inTheWay = (a: Spell, b: Spell) => {
    const [a0, a1, b0, b1] = [a.x, right(a, b), b.x, right(b, a)];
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
      if (size.inside && !inside && fits?.lines.length)
        under.push({ ...base, type: "words", id: `label of ${s.id}`, x: x0 + w + 3, y: y + (size.bar - fits.h) / 2, w: fits.w, h: fits.h, text: text(x0 + w + 3, 0, y, size.bar, false) });
      if (!size.inside && fits?.lines.length)
        under.push({ ...base, type: "words", id: `label of ${s.id}`, x, y: y + size.bar + 2, w: fits.w, h: fits.h, text: text(x, 0, y + size.bar + 2, fits.h, false) });
    } else if (s.kind !== "link")
      things.push({ ...base, type: "thing", kind: s.kind, x, y, w: size.w, h: size.h, text: text(x, size.w, y, size.h, s.kind !== "label" || s.at !== "panel" && !plan.time) });
  }
  const areas = plan.fixed.filter((f) => f.type === "area"), rest = plan.fixed.filter((f) => f.type !== "area");
  const lines: Shape[] = act.things.flatMap((l) => {
    const s = shown.get(l.id), [a, b] = (l.ends ?? []).map((id) => things.find((o) => o.id === id));
    return s?.opacity && a && b ? link(s, a, b, things, plan.height) : [];
  });
  if (plan.time) {                                         // the line of the present moment, but for where it would run through words
    const x = plan.time(t), end = Math.max(...rest.map((r) => (r.type === "line" ? r.y1 : 0))) + 4;
    const said = [...things.filter((o) => o.kind === "label"), ...under].filter((o): o is Box & Shape => o.type !== "line" && o.x < x + 2 && o.x + o.w > x - 2).sort((a, b) => a.y - b.y);
    let y = 4, n = 0;
    for (const o of [...said, { y: end, h: 0 }]) {
      if (o.y > y) lines.push({ type: "line", kind: "present", id: n++ ? `present ${n}` : "present", x1: x, x2: x, y1: y, y2: Math.min(o.y, end), bend: 0, opacity: 1, rest: false, look: "plain" });
      y = Math.max(y, o.y + o.h);
    }
  }
  const count = plan.counts.map(({ look, name: said, x, y, w, h, size }): Shape => {
    const n = things.filter((o) => o.look === look && (o.kind === "box" || o.kind === "dot") && shown.get(o.id)!.at !== "panel").length;
    return { type: "words", id: `count of ${look}`, x, y, w, h, opacity: 1, rest: true, look,
      text: { ...fit(`${said}: ${n}`, 170, { bold: true, sizes: [size] }), x, y: y + (size * LINE) / 2, middle: false, bold: true } };
  });
  return [...areas, ...lines, ...rest, ...count, ...things, ...under];
}

/** Points of a line as it is drawn: a curve whose control point is its middle, pulled `bend` to the side. */
function curve({ x1, y1, x2, y2, bend }: { x1: number; y1: number; x2: number; y2: number; bend: number }): { x: number; y: number }[] {
  const l = Math.hypot(x2 - x1, y2 - y1) || 1, nx = -(y2 - y1) / l, ny = (x2 - x1) / l;
  return Array.from({ length: 21 }, (_, i) => i / 20).map((u) => {
    const out = 2 * u * (1 - u) * bend;
    return { x: x1 + (x2 - x1) * u + nx * out, y: y1 + (y2 - y1) * u + ny * out };
  });
}

/** Straight from the edge of one thing to that of the other. Where something rests in between, or the two stand too close
 * for a line to be seen, in an arc from side to side. */
function link(s: Shown, a: Placed, b: Placed, things: Placed[], stage: number): Shape[] {
  const middle = (o: Placed) => ({ x: o.x + o.w / 2, y: o.y + o.h / 2 }), p = middle(a), q = middle(b), l = Math.hypot(q.x - p.x, q.y - p.y);
  if (l < 1) return [];
  const dx = (q.x - p.x) / l, dy = (q.y - p.y) / l, nx = -dy, ny = dx, rest = a.rest && b.rest;
  /** From the middle of a thing to its edge, that way. */
  const edge = (o: Placed, x: number, y: number) => (o.kind === "dot" && o.w === o.h ? o.w / 2 : Math.min(o.w / 2 / (Math.abs(x) || NEAR), o.h / 2 / (Math.abs(y) || NEAR))) + 1;
  const others = things.filter((o) => o !== a && o !== b && o.rest && o.opacity >= 0.5);
  /** How far the middle of a line has to be pulled to that side to clear what is in its way. */
  const pull = (x1: number, y1: number, x2: number, y2: number, side: number) => most(others.map((o) => {
    const long = Math.hypot(x2 - x1, y2 - y1) || 1, ux = (x2 - x1) / long, uy = (y2 - y1) / long, m = middle(o);
    const u = ((m.x - x1) * ux + (m.y - y1) * uy) / long, off = ((m.y - y1) * ux - (m.x - x1) * uy) * side, reach = (Math.abs(uy) * o.w + Math.abs(ux) * o.h) / 2 + 4;
    return u <= 0.05 || u >= 0.95 || Math.abs(off) >= reach ? 0 : Math.min(90, (reach + off) / (2 * u * (1 - u)));
  }));
  const draw = (x1: number, y1: number, x2: number, y2: number, bend: number): Shape[] =>
    [{ type: "line", kind: "link", id: s.id, x1, y1, x2, y2, bend, opacity: s.opacity * Math.min(a.opacity, b.opacity), rest: s.opacity === 1 && rest, look: s.look }];
  const from = edge(a, dx, dy), to = l - edge(b, dx, dy);
  const straight = [p.x + dx * from, p.y + dy * from, p.x + dx * to, p.y + dy * to] as const;
  if (to - from >= 18 ? !pull(...straight, 1) : !rest) return to - from < 2 ? [] : draw(...straight, 0);

  const arcs = [1, -1].map((side) => {
    const [i, j] = [edge(a, nx, ny), edge(b, nx, ny)].map((d) => d * side), ends = [p.x + nx * i, p.y + ny * i, q.x + nx * j, q.y + ny * j] as const;
    let bend = side * Math.max(16, pull(...ends, side));
    const on = () => curve({ x1: ends[0], y1: ends[1], x2: ends[2], y2: ends[3], bend });
    while (Math.abs(bend) > 1 && on().some((c) => c.x < EDGE || c.x > WIDTH - EDGE || (stage < Infinity && (c.y < 1 || c.y > stage - 1)))) bend *= 0.8;
    const hidden = on().filter((c) => things.some((o) => c.x > o.x && c.x < o.x + o.w && c.y > o.y && c.y < o.y + o.h)).length;
    return { ends, bend, hidden, up: on()[10].y };
  });
  // the side where less of it is behind other things, or else the upper one: labels stand under what they belong to
  const { ends, bend } = arcs.sort((one, other) => one.hidden - other.hidden || one.up - other.up)[0];
  return draw(...ends, bend);
}
