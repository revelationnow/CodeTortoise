import { useEffect } from "react";

/** While something is `open` over the page, a press or the keyboard's focus anywhere but in `its` parts closes it, and so does Escape, which does
 * nothing else then. */
export function useAway(open: boolean, close: () => void, its: string) {
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (!(e.target as Element).closest?.(its)) close(); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); close(); } };
    window.addEventListener("pointerdown", away, true);
    window.addEventListener("focusin", away, true);
    window.addEventListener("keydown", escape, true);
    return () => { window.removeEventListener("pointerdown", away, true); window.removeEventListener("focusin", away, true); window.removeEventListener("keydown", escape, true); };
  }, [open]);                                              // eslint-disable-line react-hooks/exhaustive-deps
}
