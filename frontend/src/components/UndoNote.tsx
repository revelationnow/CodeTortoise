import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { errorText } from "../api";
import { undoable } from "../lib/undo";

const LASTS = 10_000;
/** "Comment deleted. Undo", over the page for some seconds, longer while it is pointed at or has the focus, which it takes over from what was deleted
 * and hands on to what is brought back. */
export default function UndoNote() {
  const what = useSyncExternalStore(undoable.subscribe, undoable.now), [held, setHeld] = useState(false), [busy, setBusy] = useState(false), [failed, setFailed] = useState("");
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    setFailed("");
    if (what?.focus) button.current!.focus({ preventScroll: true });
    setHeld(!!what && document.activeElement === button.current);
  }, [what]);
  useEffect(() => {
    if (!what || held || busy) return;
    const t = setTimeout(() => undoable.offer(null), LASTS);
    return () => clearTimeout(t);
  }, [what, held, busy]);
  if (!what) return null;
  const undo = () => {
    if (busy) return;
    setBusy(true);
    what.undo().then(() => {
      if (undoable.now() !== what) return;
      const had = document.activeElement === button.current;
      if (had) button.current!.blur();
      undoable.offer(null);
      if (had) what.back();
    }, (e) => setFailed(errorText(e, what.failed))).finally(() => setBusy(false));
  };
  return (
    <div className="undo-note" role="status" onPointerEnter={() => setHeld(true)} onPointerLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
      {failed || what.text} <button type="button" ref={button} aria-disabled={busy} onClick={undo}>Undo</button>
    </div>
  );
}
