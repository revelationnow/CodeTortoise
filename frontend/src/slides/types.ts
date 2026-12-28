/** The review as slides, as the server sends it (GET /api/reviews/{id}/slides): backend/codetortoise/guided/slides.py, whose
 * comments say what each field holds. Texts are raw, with code between backticks: `guided/text.ts` spells out what nobody could see. */
import type { ClRow, CodeFold, CodeRow, FileAt, FileRow, Passes, Side, SystemRow } from "../guided/types";
import type { Row, Scene } from "../scenes/scene";

/** A line a topic speaks of, and what is said there: "" when only its place matters. */
export interface LineAt { path: string; side: Side; line: number; says: string }
/** What somebody says of a changelist, word for word. `by`: its creator, who was asked; "": its description says it. `kind`: what of why it was
 * made; "": they were asked about these words of its description, `about`. */
export interface Quote { text: string; by: string; cl: number; kind: "trigger" | "noticed" | "origin" | "problem" | ""; about: string }
/** `what` is empty where nobody but the creators explains it. `inferred`: nobody says why, it was read from the code. */
export interface TopicView { name: string; title: string; what: string; hit: string; quotes: Quote[]; inferred: boolean; lines: LineAt[] }
/** One call on the way to a line. "3 more" stands for calls left out, with no path; "" is a place outside any function. `line`: where it
 * calls the next one; null in the last. */
export interface Frame { name: string; path: string; line: number | null }
/** `goes_on`: the search for callers stopped before the beginning. `included_by`: the source file that a header's line runs in. */
export interface Stack { id: string; side: Side; goes_on: boolean; included_by: string; frames: Frame[] }
/** `by`: who confirmed the scene, "" when nobody has. */
export interface SceneView { scene: Scene; rows: Row[]; key: string; stacks: Stack[]; by: string }
/** Code that the change reaches and doesn't change. */
export interface Reached { label: string; path: string; line: number | null; changed: boolean; how: string; rows: CodeRow[]; folds: CodeFold[] }
/** What stood in an explanation until a second look took it out, for the creator alone; "question": what a point asked. */
export interface TakenOut { of: "batch" | "issue" | "solution" | "point" | "question" | "dispute" | "to_check" | "unknown"; text: string; why: string }
export type Kind = "fix" | "new" | "changed" | "cleanup";
export interface Slide {
  n: number; key: string; title: string; short: string; kind: Kind; changelists: ClRow[]; files: FileRow[]; reached: Reached[];
  issue: TopicView | null; solution: TopicView | null; scene: SceneView | null; reviewed_by: string[];
  /** The creator's alone: a reviewer's browser never gets either. */
  points: unknown[] | null; more: { taken_out: TakenOut[] } | null;
}
export interface SlidesView {
  role: "reviewer" | "creator"; headline: string; systems: SystemRow[]; passes: Passes[]; batches: Slide[];
  files: Record<string, FileAt>; stray: FileRow[]; notes: string[];
}
