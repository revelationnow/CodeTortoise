import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { count, spell } from "../guided/text";
import { type Called, type Caller, known, useCallers } from "./callers";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import type { At } from "./moment";
import type { Frame } from "./types";

/** What the panel of the code can do with a line that is named elsewhere: whether it has it, and going to it. */
export interface Places { canShow: (at: At) => boolean; onPick: (at: At) => void }

const base = (path: string) => path.split("/").at(-1)!;
/** A function as a box, which leads to its line where the code has that, else to `to`. */
export function FrameBox({ frame: f, side, line = f.line, here = false, to, canShow, onPick }: { frame: Frame | Caller; side: At["side"]; line?: number | null; here?: boolean; to?: string | null } & Places) {
  const at = f.path && line !== null ? { path: f.path, side, line } : null, more = "lines" in f ? f.lines - 1 : 0;
  const words = <><b>{spell(f.name || "outside functions")}</b>{f.path && <small>{spell(base(f.path))}{line !== null && `:${line}`}{more > 0 && ` and ${more} more`}</small>}</>;
  const cls = `sl-frame${here ? " here" : ""}${f.name && f.path ? "" : " out"}`, hover = at ? `${f.path}, line ${line}${more > 0 ? ` and ${count(more, "more line")}` : ""}` : f.path || undefined;
  return at && canShow(at) ? <button type="button" className={cls} title={hover} onClick={() => onPick(at)}>{words}</button>
    : at && to ? <Link className={cls} title={`${hover}, in Explore`} to={to}>{words}</Link> : <span className={cls} title={hover}>{words}</span>;
}

/** Where Explore shows a caller; null: it has the new code only. */
export function useInExplore() {
  const ws = useWs();
  return (f: Called, c: Caller) => (f.side === "after" && c.path && c.line !== null ? ws.link(place({ kind: "whole" }, { open: { file: c.path, line: c.line } })) : null);
}

/** "Who calls it?", answered from what was read in the code, without a model. It names functions, not calls, and never says that these are all.
 * `name`: of the function, where nothing is known of it; `heads`: it stands away from what was asked, so it begins with whose it is. `side`: of the code that is asked about;
 * its first line says so where that is the old one, for most functions are in both. Escape closes it before anything else. */
export function WhoCalls({ called: f, name: of = "", side = f?.side ?? "after", heads = false, onClose, ...places }: { called: Called | null; name?: string; side?: At["side"]; heads?: boolean; onClose: () => void } & Places) {
  const all = useCallers(), explore = useInExplore(), box = useRef<HTMLDivElement>(null), close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || e.target instanceof HTMLTextAreaElement) return;
      e.preventDefault();
      close.current();
    };
    window.addEventListener("keydown", down, true);
    return () => window.removeEventListener("keydown", down, true);
  }, []);
  const n = f ? known(f) : 0, old = side === "before" ? " in the old code" : "", titled = heads && !!(f || of), within = titled ? "" : old, name = f && <><b>{spell(f.name)}()</b>{within}</>;
  return (
    <div className="sl-who" role="status" ref={box}>
      <button type="button" className="link" onClick={onClose}>Close</button>
      {titled && <h4>Who calls <b>{spell(f?.name ?? of)}()</b>{old}?</h4>}
      {!f ? <p>{all === undefined ? "Looking for the callers…" : `Nothing is known of who calls ${of ? `${spell(of)}()` : "it"}${within}.`}</p> : <>
        {f.entry === "main" && <p>The program starts in {name}.</p>}
        {f.entry === "name" && <p>By its name, {name} is called from outside this code, as a callback or an interrupt handler is.</p>}
        {n > 0 ? <p>{count(n, "function")} outside tests {n === 1 ? "is" : "are"} known to call {name}. {f.others ? "There may be others." : "A call through a pointer would not be among them."}</p>
          : !f.entry ? <p>No function outside tests is known to call {name}.{f.pointer !== false && " It may be called through a pointer, which isn’t seen, or from code that isn’t here."}</p>
          : f.entry === "name" && <p>No function outside tests is known to call it.</p>}
        {n > 0 && <ul>{f.callers.map((c, i) => <li key={i}><FrameBox frame={c} side={f.side} to={explore(f, c)} {...places} /></li>)}{f.more > 0 && <li>and {count(f.more, "more function")}</li>}</ul>}
      </>}
    </div>
  );
}
