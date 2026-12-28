/** The guided read a reader has on the screen, and the one made since (spec 2026-12-24-guided-read §3): the page never swaps under
 * its reader, so a new one is an offer. */
import { createContext, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, errorText, type Tagged } from "../api";
import type { ReviewData } from "../workspace/useReview";
import { oldPage } from "./old";
import { type Offer, offerOf, retryFailed, type Shown } from "./state";

export interface Guided {
  /** The read on the screen; null: the changes are, or it is on its way (`opening`). */
  view: Shown | null;
  opening: boolean;
  /** Why the read there is could not be loaded. */
  error: string | null;
  load: () => void;
  /** What can be shown instead, on a press (`accept`). */
  offer: Offer | null;
  accept: () => void;
  /** Counts the presses: another read is another page. */
  shown: number;
  /** A new read was made since the reader came to this address, and says what the one on the screen says. */
  same: boolean;
  /** Another read was asked for, and the server took it on. */
  asked: () => void;
}

/** `asked` of the page, for the buttons in its chapters. */
export const Asked = createContext<() => void>(() => { /* outside the page nobody waits for a read */ });

/** `on`: the reader is on the review's guided page, which also is the Changes page while there is no read, or at an address of its
 * own (`changes`). `at` changes with every step the reader takes. */
export function useGuided(data: ReviewData, on: boolean, changes: boolean, at: string): Guided {
  const { id, look } = data, g = data.detail?.guided;
  const [view, setView] = useState<Shown | null>(null);
  const [latest, setLatest] = useState<Shown | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(0);
  const [tries, setTries] = useState(0);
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
  useEffect(() => {                                        // `state`, `scenes`: a try that ended may have brought another read, or its scenes
    if (!on || !read) return;
    let live = true;
    const ask: (id: number, have: string | null) => Promise<Tagged<Shown> | null> = oldPage() ? api.guided : api.slides;
    ask(id, now.current.latest && have.current.id === id ? have.current.tag : null).then((got) => {
      if (!live) return;
      const { view: mine, asReader: as, g: how } = now.current;
      setError(null);
      let other = now.current.newer;                       // nothing came: what is here is what there is, and was compared before
      if (got) {
        const v = got.value;
        have.current = { id, tag: got.tag };
        other = mine && offerOf(mine, v);
        setLatest(v);
        if (!mine ? as === "read" : !other && JSON.stringify(mine) !== JSON.stringify(v)) setView(v);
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
  }, [id, on, read, state, scenes, tries]);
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
  useEffect(() => {                                        // back from Explore the page opens anew, on the latest read
    if (!on && latest && view !== latest) setView(latest);
  }, [on, latest, view]);
  const asked = useCallback(() => { tried.current = true; load(); }, [load]);
  const mine = view ?? latest;
  const reading = asReader === "read";
  return { view: reading ? mine : null, opening: reading && !mine, error: mine ? null : error,
           offer: !read ? null : reading ? newer : mine && "read",        // one the review has no more isn't offered: its state is told
           load, accept, shown, same, asked };
}
