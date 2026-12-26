import { useContext, useState } from "react";
import { api, errorText } from "../api";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import type { StateLine } from "./state";
import { Asked } from "./useGuided";

/** What the owner can do for an explanation that isn't there: nothing while one is being made, or where runs get none. */
export function useAct(): StateLine["act"] {
  const { data } = useWs(), me = useViewer(), { guided: g, review } = data.detail!;
  if (!me?.is_owner || !data.ready || g.state === "waiting" || g.state === "making" || g.state === "off") return null;
  return review.status === "failed" ? "rerun" : "retry";
}

/** The owner's Try again, or Re-run where the review's own run was cut or failed, with the server's words when it refuses. */
export default function Again({ act }: { act: StateLine["act"] }) {
  const { data } = useWs(), asked = useContext(Asked);
  const [busy, setBusy] = useState(false), [refused, setRefused] = useState("");
  if (!act) return null;
  const go = () => {
    setBusy(true);
    setRefused("");
    (act === "rerun" ? api.rerun(data.id) : api.makeGuided(data.id)).then(data.loadDetail).then(asked)
      .catch((e) => setRefused(errorText(e, act === "rerun" ? "The server did not accept the re-run." : "The server did not accept another try.")))
      .finally(() => setBusy(false));
  };
  return (
    <>
      <button type="button" disabled={busy} onClick={go}>{act === "rerun" ? "Re-run" : "Try again"}</button>
      {refused && <span className="error" role="alert">{refused}</span>}
    </>
  );
}
