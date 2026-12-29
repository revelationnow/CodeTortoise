import Prose from "../guided/Prose";
import { spell } from "../guided/text";
import type { At } from "./moment";
import type { LineAt } from "./types";

/** The lines that a point rests on, each a way to it in the code beside. */
export function Lines({ lines, onLine }: { lines: LineAt[]; onLine: (at: At) => void }) {
  if (!lines.length) return null;
  return (
    <ul className="sl-lines" aria-label="Where">
      {lines.map((l, i) => <li key={i}><LineLink at={l} onLine={onLine} />{l.says && <> <Prose text={l.says} /></>}</li>)}
    </ul>
  );
}
export function LineLink({ at: l, onLine }: { at: At; onLine: (at: At) => void }) {
  return <button type="button" className="link" title={`${l.path}, line ${l.line}`} onClick={() => onLine({ path: l.path, side: l.side, line: l.line })}>{spell(l.path.split("/").at(-1)!)}:{l.line}</button>;
}
