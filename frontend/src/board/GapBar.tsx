import FoldButton from "../components/FoldButton";
import { type expandRange, STEP } from "./fold";

/** Where unchanged lines are folded in a diff: how many, and what opens some or all of them. */
export default function GapBar({ hidden, onOpen }: { hidden: number; onOpen: (how: Parameters<typeof expandRange>[1]) => void }) {
  const some = Math.min(STEP, hidden);
  return (
    <div className="bd-gap">
      <FoldButton icon="down" label={`Show ${some} more lines, downward`} onClick={() => onOpen("down")} />
      <FoldButton icon="all" label={`Show all ${hidden} hidden lines`} onClick={() => onOpen("all")} />
      <FoldButton icon="up" label={`Show ${some} more lines, upward`} onClick={() => onOpen("up")} />
      <span>{hidden} lines hidden</span>
    </div>
  );
}
