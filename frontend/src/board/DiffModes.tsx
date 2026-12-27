import { keys, save, type ViewerView } from "./prefs";

export type DiffMode = "unified" | "split";

interface Props { view: ViewerView; onView: (v: ViewerView) => void; mode: DiffMode; onMode: (m: DiffMode) => void }

/** How a changed file is shown: its changes or all of it (kept in this browser), stacked or side by side. */
export default function DiffModes({ view, onView, mode, onMode }: Props) {
  const pick = (v: ViewerView) => { onView(v); save(keys.viewerView, v); };
  return (
    <>
      <span className="bd-seg">
        <button className={`bd-ibtn${view === "changes" ? " on" : ""}`} aria-pressed={view === "changes"} onClick={() => pick("changes")}>Changes</button>
        <button className={`bd-ibtn${view === "full" ? " on" : ""}`} aria-pressed={view === "full"} onClick={() => pick("full")}>Full file</button>
      </span>
      <DiffLayout mode={mode} onMode={onMode} />
    </>
  );
}

/** Stacked or side by side. */
export function DiffLayout({ mode, onMode }: Pick<Props, "mode" | "onMode">) {
  return (
    <span className="bd-seg">
      <button type="button" className={`bd-ibtn${mode === "unified" ? " on" : ""}`} aria-pressed={mode === "unified"} onClick={() => onMode("unified")}>Stacked</button>
      <button type="button" className={`bd-ibtn${mode === "split" ? " on" : ""}`} aria-pressed={mode === "split"} onClick={() => onMode("split")}>Side by side</button>
    </span>
  );
}
