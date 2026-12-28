/** Bringing what the reader has just done into sight. */

/** The panel that an element scrolls in; null: only the page itself does. */
export function panelOf(el: Element): HTMLElement | null {
  for (let box = el.parentElement; box && box !== document.body; box = box.parentElement)
    if (/auto|scroll/.test(getComputedStyle(box).overflowY)) return box;
  return null;
}

const ROOM = 6;
/** Scrolls the panel as little as shows all from `el` to `last`, clear of what stays at its top (its `scroll-padding-top`), and not at all when it is
 * in sight. Of what is higher than the panel the start shows. */
export function reveal(el: Element, last: Element = el) {
  const box = panelOf(el);
  if (!box) { el.scrollIntoView({ block: "nearest" }); return; }
  const at = box.getBoundingClientRect(), top = at.top + (parseFloat(getComputedStyle(box).scrollPaddingTop) || 0) + ROOM, bottom = at.bottom - ROOM;
  const from = el.getBoundingClientRect().top, to = last.getBoundingClientRect().bottom;
  if (from < top || to - from > bottom - top) box.scrollTop += from - top;
  else if (to > bottom) box.scrollTop += to - bottom;
}
