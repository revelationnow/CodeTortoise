import { useContext, useEffect, useRef } from "react";
import Prose from "../guided/Prose";
import { DraftsContext, useDraft } from "../lib/drafts";
import Press from "../lib/Press";
import { useOnce } from "./useOnce";

/** A box for the creator's own words, in the place of a point's buttons. They are kept under `draft` until the server has them: a refusal, a new
 * explanation or another point take none away, and while they are on their way the box takes no others, wherever it is drawn by then. `post` sends
 * them, and says at once when they `arrived`, where it does more after that; `onDone`: they are sent, or given up, and whether by the keyboard. */
export default function Words({ draft, label, hint, start = "", send, cancel = "Cancel", most, focus, post, onDone }:
  { draft: string; label: string; hint: string; start?: string; send: string; cancel?: string; most: number; focus: boolean; post: (text: string, arrived: () => void) => Promise<unknown>; onDone: (sent: boolean, byKeys: boolean) => void }) {
  const [text, write] = useDraft(draft, start), { busy, refused, run } = useOnce(draft), box = useRef<HTMLTextAreaElement>(null), drafts = useContext(DraftsContext);
  useEffect(() => { if (focus) box.current!.focus({ preventScroll: true }); }, []);        // eslint-disable-line react-hooks/exhaustive-deps
  const went = useRef(busy), done = useRef(onDone), byKeys = useRef(false);
  done.current = onDone;
  useEffect(() => {                                        // also of a request that another box for the same words began
    const landed = went.current && !busy && !refused;
    went.current = busy;
    if (landed) done.current(true, byKeys.current);
  }, [busy, refused]);
  const over = [...text.trim()].length - most;             // nothing that they paste is cut without a word
  const go = () => {
    const words = text.trim();
    if (words && over <= 0) void run(() => post(words, () => drafts?.arrived(draft, words)).then(() => { drafts?.landed(draft, words); }), "It could not be saved.");
  };
  return (
    <form className="sl-words" onSubmit={(e) => { e.preventDefault(); go(); }}>
      <label><span><Prose text={label} /></span>
        <textarea ref={box} rows={3} value={text} readOnly={busy} data-draft={draft} onChange={(e) => write(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); byKeys.current = true; go(); } }} /></label>
      {over > 0 ? <small className="error" role="status">{`Too long to send. Take out ${over} character${over === 1 ? "" : "s"}.`}</small> : refused ? <small className="error" role="alert">{refused}</small> : <small>{hint}</small>}
      <div className="sl-acts">
        <Press what="send" type="submit" className="sl-btn first" disabled={busy || !text.trim() || over > 0} onClick={(e) => { byKeys.current = e.detail === 0; }}>{send}</Press>
        <Press what={`none ${draft}`} className="sl-btn" disabled={busy} onClick={(e) => onDone(false, e.detail === 0)}>{cancel}</Press>
      </div>
    </form>
  );
}
