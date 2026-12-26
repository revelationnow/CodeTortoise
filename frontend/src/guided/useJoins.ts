import { type RefObject, useLayoutEffect, useState } from "react";

/** A line from a changed expression to a place it reaches: its path, its arrowhead and its effect's number. */
export interface Join { path: string; head: string; n: number }

/** The lines that join the marked expressions on the left to those with the same number on the right, in pixels of `box`. None where
 * the two stand above each other (a phone): there the numbers alone join them. Drawn again when anything in the box changes its
 * size (a fold, another font, a turned screen) and when code is scrolled sideways; their colours follow the theme by themselves. */
export function useJoins(box: RefObject<HTMLElement | null>): Join[] {
  const [joins, setJoins] = useState<Join[]>([]);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const draw = () => setJoins((was) => {
      const now = measure(el);
      return JSON.stringify(was) === JSON.stringify(now) ? was : now;
    });
    draw();
    const seen = new ResizeObserver(draw);
    seen.observe(el);
    el.querySelectorAll(".gd-snip").forEach((s) => seen.observe(s));
    el.addEventListener("scroll", draw, true);             // code's own scrolling doesn't bubble
    return () => { seen.disconnect(); el.removeEventListener("scroll", draw, true); };
  }, [box]);
  return joins;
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
