/** The review as slides, as the server sends it (GET /api/reviews/{id}/slides): backend/codetortoise/guided/slides.py, whose
 * comments say what each field holds. Texts are raw, with code between backticks: `guided/text.ts` spells out what nobody could see. */
import type { Comment } from "../api";
import type { ClRow, CodeFold, CodeRow, FileAt, FileRow, Passes, Side, SystemRow } from "../guided/types";
import type { Row, Scene } from "../scenes/scene";

/** A line a topic speaks of, and what is said there: "" when only its place matters. */
export interface LineAt { path: string; side: Side; line: number; says: string }
/** What somebody says of a changelist, word for word. `by`: its creator, who was asked; "": its description says it. `kind`: what of why it was
 * made; "": they were asked about these words of its description, `about`. `question`: what they were asked; `sign`: which answer it is, by which whoever changes it says what they saw. */
export interface Quote { text: string; by: string; cl: number; kind: "trigger" | "noticed" | "origin" | "problem" | ""; about: string; question: string; sign: string }
/** `what` is empty where nobody but the creators explains it. `inferred`: nobody says why, it was read from the code. `tag`:
 * of the text, "" where no model wrote it. */
export interface TopicView { name: string; title: string; what: string; hit: string; quotes: Quote[]; inferred: boolean; lines: LineAt[]; tag: string; /** Who wrote it by hand; "": a model did. */ by?: string }
/** The text that stands, as a refused edit is told of it. */
export interface TextNow { title: string; what: string; hit: string; by: string; tag: string }
/** One call on the way to a line. "3 more" stands for calls left out, with no path; "" is a place outside any function. `line`: where it
 * calls the next one; null in the last. */
export interface Frame { name: string; path: string; line: number | null }
/** `goes_on`: the search for callers stopped before the beginning. `included_by`: the source file that a header's line runs in. */
export interface Stack { id: string; side: Side; goes_on: boolean; included_by: string; frames: Frame[] }
/** `by`: who confirmed the scene, "" when nobody has. */
export interface SceneView { scene: Scene; rows: Row[]; key: string; stacks: Stack[]; by: string; tag: string }
/** How far one of them is, for the creator alone (GET /api/reviews/{id}/scenes): `slide` and `point` say whose it is. `tag`: of the drawing that
 * stands; `step`: what was done last; `ready`: the tag of a new one, which nobody gets until they show it; `asked`: what they asked of the last one,
 * until it stands; `why`: why that brought nothing, `short`: the same as the start of a sentence. */
export interface SceneRow { slide: string; point: string; key: string; state: "" | "used" | "removed" | "redrawn"; by: string; wish: string; undo: boolean; tag: string; step: string; drawing: boolean; ready: string; asked: string; why: string; short: string }
export type TopicName = "issue" | "solution";
/** The same of the texts of a batch that a model wrote. `writing`: one is being written; `gone`: that a text they had written went with the explanation
 * before this one, and why; `taken_back`: an issue that was written with a reason which they took back since; `tag` "": no text
 * stands there, but `mine` did. */
export interface TextRow { slide: string; batch: string; topic: TopicName; tag: string; undo: boolean; step: string; writing: boolean; ready: string; asked: string; why: string; short: string; gone: string; before: string[]; taken_back?: boolean; /** The tag of what they wrote by hand and a change of the code replaced; "": there is none. */ mine?: string }
/** `on`: whether any can be drawn; `left`: AI calls that this may still take, of which a drawing `needs` some; `writes` and `writing_needs`: the same of
 * texts. */
export interface Scenes { on: boolean; left: number; needs: number; of: number; scenes: SceneRow[]; writes: boolean; writing_needs: number; texts: TextRow[] }
/** Code that the change reaches and doesn't change. */
export interface Reached { label: string; path: string; line: number | null; changed: boolean; how: string; rows: CodeRow[]; folds: CodeFold[] }
/** What stood in an explanation until a second look took it out, for the creator alone; "question": what a point asked. */
export interface TakenOut { of: "batch" | "issue" | "solution" | "point" | "question" | "dispute" | "to_check" | "unknown"; text: string; why: string; /** What the look put in its place; "": nothing. */ instead: string }
export type PointKind = "fix" | "check" | "reason" | "note";
/** "answered": `said` is what they answered, which stands in the issue. */
export type PointState = "open" | "fixing" | "fine" | "asked" | "answered";
/** What of why a change was made; "": words of its message that the code contradicts. */
export type About = Quote["kind"];
/** Something the creator should look at. `cl`: the changelist whose message lacks a reason, or says something that the code contradicts, which is a "check"; `about`: what of
 * it is missing. A "reason" without `cl` can be answered by nobody. */
export interface Point {
  /** What reviewers read, or see, of what it tells. */
  reads: ReadOf[];
  key: string; kind: PointKind; title: string; what: string; hit: string; ask: string; lines: LineAt[]; checks: string[]; known: string[]; scene: SceneView | null;
  state: PointState; by: string; said: string; again: boolean; cl: number | null; about: About;
  /** Which decision or answer that is, by which whoever changes it says what they saw; "": it is open. */
  sign: string;
  /** Why it was fine, before that was taken back; and the question that reviewers read above an answer to it, "": they get none. */
  note: string; shown: string;
}
/** A sentence of a text of the batch, or of its animation's last step. */
export interface ReadOf { of: TopicName | "animation"; text: string }
/** What became of a point, as the server answers. `comment`: the one that asking the reviewers made. */
export interface Became extends Pick<Point, "key" | "state" | "by" | "said" | "again" | "sign" | "note"> { comment?: Comment | null }
export interface CheckRow { at: string; check: string; text: string; path: string; line: number | null }
/** Open checks of one kind. `shown`: how many are seen at once; 0: `text` stands for all of them. */
export interface AlsoRows { label: string; rows: CheckRow[]; shown: number; at: string; text: string }
/** What a model says goes wrong, or may, which nobody confirmed. `label` "": the read doesn't describe the place. */
export interface EffectRow { key: string; label: string; path: string; line: number | null; verdict: string; text: string }
/** A finding that no model judged. Without `checks` it is settled in Explore. */
export interface UnjudgedRow { at: string; finding: string; text: string; path: string; line: number | null; checks: string[]; state: "open" | "ack" | "dismissed" }
export interface UnknownRow { at: string; text: string; checks: string[] }
/** What no point holds. `marked`: those of the checks and effects that somebody marked "Looks fine". */
export interface More {
  rows: AlsoRows[]; effects: EffectRow[]; unjudged: UnjudgedRow[]; look: string[]; left_out: string[]; unknown: UnknownRow[]; marked: string[]; taken_out: TakenOut[];
}
/** How far the explanation being made is, and what it asks already (GET /api/reviews/{id}/making). */
export interface Told { step: "" | "reasons" | "batches" | "chapters" | "points" | "opening"; done: number; of: number; asks: Asked[] }
/** `shown`: the question as everybody reads it above the answer. */
export interface Asked { cl: number; about: About; text: string; shown: string; said: string }
export type Kind = "fix" | "new" | "changed" | "cleanup";
export interface Slide {
  n: number; key: string; title: string; short: string; kind: Kind; changelists: ClRow[]; files: FileRow[]; reached: Reached[];
  issue: TopicView | null; solution: TopicView | null; scene: SceneView | null; reviewed_by: string[];
  /** The creator's alone: a reviewer's browser never gets either. */
  points: Point[] | null; more: More | null;
}
export interface SlidesView {
  role: "reviewer" | "creator"; headline: string; systems: SystemRow[]; passes: Passes[]; batches: Slide[];
  files: Record<string, FileAt>; stray: FileRow[]; notes: string[];
}
