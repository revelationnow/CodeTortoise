/** The issue or the solution of a batch as its creator corrects it by hand, until it is saved (spec 2026-12-27-issue-then-solution §5). Pure. */
import type { Drafts } from "../lib/drafts";
import { type TextAt, TOPICS } from "./texts";
import type { SlidesView, TextNow, TopicView } from "./types";

export const MOST_TITLE = 60, MOST_TEXT = 440;
/** What they are writing. `base`: the tag of the text that they began with; `from`: of the one that they know stands there, which this may take the
 * place of. */
export interface Edit { base: string; from: string; title: string; text: string }
type Told = Pick<TopicView, "title" | "what" | "hit">;

const words = (s: string) => s.split(/\s+/).filter(Boolean).join(" ");
/** A text in the two parts that the page shows as its paragraphs, as the server takes it. */
const inTwo = (text: string): [string, string] => { const [what = "", ...more] = text.split(/[\r\n]+/).map(words).filter(Boolean); return [what, more.join(" ")]; };
/** The same in one field. */
export const fieldOf = (t: Told): string => [t.what, t.hit].filter(Boolean).join("\n\n");
export const sameWords = (e: Pick<Edit, "title" | "text">, t: Told): boolean => JSON.stringify([words(e.title), ...inTwo(e.text)]) === JSON.stringify([words(t.title), ...inTwo(fieldOf(t))]);

/** Its characters, without the spaces and empty lines that the server drops. */
export const sizeOf = (text: string): number => [...inTwo(text).join("")].length;
/** How much room is left, near the end alone. */
export function leftSaid(size: number, most: number): string {
  const left = most - size, n = Math.abs(left), some = `${n} character${n === 1 ? "" : "s"}`;
  return left < 0 ? `Too long to save. Take out ${some}.` : left <= Math.min(40, most / 6) ? `${some} left` : "";
}

/** The key of what isn't saved, in the reader's drafts, and what is kept there. */
export const editKey = (at: TextAt): string => `text:${at.slide}:${at.topic}`;
export const packed = (e: Edit): string => JSON.stringify([e.base, e.from, e.title, e.text]);
export function unpacked(kept: string | undefined): Edit | null {
  try {
    const v: unknown = JSON.parse(kept ?? "");
    if (!Array.isArray(v) || v.length !== 4 || !v.every((x) => typeof x === "string")) return null;
    const [base, from, title, text] = v as string[];
    return { base, from, title, text };
  } catch { return null; }
}
/** The key of what is written on the text at one place, or would be. A new explanation may give the batch another key: then it goes by the text that they
 * began with, whose tag is on the screen. */
export function editKeyAt(written: { key: string; text: string }[], at: TextAt, tag: string): string {
  const own = editKey(at);
  return written.some((w) => w.key === own) ? own : written.find((w) => w.key.endsWith(`:${at.topic}`) && tag !== "" && unpacked(w.text)?.base === tag)?.key ?? own;
}
/** Drops those that the page has by now: they were saved when the page was left. */
export function dropSaved(drafts: Drafts, v: SlidesView) {
  for (const s of v.batches) for (const topic of TOPICS) {
    const t = s[topic], key = editKeyAt(drafts.under("text:"), { slide: s.key, topic }, t?.tag ?? ""), kept = drafts.text(key), e = unpacked(kept);
    if (t?.tag && e && sameWords(e, t) && !drafts.sending(key)) drafts.landed(key, kept!);
  }
}
export const asNow = (t: TopicView): TextNow => ({ title: t.title, what: t.what, hit: t.hit, by: t.by ?? "", tag: t.tag });
