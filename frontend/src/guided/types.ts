/** The guided read as the server sends it (GET /api/reviews/{id}/guided): backend/codetortoise/guided/shapes.py, whose comments
 * say what each field holds. Texts are raw, with code between backticks: `text.ts` spells out what nobody could see. */
export type Verdict = "copes" | "ignores" | "side_effect" | "unclear";
export type Side = "before" | "after";

/** `n`: the number of the effect; 0: it has none. `from` and `to` count UTF-16 units, as `slice` does. */
export interface Mark { from: number; to: number; n: number }
export interface CodeRow {
  old: number | null; new: number | null; text: string;
  /** "other": another batch changes the line. */
  mark: "" | "add" | "del" | "other";
  cl: number | null; marks: Mark[];
}
export interface CodeFold { first: number; last: number; text: string }
export interface Effect { n: number; text: string }
export interface ChangedCode {
  path: string; label: string; side: Side; cls: number[]; others: number[]; rows: CodeRow[]; folds: CodeFold[];
  missing: Effect[];
}
export interface CitedCode { path: string; line: number; side: Side; rows: CodeRow[] }
export interface PlaceRow {
  label: string; path: string; line: number | null; changed: boolean; how: string; via: string; others: number[];
  numbers: number[]; rows: CodeRow[]; folds: CodeFold[]; missing: string;
  /** Of a connection, which a model explained. */
  /** What an address calls it, on this page. */
  at: string;
  verdict: Verdict | null; text: string; cut: boolean; effect: Effect | null; checks: string[];
}
export interface PlaceSet {
  meets: Effect[]; meets_more: number; ruled_out: Effect[]; ruled_out_more: number; places: PlaceRow[]; shown: number;
  /** What the fold of the places past `shown` says; "": "3 more like this". */
  folded: string;
}
/** `title`: of the fold it stands in; "": it is open. */
export interface Group { title: string; code: ChangedCode[]; sets: PlaceSet[] }

export interface Ask { text: string; ai: boolean }
export interface ReasonRow {
  kind: "trigger" | "noticed" | "origin" | "problem"; told: string; text: string; quote: string; cl: number;
  source: "description" | "code";
}
/** `asked_in`: the batches above where its other questions stand. */
export interface GapRow { text: string; asked: Ask[]; asked_in: number[] }
/** Open until it was asked and all of that is resolved. */
export interface DisputeRow { at: string; quote: string; text: string; asks: string; code: CitedCode[] }
export interface Why { reasons: ReasonRow[]; disputes: DisputeRow[]; open: GapRow[]; asked_more: number }
/** `at`: what an address calls it, where it is a row of its own. */
export interface CheckRow { at: string; check: string; text: string; path: string; line: number | null }
/** `text`: what all its rows say, in one line, and `at` what an address calls that line; "": each says something else. */
export interface AlsoRows { label: string; rows: CheckRow[]; shown: number; at: string; text: string }
export interface QuestionRow { at: string; text: string; checks: string[]; about: { name: string; path: string }[]; cites: Cite | null }
/** The line a question is about, by its number in the version `side`. */
export interface Cite { path: string; side: Side; line: number }
export interface UnknownRow { at: string; text: string; checks: string[] }
export interface Untested { at: string; text: string; rows: CheckRow[]; shown: number }

export interface Hunk { cl: number | null; rows: CodeRow[] }
export interface FileRow { path: string; hunks: Hunk[]; also: number[] }
export interface ClRow { cl: number; part: boolean; elsewhere: number[]; author_text: string }
/** What is most worth knowing of a batch; `at`: the place or the question it speaks of; `more`: other side effects. */
export interface Risk { kind: "side_effect" | "question"; text: string; at: string; more: number }
export interface BatchRow {
  n: number; key: string; title: string; ai: boolean; changelists: ClRow[]; files: string[]; reach: string; why: string; risk: Risk | null;
  /** Where its first contradicted message stands; "": it has none. */
  disputed: string;
}
export interface SystemRow { name: string; does: string; batches: number[] }
export interface Passes { src: string; dst: string; text: string }
export interface TopicRow { title: string; what: string; hit: string }
/** `first`: what the issue is called, "The issue" or "The need". */
export interface ChapterView {
  n: number; key: string; title: string; ai: boolean; changelists: ClRow[]; files: string[]; source: "model" | "none";
  why: Why; first: string; issue: TopicRow | null; solution: TopicRow | null; lost: ("issue" | "solution")[]; left_out: string[]; rewritten: string[];
  numbers: number; groups: Group[]; also: AlsoRows[]; questions: QuestionRow[]; to_check: string[]; unknown: UnknownRow[];
  untested: Untested | null; changes: FileRow[]; added: number; removed: number; loose: PlaceSet[]; gone: number;
  /** Not shown yet: animated scenes are a later step. */
  scene: unknown; none_because: string;
}
/** The lines of a function in one version of a file. */
export interface FnAt { name: string; side: Side; first: number; last: number }
/** Where a file is, and with several changelists where the lines of each one's own diff are: [its line, the line here, how many]. */
export interface FileAt { depot: string; cls: number[]; maps: Record<number, { new: [number, number, number][]; old: [number, number, number][] }>; functions?: FnAt[] }
/** A finding no model has judged and no chapter holds. Without `checks` it is settled in Explore, by its `state`. */
export interface UnjudgedRow {
  at: string; finding: string; text: string; path: string; line: number | null; checks: string[]; state: "open" | "ack" | "dismissed";
}
/** A row people settle. `n`: its batch; 0: a row of `unjudged`; -1, -2…: of `unlisted`, whose rows have no address. "place": it may do harm. */
export interface OpenRow {
  n: number; at: string; kind: "place" | "unjudged" | "question" | "also" | "other"; verdict: Verdict | null;
  /** Before `text`, of a contradicted message: what is asked of it. */
  asks: string;
  text: string; path: string; line: number | null;
  checks: string[];
}
export interface ReadView {
  headline: string; count: string; why: string; systems: SystemRow[]; passes: Passes[];
  batches: BatchRow[]; chapters: ChapterView[]; stray: FileRow[]; unlisted: ChapterView[]; unjudged: UnjudgedRow[]; notes: string[]; files: Record<string, FileAt>;
  /** Every row people settle, in the order in which the end of the page lists those that are open. */
  checklist: OpenRow[];
}
