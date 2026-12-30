import { type ReactNode, type RefObject, useContext, useRef, useState } from "react";
import { DraftsContext } from "../lib/drafts";
import Press from "../lib/Press";
import { notSent, textWishKey } from "./places";
import { Rare } from "./Rare";
import { type Acted, Said, useActed } from "./SceneLine";
import { MOST_WISH } from "./scenes";
import { TEXT_NAMES, type TextDo } from "./texts";
import type { OwnText } from "./useScenes";
import Words from "./Words";

/** The buttons under a text of a batch, with what its creator can do with the text, and what they read of it. `onEdit`: they correct it by hand, in its own place; `acted`: outlasts
 * this line, which isn't there meanwhile. `children`: the buttons that everybody
 * has; `names`: who said that it looks good, last, so that nothing the creator presses moves when somebody does. From the moment they ask, the line keeps its height
 * and the ⋯ its place, so nothing under them moves when the new text comes. It stands there from the start, off until it is known what it holds. */
export default function TextLine({ own, names, children, acted, onEdit }: { acted: RefObject<Acted>; onEdit: () => void; own: OwnText; names: ReactNode; children: ReactNode }) {
  const drafts = useContext(DraftsContext), draft = textWishKey(own.at), can = own.menu.includes("again") && !own.off, begun = !!drafts?.text(draft)?.trim();
  const [open, setOpen] = useState<boolean | null>(null), [pressed, setPressed] = useState(false), box = useRef<HTMLDivElement>(null);
  if (open === null && can && begun) setOpen(true);        // what they began to write stands open again, once it is known that they can send it
  useActed(box, acted, own.busy, [".sl-others > button"]);                                 // not "Show it", which a second press would do
  const act = (what: TextDo, byKeys: boolean) => {
    if (what === "edit") { onEdit(); return; }
    if (what === "again") { setPressed(true); setOpen(true); return; }
    acted.current = byKeys && what !== "show" ? "line" : "slide";                      // a new one is read first
    void own.run(what);
  };
  if (open)
    return (
      <div className="sl-owntext" ref={box}>
        <Words draft={draft} label="What is wrong with this text?" hint="One sentence. This text stays until you show the new one." start={own.asked} send="Write it again" most={MOST_WISH} focus={pressed} post={own.ask}
          onDone={(sent, byKeys) => { if (!sent) drafts?.drop(draft); acted.current = byKeys ? "line" : "slide"; setOpen(false); }} />
      </div>);
  const text = own.text || (begun ? own.off : "");
  return (
    <div className="sl-owntext" ref={box}>
      <div className="sl-acts">{children}{(own.menu.length > 0 || own.lives || own.comes) && <Rare name="More for this text" items={own.menu.map((x) => ({ what: x, name: TEXT_NAMES[x], off: own.off !== "" && x === "again" }))} off={own.off} busy={own.busy || !own.menu.length} onAct={act} />}</div>
      {(text || begun) && (
        <div className="sl-anew">
          <Said text={text} full={own.text ? own.full : text} lives={own.lives} unsent={begun ? notSent([{ noun: "wish" }]) : ""} />
          {own.first.map((x) => <Press key={x} what={`${x} ${own.text}`} className="sl-btn first" disabled={own.busy} onClick={(e) => act(x, e.detail === 0)}>{TEXT_NAMES[x]}</Press>)}
        </div>)}
      {names}
    </div>
  );
}
