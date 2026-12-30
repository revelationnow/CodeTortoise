import { Link } from "react-router-dom";
import Prose from "../guided/Prose";
import { spell } from "../guided/text";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import type { At } from "./moment";
import { hasLine } from "./talked";
import type { LineAt, SceneView, Slide } from "./types";

/** Where a line may be gone to: the code beside the `scene` that is shown, else Explore. */
interface Way { slide: Slide; scene: SceneView | null; onLine: (at: At) => void }

/** The lines that a point rests on, each a way to it in the code beside. */
export function Lines({ lines, ...way }: { lines: LineAt[] } & Way) {
  if (!lines.length) return null;
  return (
    <ul className="sl-lines" aria-label="Where">
      {lines.map((l, i) => <li key={i}><LineLink at={l} {...way} />{l.side === "before" && <> <small>old code</small></>}{l.says && <> <Prose text={l.says} /></>}</li>)}
    </ul>
  );
}
/** Explore has the new code only, so an old line that isn't beside has no way to it. */
export function LineLink({ at: l, slide, scene, onLine }: { at: At } & Way) {
  const ws = useWs(), name = `${spell(l.path.split("/").at(-1)!)}:${l.line}`, says = `${l.path}, line ${l.line}`;
  if (hasLine(slide, scene, l)) return <button type="button" className="link" title={says} onClick={() => onLine({ path: l.path, side: l.side, line: l.line })}>{name}</button>;
  return l.side === "before" ? <span title={says}>{name}</span> : <Link to={ws.link(place({ kind: "whole" }, { open: { file: l.path, line: l.line } }))} title={`${says}, in Explore`}>{name}</Link>;
}
