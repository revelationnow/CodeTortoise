/** Where an answer stands over the code, so that what it is about stays readable. All in pixels from the top of the panel. */
export interface Span { top: number; bottom: number }
/** `over`: it stands on what is below it, so its shadow falls upwards. */
export interface Spot { top: number; high: number; over: boolean }

/** `need`: how high the answer is. `area`: the code in sight. `head`: the header that it was asked from; `lit`: what stays readable besides: the lines that run, and the header on top. `up`: it was asked under
 * the code. It never takes more than half of the code while that is room enough for it to scroll in. */
export function spotOf(need: number, area: Span, head: Span | null, lit: Span[], up: boolean): Spot {
  const within = (s: Span) => ({ top: Math.max(s.top, area.top), bottom: Math.min(s.bottom, area.bottom) }), top = head && within(head), shown = top && top.bottom > top.top ? top : null;
  const free: Span[] = [];
  let from = area.top;
  for (const s of [...(shown ? [shown] : []), ...lit.map(within)].filter((s) => s.bottom > s.top).sort((a, b) => a.top - b.top)) {
    if (s.top > from) free.push({ top: from, bottom: s.top });
    from = Math.max(from, s.bottom);
  }
  if (area.bottom > from) free.push({ top: from, bottom: area.bottom });
  const room = (s: Span) => s.bottom - s.top, most = [...free].sort((a, b) => room(b) - room(a));
  const under = free.find((s) => s.top === (shown?.bottom ?? area.top)), over = shown && free.find((s) => s.bottom === shown.top), last = free.find((s) => s.bottom === area.bottom);
  const wanted = Math.min(need, (area.bottom - area.top) / 2);
  const at = [up ? last : under, over, ...most].find((s) => s && room(s) >= wanted) ?? most[0] ?? area;
  const high = Math.min(wanted, room(at)), above = at === over || (up && at === last);
  return { top: above ? at.bottom - high : at.top, high, over: above };
}
