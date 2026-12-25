import { useId } from "react";
import type { Comment } from "../api";
import { Thread } from "./Comments";

interface Props {
  /** Root comments, each with what it was about. */
  threads: { root: Comment; about: string }[];
  comments: Comment[];
  reviewId: number;
  onChange: () => void | Promise<unknown>;
}

/** Threads shown away from what they are about, each under a line that says it. */
export default function ListedThreads({ threads, comments, reviewId, onChange }: Props) {
  return threads.map(({ root, about }) => (
    <div key={root.id}>
      <p className="cm-about">{about}</p>
      <Thread root={root} replies={comments.filter((c) => c.parent_id === root.id)} reviewId={reviewId} onChange={onChange} />
    </div>
  ));
}

/** A diff's line threads it has no line for, listed under it so none is lost; nothing when there are none. */
export function OffDiff(props: Props) {
  const id = useId();
  if (!props.threads.length) return null;
  return (
    <section className="cm-off" aria-labelledby={id}>
      <h3 id={id}>Comments on lines this diff doesn't show</h3>
      <ListedThreads {...props} />
    </section>
  );
}
