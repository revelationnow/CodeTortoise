/** At which point its creator had a text written again. The server knows a wish by its text alone, and what came of one stands where it was made. Kept for the
 * tab's session; without it that stands at the text only. */
import type { TextAt } from "./texts";

const key = (review: number, { slide, topic }: TextAt) => `ct.wished.${review}.${slide}.${topic}`;

export function wished(review: number, at: TextAt, point: string, wish: string): void {
  try { window.sessionStorage.setItem(key(review, at), JSON.stringify([point, wish.trim()])); } catch { /* full or blocked */ }
}
/** The point where this wish was made; null: nobody knows, or it was at the text. */
export function wishedAt(review: number, at: TextAt, wish: string): string | null {
  try {
    const v: unknown = JSON.parse(window.sessionStorage.getItem(key(review, at)) ?? "null");
    return Array.isArray(v) && typeof v[0] === "string" && v[1] === wish.trim() ? v[0] : null;
  } catch { return null; }
}
