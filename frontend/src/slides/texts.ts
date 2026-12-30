/** What the creator reads of one of the two texts of a batch, its issue or its solution, and can do with it (spec 2026-12-27-issue-then-solution
 * §5). Pure. */
import { at as place } from "../workspace/address";
import { SPENT } from "./scenes";
import type { Scenes, Slide, SlidesView, TextRow, TopicName } from "./types";

/** Which text: of the batch with this slide. */
export interface TextAt { slide: string; topic: TopicName }
export const TOPICS: readonly TopicName[] = ["issue", "solution"];
/** Where it stands for everybody: its creator is led there to read it whole. */
export const textPlace = (batch: number, topic: TopicName) => place({ kind: "guided", batch, side: "reviewers", ...(topic === "solution" ? { spot: "solution" } : {}) });
/** Which of its texts stands at a stop of a slide; null: none does. */
export const topicAt = (s: Slide, stop: number): TopicName | null => TOPICS.filter((t) => s[t] !== null)[stop] ?? null;

/** "edit" opens the text itself, and "again" the box for what is wrong; "mine" puts back what they wrote by hand before the code was changed; "show": puts the new one, which waits on the server, in place; "update": the page gets what the server
 * has. */
export type TextDo = "edit" | "again" | "undo" | "show" | "mine" | "update";
export const TEXT_NAMES: Record<TextDo, string> = { edit: "Edit the text…", mine: "Put mine back", again: "Write it again…", undo: "Undo", show: "Show it", update: "Update" };
/** `text` "": there is nothing to say. `refused`: why the last wish brought nothing, and what works at a point; "": it wasn't refused. The rest is as in `Says` of
 * an animation. */
export interface TextSays { text: string; full: string; refused: string; first: TextDo[]; menu: TextDo[]; off: string; lives: boolean; waits: boolean; /** What can be done with it isn't known yet. */ comes: boolean }

/** What works at a point, which a text can't tell of. */
const WAY = "Ask for a sentence that is true and leaves the problem out.";
/** Of an issue whose sentences no answer stands behind any more. */
export const TAKEN_BACK = "It was written with a reason that you took back.";
/** `tag`: of the text on the screen, "" where no model wrote it; `there`: of the one that the page can be updated to, null where a new explanation has
 * to be opened for it. As with the animations all goes by what is on the screen, and nobody acts on a text that isn't there. */
export function textSays({ row, how, tag, there, shared }: { row: TextRow | undefined; how: Scenes | null; tag: string; there: string | null; shared: boolean }): TextSays {
  const off = how?.writes && how.left < how.writing_needs ? SPENT : "";
  const just = (text: string, first: TextDo[] = [], menu: TextDo[] = [], more: Partial<TextSays> = {}): TextSays => ({ text, full: text, refused: "", first, menu, off, lives: false, waits: false, comes: false, ...more });
  if (!how) return just("", [], [], { comes: tag !== "" });
  if (!tag) return row?.mine && !row.tag && there === "" ? just(row.gone, ["mine"]) : just("");        // the changed code's explanation has no such text
  if (tag !== row?.tag) {
    if (there === null) return just(`This is the text from before. ${row?.tag ? "The present one is in the new explanation." : "There is a new explanation."}`);
    if (!row && there === tag) return just("", [], [], { comes: true });                 // the review is being run again
    return just("This text has changed.", row && there === row.tag ? ["update"] : []);
  }
  if (row.writing) return just("Writing it again. You can go on meanwhile.", [], ["edit"], { lives: true });
  const own: TextDo[] = ["edit", ...(how.writes ? ["again" as const] : []), ...(row.undo ? ["undo" as const] : [])], menu: TextDo[] = [...own, ...(row.mine ? ["mine" as const] : [])];
  if (row.ready) return there === null ? just("A new text is ready. It is in the new explanation.", [], menu, { waits: true })        // which has a "Show it" itself
    : just(`A new text is ready.${shared ? " Reviewers keep this one until you press Show it." : ""}`, ["show"], menu, { waits: true });
  if (row.why && !row.short) return just(row.why, [], menu, { refused: row.why });
  if (row.why) {
    const text = `${row.short}, so this text stays.`, full = row.why === `${row.short}.` ? text : /this text stays\.$/i.test(row.why) ? row.why : `${row.why} This text stays.`;
    return just(text, [], menu, { full, refused: `${full} ${WAY}` });
  }
  if (row.mine) return just(row.gone, ["mine"], own);
  return just(row.gone || (row.taken_back ? TAKEN_BACK : ""), [], menu);
}

/** How far the text at one place is. A new explanation may give the batch another key: then it goes by what is on the screen. */
export const textRowAt = (how: Scenes | null, at: TextAt, tag: string): TextRow | undefined => how?.texts.find((r) => r.slide === at.slide && r.topic === at.topic)
  ?? how?.texts.find((r) => r.topic === at.topic && tag !== "" && r.tag === tag);
export const textTag = (v: SlidesView, at: TextAt): string => v.batches.find((b) => b.key === at.slide)?.[at.topic]?.tag ?? "";

/** The page with this one text as it is by now (`putIn` of guided/state.ts). It goes where its creator took theirs back and none was under it. */
export function withText(shown: SlidesView, next: SlidesView, at: TextAt): SlidesView {
  const there = next.batches.find((b) => b.key === at.slide), now = there?.[at.topic] ?? null, was = shown.batches.find((b) => b.key === at.slide)?.[at.topic] ?? null;
  return now || (there && was && (!was.tag || was.by)) ? { ...shown, batches: shown.batches.map((b) => (b.key === at.slide ? { ...b, [at.topic]: now } : b)) } : shown;
}
/** The texts that are others by now. */
export const changedTexts = (shown: SlidesView, next: SlidesView): TextAt[] => shown.batches.flatMap((b) => TOPICS.map((topic) => ({ slide: b.key, topic })))
  .filter((at) => { const now = textTag(next, at), was = shown.batches.find((b) => b.key === at.slide)![at.topic]; return now !== (was?.tag ?? "") && (now !== "" || (!!was!.by && next.batches.some((b) => b.key === at.slide))); });

/** Who the batch looks good to: `text` is a line, whose end may be cut, so names come last in it; `full`: all of it, where the line says less.
 * `before`: those who said so of another text than the one that stands, as its creator is told. */
export function goodTo(who: string[], before: string[]): { text: string; full: string } {
  const now = who.filter((u) => !before.includes(u)), then = who.filter((u) => before.includes(u)), just = (text: string) => ({ text, full: text });
  if (!then.length) return just(who.length ? `Looks good to ${who.join(", ")}` : "");
  if (!now.length) return just(`Before this text, it looked good to ${then.join(", ")}`);
  return { text: `${then.length} of ${who.length} before this text. Looks good to ${[...now, ...then].join(", ")}`, full: `Looks good to ${now.join(", ")}\nBefore this text: ${then.join(", ")}` };
}

/** A new text that waits where the creator isn't, and the batch that they find it in; null: none does. `at`: where they are. */
export function textReady(how: Scenes | null, v: SlidesView, at: TextAt | null): { text: string; batch: number; topic: TopicName } | null {
  for (const r of how?.texts ?? []) {
    const s = r.ready && !(r.slide === at?.slide && r.topic === at.topic) ? v.batches.find((b) => b.key === r.slide) : undefined;
    if (s) return { text: `Your new ${r.topic} text for ${s.short} is ready.`, batch: s.n, topic: r.topic };
  }
  return null;
}
