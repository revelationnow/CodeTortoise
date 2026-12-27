import { useSyncExternalStore } from "react";
import type { DiffMode } from "./DiffModes";
import { keys, load, save } from "./prefs";

let now: DiffMode | null = null;
const seen = new Set<() => void>();
const read = (): DiffMode => (now ??= load<unknown>(keys.viewerMode, null) === "split" ? "split" : "unified");
const pick = (mode: DiffMode) => { now = mode; save(keys.viewerMode, mode); seen.forEach((fn) => fn()); };
const subscribe = (fn: () => void) => { seen.add(fn); return () => { seen.delete(fn); }; };

/** Stacked or side by side, as the reader last picked it on the Changes page or in the guided read, kept in this browser. */
export const useDiffMode = (): [DiffMode, (mode: DiffMode) => void] => [useSyncExternalStore(subscribe, read), pick];
