import { useCallback, useMemo, useState } from "react";
import { useFrames, useReducedMotion } from "../scenes/playing";
import type { Act } from "../scenes/scene";
import { FIRST, type Moment, press, type Press, shownAt } from "./moment";

/** An act that plays when it is asked to. `id`: which one it is: another act stands at its first step, also one that
 * was read before: nothing plays that wasn't asked to since it came. */
export function usePlay(act: Act | null, id: string) {
  const reduced = useReducedMotion(), [{ of, m }, set] = useState<{ of: string; m: Moment }>({ of: id, m: FIRST });
  if (of !== id) set({ of: id, m: FIRST });
  const now = of === id ? m : FIRST;
  const move = useCallback((next: (m: Moment) => Press) => {
    if (act) set((was) => { const m = was.of === id ? was.m : FIRST; return { of: id, m: press(act, m, next(m), reduced) }; });
  }, [act, id, reduced]);
  const send = useCallback((p: Press) => move(() => p), [move]);
  const toggle = useCallback(() => move((m) => ({ do: m.playing ? "pause" : "play" })), [move]);
  useFrames(!!act && now.playing, (seconds) => send({ do: "tick", seconds }));
  const shown = useMemo(() => act && shownAt(act, now), [act, now]);
  return { shown, still: now.still, playing: now.playing, send, toggle };
}
export type Play = ReturnType<typeof usePlay>;
