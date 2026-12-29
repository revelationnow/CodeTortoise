import { useEffect, useRef } from "react";
import Prose from "../guided/Prose";
import { useDraft } from "../lib/drafts";
import { useOnce } from "./useOnce";

/** A box for the creator's own words, in the place of a point's buttons. They are kept under `draft` until the server has them: a refusal, a new
 * explanation or another point take none away. `post` sends them; `onDone`: they are sent, or given up. */
export default function Words({ draft, label, hint, start = "", send, cancel = "Cancel", most, focus, post, onDone }:
  { draft: string; label: string; hint: string; start?: string; send: string; cancel?: string; most: number; focus: boolean; post: (text: string) => Promise<unknown>; onDone: (sent: boolean) => void }) {
  const [text, write] = useDraft(draft, start), { busy, refused, run } = useOnce(), box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (focus) box.current!.focus({ preventScroll: true }); }, []);        // eslint-disable-line react-hooks/exhaustive-deps
  const go = () => { if (text.trim()) run(() => post(text.trim()), "It could not be saved.").then((sent) => { if (sent) onDone(true); }); };
  return (
    <form className="sl-words" onSubmit={(e) => { e.preventDefault(); go(); }}>
      <label><span><Prose text={label} /></span>
        <textarea ref={box} rows={3} value={text} maxLength={most} readOnly={busy} data-draft={draft} onChange={(e) => write(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } }} /></label>
      <small>{hint}</small>
      <div className="sl-acts">
        <button type="submit" className="sl-btn first" disabled={busy || !text.trim()}>{send}</button>
        <button type="button" className="sl-btn" disabled={busy} onClick={() => onDone(false)}>{cancel}</button>
        {refused && <span className="error" role="alert">{refused}</span>}
      </div>
    </form>
  );
}
