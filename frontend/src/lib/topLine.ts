import { createContext } from "react";

/** Where a page tells in the bar at the top what comes by itself: nothing that stands there or under it makes room for it. Empty and without room on
 * pages that have nothing to tell there. */
export const TopLineContext = createContext<HTMLElement | null>(null);
