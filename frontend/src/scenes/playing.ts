/** What makes a scene play: the frames, and the moments worth standing still at. */
import { useEffect, useMemo, useRef, useState } from "react";
import { type Act, length, upTo } from "./scene";

export function useReducedMotion(): boolean {
  const query = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)"), []);
  const [on, setOn] = useState(query.matches);
  useEffect(() => {
    const change = () => setOn(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, [query]);
  return on;
}

/** Calls `each` with the seconds since the last frame, for as long as `on`. */
export function useFrames(on: boolean, each: (seconds: number) => void) {
  const now = useRef(each);
  useEffect(() => { now.current = each; });
  useEffect(() => {
    if (!on) return;
    let last = performance.now(), id = requestAnimationFrame(function frame(t) {
      now.current(Math.max(0, Math.min(0.1, (t - last) / 1000)));     // a page that was hidden goes on where it was
      last = t;
      id = requestAnimationFrame(frame);
    });
    return () => cancelAnimationFrame(id);
  }, [on]);
}

/** The act as it stands at the end of a step, and that moment. */
export const endOf = (act: Act, step: number) => { const told = upTo(act, step); return { told, t: length(told) }; };
