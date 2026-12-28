import { useEffect, useState, useSyncExternalStore } from "react";
import { errorText } from "../api";
import { undoable } from "../lib/undo";

const LASTS = 10_000;
/** "Comment deleted. Undo", over the page for some seconds, longer while it is pointed at or has the focus. */
export default function UndoNote() {
  const what = useSyncExternalStore(undoable.subscribe, undoable.now), [held, setHeld] = useState(false), [busy, setBusy] = useState(false), [failed, setFailed] = useState("");
  useEffect(() => { setFailed(""); setHeld(false); }, [what]);
  useEffect(() => {
    if (!what || held || busy) return;
    const t = setTimeout(() => undoable.offer(null), LASTS);
    return () => clearTimeout(t);
  }, [what, held, busy]);
  if (!what) return null;
  const undo = () => {
    setBusy(true);
    what.undo().then(() => { if (undoable.now() === what) undoable.offer(null); }, (e) => setFailed(errorText(e, what.failed))).finally(() => setBusy(false));
  };
  return (
    <div className="undo-note" role="status" onPointerEnter={() => setHeld(true)} onPointerLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
      {failed || what.text} <button type="button" disabled={busy} onClick={undo}>Undo</button>
    </div>
  );
}
