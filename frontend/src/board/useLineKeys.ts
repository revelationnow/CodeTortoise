import { type FocusEvent, type KeyboardEvent, useLayoutEffect, useRef } from "react";

const LINE = "[data-line]";

/** Commenting on a code view's lines with the keyboard (the Changes page). Its line buttons (`data-line`, the line's key) are
 * one tab stop: up and down arrows move between them, Enter or Space opens the line's comment box (`onOpen`), and Escape in a
 * box with nothing in it shuts it (`onClose`) with focus back on the line. The tab stop is set on the elements, not in state,
 * so that a held arrow key does not draw a long file again at each line. */
export function useLineKeys(on: boolean, onOpen: (key: string) => void, onClose: (key: string) => void) {
  const box = useRef<HTMLDivElement>(null);
  const at = useRef<string | null>(null);                  // the line that is the tab stop
  const opening = useRef<string | null>(null);             // the line whose box takes focus once it is drawn
  const lines = () => [...(box.current?.querySelectorAll<HTMLElement>(LINE) ?? [])];
  const lineOf = (key: string | null) => lines().find((el) => el.dataset.line === key);

  useLayoutEffect(() => {                                  // after every draw: rows come and go with folds and the layout
    if (!on) return;
    const all = lines(), stop = all.find((el) => el.dataset.line === at.current) ?? all[0];
    for (const el of all) el.tabIndex = el === stop ? 0 : -1;
    if (opening.current === null) return;
    const thread = [...box.current!.querySelectorAll<HTMLElement>("[data-thread]")].find((el) => el.dataset.thread === opening.current);
    opening.current = null;
    thread?.querySelector<HTMLElement>(":not([data-question]) > .comments > .composer textarea")?.focus();        // not one that asks a question
  });

  const onFocus = (e: FocusEvent) => {
    const el = e.target as HTMLElement;
    if (!el.matches(LINE)) return;
    const was = lineOf(at.current) ?? box.current?.querySelector<HTMLElement>(`${LINE}[tabindex="0"]`);
    if (was) was.tabIndex = -1;
    el.tabIndex = 0;
    at.current = el.dataset.line!;
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    const el = e.target as HTMLElement;
    if (el.matches(LINE)) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        const all = lines();
        all[all.indexOf(el) + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
      } else if (e.key === "Enter" || e.key === " ") {
        opening.current = el.dataset.line!;
        onOpen(opening.current);
      } else return;
      e.preventDefault();                                  // no scroll beside the move, no space typed in the box
    } else if (e.key === "Escape" && el.matches(".composer textarea") && !(el as HTMLTextAreaElement).value.trim()) {
      const key = el.closest<HTMLElement>("[data-thread]")?.dataset.thread;
      if (!key) return;
      // side by side, a removed line has no button of its own: the row its box is under has one
      (lineOf(key) ?? lines().filter((l) => l.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING).at(-1))?.focus();
      onClose(key);
    }
  };
  return on ? { ref: box, onFocus, onKeyDown } : {};
}
