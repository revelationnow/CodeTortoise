import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { type Seek, useWanted } from "./talk";

/** A row that opens. What it holds is drawn when it is first opened, and stays from then on, so that a large review is quick and
 * a row that is shut again loses nothing. `has`: whether it holds something looked for, which opens it; `level`: when it is asked. */
export default function Fold({ summary, children, className = "", open = false, has, level }:
  { summary: ReactNode; children: ReactNode; className?: string; open?: boolean; has?: (s: Seek) => boolean; level?: number }) {
  const [drawn, setDrawn] = useState(open), [start] = useState(open), box = useRef<HTMLDetailsElement>(null);
  const wanted = useWanted(has, level);
  if (wanted && !drawn) setDrawn(true);                    // drawn at once: what is looked for may be in a row of its own in it
  useLayoutEffect(() => { if (wanted) box.current!.open = true; }, [wanted]);
  return (
    <details ref={box} className={`gd-fold ${className}`} open={start} onToggle={(e) => { if (e.currentTarget.open) setDrawn(true); }}>
      <summary>{summary}</summary>
      {drawn && children}
    </details>
  );
}
