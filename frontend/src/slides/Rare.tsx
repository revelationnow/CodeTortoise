import { useState } from "react";
import { useMenu } from "../lib/useMenu";

/** What is rarely wanted, behind a ⋯. `off`: why those that are off can't be pressed. */
export function Rare<What extends string>({ name, items, off, busy, onAct }: { name: string; items: { what: What; name: string; off: boolean }[]; off: string; busy: boolean; onAct: (what: What, byKeys: boolean) => void }) {
  const [open, setOpen] = useState(false), { button, menu } = useMenu<HTMLUListElement>(open, () => setOpen(false));
  return (
    <span className="sl-others">
      <button ref={button} type="button" className="sl-btn" aria-label={name} title={name} aria-haspopup="menu" aria-expanded={open} disabled={busy} onClick={() => setOpen(!open)}>⋯</button>
      {open && (
        <ul ref={menu} className="rm-menu" role="menu" aria-label={name}>
          {items.map((x) => <li key={x.what} role="none"><button type="button" role="menuitem" disabled={x.off} onClick={(e) => { setOpen(false); onAct(x.what, e.detail === 0); }}>{x.name}</button></li>)}
          {off && <li role="none" className="sl-off">{off}</li>}
        </ul>)}
    </span>
  );
}
