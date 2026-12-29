import { type ReactNode, type RefObject, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import Prose from "../guided/Prose";
import { DraftsContext } from "../lib/drafts";
import Press from "../lib/Press";
import { useMenu } from "../lib/useMenu";
import { notSent, wishKey } from "./places";
import { hasFocus } from "./PointCard";
import { type Do, isOff, MOST_WISH, nameOf } from "./scenes";
import type { Own } from "./useScenes";
import Words from "./Words";

/** Who has the keys after the creator pressed something of the line that may be gone then: the line, where they were pressed, else the slide,
 * whose Space plays; null: nothing was pressed. */
export type Acted = "line" | "slide" | null;

/** What the creator reads of an animation, and what they can do with it. It has one place and one height, whatever it says: what they press
 * stands still, and so does all around it. `bar`: in the row of the controls, where there is no animation; `said`: what the moment tells that is
 * on the screen, which they read while they write; `acted`: outlasts this line, for another one may take its place. */
export default function SceneLine({ own, bar = false, said = "", acted }: { own: Own; bar?: boolean; said?: string; acted: RefObject<Acted> }) {
  const drafts = useContext(DraftsContext), draft = wishKey(own.at), can = own.menu.includes("wish") && !own.off, begun = !!drafts?.text(draft)?.trim();
  const [open, setOpen] = useState<boolean | null>(null), [pressed, setPressed] = useState(false), box = useRef<HTMLDivElement>(null);
  if (open === null && can && begun && !bar) setOpen(true);          // what they began to write stands open again, once it is known that they can send it
  useEffect(() => {                                        // the button that was pressed may be gone, and the keyboard's place with it
    if (!acted.current || own.busy || !box.current!.checkVisibility()) return;
    const find = (what: string) => box.current!.querySelector<HTMLElement>(`${what}:not(:disabled)`);
    const next = acted.current === "line" && (find(".sl-others > button") ?? find(".sl-acts button"));       // not "Use this", which a second press would do
    acted.current = null;
    if (!hasFocus()) (next || box.current!.closest<HTMLElement>(".sl-slide"))?.focus({ preventScroll: true });
  });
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
      <Said own={own} bar={bar} unsent={begun ? notSent([{ noun: "wish" }]) : ""} />
      {own.first.length + own.menu.length > 0 && <div className="sl-acts">{own.first.map(button)}{own.menu.length > 0 && <Rare own={own} onAct={act} />}</div>}
    </div>
  );
}

/** What the line says. Where there is more to it than its room shows, a press shows all of it over what stands beside it. */
function Said({ own, bar, unsent }: { own: Own; bar: boolean; unsent: string }) {
  const text = useRef<HTMLSpanElement>(null), [cut, setCut] = useState(false), [open, setOpen] = useState(""), whole = open !== "" && open === own.full;
  useLayoutEffect(() => {
    const el = text.current!, look = () => setCut(el.scrollHeight > el.clientHeight + 1);
    look();
    const seen = new ResizeObserver(look);
    seen.observe(el);
    return () => seen.disconnect();
  }, [own.text, cut]);
  useEffect(() => {
    if (!whole) return;
    const away = (e: Event) => { if (!(e.target as Element).closest?.(".sl-cut, .sl-whole")) setOpen(""); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); setOpen(""); } };
    window.addEventListener("pointerdown", away, true);
    window.addEventListener("focusin", away, true);
    window.addEventListener("keydown", escape, true);
    return () => { window.removeEventListener("pointerdown", away, true); window.removeEventListener("focusin", away, true); window.removeEventListener("keydown", escape, true); };
  }, [whole]);
  const says = <span ref={text}>{own.lives && <i className="sl-lives" aria-hidden />}{unsent && <span className="sl-mark unsent" title={unsent}><span aria-hidden>✎</span><span className="vh">{unsent}. </span></span>}<Prose text={own.text} /></span>;
  return (
    <>
      <p role="status" className={bar ? "sl-none" : undefined}>
        {cut || own.full !== own.text ? <button type="button" className="sl-cut" title={own.full} aria-expanded={whole} onClick={() => setOpen(whole ? "" : own.full)}>{says}</button> : says}
      </p>
      {whole && <div className="sl-whole" role="note"><Prose text={own.full} /></div>}
    </>
  );
}

/** What is rarely wanted of an animation. */
function Rare({ own, onAct }: { own: Own; onAct: (what: Do, byKeys: boolean) => void }) {
  const [open, setOpen] = useState(false), { button, menu } = useMenu<HTMLUListElement>(open, () => setOpen(false)), name = "More for this animation";
  return (
    <span className="sl-others">
      <button ref={button} type="button" className="sl-btn" aria-label={name} title={name} aria-haspopup="menu" aria-expanded={open} disabled={own.busy} onClick={() => setOpen(!open)}>⋯</button>
      {open && (
        <ul ref={menu} className="rm-menu" role="menu" aria-label={name}>
          {own.menu.map((x) => <li key={x} role="none"><button type="button" role="menuitem" disabled={isOff(own, x)} onClick={(e) => { setOpen(false); onAct(x, e.detail === 0); }}>{nameOf(own, x)}</button></li>)}
          {own.off && <li role="none" className="sl-off">{own.off}</li>}
        </ul>)}
    </span>
  );
}
