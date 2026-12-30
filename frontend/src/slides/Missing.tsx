import { useRef } from "react";
import { count } from "../guided/text";
import Press from "../lib/Press";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { NAMES } from "./scenes";
import { useOnce, useWhile } from "./useOnce";

/** On both overviews that the creator has: that animations are being drawn, or how many couldn't be made and why, and the way to have only those drawn. Once
 * it is there it keeps its room, so that "Share with reviewers" below it stays where it is. */
export default function Missing() {
  const { data } = useWs(), me = useViewer(), { read, scenes, missing } = data.detail!.guided, once = useOnce("missing animations"), { busy, refused, run } = once, was = useRef(false);
  useWhile(once, JSON.stringify([scenes, missing]), data.detail);
  const making = read && scenes === "making", n = missing?.at.length ?? 0;
  if (making || missing) was.current = true;
  if (!me?.is_owner || !was.current) return null;
  const text = making ? `The ${missing && !missing.first ? "missing " : ""}${n === 1 ? "animation is" : "animations are"} being drawn. You can go on meanwhile.`
    : missing ? `${count(n, "animation")} ${n === 1 ? "is" : "are"} missing.${missing.why && ` ${missing.why}`}` : "";
  return (
    <div className="sl-missing">
      <p role="status">{refused || text}</p>
      {!making && missing?.can && <Press what="missing" className="sl-btn" disabled={busy} onClick={() => void run(data.drawMissing, "It could not be done.")}>{NAMES.missing}</Press>}
    </div>
  );
}
