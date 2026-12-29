import { useRef, useState } from "react";
import { errorText } from "../api";

/** One request at a time, however often its button is pressed, and the server's words when it refuses. `run` settles to whether it landed. */
export function useOnce() {
  const under = useRef(false), [busy, setBusy] = useState(false), [refused, setRefused] = useState("");
  const run = async (act: () => Promise<unknown>, failed: string): Promise<boolean> => {
    if (under.current) return false;
    under.current = true;
    setBusy(true);
    setRefused("");
    try { await act(); return true; } catch (e) { setRefused(errorText(e, failed)); return false; } finally { under.current = false; setBusy(false); }
  };
  return { busy, refused, run, clear: () => setRefused("") };
}
