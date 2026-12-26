import type { Comment } from "../api";
import { spell } from "../guided/text";
import { cut } from "./anchors";

const plain = (t: string) => cut(t).replace(/\r$/, "");
/** Whether a line still says what an anchor kept of it; one that kept nothing can't be told to be the same. */
export const sameLine = (kept: unknown, now: string | undefined) => typeof kept === "string" && now !== undefined && plain(kept) === plain(now);

/** What a line's comment was written about, where the line, `now`, says something else; null: it is that line still, or nobody knows. */
export function writtenAbout(c: Comment, now: string | undefined): string | null {
  const was = c.anchor.text;
  return typeof was === "string" && was && now !== undefined && !sameLine(was, now) ? writtenOn(was) : null;
}
export const writtenOn = (text: string) => `Written about: “${spell(text).trim()}”`;
