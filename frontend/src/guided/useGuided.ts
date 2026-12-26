/** The guided read a reader has on the screen, and the one made since (spec 2026-12-24-guided-read §3): the page never swaps under
 * its reader, so a new one is an offer. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, errorText } from "../api";
import type { ReviewData } from "../workspace/useReview";
import { type Offer, offerOf } from "./state";
import type { ReadView } from "./types";

export interface Guided {
  /** The read on the screen; null: none was there when the page opened, or it is on its way (`opening`). */
  view: ReadView | null;
  opening: boolean;
  /** Why the read there is could not be loaded. */
  error: string | null;
  load: () => void;
  /** What can be shown instead, on a press (`accept`). */
  offer: Offer | null;
  accept: () => void;
  /** Counts the presses: another read is another page. */
  shown: number;
}

/** `on`: the reader is on the review's guided page, which also is the Changes page while there is no read. */
export function useGuided(data: ReviewData, on: boolean): Guided {
  const { id } = data, g = data.detail?.guided;
  const [view, setView] = useState<ReadView | null>(null);
  const [next, setNext] = useState<{ view: ReadView; offer: Offer } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(0);
  const [tries, setTries] = useState(0);
  /** How this visit opened: on the read, or on the changes, which stay until the reader asks for the read. */
  const [opened, setOpened] = useState<"read" | "changes" | null>(null);
  const known = !!g, read = !!g?.read, state = g?.state;
  const lost = opened === "read" && !view && !read;        // run again before it was here
  const asReader = !on || !known ? null : lost ? "changes" : opened ?? (read ? "read" : "changes");
  useEffect(() => { if (asReader !== opened) setOpened(asReader); }, [asReader, opened]);
  const now = useRef({ view, asReader });
  now.current = { view, asReader };

  useEffect(() => {                                        // `state`: a try that ended may have brought another read
    if (!on || !read) return;
    let live = true;
    setError(null);
    api.guided(id).then((v) => {
      if (!live) return;
      const { view: mine, asReader: as } = now.current;
      if (!mine && as === "read") { setView(v); return; }
      const offer = offerOf(mine, v);
      setNext(offer && { view: v, offer });
    }, (e) => {
      if (live && !(e instanceof ApiError && e.status === 404 && now.current.view)) setError(errorText(e, "The explanation could not be loaded."));
    });
    return () => { live = false; };
  }, [id, on, read, state, tries]);

  const accept = useCallback(() => {
    if (!next) return;
    setView(next.view);
    setNext(null);
    setOpened("read");
    setShown((n) => n + 1);
  }, [next]);
  useEffect(() => {                                        // back from Explore, the page opens anew: on the latest read
    if (!on && next) { setView(next.view); setNext(null); }
  }, [on, next]);
  const load = useCallback(() => setTries((n) => n + 1), []);
  return { view, opening: asReader === "read" && !view, error, load,
           offer: next?.offer ?? null, accept, shown };
}
