import { type KeyboardEvent, type PointerEvent, useLayoutEffect, useRef, useState } from "react";
import { keys, load, save } from "../board/prefs";
import { spell } from "../guided/text";
import type { At } from "./moment";
import type { Stack } from "./types";

const SOURCES = /\.(c|cc|cpp|cxx|c\+\+|h|hh|hpp|hxx|inl|inc|m|mm)$/i;
const LOW = 46, KEY = 16;
/** What the code above it keeps at the least. */
const CODE = 190;
const base = (path: string) => path.split("/").at(-1)!;

/** How the line that is lit was reached, the first caller first, in a split under the code. `here`: that line; `ran`: something has run by now.
 * `canShow`: whether the code above has a line; `onPick` goes to it. */
export default function CallStack({ stack, here, before, ran, canShow, onPick }:
  { stack: Stack | null; here: At | null; before: boolean; ran: boolean; canShow: (at: At) => boolean; onPick: (at: At) => void }) {
  const [high, setHigh] = useState<number | null>(() => { const v = load<unknown>(keys.stackH, null); return typeof v === "number" && v >= LOW && v < 4000 ? v : null; });
  const box = useRef<HTMLElement>(null), bar = useRef<HTMLDivElement>(null);
  const most = () => Math.max(LOW, box.current!.parentElement!.offsetHeight - CODE);
  const now = () => box.current!.offsetHeight;
  const to = (h: number) => { const v = Math.round(Math.max(LOW, Math.min(most(), h))); setHigh(v); return v; };
  useLayoutEffect(() => {                                  // what a screen reader hears of the split
    bar.current!.setAttribute("aria-valuemax", String(most()));
    bar.current!.setAttribute("aria-valuenow", String(now()));
  });
  useLayoutEffect(() => { box.current!.scrollTop = box.current!.scrollHeight; }, [stack]);      // where it is now stays in sight; its callers are above
  const drag = (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const el = e.currentTarget, y = e.clientY, was = now();
    let v = was;
    el.setPointerCapture(e.pointerId);
    const move = (ev: globalThis.PointerEvent) => { v = to(was + y - ev.clientY); };
    const up = () => { el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up); save(keys.stackH, v); };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
  };
  const press = (e: KeyboardEvent) => {
    const by = { ArrowUp: KEY, ArrowDown: -KEY }[e.key];
    if (!by) return;
    e.preventDefault();
    save(keys.stackH, to(now() + by));
  };
  const title = `Call stack${before ? ", before" : ""}`, side = before ? "before" as const : "after" as const;
  return (
    <>
      <div className="sl-split" ref={bar} role="separator" aria-orientation="horizontal" aria-label="Height of the call stack" aria-valuemin={LOW} tabIndex={0}
           title="Drag to resize" onPointerDown={drag} onKeyDown={press} />
      <section className="sl-stack" ref={box} aria-label={title} style={high === null ? undefined : { height: high }}>
        <h3>{title}</h3>
        {stack ? (
          <ol>
            {stack.goes_on && <li title="The search for callers stopped here">…</li>}
            {stack.frames.map((f, i) => {
              const last = i === stack.frames.length - 1, line = last && here ? here.line : f.line, at = f.path && line !== null ? { path: f.path, side, line } : null;
              const name = f.name || "outside functions", words = <><b>{spell(name)}</b>{f.path && <small>{spell(base(f.path))}{line !== null && `:${line}`}</small>}</>;
              const cls = `sl-frame${last ? " here" : ""}${f.name && f.path ? "" : " out"}`, hover = at ? `${f.path}, line ${line}` : f.path || undefined;
              return (
                <li key={i} aria-current={last ? "true" : undefined}>
                  {(i > 0 || stack.goes_on) && <i aria-hidden>→</i>}
                  {at && canShow(at) ? <button type="button" className={cls} title={hover} onClick={() => onPick(at)}>{words}</button>
                    : <span className={cls} title={hover}>{words}</span>}
                </li>
              );
            })}
            {stack.included_by && <li className="sl-also">a header, as {spell(base(stack.included_by))} includes it</li>}
          </ol>
        ) : <p>{!here ? (ran ? "No line of the code runs now." : "No line runs yet.") : SOURCES.test(here.path) ? "Call path not known" : "Build file, no calls"}</p>}
      </section>
    </>
  );
}
