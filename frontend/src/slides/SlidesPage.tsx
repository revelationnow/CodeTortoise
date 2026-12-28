import { type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { keys as stored, load, save } from "../board/prefs";
import { Usage } from "../components/AiPill";
import Prose from "../guided/Prose";
import { shownLine } from "../guided/anchors";
import { AskContext, TalkProvider, useFresh, useTalk } from "../guided/talk";
import { count, spell } from "../guided/text";
import type { Box } from "../lib/drafts";
import { useAi } from "../lib/ai";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import ReviewMenu from "../workspace/ReviewMenu";
import { shortcutsOn, useShortcutsOn } from "../workspace/shortcuts";
import { CallersContext, useLoadCallers } from "./callers";
import type { Target } from "./Change";
import { usePlaced } from "./CommentsPanel";
import { backOf, nextOf, OTHER, type Spot, stopsOf, topicsOf } from "./order";
import Overview from "./Overview";
import { commentOf, lineAt, mayShow, openIn, spotOf, unsentIn } from "./places";
import SlideView from "./SlideView";
import { talkOf } from "./talked";
import type { SlidesView } from "./types";
import "../scenes/scenes.css";
import "./slides.css";

/** What a review with AI opens on (spec 2026-12-27-issue-then-solution §3): the overview, then a slide for every topic of every batch, each on one
 * screen. `line`: how far a newer explanation is. `asked`: the reader has just asked for this one, so the focus goes to its headline. */
export default function SlidesPage(props: { view: SlidesView; line: ReactNode; asked: boolean }) {
  const callers = useLoadCallers(useWs().data.id, props.view);
  return (
    <TalkProvider of={useMemo(() => talkOf(props.view), [props.view])}>
      <AskContext.Provider value={aboutTopic}><CallersContext.Provider value={callers}><Page {...props} /></CallersContext.Provider></AskContext.Provider>
    </TalkProvider>);
}

/** What a question to the AI on a topic is about. What the panel of the code says of one on a line stands in Change.tsx. */
const aboutTopic = (b: Box) => ({ about: String(b.anchor.text ?? "").split(":")[0].toLowerCase() || "this batch",
  more: <p className="muted small">Everyone in this review sees the question and the answer.</p> });

/** With more tabs than this only the open one has its name; the others are their numbers. */
const MANY = 8;
/** Where a key belongs to what has the focus. */
const typing = (el: Element | null) => !!el?.closest("input, textarea, select, [contenteditable=true], [role=menu], [role=dialog]");

function Page({ view: v, line, asked }: { view: SlidesView; line: ReactNode; asked: boolean }) {
  const ws = useWs(), navigate = useNavigate(), ai = useAi(), { data, addr } = ws, ticks = data.ticks?.batches;
  const spot = addr.place.kind === "guided" ? addr.place.spot : undefined, asksFor = useAsked(v, commentOf(spot)), shows = asksFor?.at;
  const batch = shows ? shows.batch : asksFor || addr.place.kind !== "guided" ? null : addr.place.batch ?? null, placed = usePlaced(v);
  const stops = useMemo(() => stopsOf(v), [v]), many = stops.length > MANY, slide = stops.find((b) => b.n === batch) ?? null, all = slide ? topicsOf(slide) : [];
  const topic = shows ? shows.topic : spot === "solution" ? Math.max(0, all.length - 1) : 0;
  const at: Spot = useMemo(() => (slide ? { batch: slide.n, topic } : { batch: null, topic: 0 }), [slide, topic]);
  const done = useCallback((key: string) => !!ticks?.includes(key), [ticks]);
  const next = nextOf(v, at, done), back = backOf(v, at);
  const link = useCallback((to: Spot) => ws.link(place({ kind: "guided", ...(to.batch === null ? {} : { batch: to.batch, ...(to.topic > 0 ? { spot: "solution" } : {}) }) })), [ws]);
  useFresh();

  const id = slide ? `${slide.key}|${topic}` : null, [read, setRead] = useState<ReadonlySet<string>>(() => {
    const was = load<unknown>(stored.topicsRead(data.id), []);
    return new Set(Array.isArray(was) ? was.filter((x) => typeof x === "string") : []);
  });
  useEffect(() => { if (id) setRead((was) => (was.has(id) ? was : new Set(was).add(id))); }, [id]);
  useEffect(() => { if (read.size) save(stored.topicsRead(data.id), [...read]); }, [read, data.id]);

  const main = useRef<HTMLElement>(null), tabs = useRef<HTMLElement>(null), pressed = useRef<"next" | "back" | "slide" | null>(null), keys = useRef<((key: string) => boolean) | null>(null);
  const goal = useRef(asksFor);
  goal.current = asksFor;
  const toTab = () => {
    const tab = tabs.current!.querySelector<HTMLElement>("[aria-current]");
    if (tab) tabs.current!.scrollLeft = tab.offsetLeft - (tabs.current!.clientWidth - tab.offsetWidth) / 2;
  };
  const go = useCallback((to: Spot | null) => { if (to) navigate(link(to)); }, [navigate, link]);
  useLayoutEffect(() => {                                  // Next stands in another place of the page's tree now: the keyboard stays on it
    const was = pressed.current, now = document.activeElement;
    pressed.current = null;
    if (goal.current) { /* the comment that was asked for has it */ }
    else if (was === "slide") main.current!.querySelector<HTMLElement>(".sl-slide, .sl-overview")?.focus({ preventScroll: true });       // so that Space plays
    else if (was && (!now || now === document.body)) (main.current!.querySelector<HTMLElement>(was === "back" ? ".sl-back" : ".sl-next") ?? main.current!.querySelector<HTMLElement>(".sl-next"))?.focus({ preventScroll: true });
    toTab();
  }, [at]);
  const greets = useRef(asked);
  useEffect(() => {                                        // the new explanation opens on its overview, where the address leads a moment later
    if (!greets.current || at.batch !== null) return;
    greets.current = false;
    main.current!.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true });
  }, [at]);
  const now = useRef({ next, back, go });
  now.current = { next, back, go };
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const el = e.target as Element | null, { next, back, go } = now.current;
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || typing(el)) return;
      if (e.key !== "Escape" && !shortcutsOn()) return;
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); if (!e.repeat) go(e.key === "ArrowRight" ? next.to : back); }
      else if (e.key === " " && el?.closest("button, a, summary, [role=button]")) return;
      else if (e.key === " " && e.repeat) e.preventDefault();
      else if (keys.current?.(e.key)) e.preventDefault();
    };
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  }, []);

  /** On which sides there are more tabs than are in sight. */
  const edges = useCallback(() => {
    const el = tabs.current!, left = el.scrollLeft > 1, right = el.scrollLeft < el.scrollWidth - el.clientWidth - 1;
    el.dataset.more = [left && "left", right && "right"].filter(Boolean).join(" ");
  }, []);
  useEffect(() => {
    const seen = new ResizeObserver(() => { toTab(); edges(); });
    seen.observe(tabs.current!);
    return () => seen.disconnect();
  }, [edges]);
  const bar = useRef<HTMLElement>(null), under = useCallback(() => (bar.current?.getBoundingClientRect().bottom ?? 50) + 6, []), [top, setTop] = useState(56);
  useLayoutEffect(() => { if (ai?.usageOpen) setTop(under()); }, [ai?.usageOpen, under]);
  const named = useShortcutsOn(), says = `${next.first}${next.first.includes(":") ? "," : ":"} ${next.second}`;
  /** Pressed with the keyboard, a control keeps the focus; the mouse leaves it to the slide. */
  const by = (e: React.MouseEvent, what: "next" | "back") => { pressed.current = e.detail === 0 ? what : "slide"; };
  const nav = (
    <div className="sl-nav">
      {slide && <button type="button" className="sl-btn sl-back" aria-label="Back" title={named ? "Back (←)" : "Back"} onClick={(e) => { by(e, "back"); go(back); }}><span aria-hidden>‹</span> Back</button>}
      {stops.length > 0 && (
        <button type="button" className={`sl-next${next.quiet ? " quiet" : ""}`} title={named ? `${says} (→)` : says} onClick={(e) => { by(e, "next"); go(next.to); }}>
          <span><small>{next.first}</small> <b><Prose text={next.second} /></b></span><span aria-hidden>›</span>
        </button>)}
    </div>
  );
  return (
    <main className="sl-page" ref={main}>
      <header className="sl-tabs" ref={bar}>
        <nav aria-label="Batches" className={many ? "many" : undefined} ref={tabs} onScroll={edges}>
          <Link to={link({ batch: null, topic: 0 })} aria-current={slide ? undefined : "page"}>Overview<Mark open={openIn(placed, null)} unsent={unsentIn(placed, null)} /></Link>
          {stops.map((b) => (
            <Link key={b.n} to={link({ batch: b.n, topic: 0 })} title={many ? spell(`${b.short}. ${b.title}`) : spell(b.title)} onClick={(e) => { if (e.detail) pressed.current = "slide"; }} aria-current={b === slide ? "page" : undefined}>
              <i aria-hidden className={done(b.key) ? "ok" : ""}>{done(b.key) ? "✓" : ""}</i>{many && b !== slide ? <>{b.n || "+"}<span className="vh"><Prose text={b.short} /></span></> : <Prose text={b.short} />}{done(b.key) && <span className="vh">reviewed</span>}<Mark open={openIn(placed, b.n)} unsent={unsentIn(placed, b.n)} />
            </Link>
          ))}
        </nav>
        {!data.ready && <span className="muted">{data.detail!.review.status}</span>}
        <ReviewMenu under={under} slides />
        {ai?.usageOpen && ai.view?.llm && <Usage top={top} log={ai.view.is_owner} onClose={() => ai.setUsageOpen(false)} />}
      </header>
      {line}
      <p className="vh" role="status">{slide ? `${slide.n === OTHER ? "" : `Batch ${slide.n} of ${v.batches.length}, `}${slide.short}${all[topic] ? `. ${all[topic].name}: ${all[topic].title}` : ""}` : "Overview"}</p>
      {asksFor === undefined ? <p className="muted sl-wait" role="status">Loading…</p> : slide ? <SlideView key={slide.key || slide.n} slide={slide} topic={topic} read={(i) => read.has(`${slide.key}|${i}`)} onTopic={(i, byMouse) => { if (i === topic) return; if (byMouse) pressed.current = "slide"; go({ batch: slide.n, topic: i }); }} nav={nav} keys={keys} to={asksFor} />
        : <Overview view={v} done={done} to={(n) => link({ batch: n, topic: 0 })} nav={nav} placed={placed} comments={spot === "comments" || !!asksFor?.id} comment={asksFor?.id ?? null}
            lost={asksFor && !asksFor.id ? "There is no such comment in this review." : batch !== null ? `There is no batch ${batch} here.` : ""} />}
    </main>
  );
}

/** How much is open in a batch, and that something of the reader's own wasn't sent. */
function Mark({ open, unsent }: { open: number; unsent: number }) {
  const says = [open && count(open, "open comment"), unsent && `${count(unsent, "comment")} not sent`].filter(Boolean).join(", ");
  return says ? <span className={`sl-mark${unsent ? " unsent" : ""}`} title={says}><span aria-hidden>{open || "✎"}</span><span className="vh">{says}</span></span> : null;
}

/** The comment that an address names, and where it stands. null: it names none; undefined: that isn't known yet; `id` 0: the review
 * has no such comment. It stays where it was found: what becomes of it takes nobody away from what they read. */
function useAsked(v: SlidesView, id: number | null): (Target & { at: Spot | null }) | null | undefined {
  const { comments, commentsLoaded } = useWs().data, { index, pending } = useTalk();
  const [found, setFound] = useState<{ of: number; target: Target & { at: Spot | null } } | null>(null);
  if (id === null) { if (found) setFound(null); return null; }
  if (found?.of === id) return found.target;
  if (!commentsLoaded || pending) return undefined;
  const c = comments.find((x) => x.id === id), top = c && comments.find((x) => x.id === (c.parent_id ?? c.id)), root = top && mayShow(top, v.role) ? top : undefined;
  const at = root ? spotOf(root.anchor_kind, root.anchor, v, index) : null;
  const target = { id: root?.id ?? 0, at, line: at && root!.anchor_kind === "line" ? lineAt(shownLine(root!.anchor, v.files, index)) : null };
  setFound({ of: id, target });
  return target;
}
