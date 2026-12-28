/** What stands beside the picture at a moment of a scene: the lines that run, how they were reached, and the values. Pure. */
import { type Act, length, NEAR, runs, type Source, starts, stepAt, upTo, values } from "../scenes/scene";
import type { Side } from "../scenes/Picture";
import type { SceneView, Stack } from "./types";

/** A line of a file in one of its two versions. */
export interface At { path: string; side: "before" | "after"; line: number }
export const sameLine = (a: At, b: At) => a.path === b.path && a.side === b.side && a.line === b.line;

/** `still`: the step is shown as it ends, as it is when nothing plays. */
export interface Moment { t: number; playing: boolean; still: boolean }
export const FIRST: Moment = { t: 0, playing: false, still: true };

export type Press = { do: "tick"; seconds: number } | { do: "play" } | { do: "pause" } | { do: "go"; step: number };
/** Plays from the beginning of the step it stands on, and from the start again when it stands on the last. `reduced`: step after step,
 * without the movement between them. */
export function press(act: Act, m: Moment, p: Press, reduced: boolean): Moment {
  const last = act.steps.length - 1, rest = (step: number): Moment => ({ t: starts(act)[step], playing: false, still: true });
  switch (p.do) {
    case "tick": return !m.playing ? m : m.t + p.seconds >= length(act) ? rest(last) : { ...m, t: m.t + p.seconds };
    case "play": return { t: m.still && stepAt(act, m.t) === last ? 0 : m.t, playing: true, still: reduced };
    case "pause": return { ...m, playing: false };
    case "go": return rest(Math.max(0, Math.min(last, p.step)));
  }
}

/** The step a moment is in, what is told by then, and the second of it that the picture shows. */
export function shownAt(act: Act, m: Moment): { step: number; told: Act; t: number } {
  const step = stepAt(act, m.t), told = m.still ? upTo(act, step) : act;
  return { step, told, t: m.still ? length(told) : m.t };
}

/** The lines that run then, the last one begun first, and the call path of that one. `ran`: something has run by now. */
export function linesAt(v: SceneView, side: Side, told: Act, t: number): { lines: At[]; stack: Stack | null; ran: boolean } {
  const begun = new Map<string, ReturnType<typeof runs>[number]>();
  for (const r of runs(told)) if (t >= r.start - NEAR) { begun.delete(r.actor ?? ""); begun.set(r.actor ?? "", r); }
  const all = [...begun.values()].reverse(), now = all.filter((r) => r.line !== null);
  const lines = now.map((r): At => ({ path: v.scene.code[r.excerpt ?? 0].path, side: side === "now" ? "after" : "before", line: r.line! }));
  return { lines, stack: v.stacks.find((s) => !!now[0]?.stack && s.id === now[0].stack) ?? null, ran: all.length > 0 };
}

/** Every line the act runs. */
export const linesOf = (v: SceneView, side: Side): At[] => (v.scene[side]?.steps ?? []).flatMap((s) => s.runs ?? [])
  .filter((r) => r.line !== null).map((r) => ({ path: v.scene.code[r.excerpt ?? 0].path, side: side === "now" ? "after" : "before", line: r.line! }));

/** A row of the list of values. `value`: "" where it isn't known yet; `was`: what it was before this step, where the step changed it;
 * null: it didn't. */
export interface ValueRow { key: string; name: string; value: string; was: string | null; source: Source | null }
/** All the values of an act in one order, so that no row moves when another comes. */
export function valuesAt(act: Act, step: number, told: Act, t: number): ValueRow[] {
  const id = (v: { actor: string; name: string }) => `${v.actor}\n${v.name}`;
  const now = new Map(values(told, t).map((v) => [id(v), v]));
  const old = new Map(step ? values(upTo(act, step - 1), Infinity).map((v) => [id(v), v.value]) : []);
  return values(act, Infinity).map((v) => {
    const here = now.get(id(v)), before = old.get(id(v)) ?? "";
    return { key: id(v), name: v.actor ? `${v.actor}: ${v.name}` : v.name, value: here?.value ?? "", source: here?.source ?? null,
             was: step && here && here.value !== before ? before : null };
  });
}
