import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Comment } from "../api";
import type { ReviewData } from "./useReview";

/** How long until comments that couldn't be had are asked for again. */
const AGAIN = 3000;

/** The review as its creator sees it on the reviewers' side: with the comments that a reviewer gets, from the server, which asks nobody else for them.
 * `on`: that side is on the screen. What they write there is theirs, as everywhere. */
export function useSeen(data: ReviewData, on: boolean): ReviewData {
  const { id, comments: mine, commentsLoaded, loadComments: own } = data, [seen, setSeen] = useState<Comment[] | null>(null);
  const asked = useRef(0), shown = useRef(0);              // an answer that comes after a later one's is old
  const look = useCallback(() => {
    const n = ++asked.current;
    return api.comments(id, "reviewer").then((all) => { if (n > shown.current) { shown.current = n; setSeen(all); } });
  }, [id]);
  useEffect(() => {
    if (!on || !commentsLoaded) return;
    let timer = 0, live = true;
    const go = () => { look().catch(() => { if (live) timer = window.setTimeout(go, AGAIN); }); };       // until then it says that they are on their way
    go();
    return () => { live = false; clearTimeout(timer); };
  }, [on, commentsLoaded, mine, look]);
  const loadComments = useCallback(() => Promise.all([own(), look()]).then(() => { /* both are in */ }), [own, look]);
  const theirs = useMemo(() => {                           // what they may still do with their own words stays what it is
    const by = new Map(mine.map((c) => [c.id, c]));
    return (seen ?? []).map((c) => { const m = by.get(c.id); return m?.kept || m?.undo ? { ...c, kept: m.kept, undo: m.undo } : c; });
  }, [seen, mine]);
  return useMemo(() => (on ? { ...data, comments: theirs, commentsLoaded: seen !== null, loadComments } : data), [on, data, seen, theirs, loadComments]);
}
