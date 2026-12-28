/** An animated scene as data, and what of it holds at a moment (spec 2026-12-25-animated-scenes §3). The types mirror
 * backend/codetortoise/scenes/model.py, whose docstrings say what each field means; fields with a default there may be
 * missing here. Everything is worked out from the act and the moment alone, so any moment can be shown, linked to and
 * drawn as a still. Moments are seconds from the start of the act. */
export type Look = "plain" | "main" | "new" | "good" | "bad" | "waiting" | "faded";
export type Source = "code" | "field" | "creator" | "illustration";
export interface Excerpt { path: string; old: [number, number] | null; new: [number, number] | null }
export interface Slot { id: string; name: string; col?: number; row?: number }
export interface Layout { kind: "lanes" | "graph" | "places" | "grid"; slots?: Slot[]; cells?: number; counts?: Partial<Record<Look, string>>; panel?: string }
export interface Thing { id: string; kind: "box" | "dot" | "bar" | "label" | "link"; label?: string; look?: Look; at?: string; ends?: [string, string] | null; shown?: boolean }
export interface Move { thing: string; after?: number; takes?: number; do: "appear" | "disappear" | "go" | "grow" | "look" | "label"; to?: string }
/** `stack`: the id of the call path that led to the line, "S1"; the scene comes with its paths. */
export interface Run { after?: number; actor?: string; excerpt?: number; line: number | null; thing?: string; stack?: string }
export interface Value { after?: number; actor?: string; name: string; value: string; code?: string; source: Source }
export interface Step { text: string; takes: number; source: Source; moves?: Move[]; runs?: Run[]; values?: Value[] }
export interface Act { things: Thing[]; steps: Step[] }
export interface Scene { name: string; pitch: string; layout: Layout; code: Excerpt[]; before: Act | null; now: Act; confirm: string[] }

/** A row of the diff shown (backend scenes/check.py): a line's numbers in the two files, null where it isn't in one. */
export interface Row { excerpt: number; old: number | null; new: number | null; text: string }

/** Rows of code without the indentation they all share, so that a narrow page has room for the code. Tabs and spaces are
 * measured alike, and blank rows have no say. Only for showing: a scene's lines and checks go by the rows as they are.
 * How wide a tab was meant to be is a guess: eight where four spaces stand beside tabs, since at four what is inside a loop
 * could stand level with it, or else four, as in scenes.css. Give it all the rows of a file together, so that one guess and
 * one edge hold for the file. */
export function outdented(texts: string[]): string[] {
  const code = texts.filter((text) => text.trim()), tab = code.some((text) => /^\s* {4}/.test(text)) ? 8 : 4;
  const all = texts.map((text) => {
    const rest = text.trimStart();
    let wide = 0;
    for (const c of text.slice(0, text.length - rest.length)) wide += c === "\t" ? tab - (wide % tab) : 1;
    return { rest, wide };
  });
  const shared = Math.min(...all.filter((r) => r.rest).map((r) => r.wide));
  return all.map(({ rest, wide }) => rest && " ".repeat(wide - shared) + rest);
}

/** The rows of each excerpt as they are shown: how deep one stands beside another of the same file can be seen. */
export function shownCode(code: Excerpt[], rows: Row[]): Row[][] {
  const texts = new Map<Row, string>();
  for (const path of new Set(code.map((e) => e.path))) {
    const own = rows.filter((r) => code[r.excerpt].path === path);
    outdented(own.map((r) => r.text)).forEach((text, i) => texts.set(own[i], text));
  }
  return code.map((_, n) => rows.filter((r) => r.excerpt === n).map((r) => ({ ...r, text: texts.get(r)! })));
}

const linesOf = ([a, b]: [number, number]) => (a === b ? `line ${a}` : `lines ${a} to ${b}`);

/** Where in its file an excerpt stands: said once if it is the same before and now. */
export function whereOf({ old, new: now }: Excerpt): string {
  const said = old && now && `${old}` === `${now}` ? linesOf(now)
    : [old && `${linesOf(old)} before`, now && `${linesOf(now)} now`].filter(Boolean).join(", ");
  return said[0].toUpperCase() + said.slice(1);
}

/** Whether an excerpt goes on right where another of its file ends. */
export function goesOn(from: Excerpt, to: Excerpt): boolean {
  const follows = (side: "old" | "new") => (from[side] && to[side] ? to[side][0] === from[side][1] + 1 : null);
  return follows("new") !== false && follows("old") !== false && (follows("new") ?? follows("old") ?? false);
}

export const SOURCE: Record<Source, string> =
  { code: "From the code", field: "From the field", creator: "From the creator", illustration: "Illustration" };

/** Seconds that adding up decimals may be off by. */
export const NEAR = 1e-6;

export const length = (act: Act): number => act.steps.reduce((sum, s) => sum + s.takes, 0);

/** Each step's start. */
export function starts(act: Act): number[] {
  let t = 0;
  return act.steps.map((s) => (t += s.takes) - s.takes);
}

/** The step told at a moment, from 0. */
export const stepAt = (act: Act, t: number): number => Math.max(0, starts(act).filter((s) => t >= s - NEAR).length - 1);

/** The act up to the end of a step. Its last moment is that end, before the next step's first moves. */
export const upTo = (act: Act, step: number): Act => ({ ...act, steps: act.steps.slice(0, step + 1) });

/** One kind of the steps' events, each with its step and the moment it starts, in order; those that start together keep
 * their order. */
function timed<K extends "moves" | "runs" | "values">(act: Act, kind: K) {
  const begin = starts(act);
  type Item = NonNullable<Step[K]>[number];
  return act.steps
    .flatMap((s, n) => ((s[kind] ?? []) as Item[]).map((item) => ({ ...item, step: n, start: begin[n] + (item.after ?? 0) })))
    .sort((a, b) => (Math.abs(a.start - b.start) < NEAR ? 0 : a.start - b.start));
}

export type TimedMove = Move & { step: number; start: number; takes: number };
export const moves = (act: Act): TimedMove[] => timed(act, "moves").map((m) => ({ ...m, takes: m.takes ?? 0.6 }));
export const runs = (act: Act) => timed(act, "runs");

/** A thing at a moment. `at` is its slot, or the one it is going to: `along`, 0 to 1, is then how far it is from `from`.
 * `born` is when it last appeared, and `grown` how many seconds after that its right end is, for a bar in a lane. */
export interface Shown {
  id: string; kind: Thing["kind"]; label: string; look: Look; at: string; from?: string; along: number; opacity: number; grown: number; born: number;
}

const ease = (p: number) => p * p * (3 - 2 * p);

export function at(act: Act, t: number): Map<string, Shown> {
  const out = new Map<string, Shown>(), there = new Set<string>();
  for (const { id, kind, label = "", look = "plain", at = "", shown = true } of act.things) {
    out.set(id, { id, kind, label, look, at, along: 1, opacity: shown ? 1 : 0, grown: 0, born: 0 });
    if (shown) there.add(id);
  }
  for (const m of moves(act)) {
    const s = out.get(m.thing);
    if (!s || t < m.start - NEAR) continue;
    const p = t >= m.start + m.takes - NEAR ? 1 : Math.max(0, (t - m.start) / m.takes);
    if (m.do === "appear") {
      if (!there.has(s.id)) { s.born = m.start; s.grown = 0; }
      there.add(s.id);
      s.opacity += (1 - s.opacity) * ease(p);
    } else if (m.do === "disappear") {
      there.delete(s.id);
      s.opacity *= 1 - ease(p);
    } else if (m.do === "go") {
      if (m.to === s.at) continue;              // it is there already
      if (p < 1) s.from = s.at;
      else delete s.from;
      s.at = m.to ?? "";
      s.along = ease(p);
    } else if (m.do === "grow") {
      s.grown += (m.start + m.takes - s.born - s.grown) * p;
    } else if (m.do === "look") {
      s.look = m.to as Look;
    } else {
      s.label = m.to ?? "";
    }
  }
  return out;
}

/** What runs at a moment: each actor's last line, null while it runs nothing of the code shown. An actor that hasn't
 * begun isn't there. */
export function running(act: Act, t: number): { actor: string; excerpt: number; line: number | null; thing: string }[] {
  const last = new Map<string, { actor: string; excerpt: number; line: number | null; thing: string }>();
  for (const { start, actor = "", excerpt = 0, line, thing = "" } of runs(act))
    if (t >= start - NEAR) last.set(actor, { actor, excerpt, line, thing });
  return [...last.values()];
}

/** The list of values at a moment, each with the moment since which it stands. */
export function values(act: Act, t: number): { actor: string; name: string; value: string; source: Source; since: number }[] {
  const last = new Map<string, { actor: string; name: string; value: string; source: Source; since: number }>();
  for (const { start, actor = "", name, value, source } of timed(act, "values")) {
    if (t < start - NEAR) continue;
    const key = JSON.stringify([actor, name]), was = last.get(key);
    last.set(key, { actor, name, value, source, since: was?.value === value ? was.since : start });
  }
  return [...last.values()];
}
