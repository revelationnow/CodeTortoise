/** Where in the review what people say stands (spec 2026-12-27-issue-then-solution §4): a line is told with the issue while it is one of
 * the code before, else with the solution. Pure. */
import type { Comment } from "../api";
import { mentionsAi, TORTOISE } from "../lib/mention";
import { type Index, lineOf, shownLine, topicIn } from "../guided/anchors";
import { count } from "../guided/text";
import type { Box } from "../lib/drafts";
import type { At } from "./moment";
import { itemAt, itemsOf } from "./points";
import { showsLine } from "./talked";
import { type Spot, stopsOf, topicsOf } from "./order";
import type { Place } from "./scenes";
import { editKeyAt, unpacked } from "./edits";
import { type TextAt, TOPICS } from "./texts";
import type { Slide, SlidesView } from "./types";

const last = (s: Slide) => Math.max(0, topicsOf(s).length - 1);

/** The point beside which a line stands: the first, but for one that only another point's animation shows, or only the batch's. */
function besideOf(s: Slide, key: string): number {
  const shown = [s.scene, ...(s.points ?? []).map((p) => p.scene)].some((x) => showsLine(s, x, key));
  return shown ? Math.max(0, itemsOf(s).findIndex((i) => showsLine(s, i.point?.scene ?? s.scene, key))) : 0;
}

/** The batch and topic that show a comment; null: none does. `own`: a draft, whose topic has to be there. */
export function spotOf(kind: string, anchor: Record<string, unknown>, v: SlidesView, index: Index, own = false): Spot | null {
  const creators = v.role === "creator";
  if (kind === "point") {
    const s = creators ? v.batches.find((b) => b.points?.some((p) => p.key === anchor.key)) : undefined;
    return s ? { batch: s.n, topic: itemAt(s, String(anchor.key)) } : null;
  }
  if (kind === "line") {
    const key = shownLine(anchor, v.files, index), n = key === null ? null : index.get(key)!.n, s = stopsOf(v).find((b) => b.n === n);
    return s ? { batch: s.n, topic: creators ? besideOf(s, key!) : /\|old\|\d+$/.test(key!) ? 0 : last(s) } : null;
  }
  const s = kind === "batch" ? v.batches.find((b) => b.key === anchor.key) : undefined;
  if (!s) return null;
  const topic = topicsOf(s).findIndex((t) => t.name === topicIn(anchor.text));
  if (topic < 0 && own) return null;
  return { batch: s.n, topic: topic < 0 ? last(s) : topic, ...(creators ? { side: "reviewers" as const } : {}) };
}

/** What everybody in a review may talk about on the slides. The others are what Explore finds and checks, which is the creator's: a kind that is
 * new stays with them until somebody puts it here. `hidden` is what the server makes of an old one of those: what people said, and not on what. */
const FOR_ALL: ReadonlySet<string> = new Set(["line", "file", "review", "batch", "scene", "hidden"]);
export const mayShow = (root: Comment, role: SlidesView["role"]): boolean => role === "creator" || FOR_ALL.has(root.anchor_kind);

/** Whether somebody still has to do something about a comment: it isn't resolved nor closed, and no question to the AI that has its answer. */
export function isOpen(root: Comment, answers: Comment[]): boolean {
  const last = answers.at(-1);
  return !root.resolved && root.anchor_kind !== "hidden" && !(mentionsAi(root.body) && last?.author === TORTOISE && !last.ai_meta?.pending && !last.ai_meta?.error);
}

/** Something that is written and not sent. `box`: a new comment, which can be drawn where nothing else shows it; `to`: the comment that a reply or
 * an edit is of. `at` null: no batch shows it. `noun`: it is on one of the creator's points, else a comment, or says what an animation should show or what is wrong with a text, or is a text itself; `gone`: that isn't there any more. */
export interface Unsent { noun?: "reason" | "sentence" | "wish" | "edit"; gone?: boolean; key: string; text: string; at: Spot | null; kind: string; anchor: Record<string, unknown>; box?: Box; to?: number }
/** What a batch's tab and the overview tell of what was said. `at` null: no batch shows it. What stands on the other side is told there. */
export interface Placed {
  roots: { root: Comment; at: Spot | null; open: boolean }[];
  /** Those that were deleted while the reader writes on them. */
  deleted: { root: Comment; at: Spot | null }[];
  drafts: Unsent[];
}
export const openIn = (p: Placed, batch: number | null) => p.roots.filter(({ open, at }) => open && !at?.side && (at?.batch ?? null) === batch).length;
/** `topic`: in that one alone. */
export const unsentIn = (p: Placed, batch: number | null, topic?: number) =>
  p.drafts.filter(({ text, at }) => text && !at?.side && (at?.batch ?? null) === batch && (topic === undefined || at?.topic === topic));

/** The key of what the creator wishes to see in an animation. */
export const wishKey = (at: Place): string => `wish:${at.slide}:${at.point}`;
/** The key of what the creator says is wrong with a text. */
export const textWishKey = (at: TextAt): string => `wish:${at.slide}:the ${at.topic}`;
/** The wishes that weren't sent, with what they are about. A batch's animation stands with its solution, on the side that reviewers see, too. */
export function wishesOn(v: SlidesView, written: { key: string; text: string }[]): Unsent[] {
  const creators = v.role === "creator";
  const texts = v.batches.flatMap((s) => TOPICS.flatMap((topic): Unsent[] => {
    const { key, text } = written.find((w) => w.key === textWishKey({ slide: s.key, topic })) ?? {}, t = s[topic];
    return key && text && t ? [{ key, text, noun: "wish", at: { batch: s.n, topic: topicsOf(s).indexOf(t), ...(creators ? { side: "reviewers" as const } : {}) }, kind: "batch", anchor: { key: s.key, text: t.name } }] : [];
  }));
  return [...texts, ...v.batches.flatMap((s) => [undefined, ...(creators ? s.points ?? [] : [])].flatMap((p): Unsent[] => {
    const { key, text } = written.find((w) => w.key === wishKey({ slide: s.key, point: p?.key ?? "" })) ?? {};
    return key && text ? [{ key, text, noun: "wish", ...(p ? { at: { batch: s.n, topic: itemAt(s, p.key) }, kind: "point", anchor: { key: p.key, text: p.title } }
      : { at: { batch: s.n, topic: last(s), ...(creators ? { side: "reviewers" as const } : {}) }, kind: "batch", anchor: { key: s.key, text: "The animation" } }) }] : [];
  }))];
}

/** The texts that the creator is correcting, with their words. One whose text is gone is told of on their own side, whole. */
export function editsOn(v: SlidesView, written: { key: string; text: string }[]): Unsent[] {
  const creators = v.role === "creator", found = new Set<string>();
  const here = v.batches.flatMap((s) => TOPICS.flatMap((topic): Unsent[] => {
    const t = s[topic], key = editKeyAt(written, { slide: s.key, topic }, t?.tag ?? ""), e = unpacked(written.find((w) => w.key === key)?.text);
    if (!t || !e || found.has(key)) return [];
    found.add(key);
    return [{ key, text: `${e.title.trim()}: ${e.text.trim()}`, noun: "edit", at: { batch: s.n, topic: topicsOf(s).indexOf(t), ...(creators ? { side: "reviewers" as const } : {}) }, kind: "batch", anchor: { key: s.key, text: t.name } }];
  }));
  const gone = creators ? written.flatMap(({ key, text }): Unsent[] => { const e = found.has(key) ? null : unpacked(text); return e ? [{ key, text: `${e.title}\n\n${e.text}`, noun: "edit", at: null, kind: "batch", anchor: {}, gone: true }] : []; }) : [];
  return [...here, ...gone];
}

/** "1 comment, 2 reasons not sent"; "": nothing is. */
export function notSent(some: Pick<Unsent, "noun">[]): string {
  const said = (["reason", "sentence", "wish", "edit", undefined] as const).flatMap((noun) => { const n = some.filter((d) => d.noun === noun).length; return n ? [count(n, noun ?? "comment")] : []; });
  return said.length ? `${said.join(", ")} not sent` : "";
}

/** The thing a comment is on, where a batch shows it: "uart.c, line 18", "The solution". */
export function thingOf(c: Pick<Comment, "anchor_kind" | "anchor">, v: SlidesView): string {
  if (c.anchor_kind === "point") return String(c.anchor.text ?? "");
  if (c.anchor_kind !== "line") return String(c.anchor.text ?? "").split(":")[0];
  const [path, side, no] = lineOf(c.anchor, v.files)!.split("|");
  return `${path.split("/").at(-1)}, ${side === "old" ? "old " : ""}line ${no}`;
}
/** The line of a key that `rowKey` made. */
export function lineAt(key: string | null): At | null {
  const m = key && /^(.*)\|(old|new)\|(\d+)$/.exec(key);
  return m ? { path: m[1], side: m[2] === "old" ? "before" : "after", line: Number(m[3]) } : null;
}
/** The comment an address names, or null: "comment-12", and "line-comment-12" from before the slides. */
export const commentOf = (spot: string | undefined): number | null => { const m = /^(?:line-)?comment-(\d+)$/.exec(spot ?? ""); return m && Number(m[1]); };
