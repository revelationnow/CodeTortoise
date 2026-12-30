import { type RefObject, useEffect } from "react";

/** What scrolls on the slides beside the code, whose cut lines tell so by themselves. */
const PANELS = ".sl-cardin, .sl-items, .sl-left, .sl-list, .sl-tell, .sl-map, .sl-told-who";

/** Tells of each panel on which sides there is more than can be seen, for its edge to show it: a line that ends well at the edge looks like the
 * last (slides.css, `data-more`). */
export function useEdges(page: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = page.current!, seen = new Set<Element>();
    let frame = 0;
    const look = () => {
      frame = 0;
      for (const old of seen) if (!old.isConnected) { seen.delete(old); size.unobserve(old); }
      for (const p of el.querySelectorAll<HTMLElement>(PANELS)) {
        if (!seen.has(p)) { seen.add(p); size.observe(p); }
        const more = [p.scrollTop > 2 && "up", p.scrollTop < p.scrollHeight - p.clientHeight - 2 && "down"].filter(Boolean).join(" ");
        if ((p.dataset.more ?? "") !== more) { if (more) p.dataset.more = more; else delete p.dataset.more; }
      }
    };
    const soon = () => { frame ||= requestAnimationFrame(look); };
    const size = new ResizeObserver(soon), change = new MutationObserver(soon);
    change.observe(el, { childList: true, characterData: true, subtree: true });
    el.addEventListener("scroll", soon, { capture: true, passive: true });
    look();
    return () => { size.disconnect(); change.disconnect(); el.removeEventListener("scroll", soon, true); cancelAnimationFrame(frame); };
  }, [page]);
}
