import { type ReactNode, useState } from "react";

/** A row that opens. What it holds is drawn when it is first opened, and stays from then on, so that a large review is quick and
 * a row that is shut again loses nothing. */
export default function Fold({ summary, children, className = "", open = false }:
  { summary: ReactNode; children: ReactNode; className?: string; open?: boolean }) {
  const [drawn, setDrawn] = useState(open), [start] = useState(open);
  return (
    <details className={`gd-fold ${className}`} open={start} onToggle={(e) => { if (e.currentTarget.open) setDrawn(true); }}>
      <summary>{summary}</summary>
      {drawn && children}
    </details>
  );
}
