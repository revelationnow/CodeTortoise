import { reveal } from "./reveal";

/** What was just done and can be taken back, for a few seconds, on whatever page the reader is by then. `focus`: Undo gets it, for what had
 * it is gone; `back` gives it to what was brought back. */
export interface Undoable { text: string; undo: () => Promise<unknown>; failed: string; focus: boolean; back: () => void }

let now: Undoable | null = null;
const seen = new Set<() => void>();
export const undoable = {
  now: () => now,
  subscribe: (fn: () => void) => { seen.add(fn); return () => { seen.delete(fn); }; },
  /** Offers it in the place of the one before; null: nothing any more. */
  offer: (what: Undoable | null) => { now = what; seen.forEach((fn) => fn()); },
};

/** Comments that are brought back and were resolved: they are again in a moment, though a list may come before that. One is
 * taken out once it was drawn so, or when the reader resolves or reopens it. */
export const folding = new Set<number>();

/** What stands together with a comment: what is said on one line or topic, or all in the list. */
const PLACE = ".gd-thread, .gd-talk, .sl-comments, .comments, .cm-off";
/** To be asked before a comment is deleted. Once it is, it says how the focus goes on: to the comment after it, else the one before it, the box they
 * have, the line they stood on, or what is round them. null: the reader has the focus elsewhere by then, and keeps it. */
export function leaving(comment: HTMLElement): () => (() => void) | null {
  const thread = comment.closest(".thread")!, whole = thread.querySelector(".comment") === comment, place = comment.closest(PLACE) ?? thread.parentElement!;
  return () => {
    const now = document.activeElement;
    if (now && now !== document.body && !(whole ? thread : comment).contains(now)) return null;
    const others = [...place.querySelectorAll<HTMLElement>(".comment, .cm-fold")].filter((c) => c !== comment && !(whole && thread.contains(c)));
    const line = place.closest(".gd-thread")?.getAttribute("data-thread"), outside = (all: Iterable<HTMLElement>) => [...all].find((e) => !thread.contains(e));
    const to = others.find((c) => comment.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING) ?? others.at(-1)
      ?? outside(place.querySelectorAll("textarea"))
      ?? (line && place.closest(".gd-code")?.querySelector<HTMLElement>(`[data-line="${CSS.escape(line)}"]`)
        || outside(place.closest(".sl-topic, .sl-card")?.querySelectorAll<HTMLElement>(".sl-acts button") ?? [])
        || place.parentElement!.closest<HTMLElement>("[tabindex], main"));
    return () => { if (to) put(to); };
  };
}

function put(el: HTMLElement) {
  if (el.tabIndex < 0 && !el.hasAttribute("tabindex")) el.tabIndex = -1;
  el.focus({ preventScroll: true });
  if (el.matches(".comment, .cm-fold")) reveal(el);
}

/** To a comment that is on its way into the page, or to the line that it is folded to. */
export const focusComment = (id: number, tries?: number) => focusSoon(() => [...document.querySelectorAll<HTMLElement>(`[data-c="${id}"], [data-root="${id}"] > .cm-fold`)].find((e) => e.checkVisibility()), tries);

/** To what is on its way into the page. Not shown where the reader is by then, the page has the focus. */
export function focusSoon(find: () => HTMLElement | null | undefined, tries = 20) {
  const seen = find(), now = document.activeElement;
  if (now && now !== document.body) return;
  if (seen) put(seen);
  else if (tries) requestAnimationFrame(() => focusSoon(find, tries - 1));
  else { const main = document.querySelector<HTMLElement>("main"); if (main) put(main); }
}
