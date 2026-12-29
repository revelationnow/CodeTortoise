import { type ReactNode, useContext, useEffect, useRef, useState } from "react";
import Prose from "../guided/Prose";
import { DraftsContext } from "../lib/drafts";
import Press from "../lib/Press";
import { useMenu } from "../lib/useMenu";
import { hasFocus } from "./PointCard";
import { type Do, isOff, MOST_WISH, NAMES } from "./scenes";
import type { Own } from "./useScenes";
import Words from "./Words";

/** What the creator reads of an animation, and what they can do with it. It has one place and one height, whatever it says: what they press
 * stands still, and so does all around it. `bar`: in the row of the controls, where there is no animation. */
export default function SceneLine({ own, bar = false }: { own: Own; bar?: boolean }) {
  const drafts = useContext(DraftsContext), draft = `wish:${own.at.slide}:${own.at.point}`, can = own.menu.includes("wish") && !own.off;
  const [writes, setWrites] = useState(() => can && !!drafts?.text(draft)?.trim()), [pressed, setPressed] = useState(false), box = useRef<HTMLDivElement>(null), acted = useRef(false);
  useEffect(() => {                                        // the button that was pressed is gone: the keys are the slide's again
    if (!acted.current || own.busy) return;
    acted.current = false;
    if (!hasFocus()) box.current?.closest<HTMLElement>(".sl-slide")?.focus({ preventScroll: true });
  });
  const act = (what: Do) => {
    if (what === "wish") { setPressed(true); setWrites(true); return; }
    acted.current = true;
    void own.run(what);
  };
  if (writes && own.key && !bar)                           // whatever comes meanwhile, nobody loses the box they write in
    return (
      <div className="sl-own writes" ref={box}>
        <Words draft={draft} label="What should it show instead?" hint="It is drawn again. This one stays until the new one is there." send="Draw it again" most={MOST_WISH} focus={pressed} post={own.ask}
          onDone={(sent) => { if (!sent) drafts?.drop(draft); acted.current = true; setWrites(false); }} />
      </div>);
  const button = (what: Do): ReactNode => (
    <Press key={what} what={`${what} ${own.text}`} className={`sl-btn${what === "use" || what === "show" ? " first" : ""}`} disabled={own.busy || isOff(own, what)} onClick={() => act(what)}>{NAMES[what]}</Press>);
  const off = own.first.some((x) => isOff(own, x)) && own.off;
  return (
    <div className={`sl-own${bar ? " alone" : ""}`} ref={box}>
      <p role="status" className={bar ? "sl-none" : undefined} title={own.text}><Prose text={own.text} />{off && <small>{off}</small>}</p>
      {own.first.length + own.menu.length > 0 && <div className="sl-acts">{own.first.map(button)}{own.menu.length > 0 && <Rare own={own} onAct={act} />}</div>}
    </div>
  );
}

/** What is rarely wanted of an animation. */
function Rare({ own, onAct }: { own: Own; onAct: (what: Do) => void }) {
  const [open, setOpen] = useState(false), { button, menu } = useMenu<HTMLUListElement>(open, () => setOpen(false)), name = "More for this animation";
  return (
    <span className="sl-others">
      <button ref={button} type="button" className="sl-btn" aria-label={name} title={name} aria-haspopup="menu" aria-expanded={open} disabled={own.busy} onClick={() => setOpen(!open)}>⋯</button>
      {open && (
        <ul ref={menu} className="rm-menu" role="menu" aria-label={name}>
          {own.menu.map((x) => <li key={x} role="none"><button type="button" role="menuitem" disabled={isOff(own, x)} onClick={() => { setOpen(false); onAct(x); }}>{NAMES[x]}</button></li>)}
          {own.off && <li role="none" className="sl-off">{own.off}</li>}
        </ul>)}
    </span>
  );
}
