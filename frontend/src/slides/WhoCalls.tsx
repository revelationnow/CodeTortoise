import { useEffect, useRef } from "react";
import { count, spell } from "../guided/text";
import { type Called, useCallers } from "./callers";
import type { At } from "./moment";
import type { Frame } from "./types";

/** What the panel of the code can do with a line that is named elsewhere: whether it has it, and going to it. */
export interface Places { canShow: (at: At) => boolean; onPick: (at: At) => void }

const base = (path: string) => path.split("/").at(-1)!;
/** A function as a box, which leads to its line where the code has that. */
export function FrameBox({ frame: f, side, line = f.line, here = false, canShow, onPick }: { frame: Frame; side: At["side"]; line?: number | null; here?: boolean } & Places) {
  const at = f.path && line !== null ? { path: f.path, side, line } : null, words = <><b>{spell(f.name || "outside functions")}</b>{f.path && <small>{spell(base(f.path))}{line !== null && `:${line}`}</small>}</>;
  const cls = `sl-frame${here ? " here" : ""}${f.name && f.path ? "" : " out"}`, hover = at ? `${f.path}, line ${line}` : f.path || undefined;
  return at && canShow(at) ? <button type="button" className={cls} title={hover} onClick={() => onPick(at)}>{words}</button> : <span className={cls} title={hover}>{words}</span>;
}

/** "Who calls it?", answered from what was read in the code, without a model. */
export function WhoCalls({ called: f, ...places }: { called: Called | null } & Places) {
  const all = useCallers(), box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.scrollIntoView({ block: "nearest" }); }, [f]);            // it was asked for: all of it is in sight
  if (!f) return <p className="sl-who" role="status">{all === undefined ? "Looking for the callers…" : "Nothing is known of who calls it."}</p>;
  const name = `${spell(f.name)}()`;
  return (
    <div className="sl-who" role="status" ref={box}>
      {f.entry ? <p>The program starts in <b>{name}</b>.</p> : !f.callers.length ? <p>No call of <b>{name}</b> was found in the code. It may be called through a pointer, or from code that isn’t here.</p> : (
        <>
          <p>{f.callers.length + f.more === 1 ? "One call" : `${f.callers.length + f.more} calls`} of <b>{name}</b> found in the code. {f.others ? "There may be others, which can’t be told from the text." : "A call through a pointer would not be among them."}</p>
          <ul>{f.callers.map((c, i) => <li key={i}><FrameBox frame={c} side={f.side} {...places} /></li>)}{f.more > 0 && <li>and {count(f.more, "more call")}</li>}</ul>
        </>)}
    </div>
  );
}
