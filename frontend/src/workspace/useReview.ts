/** Everything the workspace shows about one review (spec 2026-10-04-review-workspace §5: Review.tsx's data loading,
 * progress events and AI state, moved into a hook). */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type AiJob, type Board, type ChangedFile, type Comment, errorText, type Finding, type Mark, type Names, onClosed, type Overview,
  type Reading, type ReviewDetail, type StoryDetail, type StorySet } from "../api";
import { homeOf } from "../guided/state";
import { seesAll } from "../viewer";
import { useAiState } from "../lib/ai";
import { withDeleted, writesOn } from "../lib/deleted";
import { draftsOf } from "../lib/drafts";
import { commentsCame } from "../lib/listed";
import { pollLoop } from "../lib/poll";
import type { ReadTicks } from "../reading/plan";

const TERMINAL = new Set(["done", "degraded", "failed"]);
const INGESTED = new Set(["ok", "degraded"]);
const NONE: Finding[] = [];
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
/** Until a stream that the server refused is asked for again. */
const REFUSED = 5000;
/** What a page that opens is asking for itself is here by then, and isn't sent twice: only whether it is still so is asked again. */
const SETTLED = 1500;
const missing = <T,>(fallback: T) => (e: unknown): T => {
  if (e instanceof ApiError && e.status === 404) return fallback;
  throw e;
};
/** Whether a review's design stage waits or runs: saving a design context re-runs it alone (spec 2026-11-02 §8). */
const designBusy = (d: ReviewDetail | null | undefined) =>
  !!d?.stages.some((s) => s.name === "design" && (s.status === "pending" || s.status === "running"));

/** The names of what stands there for this reader (`stands_now` of the server). */
interface Stands { slides: string; comments: string; ticks: string; guided: string }

export function useReview(id: number) {
  const [detail, setDetail] = useState<ReviewDetail | null>(null);
  const [board, setBoard] = useState<Board | null | undefined>(undefined);          // null: a split review, or none
  const [overview, setOverview] = useState<Overview | null | undefined>(undefined); // null: shown as one board
  const [stories, setStories] = useState<StorySet | null | undefined>(undefined);   // null: run before stories
  const [findings, setFindings] = useState<Finding[] | undefined>(undefined);       // undefined: on its way
  const [files, setFiles] = useState<ChangedFile[] | undefined>(undefined);         // undefined: on its way, again at a run's end
  const [comments, setComments] = useState<Comment[]>([]);
  const [commentsLoaded, setCommentsLoaded] = useState(false);
  const [names, setNames] = useState<Names>({});
  const [reading, setReading] = useState<Reading | null | undefined>(undefined);   // null: run before the reading existed
  const [marks, setMarks] = useState<Record<string, Mark> | null>(null);               // the reading's, also without it; null: on their way
  const [ticks, setTicks] = useState<ReadTicks | null>(null);                          // the reader's own (phase 2 §6)
  const [reload, setReload] = useState(0);                // story pages and cluster graphs fetch again: new results, AI text
  const [error, setError] = useState<string | null>(null);
  const guided = useRef(false);                           // whether the review has, or had here, a guided read (see `apart`)
  const [signIn, setSignIn] = useState<string | null>(null);   // the server to sign in to before this review opens (spec 2026-10-31 §9)
  const [draftOf, setDraftOf] = useState<string | null>(null);  // whose draft this is, which they haven't shared
  const [stream, setStream] = useState(0);                // the progress stream opened again: it dropped while the run went on
  const [gone, setGone] = useState(false);                // the server refused a look at the review for good (see below)
  const [refused, setRefused] = useState(false);          // or one that waits for the guided read

  const fail = useCallback((e: unknown) => {
    if (e instanceof ApiError && e.status === 401 && e.server) setSignIn(e.server);   // a review on a server the session isn't signed in to
    else if (e instanceof ApiError && e.status === 403 && (e.body as { creator?: string } | null)?.creator) setDraftOf((e.body as { creator: string }).creator);
    else setError(errorText(e, "The review could not be loaded."));
  }, []);
  /** One answer takes the place of another: who signs in at the form may get "Not shared", or an error, and no form any more. */
  const loadDetail = useCallback(() => api.review(id).then((d) => { setSignIn(null); setDraftOf(null); setGone(false); setRefused(false); setDetail(d); return d; })
    .catch((e) => { setSignIn(null); setDraftOf(null); fail(e); }), [id, fail]);
  const closed = draftOf !== null;
  useEffect(() => {                                        // it may be shared by now; a look that finds no answer leaves the page as it is
    if (!closed) return;
    const back = () => { api.review(id).then(loadDetail, (e) => { if (e instanceof ApiError && [401, 404].includes(e.status)) void loadDetail(); }); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [closed, id, loadDetail]);
  // its creator stopped sharing while it is open: whatever learns of it, the page goes. What was written is kept, and is there when it is shared again
  useEffect(() => onClosed(id, setDraftOf), [id]);
  const viewer = detail?.viewer, reader = viewer && !viewer.is_owner ? viewer.user : null;
  useEffect(() => {
    if (closed || reader === null) return;
    const back = () => { api.review(id).catch(() => { /* `onClosed` hears what matters */ }); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [closed, reader, id]);
  const wasClosed = useRef(false);
  useEffect(() => {
    if (wasClosed.current && !closed && reader !== null) draftsOf(id, reader).pardon();                     // nothing is refused for it any more
    wasClosed.current = closed;
  }, [closed, reader, id]);
  const me = useRef("");
  me.current = viewer?.user ?? "";
  const asks = useRef({ comments: 0, ticks: 0 });          // an answer that was overtaken is old
  /** `quiet`: nobody did anything here, so the same list draws nothing anew. */
  const takeComments = useCallback((quiet: boolean) => {
    const n = ++asks.current.comments;
    return api.comments(id).then((now) => {
      const drafts = me.current ? draftsOf(id, me.current) : null;
      if (n === asks.current.comments) commentsCame.tell();
      if (n === asks.current.comments) setComments((was) => { const c = withDeleted(was, now, (x) => x.review_id === id && writesOn(x, drafts)); return quiet && same(was, c) ? was : c; });
      setCommentsLoaded(true);
    });
  }, [id]), loadComments = useCallback(() => takeComments(false), [takeComments]);
  const loadFindings = useCallback(() => api.findings(id).then(setFindings), [id]);
  const loadStories = useCallback(() => api.stories(id).then(setStories, (e) => setStories(missing(null)(e))), [id]);
  const loadNames = useCallback(() => api.names(id).then(setNames).catch(() => { /* names fall back to "a function" */ }), [id]);
  const all = seesAll(detail);
  /** The reading, and its marks. A reviewer gets none, and of the reading what it says of the changelists. The explanation has checks of its own, which the reading knows nothing of: where there is one, all marks. */
  const loadReading = useCallback(() => Promise.all([api.reading(id), all && guided.current ? api.marks(id) : null])
    .then(([r, every]) => { setReading(r); setMarks(every ?? r.marks); }, (e) => setReading(missing(null)(e))), [id, all]);
  const loadMarks = useCallback(() => api.marks(id).then(setMarks, (e) => setMarks(missing({})(e))), [id]);
  /** The reader's ticks; a failure reaches the caller, and the last ticks stay on screen. */
  const takeTicks = useCallback((quiet: boolean) => {
    const n = ++asks.current.ticks;
    return api.ticks(id).then((t) => { if (n === asks.current.ticks) setTicks((was) => (quiet && same(was, t) ? was : t)); });
  }, [id]), loadTicks = useCallback(() => takeTicks(false), [takeTicks]);
  /** Tick or untick a story, check, file or batch for the reader, then show what the server holds. */
  const tick = useCallback((kind: "story" | "check" | "file" | "batch", key: string, on: boolean) => api.tick(id, kind, key, on).then(loadTicks), [id, loadTicks]);
  const loadBoard = useCallback(() => api.board(id).then(setBoard, (e) => setBoard(missing(null)(e))), [id]);
  // asked in this order: what the layout and a page wait on first (the reading, the stories), then the list of changed
  // files a panel waits on; the names, the slowest, last. The old list is dropped at once, and a finished run's texts with it.
  // A review without AI has files, comments and ticks alone; its old list stays up until the new one is in. So does that of a
  // review with a guided read (`apart`), which shows the same page until the read is there; the rest is for Explore, once opened.
  const changes = detail?.mode === "changes";
  if (homeOf(detail) === "guided") guided.current = true;   // and stays so: its page may still be open when it gets no read any more
  const apart = changes || guided.current;
  const [explored, setExplored] = useState(false);
  const openExplore = useCallback(() => setExplored(true), []);
  const loadChanges = useCallback(() => Promise.all([
    api.files(id).then((now) => setFiles((was) => (same(was, now) ? was : now))),   // the same list draws nothing anew
    loadComments(), loadTicks().catch(() => { /* nothing counts as viewed until the ticks load */ }),
  ]).catch(fail), [id, loadComments, loadTicks, fail]);
  const loadResults = useCallback(() => (setReload((k) => k + 1), apart || setFiles(undefined), Promise.all([
    loadReading(), all && loadStories(), apart || api.files(id).then(setFiles),
    loadTicks().catch(() => { /* no reading plan until the ticks load */ }),
    api.overview(id).then((ov) => { setOverview(ov); setBoard(null); },
                          (e) => { setOverview(missing(null)(e)); return loadBoard(); }),
    all && loadFindings(), loadComments(), loadNames(),
  ]).catch(fail)), [id, all, apart, loadBoard, loadStories, loadFindings, loadComments, loadNames, loadReading, loadTicks, fail]);

  useEffect(() => { loadDetail(); }, [loadDetail]);
  const status = detail?.review.status;
  useEffect(() => {
    if (!status) return;
    if (TERMINAL.has(status)) return;
    const es = new EventSource(`/api/reviews/${id}/events`);
    let later: ReturnType<typeof setTimeout> | undefined;
    es.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      setDetail((d) => (d ? { ...d, review: data.review, stages: data.stages } : d));
      if (TERMINAL.has(data.review.status)) { es.close(); loadDetail(); }
    };
    // the stream ended before the run did (a dropped connection, a restarted server): after a moment the review loads
    // again; a new status follows it on a new stream, and the same status opens this stream again
    es.onerror = () => {
      es.close();
      later = setTimeout(() => loadDetail().then((d) => { if (d?.review.status === status) setStream((k) => k + 1); }), 1000);
    };
    return () => { es.close(); clearTimeout(later); };
  }, [id, status, stream, loadDetail]);
  const exploring = !changes && (!apart || explored);      // one value: `explored` turns true on a page that loaded without it, too
  /** After a mark: the reading, which has it, or on a page without one the marks alone. */
  const refreshMarks = exploring ? loadReading : loadMarks;
  // whose results they are: a run started and ended in another window leaves the status as it was, but not its ingest's end
  const run = status && TERMINAL.has(status) ? `${status} ${detail?.stages.find((s) => s.name === "ingest")?.finished_at}` : null;
  useEffect(() => {
    if (run !== null && exploring) loadResults();
  }, [run, exploring, loadResults]);
  // the Changes page is ready to read once the ingest is over, before the run's end: the files are listed then, and the
  // CLs have their descriptions. Once per ingest, so that the run's end takes no draft away.
  const ingest = apart ? detail?.stages.find((s) => s.name === "ingest") : undefined;
  const listed = ingest && (INGESTED.has(ingest.status) || TERMINAL.has(status ?? "")) ? ingest.finished_at ?? "unknown" : null;
  useEffect(() => {
    if (listed !== null) loadChanges();
  }, [listed, loadChanges]);
  const early = !!ingest && INGESTED.has(ingest.status) && !TERMINAL.has(status ?? "");
  useEffect(() => { if (early) loadDetail(); }, [early, loadDetail]);

  // the guided read is made after the run, which no stream tells of: the review is asked for until it is there or has failed.
  // A look that fails is skipped until the next, so that it takes no draft away; one refused for good is the last.
  const look = useCallback(() => api.review(id).then(setDetail, (e) => {
    if (e instanceof ApiError && [401, 403, 404].includes(e.status)) setRefused(true);
  }), [id]);
  /** Has the animations drawn that are missing. The review then says that they are being drawn, or, when that is refused, what there is. Neither
   * takes the page away when the server doesn't answer. */
  const drawMissing = useCallback(async () => {
    try { await api.drawMissing(id); } catch (e) { await look(); throw e; }
    setDetail((d) => d && { ...d, guided: { ...d.guided, scenes: "making", missing: d.guided.missing && { ...d.guided.missing, why: "", can: false, drawing: true } } });       // also when the look fails: so it is asked again
    await look();
  }, [id, look]);
  const writing = !!status && TERMINAL.has(status) && !refused && (detail?.guided?.state === "waiting" || detail?.guided?.state === "making" || detail?.guided?.scenes === "making");
  useEffect(() => {
    if (!writing) return;
    return pollLoop(look, 2000);
  }, [writing, look]);

  // what the same person or others do elsewhere while the page is open: the stream names what stands there now, and what has another name is
  // fetched. Only while the page can be seen, for a browser has few connections to one server; it may be without the focus
  const [beat, setBeat] = useState(0), over = !!status && TERMINAL.has(status), heard = useRef<{ of: number; now: Stands; about: string } | null>(null);
  useEffect(() => {
    if (!over || closed || refused) return;
    let es: EventSource | null = null, later: ReturnType<typeof setTimeout> | undefined;
    const quietly = () => { /* with the next */ };
    const open = () => {
      if (es || document.hidden) return;
      const mine = es = new EventSource(`/api/reviews/${id}/events?follow=true`);
      mine.onmessage = (ev) => {
        const { review, stages, now } = JSON.parse(ev.data) as Pick<ReviewDetail, "review" | "stages"> & { now?: Stands };
        if (!now) { setDetail((d) => (d ? { ...d, review, stages } : d)); return; }              // it is run again
        const was = heard.current?.of === id ? heard.current : null, about = JSON.stringify([review, now.guided]), other = (what: keyof Stands) => was?.now[what] !== now[what];
        heard.current = { of: id, now, about };
        if (other("comments")) takeComments(true).catch(quietly);
        if (other("ticks")) takeTicks(true).catch(quietly);
        if (!was) setTimeout(() => setBeat((n) => n + 1), SETTLED); else if (other("slides")) setBeat((n) => n + 1);
        if (was && was.about !== about) void look();
      };
      mine.onerror = () => {
        if (mine.readyState !== EventSource.CLOSED) return;                                     // the browser asks again by itself
        es = null;
        api.review(id).then(() => { later = setTimeout(open, REFUSED); }, () => { later = setTimeout(open, REFUSED); });       // `onClosed` hears that it isn't shared any more
      };
    };
    const shut = () => { es?.close(); es = null; clearTimeout(later); }, turn = () => { if (document.hidden) shut(); else open(); };
    open();
    document.addEventListener("visibilitychange", turn);
    return () => { document.removeEventListener("visibilitychange", turn); shut(); };
  }, [id, over, closed, refused, look, takeComments, takeTicks]);

  // a design context saved re-runs the design stage alone (spec 2026-11-02 §8): the review stays done, so no stream
  // tells of it. The stage is polled while it waits or runs — from the save on (`awaitDesign`), as it may be done before
  // the first look — and the reading (its design and its lead) loads again once it is done. A look that fails for a
  // while (no answer, a server error) is skipped until the next (phase 3 minor 4); one the server refuses for good (the
  // session ended, the review was taken away or removed: 401, 403, 404) ends the polling and says why (final review
  // minor 6), until the review loads again — signed in again in place — or a new save waits (final review M3). A full
  // run's design stage is not a re-run: its end loads the results, the reading among them, once (phase 3 minor 10d).
  const [designWait, setDesignWait] = useState(false);
  const designing = designWait || designBusy(detail);
  const awaitDesign = useCallback(() => { setGone(false); setDesignWait(true); }, []);
  const rerun = designing && !gone && !!status && TERMINAL.has(status);
  useEffect(() => {
    if (!rerun) return;
    const t = setInterval(() => {
      api.review(id).then((d) => { setDetail(d); if (!designBusy(d)) setDesignWait(false); }, (e) => {
        if (e instanceof ApiError && [401, 403, 404].includes(e.status)) { setGone(true); fail(e); }
      });
    }, 1500);
    return () => clearInterval(t);
  }, [rerun, id, fail]);
  const wasRerun = useRef(false);
  useEffect(() => {
    if (wasRerun.current && !rerun && !gone && status && TERMINAL.has(status)) loadReading();
    wasRerun.current = rerun;
  }, [rerun, gone, status, loadReading]);

  const ready = !!status && TERMINAL.has(status);
  const people = useMemo(() => [...new Set([detail?.review.created_by ?? "", ...comments.map((c) => c.author)])].filter(Boolean),
                         [detail, comments]);
  const onAiDone = useCallback((jobs: AiJob[]) => {      // an explanation finished: show it
    if (jobs.some((j) => j.kind === "flow" || j.kind === "story")) {
      setReload((k) => k + 1);
      loadStories();
      loadNames();
      if (overview === null) loadBoard();
    }
    if (jobs.some((j) => j.kind === "finding")) { loadFindings(); loadNames(); }
    if (jobs.some((j) => j.kind === "design")) loadReading();         // a part of the design overview was rewritten
  }, [loadStories, loadNames, loadBoard, loadFindings, loadReading, overview]);
  const cache = useRef(new Map<string, Promise<StoryDetail>>());
  /** A story's page data, fetched once and again after AI text changes it. */
  const story = useCallback((sid: string) => {
    let p = cache.current.get(`${reload}:${sid}`);
    if (!p) {
      p = api.story(id, sid);
      p.catch(() => cache.current.delete(`${reload}:${sid}`));
      cache.current.set(`${reload}:${sid}`, p);
    }
    return p;
  }, [id, reload]);
  const ai = useAiState(id, ready, people, comments.some((c) => c.ai_meta?.pending), onAiDone, loadComments);
  const about = (board ?? overview)?.about ?? null;

  // the findings so far ([] until they come), and whether they came: a finding's page waits for them. A reviewer's page has no reading,
  // stories or findings, also when it had them until a run made them the creator's
  return useMemo(() => ({ id, detail, seesAll: all, board, overview, stories: all ? stories : null, findings: (all && findings) || NONE, findingsLoaded: !all || findings !== undefined,
                         files, comments, commentsLoaded, names, reading: all ? reading : null, stacked: reading ?? null, marks, ticks, about, reload, beat, error, signIn, draftOf,
                         ready, designing, awaitDesign, ai, story, openExplore, look, drawMissing, loadDetail, loadComments, loadFindings, loadReading, loadMarks, refreshMarks,
                         loadTicks, tick }),
                 [id, detail, all, board, overview, stories, findings, files, comments, commentsLoaded, names, reading, marks, ticks, about, reload, beat, error, signIn, draftOf, ready,
                  designing, awaitDesign, ai, story, openExplore, look, drawMissing, loadDetail, loadComments, loadFindings, loadReading, loadMarks, refreshMarks, loadTicks,
                  tick]);
}

export type ReviewData = ReturnType<typeof useReview>;
