import { reveal } from "../lib/reveal";

/** To what the reader has written, by its key in `Drafts`: in sight, to be written on. Whether it is on the page. */
export function toDraft(page: HTMLElement, key: string): boolean {
  const el = [...page.querySelectorAll<HTMLElement>("[data-draft]")].find((e) => e.dataset.draft === key && e.checkVisibility()) as HTMLTextAreaElement | undefined;
  if (!el) return false;
  el.focus({ preventScroll: true });
  el.setSelectionRange(el.value.length, el.value.length);
  reveal(el.closest("form, .stack") ?? el);
  return true;
}
