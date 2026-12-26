import { type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import AiPill, { Usage } from "../components/AiPill";
import { useAi } from "../lib/ai";
import { at } from "../workspace/address";
import { useWs } from "../workspace/context";
import ReviewMenu from "../workspace/ReviewMenu";
import Chapter from "./Chapter";
import { spotId } from "./links";
import Opening from "./Opening";
import Rest from "./Rest";
import type { ReadView } from "./types";

/** A review explained (spec 2026-12-24-guided-read §5): the opening, then a chapter for each batch. `line`: how far a newer one is.
 * `asked`: the reader has just asked for this read, so the focus goes to its headline. */
export default function GuidedPage({ view, line, asked }: { view: ReadView; line: ReactNode; asked: boolean }) {
  const ws = useWs(), { place } = ws.addr, batch = place.kind === "guided" ? place.batch ?? null : null;
  const spot = place.kind === "guided" ? place.spot : undefined, there = batch === null || view.chapters.some((c) => c.n === batch);
  const main = useRef<HTMLElement>(null), key = useLocation().key, was = useRef<number | null>(null);
  useEffect(() => { if (asked) main.current?.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true }); }, [asked]);
  useEffect(() => {                                        // a batch's address goes to it, also when it is picked again
    const el = spot && document.getElementById(spotId(batch!, spot)), title = document.getElementById(`batch-${batch}-title`);
    if (el) {                                              // a place or a question, in the middle of what is around it
      el.scrollIntoView({ block: "center" });
      (el.querySelector<HTMLElement>("h4[tabindex]") ?? el).focus({ preventScroll: true });
    } else if (batch !== null) {
      title?.scrollIntoView({ block: "start" });
      title?.focus({ preventScroll: true });
    } else if (was.current !== null) main.current?.scrollTo(0, 0);
    was.current = batch;
  }, [batch, spot, key]);
  return (
    <main className="gd-page" ref={main}>
      <Bar />
      {line}
      <div className="gd">
        {!there && <p className="gd-none" role="status">There is no batch {batch} here.</p>}
        <Opening view={view} />
        {view.chapters.map((c) => <Chapter key={c.key} ch={c} />)}
        <Rest view={view} />
      </div>
    </main>
  );
}

/** The review's name, the ways to its changes (on a phone the menu has it) and to Explore and the review's menu. */
function Bar() {
  const ws = useWs(), ai = useAi(), { review, workspace } = ws.data.detail!;
  const box = useRef<HTMLElement>(null), [top, setTop] = useState(56);
  const under = useCallback(() => (box.current?.getBoundingClientRect().bottom ?? 50) + 6, []);
  useLayoutEffect(() => { if (ai?.usageOpen) setTop(under()); }, [ai?.usageOpen, under]);
  return (
    <header className="gd-bar" ref={box}>
      <span className="name" title={review.title}>{review.title}</span>
      <span className="where" title={`Workspace ${workspace.name} on ${workspace.server}`}>{workspace.name}</span>
      <Link className="wide" to={ws.link(at({ kind: "guided", changes: true }))}>Changes</Link>
      <Link to={ws.whole}>Explore all code</Link>
      {ws.data.ready ? <AiPill /> : <span className="bd-pill ghost">{review.status}</span>}
      <ReviewMenu under={under} explore={false} />
      {ai?.usageOpen && ai.view?.llm && <Usage top={top} onClose={() => ai.setUsageOpen(false)} />}
    </header>
  );
}
