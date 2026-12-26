import { type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import AiPill, { Usage } from "../components/AiPill";
import { useAi } from "../lib/ai";
import { at } from "../workspace/address";
import { useWs } from "../workspace/context";
import ReviewMenu from "../workspace/ReviewMenu";
import Chapter from "./Chapter";
import { placeOf, shownLine } from "./anchors";
import End from "./End";
import { spotId } from "./links";
import Opening from "./Opening";
import Rest from "./Rest";
import { seen, show, TalkProvider, useFresh, useTalk } from "./talk";
import { count } from "./text";
import type { ReadView } from "./types";

/** A review explained (spec 2026-12-24-guided-read §5): the opening, then a chapter for each batch. `line`: how far a newer one is.
 * `asked`: the reader has just asked for this read, so the focus goes to its headline. */
export default function GuidedPage(props: { view: ReadView; line: ReactNode; asked: boolean }) {
  return <TalkProvider view={props.view}><Page {...props} /></TalkProvider>;
}

function Page({ view, line, asked }: { view: ReadView; line: ReactNode; asked: boolean }) {
  const ws = useWs(), { place } = ws.addr, batch = place.kind === "guided" ? place.batch ?? null : null;
  const spot = place.kind === "guided" ? place.spot : undefined, there = batch === null || view.chapters.some((c) => c.n === batch);
  const main = useRef<HTMLElement>(null), key = useLocation().key, was = useRef<number | null>(null);
  useEffect(() => { if (asked) main.current?.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true }); }, [asked]);
  const { go, index } = useTalk(), { comments, commentsLoaded } = ws.data;
  const now = useRef({ comments, index });
  now.current = { comments, index };
  const waits = !!spot?.startsWith("comment-") && !commentsLoaded;
  useEffect(() => {                                        // a batch's address goes to it, also when it is picked again
    if (waits) return;
    const title = document.getElementById(`batch-${batch}-title`);
    const toBatch = () => {
      if (batch !== null) {
        title?.scrollIntoView({ block: "start" });
        title?.focus({ preventScroll: true });
      } else if (was.current !== null) main.current?.scrollTo(0, 0);
    };
    if (!spot) toBatch();
    else if (spot.startsWith("comment-")) {                // what a person said, wherever it stands
      const id = spot.slice(8), c = now.current.comments.find((x) => String(x.id) === id && x.parent_id === null);
      const n = c ? placeOf(c, view, now.current.index)?.n ?? null : batch;      // the address may be from an older read, with other batches
      go({ row: (c?.anchor_kind === "line" && shownLine(c.anchor, view.files, now.current.index)) || undefined,
           text: c?.anchor_kind === "batch" ? String(c.anchor.text) : undefined, n,
           find: () => seen(`[data-comment="${id}"]`, n), then: show, lost: toBatch });
    } else                                                 // a place, a question or a row, in the middle of what is around it
      go({ id: spot, n: batch, lost: toBatch, find: () => seen(`#${spotId(batch ?? 0, spot)}`, batch),
           then: (el) => { el.scrollIntoView({ block: "center" }); (el.querySelector<HTMLElement>("h4[tabindex]") ?? el).focus({ preventScroll: true }); } });
    was.current = batch;
  }, [batch, spot, key, waits, go, view]);
  useFresh();
  return (
    <main className="gd-page" ref={main}>
      <Bar view={view} />
      {line}
      <div className="gd" id="gd">
        {!there && <p className="gd-none" role="status">There is no batch {batch} here.</p>}
        <Opening view={view} />
        {view.chapters.map((c) => <Chapter key={c.key} ch={c} />)}
        <Rest view={view} />
        <End view={view} />
      </div>
    </main>
  );
}

/** The review's name, the ways to its changes (on a phone the menu has it) and to Explore and the review's menu. */
function Bar({ view }: { view: ReadView }) {
  const batches = useWs().data.ticks?.batches;
  const ws = useWs(), ai = useAi(), { review, workspace } = ws.data.detail!;
  const box = useRef<HTMLElement>(null), [top, setTop] = useState(56);
  const under = useCallback(() => (box.current?.getBoundingClientRect().bottom ?? 50) + 6, []);
  useLayoutEffect(() => { if (ai?.usageOpen) setTop(under()); }, [ai?.usageOpen, under]);
  useLayoutEffect(() => {                                  // it stays in sight: what is scrolled to goes below it
    const bar = box.current!, tell = () => bar.parentElement!.style.setProperty("--gd-bar", `${bar.offsetHeight}px`);
    const seen = new ResizeObserver(tell);
    tell();
    seen.observe(bar);
    return () => seen.disconnect();
  }, []);
  return (
    <header className="gd-bar" ref={box}>
      <span className="name" title={review.title}>{review.title}</span>
      <span className="where" title={`Workspace ${workspace.name} on ${workspace.server}`}>{workspace.name}</span>
      {batches && <span className="read">{view.chapters.filter((c) => batches.includes(c.key)).length} of {count(view.chapters.length, "batch")} read</span>}
      <Link className="wide" to={ws.link(at({ kind: "guided", changes: true }))}>Changes</Link>
      <Link to={ws.whole}>Explore all code</Link>
      {ws.data.ready ? <AiPill /> : <span className="bd-pill ghost">{review.status}</span>}
      <ReviewMenu under={under} explore={false} />
      {ai?.usageOpen && ai.view?.llm && <Usage top={top} onClose={() => ai.setUsageOpen(false)} />}
    </header>
  );
}
