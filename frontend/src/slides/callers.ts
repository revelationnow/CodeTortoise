/** Who calls a function, as the server read it from the code without a model (GET /api/reviews/{id}/callers): backend/codetortoise/guided/
 * callers.py, whose comments say what each field holds. A list of callers is never said to be whole. */
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Side } from "../guided/types";
import type { At } from "./moment";
import type { Frame, SlidesView } from "./types";

/** `line` is the first of `lines` that are known to call. */
export interface Caller extends Frame { lines: number }
export interface Called {
  name: string; path: string; side: Side; first: number; last: number; entry: "" | "main" | "name"; callers: Caller[]; more: number; others: boolean;
  way: Caller[]; goes_on: boolean;
}
export interface Callers { functions: Called[]; included: Record<string, string> }

/** The function a line is in, the inner one of two; null: none that is known. */
export const calledAt = (all: Callers | null | undefined, a: At): Called | null =>
  all?.functions.reduce<Called | null>((best, f) => (f.path === a.path && f.side === a.side && f.first <= a.line && a.line <= f.last && (!best || f.first > best.first) ? f : best), null) ?? null;
/** How many functions outside tests are known to call it. */
export const known = (f: Called): number => f.callers.length + f.more;

/** undefined: they are on their way; null: they couldn't be had. */
export const CallersContext = createContext<Callers | null | undefined>(null);
export const useCallers = () => useContext(CallersContext);
/** What a review's slides explain, whoever has marked what of it. */
const explained = (v: SlidesView) => JSON.stringify([v.headline, v.batches.map(({ reviewed_by: _, points: __, more: ___, scene, ...b }) => [b, scene?.key, scene?.scene])]);
/** Those of a review, asked for once for each explanation it shows. Until the next ones are there the last ones stay. */
export function useLoadCallers(review: number, v: SlidesView): Callers | null | undefined {
  const [got, set] = useState<{ review: number; all: Callers | null } | null>(null), of = useMemo(() => explained(v), [v]);
  useEffect(() => {
    let here = true;
    api.callers(review).catch(() => null).then((all) => { if (here) set((was) => ({ review, all: all ?? (was?.review === review ? was.all : null) })); });
    return () => { here = false; };
  }, [review, of]);
  return got?.review === review ? got.all : undefined;
}
