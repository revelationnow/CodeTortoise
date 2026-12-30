/** The guided read a reader has on the screen, and the one made since (spec 2026-12-24-guided-read §3): the page never swaps under
 * its reader, so a new one is an offer. */
import { createContext, type MutableRefObject, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type As, errorText } from "../api";
import type { ReviewData } from "../workspace/useReview";
import { type Place, sameScene, sceneAt } from "../slides/scenes";
import type { TextAt } from "../slides/texts";
import { became, marked, withDone } from "../slides/points";
import type { Became, SlidesView } from "../slides/types";
import { isText, type Offer, offerOf, putIn, retryFailed } from "./state";

export interface Guided {
  /** The read on the screen; null: the changes are, or it is on its way (`opening`). */
  view: SlidesView | null;
  opening: boolean;
  /** Why the read there is could not be loaded. */
  error: string | null;
  load: () => void;
  /** What can be shown instead, on a press (`accept`). */
  offer: Offer | null;
  accept: () => void;
  /** Puts the animations that are offered on the page, whose texts and code are the same. */
  update: () => void;
  /** The last one that the server gave, for one animation or text of it: `show` puts it on the page; `take` asks the server first. */
  latest: SlidesView | null;
  /** Counts the server's answers, also that `latest` is still the one: the review may have been run again, and what goes with it is asked for anew. */
  heard: number;
  show: (at: Place | TextAt) => void;
  take: (at: Place | TextAt) => Promise<void>;
  /** The same for the side that they aren't on, for it to open on; nothing when it was never open. They may have come to it by now: what they did is no news there. */
  renew: (at: Place | TextAt) => Promise<void>;
  /** While `act` runs, what the server says of `at` is what the creator is doing there, on whatever side they are by then. */
  during: <T>(at: Place | TextAt, act: Promise<T>) => Promise<T>;
  /** Counts the presses: another read is another page. */
  shown: number;
  /** A new read was made since the reader came to this address, and says what the one on the screen says. */
  same: boolean;
  /** Another read was asked for, and the server took it on. */
  asked: () => void;
  /** What the creator did with a point or with checks stands on the page at once, and then as the server has it. */
  did: Did;
}
export interface Did { point: (b: Became) => void; checks: (keys: string[], on: boolean) => void }
/** `did` of the page, for what settles something on it. */
export const DidContext = createContext<Did>({ point: () => { /* no points here */ }, checks: () => { /* nor checks */ } });

/** `asked` of the page, for the buttons in its chapters. */
export const Asked = createContext<() => void>(() => { /* outside the page nobody waits for a read */ });

/** What the creator is doing at this moment, and where. */
export type Doing = MutableRefObject<ReadonlySet<Place | TextAt>>;
/** `on`: the reader is on the review's guided page, which also is the Changes page while there is no read, or at an address of its
 * own (`changes`). `at` changes with every step the reader takes. `doing`: both sides have one. `as`: whose slides the review's creator reads. */
export function useGuided(data: ReviewData, on: boolean, changes: boolean, at: string, doing: Doing, as: As = null): Guided {
  const { id, look, beat } = data, g = data.detail?.guided;
  const [view, setView] = useState<SlidesView | null>(null);
  const [latest, setLatest] = useState<SlidesView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(0);
  const [tries, setTries] = useState(0);
  const [heard, setHeard] = useState(0);
  const [same, setSame] = useState(false);
  /** How this visit opened: on the read, or on the changes, which stay until the reader asks for the read. */
  const [opened, setOpened] = useState<"read" | "changes" | null>(null);
  const without = data.detail?.mode === "changes";         // a review without AI, on its Changes page
  const bare = useRef(false);                              // it was one until now: a read there is at once is an offer too
  if (!on) bare.current = without;
  const known = !!g, read = !!g?.read, state = g?.state, scenes = g?.scenes;
  const lost = opened === "read" && !view && !read;        // run again before it was here
  const own = !on || !known ? null : lost ? "changes" : opened ?? (read && !bare.current ? "read" : "changes");
  const asReader = own && changes ? "changes" : own;
  useEffect(() => { if (!changes && own !== opened) setOpened(own); }, [changes, own, opened]);
  useEffect(() => { setSame(false); }, [at]);

  const tried = useRef(false);                             // another read is being made, or was asked for
  useEffect(() => { if (state === "waiting" || state === "making") tried.current = true; }, [state]);
  const newer = useMemo(() => view && latest && offerOf(view, latest), [view, latest]);      // both are compared whole
  const now = useRef({ view, latest, asReader, g, newer });
  now.current = { view, latest, asReader, g, newer };
  const have = useRef<{ id: number; tag: string | null }>({ id, tag: null });      // what `latest` is, for the server not to send it again
  useEffect(() => {                                        // `state`, `scenes`: a try that ended may have brought another read, or its scenes; `beat`: something was done elsewhere
    if (!on || !read) return;
    let live = true;
    api.slides(id, now.current.latest && have.current.id === id ? have.current.tag : null, as).then((got) => {
      if (!live) return;
      const { view: mine, asReader: reads, g: how } = now.current;
      setError(null);
      setHeard((n) => n + 1);
      let other = now.current.newer;                       // nothing came: what is here is what there is, and was compared before
      if (got) {
        const v = got.value;
        have.current = { id, tag: got.tag };
        const has = mine && [...doing.current].reduce((mine, at) => (offerOf(mine, v) !== "read" ? putIn(mine, v, at) : mine), mine);
        other = has && offerOf(has, v);
        setLatest(v);
        const done = has && other && withDone(has, v);
        if (done) { if (JSON.stringify(done) !== JSON.stringify(mine)) setView(done); }
        else if (!mine ? reads === "read" : JSON.stringify(mine) !== JSON.stringify(v)) setView(v);
      }
      if (how!.state === "waiting" || how!.state === "making") return;
      if (tried.current && mine && !retryFailed(how!) && !other) setSame(true);
      tried.current = false;
    }, (e) => {
      if (!live || now.current.view || now.current.latest) return;
      setError(errorText(e, "the server did not answer."));
      setOpened("changes");                                // there is something to work with, and it stays when the read comes
    });
    return () => { live = false; };
  }, [id, as, on, read, state, scenes, tries, beat, doing]);
  const load = useCallback(() => setTries((n) => n + 1), []);
  useEffect(() => {                                        // a read made for another window: no stream tells of it
    if (!on && !without) return;
    const back = () => { look().then(load); };
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [on, without, look, load]);

  useEffect(() => {                                        // what is on the screen stays when a newer one is loaded
    if (asReader === "read" && !view && latest) setView(latest);
  }, [asReader, view, latest]);

  const accept = useCallback(() => {
    setView(latest ?? view);
    setOpened("read");
    setSame(false);
    setShown((n) => n + 1);
  }, [latest, view]);
  const update = useCallback(() => setView((mine) => now.current.latest ?? mine), []);
  useEffect(() => {                                        // back from Explore the page opens anew, on the latest read
    if (!on && latest && view !== latest) setView(latest);
  }, [on, latest, view]);
  const asked = useCallback(() => { tried.current = true; load(); }, [load]);
  const did = useMemo<Did>(() => {
    const both = (edit: (v: SlidesView) => SlidesView) => { setView((v) => v && edit(v)); setLatest((v) => v && edit(v)); have.current.tag = null; load(); };
    return { point: (b) => both((v) => became(v, b)), checks: (keys, on) => both((v) => marked(v, keys, on)) };
  }, [load]);
  const show = useCallback((at: Place | TextAt) => { const { latest: v } = now.current; if (v) setView((mine) => mine && offerOf(mine, v) !== "read" ? putIn(mine, v, at) : mine); }, []);
  /** After the creator did something with it: they see it at once. Of another explanation, whose code may be other code, only that it is gone. */
  const take = useCallback((at: Place | TextAt) => api.slides(id, null, as).then((got) => {
    const v = got!.value;
    have.current = { id, tag: got!.tag };
    setLatest(v);
    setView((mine) => mine && (offerOf(mine, v) !== "read" || (!isText(at) && (!sceneAt(v, at) || sameScene(sceneAt(mine, at), sceneAt(v, at)))) ? putIn(mine, v, at) : mine));
  }, () => load()), [id, as, load]);                       // it is done all the same
  const renew = useCallback((at: Place | TextAt) => (now.current.latest ? take(at) : Promise.resolve()), [take]);
  const during = useCallback(<T,>(at: Place | TextAt, act: Promise<T>) => {
    doing.current = new Set([...doing.current, at]);
    return act.finally(() => { doing.current = new Set([...doing.current].filter((x) => x !== at)); });
  }, [doing]);
  const mine = view ?? latest;
  const reading = asReader === "read";
  return { view: reading ? mine : null, opening: reading && !mine, error: mine ? null : error,
           offer: !read ? null : reading ? newer : mine && "read",        // one the review has no more isn't offered: its state is told
           latest, heard, show, take, renew, during, load, accept, update, shown, same, asked, did };
}
