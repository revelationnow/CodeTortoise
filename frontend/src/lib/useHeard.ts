import { useEffect, useRef } from "react";
import type { ReviewData } from "../workspace/useReview";
import type { Drafts } from "./drafts";

/** Drops the drafts of comments, answers and edits that the server has, though the page was left before it heard so. One that was still on its way
 * when this page asked is asked for once more. */
export function useHeard({ comments, commentsLoaded, loadComments }: Pick<ReviewData, "comments" | "commentsLoaded" | "loadComments">, drafts: Drafts, user: string) {
  const again = useRef(false);
  useEffect(() => { if (commentsLoaded) drafts.heard(comments, user); }, [comments, commentsLoaded, drafts, user]);
  useEffect(() => {
    if (!commentsLoaded || again.current) return;
    again.current = true;
    if (!drafts.unsure()) return;
    const later = setTimeout(() => { loadComments().catch(() => { /* with the next */ }); }, 1500);
    return () => clearTimeout(later);
  }, [commentsLoaded, drafts, loadComments]);
}
