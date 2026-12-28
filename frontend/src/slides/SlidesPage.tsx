import { type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { keys as stored, load, save } from "../board/prefs";
import { Usage } from "../components/AiPill";
import Prose from "../guided/Prose";
import { AskContext, TalkProvider, useFresh } from "../guided/talk";
import type { Box } from "../lib/drafts";
import { useAi } from "../lib/ai";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import ReviewMenu from "../workspace/ReviewMenu";
import { shortcutsOn, useShortcutsOn } from "../workspace/shortcuts";
import { CallersContext, useLoadCallers } from "./callers";
import { backOf, nextOf, type Spot, topicsOf } from "./order";
import Overview from "./Overview";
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

/** Where a key belongs to what has the focus. */
const typing = (el: Element | null) => !!el?.closest("input, textarea, select, [contenteditable=true], [role=menu], [role=dialog]");

function Page({ view: v, line, asked }: { view: SlidesView; line: ReactNode; asked: boolean }) {
  const ws = useWs(), navigate = useNavigate(), ai = useAi(), { data, addr } = ws, ticks = data.ticks?.batches;
  const batch = addr.place.kind === "guided" ? addr.place.batch ?? null : null, spot = addr.place.kind === "guided" ? addr.place.spot : undefined;
  const slide = v.batches.find((b) => b.n === batch) ?? null, all = slide ? topicsOf(slide) : [];
  const topic = spot === "solution" ? Math.max(0, all.length - 1) : 0;
  const at: Spot = useMemo(() => (slide ? { batch: slide.n, topic } : { batch: null, topic: 0 }), [slide, topic]);
  const done = useCallback((key: string) => !!ticks?.includes(key), [ticks]);
  const next = nextOf(v, at, done), back = backOf(v, at);
  const link = useCallback((to: Spot) => ws.link(place({ kind: "guided", ...(to.batch === null ? {} : { batch: to.batch, ...(to.topic > 0 ? { spot: "solution" } : {}) }) })), [ws]);
  useFresh(false);

  const id = slide ? `${slide.key}|${topic}` : null, [read, setRead] = useState<ReadonlySet<string>>(() => {
    const was = load<unknown>(stored.topicsRead(data.id), []);
    return new Set(Array.isArray(was) ? was.filter((x) => typeof x === "string") : []);
  });
  useEffect(() => { if (id) setRead((was) => (was.has(id) ? was : new Set(was).add(id))); }, [id]);
  useEffect(() => { if (read.size) save(stored.topicsRead(data.id), [...read]); }, [read, data.id]);

  const main = useRef<HTMLElement>(null), tabs = useRef<HTMLElement>(null), pressed = useRef<"next" | "back" | "slide" | null>(null), keys = useRef<((key: string) => boolean) | null>(null);
  const toTab = () => {
    const tab = tabs.current!.querySelector<HTMLElement>("[aria-current]");
    if (tab) tabs.current!.scrollLeft = tab.offsetLeft - (tabs.current!.clientWidth - tab.offsetWidth) / 2;
  };
  const go = useCallback((to: Spot | null) => { if (to) navigate(link(to)); }, [navigate, link]);
  useLayoutEffect(() => {                                  // Next stands in another place of the page's tree now: the keyboard stays on it
    const was = pressed.current, now = document.activeElement;
    pressed.current = null;
    if (was === "slide") main.current!.querySelector<HTMLElement>(".sl-slide, .sl-overview")!.focus({ preventScroll: true });       // so that Space plays
    else if (was && (!now || now === document.body)) (main.current!.querySelector<HTMLElement>(was === "back" ? ".sl-back" : ".sl-next") ?? main.current!.querySelector<HTMLElement>(".sl-next"))?.focus({ preventScroll: true });
    toTab();
  }, [at]);
  useEffect(() => { if (asked) main.current?.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true }); }, [asked]);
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
      {v.batches.length > 0 && (
        <button type="button" className={`sl-next${next.quiet ? " quiet" : ""}`} title={named ? `${says} (→)` : says} onClick={(e) => { by(e, "next"); go(next.to); }}>
          <span><small>{next.first}</small> <b><Prose text={next.second} /></b></span><span aria-hidden>›</span>
        </button>)}
    </div>
  );
  return (
    <main className="sl-page" ref={main}>
      <header className="sl-tabs" ref={bar}>
        <nav aria-label="Batches" ref={tabs} onScroll={edges}>
          <Link to={link({ batch: null, topic: 0 })} aria-current={slide ? undefined : "page"}>Overview</Link>
          {v.batches.map((b) => (
            <Link key={b.key} to={link({ batch: b.n, topic: 0 })} title={b.title} onClick={(e) => { if (e.detail) pressed.current = "slide"; }} aria-current={b === slide ? "page" : undefined}>
              <i aria-hidden className={done(b.key) ? "ok" : ""}>{done(b.key) ? "✓" : ""}</i><Prose text={b.short} />{done(b.key) && <span className="vh">reviewed</span>}
            </Link>
          ))}
        </nav>
        {!data.ready && <span className="muted">{data.detail!.review.status}</span>}
        <ReviewMenu under={under} explore={false} slides />
        {ai?.usageOpen && ai.view?.llm && <Usage top={top} onClose={() => ai.setUsageOpen(false)} />}
      </header>
      {line}
      <p className="vh" role="status">{slide ? `Batch ${slide.n} of ${v.batches.length}, ${slide.short}${all[topic] ? `. ${all[topic].name}: ${all[topic].title}` : ""}` : "Overview"}</p>
      {slide ? <SlideView key={slide.key} slide={slide} topic={topic} read={(i) => read.has(`${slide.key}|${i}`)} onTopic={(i, byMouse) => { if (i === topic) return; if (byMouse) pressed.current = "slide"; go({ batch: slide.n, topic: i }); }} nav={nav} keys={keys} />
        : <Overview view={v} done={done} to={(n) => link({ batch: n, topic: 0 })} nav={nav} lost={batch} />}
    </main>
  );
}
