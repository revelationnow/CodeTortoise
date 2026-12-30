import { useAi } from "../lib/ai";
import { useWs } from "../workspace/context";

/** Whether an AI can be asked in this review. The review itself says so, long before `/ai` has told what was used: a button that is about to come
 * would move the ones beside it. */
export function useModel(): boolean {
  const { data } = useWs(), view = useAi()?.view;
  return view ? view.llm : data.detail!.workspace.model;
}
