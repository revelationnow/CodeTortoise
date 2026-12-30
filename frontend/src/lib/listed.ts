/** How often the page has got the comments, by whatever asked for them: who said that they could not be reloaded is wrong from the next time on. */
let times = 0;
const hears = new Set<() => void>();
export const commentsCame = {
  times: () => times,
  tell: () => { times++; for (const hear of hears) hear(); },
  subscribe: (hear: () => void) => { hears.add(hear); return () => { hears.delete(hear); }; },
};
