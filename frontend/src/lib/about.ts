import type { Comment } from "../api";
import { spell } from "../guided/text";
import { cut } from "./anchors";

/** What a line's comment was written about, where the line, `now`, says something else; null: it is that line still, or nobody knows. */
export function writtenAbout(c: Comment, now: string | undefined): string | null {
  const was = c.anchor.text, plain = (t: string) => cut(t).replace(/\r$/, "");
  return typeof was === "string" && was && now !== undefined && plain(was) !== plain(now) ? `Written about: “${spell(was).trim()}”` : null;
}
