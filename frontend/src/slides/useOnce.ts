import { useContext, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { refusal, UNREACHED } from "../api";
import { DraftsContext } from "../lib/drafts";

const none = () => () => { /* nothing to hear of */ };
export interface Once { busy: boolean; refused: string; run: (act: () => Promise<unknown>, failed: string) => Promise<boolean>; clear: () => void }

/** One request at a time for one thing, however often its button is pressed, and the server's words when it refuses. Both are kept with the
 * reader's drafts under `key`, so they are the same when the page draws the thing anew meanwhile. `run` settles to whether it landed.
 * `told`: where the words of a refusal are kept, for things that have one place for them all. */
export function useOnce(key: string, told = key): Once {
  const drafts = useContext(DraftsContext), [here, setHere] = useState({ busy: false, refused: "" });
  const busy = useSyncExternalStore(drafts?.subscribe ?? none, () => (drafts ? drafts.sending(key) : here.busy));
  const refused = useSyncExternalStore(drafts?.subscribe ?? none, () => (drafts ? drafts.refused(told) ?? "" : here.refused));
  const tell = (on: boolean, why: string) => { if (drafts) { if (on) drafts.send(key, on); if (on || why || told === key) drafts.refuse(told, why || null); if (!on) drafts.send(key, on); } else setHere({ busy: on, refused: why }); };
  const run = async (act: () => Promise<unknown>, failed: string): Promise<boolean> => {
    if (drafts ? drafts.sending(key) : here.busy) return false;
    tell(true, "");
    try { await act(); tell(false, ""); return true; } catch (e) { tell(false, refusal(e, failed)); return false; }
  };
  return { busy, refused, run, clear: () => { if (drafts) drafts.refuse(told, null); else if (!busy) setHere({ busy, refused: "" }); } };
}

/** Drops the words of a refusal once `now`, what they were true of, is something else. What changes while a request is under way was so when it was
 * refused. `heard`: the server's last answer: another one means that it can be reached again. */
export function useWhile({ busy, refused, clear }: Once, now: string, heard: unknown) {
  const was = useRef({ now, heard, busy });
  useEffect(() => {
    const { now: then, heard: last, busy: began } = was.current;
    was.current = { now, heard, busy };
    if (refused && !busy && !began && (then !== now || (refused === UNREACHED && last !== heard))) clear();
  });
}
