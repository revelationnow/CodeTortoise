/** What the slides show of the code and of the changelists, as the server sends it (GET /api/reviews/{id}/slides): backend/codetortoise/guided/shapes.py,
 * whose comments say what each field holds. Texts are raw, with code between backticks: `text.ts` spells out what nobody could see. */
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
export interface Hunk { cl: number | null; rows: CodeRow[] }
export interface FileRow { path: string; hunks: Hunk[]; also: number[] }
export interface ClRow { cl: number; part: boolean; elsewhere: number[]; author_text: string }
export interface SystemRow { name: string; does: string; batches: number[] }
export interface Passes { src: string; dst: string; text: string }
/** The lines of a function in one version of a file. */
export interface FnAt { name: string; side: Side; first: number; last: number }
/** Where a file is, and with several changelists where the lines of each one's own diff are: [its line, the line here, how many]. */
export interface FileAt { depot: string; cls: number[]; maps: Record<number, { new: [number, number, number][]; old: [number, number, number][] }>; functions?: FnAt[] }
