import { type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { keys as stored, load, save } from "../board/prefs";
import { Usage } from "../components/AiPill";
import Prose from "../guided/Prose";
import { shownLine } from "../guided/anchors";
import { AskContext, TalkProvider, useFresh, useTalk } from "../guided/talk";
import type { Waits } from "../guided/Line";
import { count, spell } from "../guided/text";
import type { Box } from "../lib/drafts";
import { useAi } from "../lib/ai";
import { TopLineContext } from "../lib/topLine";
import { at as place } from "../workspace/address";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import ReviewMenu from "../workspace/ReviewMenu";
import { shortcutsOn, useShortcutsOn } from "../workspace/shortcuts";
import { CallersContext, useLoadCallers } from "./callers";
import type { Target } from "./Change";
import type { At } from "./moment";
import { type From, usePlaced } from "./CommentsPanel";
import { OTHER, READING, type Spot, stopsOf, topicsOf } from "./order";
import Overview from "./Overview";
import Points from "./Points";
import { dropStored, quoted } from "./answers";
import { allPoints, fixesSaid, isOpen, isSettled, placesSaid, promised, SETTLING, worstOf } from "./points";
import PointsOverview from "./PointsOverview";
import { dropSaved } from "./edits";
import { commentOf, lineAt, mayShow, notSent, openIn, spotOf, type Unsent, unsentIn } from "./places";
import SlideView, { type Shows } from "./SlideView";
import { changedAt, readyElsewhere, rowAt, sceneAt } from "./scenes";
import { talkOf } from "./talked";
import { changedTexts, textPlace, textReady, topicAt } from "./texts";
import Topics from "./Topics";
import type { Just } from "./Share";
import type { Slide, SlidesView } from "./types";
import { useEdges } from "./useEdges";
import { type Changing, ScenesContext } from "./useScenes";
import "../scenes/scenes.css";
import "./slides.css";

/** What a review with AI opens on (spec 2026-12-27-issue-then-solution §3): the overview, then a slide for every topic of every batch, each on one
 * screen. `line`: how far a newer explanation is; "quiet": but for an animation or a text that the slide itself offers; "waits": one of the creator's elsewhere.
 * `asked`: the reader has just asked for this one, so the focus goes to its headline. `latest`: what the server has by now; `coming`: that
 * may still get animations. */
export default function SlidesPage(props: { view: SlidesView; latest: SlidesView | null; coming: boolean; line: Above; asked: boolean }) {
  const callers = useLoadCallers(useWs().data.id, props.view);
  return (
    <TalkProvider of={useMemo(() => talkOf(props.view), [props.view])}>
      <AskContext.Provider value={aboutTopic}><CallersContext.Provider value={callers}><Page {...props} /></CallersContext.Provider></AskContext.Provider>
    </TalkProvider>);
}

/** What a question to the AI on a topic is about. What the panel of the code says of one on a line stands in Change.tsx. */
const aboutTopic = (b: Box) => (b.kind === "point" ? { about: "this point", more: <p className="muted small">Only you see the question and the answer.</p> }
  : { about: String(b.anchor.text ?? "").split(":")[0].toLowerCase() || "this batch", more: <p className="muted small">Everyone in this review sees the question and the answer.</p> });

export type Above = (quiet: boolean, waits: Waits | null) => ReactNode;
const NO_LINES: Shows["lines"] = [];
/** What a slide shows beside a topic, or beside one of the creator's points: that one's own scene, where it has one, else its batch's. */
function showsAt(s: Slide, topic: number, creators: boolean, changing: Changing | null, coming: boolean): Shows {
  const p = creators ? s.points?.[topic] : undefined, t = creators ? null : topicsOf(s)[topic] ?? null, title = SETTLING.stopsIn(s)[topic]?.says;
  if (creators) {
    const at = p ? { slide: s.key, point: p.key } : null, own = p?.scene ?? null, scene = at && rowAt(changing?.how ?? null, at, "")?.state === "removed" ? own : own ?? s.scene;
    return { at, here: own ? "own" : scene ? "batch" : "none", lines: p?.lines ?? NO_LINES, scene, side: "now", title: title ? `${s.short}. ${title}` : s.short, none: "No animation", still: p?.lines[0] ?? null, text: null };
  }
  const which = topicAt(s, topic);
  return { at: s.n === OTHER ? null : { slide: s.key, point: "" }, here: s.scene ? "own" : "none", lines: t?.lines ?? NO_LINES, scene: s.scene, side: t && t !== s.solution ? "before" : "now", title: t ? `${s.short}. ${t.name}: ${t.title}` : s.short,
    none: s.scene ? "The animation is with the solution" : coming && s.n !== OTHER ? "" : "No animation", still: null, text: which && t?.tag ? { at: { slide: s.key, topic: which }, tag: t.tag } : null };
}

/** With more tabs than this, or where their names don't fit, only the open one has its name; the others are their numbers. */
const MANY = 8;
/** Where a key belongs to what has the focus. */
const typing = (el: Element | null) => !!el?.closest("input, textarea, select, [contenteditable=true], [role=menu], [role=dialog]");

/** One of the reader's own comments. `line`: where it stands in the code; null: at a topic. */
interface Said { id: number; line: At | null }
/** The topic that a reader had open last in each batch, by the review and the slide's key: they come back to it. */
const LEFT = new Map<string, number>();

function Page({ view: v, latest, coming, line, asked }: { view: SlidesView; latest: SlidesView | null; coming: boolean; line: Above; asked: boolean }) {
  const ws = useWs(), navigate = useNavigate(), ai = useAi(), tell = useContext(TopLineContext), { data, addr } = ws, ticks = data.ticks?.batches;
  const spot = addr.place.kind === "guided" ? addr.place.spot : undefined, asksFor = useAsked(v, commentOf(spot)), shows = asksFor?.at;
  const batch = shows ? shows.batch : asksFor || addr.place.kind !== "guided" ? null : addr.place.batch ?? null, placed = usePlaced(v);
  const stops = useMemo(() => stopsOf(v), [v]), [roomy, setRoomy] = useState(true), many = stops.length > MANY || !roomy, slide = stops.find((b) => b.n === batch) ?? null;
  const creators = v.role === "creator", way = creators ? SETTLING : READING, all = useMemo(() => (slide ? way.stopsIn(slide) : []), [slide, way]);
  const topic = shows ? shows.topic : slide ? way.topicAt(slide, spot) : 0;
  const at: Spot = useMemo(() => (slide ? { batch: slide.n, topic } : { batch: null, topic: 0 }), [slide, topic]);
  const own = ws.side !== null, done = useCallback((key: string) => !own && !!ticks?.includes(key), [own, ticks]);        // nobody reviews their own change
  const { state, key: visit, pathname, search, hash } = useLocation(), here = pathname + search + hash, from = (state as From | null)?.from === "comments" && slide !== null, draft = (state as From | null)?.draft ?? null, { film = false, told = false } = (state ?? {}) as Waits["state"];
  const to = useDraftAt(v, draft, visit, asksFor) ?? asksFor ?? null, jump = useRef<{ top: number; to: string } | null>(null);
  const link = useCallback((to: Spot) => ws.link(place({ kind: "guided", ...(to.side ? { side: to.side } : {}), ...(to.batch === null ? {} : { batch: to.batch, spot: way.spotOf(stops.find((b) => b.n === to.batch)!, to.topic) }) })), [ws, way, stops]);
  const [shared, setShared] = useState<string | null>(null), just = (state as Just | null)?.shared === true;
  useEffect(() => { if (just) { setShared(here); navigate(here, { replace: true }); } }, [just]);          // eslint-disable-line react-hooks/exhaustive-deps
  if (shared !== null && shared !== here) setShared(null);                               // said once, until they go on
  useFresh();
  const { drafts } = useTalk(), newest = latest ?? v;
  useEffect(() => dropSaved(drafts, newest), [drafts, newest]);
  useEffect(() => { if (newest.role === "creator") dropStored(drafts, allPoints(newest), quoted(newest)); }, [drafts, newest]);          // what was sent when the page was left
  const over = shows?.side;                                // the comment that is asked for stands on the other side
  useEffect(() => { if (over) navigate(ws.link(place({ kind: "guided", side: over, spot })), { replace: true, state }); }, [over]);        // eslint-disable-line react-hooks/exhaustive-deps

  /** An issue that comes or goes, as its creator answers or takes that back, takes nobody from the topic that they read. */
  const stood = useRef<{ at: string; batch: string; name: string } | null>(null);
  useLayoutEffect(() => {
    const names = creators || !slide ? [] : topicsOf(slide).map((t) => t.name), was = stood.current, name = names[topic] ?? "";
    stood.current = { at: visit, batch: slide?.key ?? "", name };
    if (was?.at === visit && was.batch === slide?.key && was.name !== name && names.includes(was.name))
      navigate(link({ batch: slide.n, topic: names.indexOf(was.name) }), { replace: true, state });
  }, [v, visit]);                                          // eslint-disable-line react-hooks/exhaustive-deps
  const id = slide ? all[topic]?.id ?? null : null, [read, setRead] = useState<ReadonlySet<string>>(() => {
    const was = load<unknown>(stored.topicsRead(data.id), []);
    return new Set(Array.isArray(was) ? was.filter((x) => typeof x === "string") : []);
  });
  useEffect(() => { if (id) setRead((was) => (was.has(id) ? was : new Set(was).add(id))); }, [id]);
  useEffect(() => { if (read.size) save(stored.topicsRead(data.id), [...read]); }, [read, data.id]);

  // "Go to it" leads a creator to one text or animation of the reviewers' side: from there the overview and the tabs, and "Your points", lead back to their own
  const came = ws.side === "reviewers" ? ws.came.current : null, guest = !!came && (film || told), side = guest ? { side: "points" as const } : {};
  const theirs = came?.batch !== undefined && (guest || came.batch === batch) ? ws.link(place({ kind: "guided", side: "points", batch: came.batch, ...(came.spot ? { spot: came.spot } : {}) })) : link({ batch: at.batch, topic: 0, side: "points" });
  const kept = (b: Slide) => `${data.id} ${b.key}`, again = (n: number): Spot => { const b = creators || guest ? undefined : stops.find((b) => b.n === n); return { batch: n, topic: b ? LEFT.get(kept(b)) ?? 0 : 0, ...side }; };        // where they were in a batch
  useEffect(() => { if (slide && !creators) LEFT.set(kept(slide), topic); }, [slide, creators, topic]);           // eslint-disable-line react-hooks/exhaustive-deps

  const next = way.next(v, at, done, (x) => read.has(x)), back = way.back(v, at);
  const main = useRef<HTMLElement>(null), tabs = useRef<HTMLElement>(null), pressed = useRef<"next" | "back" | "slide" | null>(null), keys = useRef<((key: string) => boolean) | null>(null);
  const goal = useRef<Target | null>(to);
  goal.current = to;
  const toTab = () => {
    const tab = tabs.current!.querySelector<HTMLElement>("[aria-current]");
    if (tab) tabs.current!.scrollLeft = tab.offsetLeft - (tabs.current!.clientWidth - tab.offsetWidth) / 2;
  };
  const go = useCallback((to: Spot | null) => { if (to) navigate(link(to)); }, [navigate, link]);
  /** After a jump from the list of comments, and only then, Back is the way back to it. */
  const goBack = () => { if (from) navigate(ws.link(place({ kind: "guided", spot: "comments" }))); else go(back); };
  useLayoutEffect(() => {                                  // Next stands in another place of the page's tree now: the keyboard stays on it
    const was = pressed.current, now = document.activeElement;
    pressed.current = null;
    const kept = !slide && spot === "comments" ? jump.current : null, list = kept && main.current!.querySelector<HTMLElement>(".sl-list");
    if (list) {                                            // the list as it was left, at the comment that was gone to
      jump.current = null;
      list.scrollTop = kept.top;
      [...list.querySelectorAll<HTMLAnchorElement>(".sl-comments a")].find((a) => a.getAttribute("href") === kept.to)?.focus({ preventScroll: true });
    } else if (goal.current) { /* the comment that was asked for has it */ }
    else if (was === "slide" || film || told) main.current!.querySelector<HTMLElement>(".sl-slide, .sl-overview")?.focus({ preventScroll: true });       // so that Space plays
    else if (was && (!now || now === document.body)) (main.current!.querySelector<HTMLElement>(was === "back" ? ".sl-back" : ".sl-next") ?? main.current!.querySelector<HTMLElement>(".sl-next"))?.focus({ preventScroll: true });
    toTab();
  }, [at]);                                                // eslint-disable-line react-hooks/exhaustive-deps
  const sided = (state as { side?: boolean } | null)?.side, greets = useRef(asked && !sided);
  useEffect(() => {                                        // the new explanation opens on its overview, where the address leads a moment later
    if (!greets.current || at.batch !== null) return;
    greets.current = false;
    main.current!.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true });
  }, [at]);
  useEdges(main);
  const now = useRef({ next, goBack, go });
  now.current = { next, goBack, go };
  useLayoutEffect(() => {                                  // before the page is seen: a key that comes at once finds it
    const down = (e: KeyboardEvent) => {
      const el = e.target as Element | null, { next, goBack, go } = now.current;
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || typing(el)) return;
      if (e.key !== "Escape" && !shortcutsOn()) return;
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); if (!e.repeat) { if (e.key === "ArrowRight") go(next?.to ?? null); else goBack(); } }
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
  /** Whether every name fits: as wide as they are at most, whichever is open or reviewed, so that only a change of the room or of the batches
   * can turn names into numbers and back. Not while the reader writes, or during the click that ends it: no tab moves then. It is `owed` after. */
  const owed = useRef(false), held = useRef(false);
  const measure = useCallback(() => {
    const el = tabs.current!, last = el.lastElementChild as HTMLElement;
    if (owed.current = held.current || document.activeElement instanceof HTMLTextAreaElement) return;
    const was = el.className;
    el.className = "widest";
    const needs = last.offsetLeft + last.offsetWidth;
    el.className = was;
    setRoomy(needs <= el.clientWidth);
  }, []);
  useLayoutEffect(measure, [measure, stops, at]);
  useEffect(() => { if (owed.current) measure(); });                                // a box that was sent goes without a word
  useEffect(() => {
    const press = () => { held.current = document.activeElement instanceof HTMLTextAreaElement; };
    const after = () => setTimeout(() => { if (owed.current && tabs.current) measure(); });       // once the click itself is through
    const release = () => { held.current = false; after(); };
    const on = [["mousedown", press], ["mouseup", release], ["dragend", release], ["focusout", after]] as const;
    for (const [name, f] of on) window.addEventListener(name, f, true);
    return () => { for (const [name, f] of on) window.removeEventListener(name, f, true); };
  }, [measure]);
  useLayoutEffect(() => { toTab(); edges(); }, [many, edges]);
  useEffect(() => {
    const seen = new ResizeObserver(() => { if (tabs.current) { measure(); toTab(); edges(); } });       // told of its going, too
    seen.observe(tabs.current!);
    return () => seen.disconnect();
  }, [edges, measure]);
  const bar = useRef<HTMLElement>(null), under = useCallback(() => (bar.current?.getBoundingClientRect().bottom ?? 50) + 6, []), [top, setTop] = useState(56);
  useLayoutEffect(() => { if (ai?.usageOpen) setTop(under()); }, [ai?.usageOpen, under]);
  const named = useShortcutsOn(), says = next && `${next.first}${next.first.includes(":") ? "," : ":"} ${next.second}`;
  /** Pressed with the keyboard, a control keeps the focus; the mouse leaves it to the slide. */
  const by = (e: React.MouseEvent, what: "next" | "back") => { pressed.current = e.detail === 0 ? what : "slide"; };
  const lost = asksFor && !asksFor.id ? "There is no such comment in this review." : batch !== null ? `There is no batch ${batch} here.` : "", changing = useContext(ScenesContext), comes = coming || !!slide && !!latest && !!sceneAt(latest, { slide: slide.key, point: "" }), shown = useMemo(() => slide && showsAt(slide, topic, creators, changing, comes), [slide, topic, creators, changing, comes]);
  const has = !shown?.scene || !!shown.scene.scene[shown.side];                          // whether the slide has a line for its animation
  const others = changing?.there ? changedAt(v, changing.there) : [], words = changing?.there ? changedTexts(v, changing.there) : [];
  const offered = others.length + words.length > 0 && others.every((x) => has && x.slide === shown?.at?.slide && x.point === shown.at.point) && words.every((x) => x.slide === shown?.text?.at.slide && x.topic === shown.text.at.topic);
  const ready = readyElsewhere(changing?.how ?? null, v, (has && shown?.at) || null), text = ready ? null : textReady(changing?.how ?? null, v, shown?.text?.at ?? null);              // one at a time
  const waiting: Waits | null = ready ? { text: ready.text, what: "New animation", to: ws.link(place({ kind: "guided", batch: ready.batch, side: ready.at.point ? "points" : "reviewers", spot: ready.at.point || "solution" })), state: { film: true } }
    : text && { text: text.text, what: "New text", to: ws.link(textPlace(text.batch, text.topic)), state: { told: true } };
  const onTopic = (i: number, byMouse: boolean) => { if (i === topic) return; if (byMouse) pressed.current = "slide"; go({ batch: slide!.n, topic: i }); };
  /** All that the reader said on the batch, in the order of the comments: each leads to where it stands, those on a line without leaving the topic. */
  const me = useViewer()?.user, { index } = useTalk(), mine = useMemo((): Said[] => {
    const here = creators || !slide ? [] : placed.roots.filter(({ at }) => at?.batch === slide.n);
    return data.comments.filter((c) => c.author === me && !c.deleted).flatMap((c): Said[] => {
      const root = here.find(({ root }) => root.id === (c.parent_id ?? c.id))?.root;
      return root ? [{ id: c.id, line: root.anchor_kind === "line" ? lineAt(shownLine(root.anchor, v.files, index)) : null }] : [];
    });
  }, [creators, slide, placed, data.comments, me, v, index]);
  const nth = useRef({ batch: "", n: 0 }), toMine = useCallback((onLine: (at: At) => void) => {
    const n = nth.current.batch === slide!.key ? nth.current.n : 0, c = mine[n % mine.length];
    nth.current = { batch: slide!.key, n: n + 1 };
    if (c.line) onLine(c.line); else navigate(ws.link(place({ kind: "guided", batch: slide!.n, spot: `comment-${c.id}` })));
  }, [mine, slide, navigate, ws]);
  const backs = from ? "Back to Comments" : "Back";
  const nav = (
    <div className="sl-nav">
      {slide && <button type="button" className={`sl-btn sl-back${from ? " list" : ""}`} aria-label={backs} title={named ? `${backs} (←)` : backs} onClick={(e) => { by(e, "back"); goBack(); }}>{from ? <>Back to Comments</> : <><span aria-hidden>‹</span> Back</>}</button>}
      {!next && !slide && creators && <Link className="sl-next" to={link({ ...at, side: "reviewers" })} state={{ side: true }}><span><small>Go on to</small> <b>What reviewers see</b></span><span aria-hidden>›</span></Link>}
      {stops.length > 0 && next && says && (
        <button type="button" className={`sl-next${next.quiet ? " quiet" : ""}`} title={named ? `${says} (→)` : says} onClick={(e) => { by(e, "next"); go(next.to); }}>
          <span><small>{next.first}</small> <b><Prose text={next.second} /></b></span><span aria-hidden>›</span>
        </button>)}
    </div>
  );
  return (
    <main className="sl-page" ref={main} onClickCapture={(e) => {
      const a = (e.target as Element).closest<HTMLElement>(".sl-comments a"), list = a?.closest(".sl-list");
      if (list) jump.current = { top: list.scrollTop, to: a!.getAttribute("href")! };
    }}>
      <header className={`sl-tabs${ws.side === "reviewers" ? " theirs" : ""}`} ref={bar}>
        <nav aria-label="Batches" className={many ? "many" : undefined} ref={tabs} onScroll={edges}>
          <Link to={link({ batch: null, topic: 0, ...side })} aria-current={slide ? undefined : "page"}>Overview<Mark open={openIn(placed, null)} unsent={unsentIn(placed, null)} /></Link>
          {stops.map((b) => { const said = [creators && fixesSaid(b.points ?? []), creators && placesSaid([b.more]), tells(openIn(placed, b.n), unsentIn(placed, b.n))].filter(Boolean).join(", "); return (
            <Link key={b.n} to={link(again(b.n))} title={[spell(many ? `${b.short}. ${b.title}` : b.title), (many || creators) && said].filter(Boolean).join("\n")} onClick={(e) => { if (e.detail) pressed.current = "slide"; }} aria-current={b === slide ? "page" : undefined}>
              <Dot slide={b} done={done(b.key)} creators={creators} />{b.n !== OTHER && <span className="no" data-n={b.n} />}<span className={b.n === OTHER ? undefined : "name"}><Prose text={b.short} /></span>{!creators && done(b.key) && <span className="vh">reviewed</span>}<Mark open={openIn(placed, b.n)} unsent={unsentIn(placed, b.n)} />
            </Link>); })}
        </nav>
        {ws.side === "reviewers" && <span className="sl-theirs" title="The review as the server gives it to a reviewer">What reviewers see</span>}
        {ws.side && <Link className="sl-btn sl-side" to={creators ? link({ batch: at.batch, topic: 0, side: "reviewers" }) : theirs} state={{ side: true }} ref={sided ? (el) => { if (el && !document.activeElement?.closest("main")) el.focus({ preventScroll: true }); } : undefined}
          title={creators ? "The review as the server gives it to a reviewer" : "What you settle, which no reviewer sees"}>{creators ? <>What reviewers see</> : <>Your points</>}</Link>}
        {tell && createPortal(<>{line(offered, waiting)}{!data.ready && <span className="muted">{data.detail!.review.status}</span>}</>, tell)}
        <ReviewMenu under={under} slides />
        {ai?.usageOpen && ai.view?.llm && <Usage top={top} log={ai.view.is_owner} onClose={() => ai.setUsageOpen(false)} />}
      </header>
      <p className="vh" role="status">{slide ? `${slide.n === OTHER ? "" : `Batch ${slide.n} of ${v.batches.length}, `}${slide.short}${all[topic] ? `. ${all[topic].says}` : ""}` : "Overview"}</p>
      {asksFor === undefined ? <p className="muted sl-wait" role="status">Loading…</p> : slide ? <SlideView key={slide.n} slide={slide} topic={topic} shows={shown!} nav={nav} keys={keys} to={to} film={film}
          left={(onLine) => (creators ? <Points slide={slide} at={topic} read={(x) => read.has(x)} onTopic={onTopic} onLine={onLine} />
            : <Topics slide={slide} at={topic} read={(i) => read.has(all[i].id)} unsent={(i) => unsentIn(placed, slide.n, i)} mine={mine.length} onMine={() => toMine(onLine)} onTopic={onTopic} />)} />
        : creators ? <PointsOverview view={v} to={link} nav={nav} placed={placed} comments={spot === "comments" || !!asksFor?.id} comment={asksFor?.id ?? null} draft={draft} lost={lost} />
        : <Overview view={v} shared={shared === here} done={done} to={(n) => link(again(n))} nav={nav} placed={placed} comments={spot === "comments" || !!asksFor?.id} comment={asksFor?.id ?? null} draft={draft} lost={lost} />}
    </main>
  );
}

/** What a batch's tab says of it: for a reader that they reviewed it, for its creator how much is open, in the colour of the worst, else how much they said they'd fix. */
function Dot({ slide: b, done, creators }: { slide: Slide; done: boolean; creators: boolean }) {
  if (!creators) return <i aria-hidden className={done ? "ok" : ""}>{done ? "✓" : ""}</i>;
  const points = b.points ?? [], worst = worstOf(b), n = points.filter(isOpen).length, settled = isSettled(b), fixes = fixesSaid(points), says = [worst && `${n} open`, fixes, settled && "settled"].filter(Boolean).join(", ");
  return <><i aria-hidden className={worst ? `n ${worst}` : fixes ? "n owed" : settled ? "ok" : ""}>{worst ? n : fixes ? promised(points) : settled ? "✓" : ""}</i>{says && <span className="vh">{says}</span>}</>;
}

const tells = (open: number, unsent: Unsent[]) => [open && count(open, "open comment"), notSent(unsent)].filter(Boolean).join(", ");
/** That something of the reader's own wasn't sent, else how much is open in a batch. Its place is kept, so that no tab moves when it comes; among
 * tabs that are numbers it is a dot, which takes none. */
function Mark({ open, unsent }: { open: number; unsent: Unsent[] }) {
  const says = tells(open, unsent);
  if (!says) return <span className="sl-mark none" aria-hidden />;
  return <span className={`sl-mark${unsent.length ? " unsent" : ""}`} title={says}><span aria-hidden>{unsent.length ? "✎" : open}</span><span className="vh">{says}</span></span>;
}

/** Where what the reader has written stands, when a link of the list leads to it: a reply with the comment that the address names (`on`), a new one
 * at its line or topic. Not looked for again when it is sent. */
function useDraftAt(v: SlidesView, key: string | null, visit: string, on: Target | null | undefined): Target | null {
  const { drafts, index, pending } = useTalk(), reply = useMemo(() => (key && on?.id ? { ...on, draft: key } : null), [key, on]);
  const found = useRef<{ of: string; target: Target | null }>({ of: "", target: null });
  if (found.current.of !== visit && !pending) {
    const box = key === null ? undefined : drafts.boxes().find((b) => b.key === key);
    found.current = { of: visit, target: key && /^(here:point|wish|text):/.test(key) ? { id: 0, line: null, draft: key } : box ? { id: 0, line: box.kind === "line" ? lineAt(shownLine(box.anchor, v.files, index)) : null, draft: box.key } : null };
  }
  return reply ?? (found.current.of === visit ? found.current.target : null);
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
