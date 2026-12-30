import { type ReactNode, type RefObject, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import Prose from "../guided/Prose";
import { DraftsContext } from "../lib/drafts";
import Press from "../lib/Press";
import { onRead, useAway } from "../lib/useAway";
import { notSent, wishKey } from "./places";
import { hasFocus } from "./PointCard";
import { Rare } from "./Rare";
import { type Do, isOff, MOST_WISH, nameOf } from "./scenes";
import type { Own } from "./useScenes";
import Words from "./Words";

/** Who has the keys after the creator pressed something of the line that may be gone then: the line, where they were pressed, else the slide,
 * whose Space plays; null: nothing was pressed. */
export type Acted = "line" | "slide" | null;

/** The button that was pressed may be gone, and the keyboard's place with it: then the first of `finds` in `box` that there is gets it, else the slide. */
export function useActed(box: RefObject<HTMLElement | null>, acted: RefObject<Acted>, busy: boolean, finds: string[]) {
  useEffect(() => {
    if (!acted.current || busy || !box.current!.checkVisibility() || box.current!.querySelector(".sl-words")) return;                // a form that is over is still there
    const next = acted.current === "line" && finds.map((x) => box.current!.querySelector<HTMLElement>(`${x}:not(:disabled)`)).find((el) => el);
    acted.current = null;
    if (!hasFocus()) (next || box.current!.closest<HTMLElement>(".sl-slide"))?.focus({ preventScroll: true });
  });
}

/** What the creator reads of an animation, and what they can do with it. It has one place and one height, whatever it says: what they press
 * stands still, and so does all around it. `bar`: in the row of the controls, where there is no animation; `said`: what the moment tells that is
 * on the screen, which they read while they write; `acted`: outlasts this line, for another one may take its place. */
export default function SceneLine({ own, bar = false, said = "", acted }: { own: Own; bar?: boolean; said?: string; acted: RefObject<Acted> }) {
  const drafts = useContext(DraftsContext), draft = wishKey(own.at), can = own.menu.includes("wish") && !own.off, begun = !!drafts?.text(draft)?.trim();
  const [open, setOpen] = useState<boolean | null>(null), [pressed, setPressed] = useState(false), box = useRef<HTMLDivElement>(null);
  if (open === null && can && begun && !bar) setOpen(true);          // what they began to write stands open again, once it is known that they can send it
  useActed(box, acted, own.busy, [".sl-others > button", ".sl-acts button"]);               // not "Use this", which a second press would do
  const act = (what: Do, byKeys: boolean) => {
    if (what === "wish") { setPressed(true); setOpen(true); return; }
    acted.current = byKeys && what !== "show" ? "line" : "slide";                      // a new one is looked at first
    void own.run(what);
  };
  if (open && own.key && !bar)                             // whatever comes meanwhile, nobody loses the box they write in
    return (
      <div className="sl-own writes" ref={box}>
        {said && <p className="sl-now" tabIndex={-1}><Prose text={said} /></p>}
        <Words draft={draft} label="What should it show instead?" hint="This one stays until you show the new one." start={own.asked} send="Draw it again" most={MOST_WISH} focus={pressed} post={own.ask}
          onDone={(sent, byKeys) => { if (!sent) drafts?.drop(draft); acted.current = byKeys ? "line" : "slide"; setOpen(false); }} />
      </div>);
  const button = (what: Do): ReactNode => (
    <Press key={what} what={`${what} ${own.text}`} className={`sl-btn${what === "use" || what === "show" || what === "update" ? " first" : ""}`} disabled={own.busy || isOff(own, what)} onClick={(e) => act(what, e.detail === 0)}>{nameOf(own, what)}</Press>);
  return (
    <div className={`sl-own${bar ? " alone" : ""}`} ref={box}>
      <Said text={own.text} full={own.full} lives={own.lives} bar={bar} unsent={begun ? notSent([{ noun: "wish" }]) : ""} />
      {own.first.length + own.menu.length > 0 && <div className="sl-acts">{own.first.map(button)}{own.menu.length > 0 && <Rare name="More for this animation" items={own.menu.map((x) => ({ what: x, name: nameOf(own, x), off: isOff(own, x) }))} off={own.off} busy={own.busy} onAct={act} />}</div>}
    </div>
  );
}

/** What the line says. Where there is more to it than its room shows, a press shows all of it over what stands beside it. */
export function Said({ text: says, full, lives, bar = false, unsent }: { text: string; full: string; lives: boolean; bar?: boolean; unsent: string }) {
  const text = useRef<HTMLSpanElement>(null), [cut, setCut] = useState(false), [open, setOpen] = useState(""), whole = open !== "" && open === full;
  useLayoutEffect(() => {
    const el = text.current!, look = () => setCut(el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1);
    look();
    const seen = new ResizeObserver(look);
    seen.observe(el);
    return () => seen.disconnect();
  }, [says, cut]);
  useAway(whole, () => setOpen(""), ".sl-cut, .sl-whole");
  const line = <span ref={text}>{lives && <i className="sl-lives" aria-hidden />}{unsent && <span className="sl-mark unsent" title={unsent}><span aria-hidden>✎</span><span className="vh">{unsent}. </span></span>}<Prose text={says} /></span>;
  return (
    <>
      <p role="status" className={bar ? "sl-none" : undefined}>
        {cut || full !== says ? <button type="button" className="sl-cut" title={full} aria-expanded={whole} onClick={() => setOpen(whole ? "" : full)}>{line}</button> : line}
      </p>
      {whole && <div className="sl-whole" role="note" onClick={onRead(() => setOpen(""))}><Prose text={full} /></div>}
    </>
  );
}
