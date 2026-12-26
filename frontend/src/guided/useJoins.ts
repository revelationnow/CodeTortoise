import { type RefObject, useLayoutEffect, useState } from "react";

/** A line from a changed expression to a place it reaches: its path, its arrowhead and its effect's number. */
export interface Join { path: string; head: string; n: number }

/** Kept free above and below changed code that stays in sight, in pixels: an offer may stand there. */
const ROOM = 90;

/** The lines that join the marked expressions on the left to those with the same number on the right, in pixels of `box`. None where
 * the two stand above each other (a phone): there the numbers alone join them. Drawn again when anything in the box changes its
 * size (a fold, another font, a turned screen) and when code is scrolled sideways; their colours follow the theme by themselves.
 * `still`: the changed code fits the window, so it stays in sight while its places scroll by; its lines then follow the scrolling. */
export function useJoins(box: RefObject<HTMLElement | null>): { joins: Join[]; still: boolean } {
  const [joins, setJoins] = useState<Join[]>([]);
  const [still, setStill] = useState(false);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const draw = () => setJoins((was) => {
      const now = measure(el);
      return JSON.stringify(was) === JSON.stringify(now) ? was : now;
    });
    const page = el.closest<HTMLElement>(".gd-page"), left = el.querySelector<HTMLElement>(".gd-left");
    const fit = () => { setStill(!!page && !!left && left.offsetHeight + ROOM <= page.clientHeight); draw(); };
    fit();
    const seen = new ResizeObserver(fit);
    seen.observe(el);
    el.querySelectorAll(".gd-snip").forEach((s) => seen.observe(s));
    if (page) seen.observe(page);
    el.addEventListener("scroll", draw, true);             // code's own scrolling doesn't bubble
    const follow = () => { if (left && getComputedStyle(left).position === "sticky") draw(); };
    page?.addEventListener("scroll", follow, { passive: true });
    return () => { seen.disconnect(); el.removeEventListener("scroll", draw, true); page?.removeEventListener("scroll", follow); };
  }, [box]);
  useLayoutEffect(() => { box.current?.dispatchEvent(new Event("scroll")); }, [box, still]);        // where it stands changes with it
  return { joins, still };
}

const marked = (el: Element) => [...el.querySelectorAll<HTMLElement>("mark[data-ns]")]
  .flatMap((mark) => mark.dataset.ns!.split(" ").map((n) => ({ mark, n: Number(n) })));

function measure(el: HTMLElement): Join[] {
  const o = el.getBoundingClientRect(), out: Join[] = [];
  const [left, right] = [el.querySelector(".gd-left"), el.querySelector(".gd-right")];
  if (!left || !right || left.getBoundingClientRect().right > right.getBoundingClientRect().left) return [];
  const from = new Map<number, HTMLElement>();
  for (const { mark, n } of marked(left)) if (!from.has(n)) from.set(n, mark);
  const done = new Set<string>();
  for (const { mark, n } of marked(right)) {
    const start = from.get(n), snip = mark.closest(".gd-snip")!;
    const key = `${n}:${[...el.querySelectorAll(".gd-snip")].indexOf(snip)}`;
    if (!start || done.has(key) || !mark.checkVisibility({ contentVisibilityAuto: true })) continue;    // one for each effect and place; none into a shut row
    done.add(key);
    const a = start.getBoundingClientRect(), own = start.closest(".gd-snip")!.getBoundingClientRect();
    const b = mark.getBoundingClientRect(), to = snip.getBoundingClientRect();
    const end = start.closest(".gd-line")!.lastElementChild!.getBoundingClientRect().right;
    const over = end - a.right > 24;                       // more than a ";" follows: the line runs under it, not through it
    const edge = own.right - o.left, x = Math.min(Math.max(over ? a.right : end + 3, own.left), own.right) - o.left;
    const y = (over ? a.bottom + 1 : a.top + a.height / 2) - o.top;
    const X = to.left - o.left, Y = b.top + b.height / 2 - o.top, bend = (X - edge) / 2;
    out.push({ n, path: `M${r(Math.min(x, edge))} ${r(y)}H${r(edge)}C${r(edge + bend)} ${r(y)} ${r(X - bend)} ${r(Y)} ${r(X - 6)} ${r(Y)}`,
               head: `M${r(X - 9)} ${r(Y - 5)}L${r(X - 1)} ${r(Y)}L${r(X - 9)} ${r(Y + 5)}Z` });
  }
  return out;
}
const r = (n: number) => Math.round(n * 2) / 2;
