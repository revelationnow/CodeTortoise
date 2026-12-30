import { useEffect } from "react";

/** `close` is told whether it was Escape, after which the focus goes back to what opened it. While something is `open` over the page, a press or the keyboard's focus anywhere but in `its` parts closes it, and so does Escape, which does
 * nothing else then. Nor does a finger's tap: what it covers is no wider than what a finger hides. */
export function useAway(open: boolean, close: (byEscape: boolean) => void, its: string) {
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => {
      if ((e.target as Element).closest?.(its)) return;
      if ((e as PointerEvent).pointerType === "touch") swallow();
      close(false);
    };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); close(true); } };
    window.addEventListener("pointerdown", away, true);
    window.addEventListener("focusin", away, true);
    window.addEventListener("keydown", escape, true);
    return () => { window.removeEventListener("pointerdown", away, true); window.removeEventListener("focusin", away, true); window.removeEventListener("keydown", escape, true); };
  }, [open]);                                              // eslint-disable-line react-hooks/exhaustive-deps
}

/** What a browser makes of the tap that has just begun does nothing. One that became a scroll makes nothing, and the next tap is one of its own. */
function swallow() {
  const names = ["mousedown", "mouseup", "click"] as const;
  const stop = (e: Event) => { e.preventDefault(); e.stopImmediatePropagation(); if (e.type === "click") end(); };
  const end = () => { names.forEach((n) => window.removeEventListener(n, stop, true)); ["pointerdown", "pointercancel"].forEach((n) => window.removeEventListener(n, end, true)); };
  names.forEach((n) => window.addEventListener(n, stop, true));
  ["pointerdown", "pointercancel"].forEach((n) => window.addEventListener(n, end, true));
}
/** Closes what is read when it is pressed, unless its words are being marked. */
export const onRead = (close: () => void) => () => { if (window.getSelection()?.isCollapsed !== false) close(); };
