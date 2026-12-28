/** Who calls a function, as the server read it from the code without a model (GET /api/reviews/{id}/callers): backend/codetortoise/guided/
 * callers.py, whose comments say what each field holds. A list of callers is never said to be whole. */
import { createContext, useContext, useEffect, useState } from "react";
import { api } from "../api";
import type { Side } from "../guided/types";
import type { At } from "./moment";
import type { Frame } from "./types";

export interface Called {
  name: string; path: string; side: Side; first: number; last: number; entry: boolean; callers: Frame[]; more: number; others: boolean;
  way: Frame[]; goes_on: boolean;
}
export interface Callers { functions: Called[]; included: Record<string, string> }

/** The function a line is in, the inner one of two; null: none that is known. */
export const calledAt = (all: Callers | null | undefined, a: At): Called | null =>
  all?.functions.reduce<Called | null>((best, f) => (f.path === a.path && f.side === a.side && f.first <= a.line && a.line <= f.last && (!best || f.first > best.first) ? f : best), null) ?? null;
/** How many calls of it are known. */
export const known = (f: Called): number => f.callers.length + f.more;

/** undefined: they are on their way; null: they couldn't be had. */
export const CallersContext = createContext<Callers | null | undefined>(null);
export const useCallers = () => useContext(CallersContext);
/** Those of a review, asked for once for each explanation (`of`) it shows. */
export function useLoadCallers(review: number, of: object): Callers | null | undefined {
  const [got, set] = useState<{ of: object; all: Callers | null } | null>(null);
  useEffect(() => {
    let here = true;
    api.callers(review).catch(() => null).then((all) => { if (here) set({ of, all }); });
    return () => { here = false; };
  }, [review, of]);
  return got?.of === of ? got.all : undefined;
}
