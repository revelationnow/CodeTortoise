import { load } from "../board/prefs";

/** Whether this browser still gets the long page (GuidedPage.tsx) in place of the slides. Only e2e/guided.spec.ts asks for it, until that page
 * and its tests go (Task 6b of spec 2026-12-27-issue-then-solution). */
export const oldPage = (): boolean => load<unknown>("ct.guided.old", false) === true;
