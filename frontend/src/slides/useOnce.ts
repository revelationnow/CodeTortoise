import { useContext, useState, useSyncExternalStore } from "react";
import { refusal } from "../api";
import { DraftsContext } from "../lib/drafts";

const none = () => () => { /* nothing to hear of */ };
export interface Once { busy: boolean; refused: string; run: (act: () => Promise<unknown>, failed: string) => Promise<boolean>; clear: () => void }

/** One request at a time for one thing, however often its button is pressed, and the server's words when it refuses. Both are kept with the
 * reader's drafts under `key`, so they are the same when the page draws the thing anew meanwhile. `run` settles to whether it landed. */
export function useOnce(key: string): Once {
  const drafts = useContext(DraftsContext), [here, setHere] = useState({ busy: false, refused: "" });
  const busy = useSyncExternalStore(drafts?.subscribe ?? none, () => (drafts ? drafts.sending(key) : here.busy));
  const refused = useSyncExternalStore(drafts?.subscribe ?? none, () => (drafts ? drafts.refused(key) ?? "" : here.refused));
  const tell = (on: boolean, why: string) => { if (drafts) { if (on) drafts.send(key, on); drafts.refuse(key, why || null); if (!on) drafts.send(key, on); } else setHere({ busy: on, refused: why }); };
  const run = async (act: () => Promise<unknown>, failed: string): Promise<boolean> => {
    if (drafts ? drafts.sending(key) : here.busy) return false;
    tell(true, "");
    try { await act(); tell(false, ""); return true; } catch (e) { tell(false, refusal(e, failed)); return false; }
  };
  return { busy, refused, run, clear: () => { if (!busy) tell(false, ""); } };
}
