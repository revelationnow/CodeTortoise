import { type ButtonHTMLAttributes, type MouseEvent, type Ref, useLayoutEffect, useRef } from "react";

/** How long a button that has just come where one was pressed takes no press. */
const TOO_SOON = 400;
/** Two presses this near are at one place: a hand isn't still, and a mouse tells whole pixels. */
const NEAR = 12;
interface Click { time: number; x: number; y: number; byKey: boolean; onPress: boolean }
let last: Click | null = null, before: Click | null = null;       // the press that is being handled, and the one before it
if (typeof window !== "undefined")
  window.addEventListener("click", (e) => {
    before = last;
    last = { time: performance.now(), x: e.clientX, y: e.clientY, byKey: e.detail === 0, onPress: !!(e.target as Element | null)?.closest?.("[data-press]") };
  }, true);
/** The keys that press a button, and those that are held with another. */
const PRESSES = new Set(["Enter", " ", "Shift", "Control", "Alt", "Meta"]);
if (typeof window !== "undefined") {                       // they wrote since, or went on with a key: the next press is meant
  window.addEventListener("input", () => { last = null; }, true);
  window.addEventListener("keydown", (e) => { if (!PRESSES.has(e.key)) last = null; }, true);
}

/** Whether a press was meant for the button that stood there before. `born`: when this one came; `detail`: which click of a quick row it is; `where`:
 * whether the press before was at this place, or by the keyboard, whose focus was moved here; `keysSoon`: how long after it a key isn't meant, which no
 * browser counts as a double press. Pure. */
export const meantForOther = (now: number, born: number, was: { time: number } | null, detail: number, where: boolean, keysSoon = 0): boolean =>
  !!was && was.time <= born && where && (detail > 1 || now - born < TOO_SOON || (detail === 0 && now - was.time < keysSoon));

/** A button that can take the place of another one, and does something that the reader has to mean: Undo where "Fine as it is" was. The second
 * click of a double click, and one that comes at once, were meant for the other, so it takes neither. `what`: what it does; with another it
 * is another button. Holding Enter down presses it once. `keysSoon`: for one that keeps the focus as it becomes another. */
export default function Press({ what, onClick, onKeyDown, type = "button", keysSoon, ...rest }: { what: string; keysSoon?: number; ref?: Ref<HTMLButtonElement>; onClick?: (e: MouseEvent<HTMLButtonElement>) => void } & Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick">) {
  const born = useRef(0);
  const el = useRef<HTMLButtonElement>(null), { ref } = rest;
  useLayoutEffect(() => {                                  // where it takes no press yet, it looks so
    born.current = performance.now();
    const b = el.current!, at = b.getBoundingClientRect(), was = last;
    if (!was || !(was.byKey ? was.onPress : was.x >= at.left && was.x <= at.right && was.y >= at.top && was.y <= at.bottom)) return;
    b.dataset.soon = "";
    const later = setTimeout(() => { delete b.dataset.soon; }, TOO_SOON);
    return () => { clearTimeout(later); delete b.dataset.soon; };
  }, [what]);
  return (
    <button {...rest} ref={(b) => { el.current = b; if (typeof ref === "function") ref(b); else if (ref) ref.current = b; }} type={type} data-press="" onKeyDown={(e) => { if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault(); onKeyDown?.(e); }}
      onClick={(e) => {
        const b = e.currentTarget.getBoundingClientRect(), was = before, there = !!was && (was.byKey || e.detail === 0 ? was.onPress
          : Math.hypot(was.x - e.clientX, was.y - e.clientY) < NEAR || (was.x >= b.left && was.x <= b.right && was.y >= b.top && was.y <= b.bottom));
        if (meantForOther(performance.now(), born.current, was, e.detail, there, keysSoon)) { last = before; e.preventDefault(); e.stopPropagation(); return; }
        onClick?.(e);
      }} />
  );
}
