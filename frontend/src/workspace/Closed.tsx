import { Link } from "react-router-dom";

/** A review that its creator hasn't shared, or shares no more, for anybody else (spec 2026-12-27-issue-then-solution §4). */
export function NotShared({ creator }: { creator: string }) {
  return (
    <main className="page closed">
      <h1>Not shared</h1>
      <p><b>{creator}</b> isn't sharing this review with its reviewers at the moment. When they do, it opens at this address.</p>
      <Link to="/">All reviews</Link>
    </main>
  );
}

/** An address of a finding, a check or a story, for somebody who gets none of them. `to`: the review. */
export function CreatorOnly({ creator, to }: { creator: string; to: string }) {
  return (
    <main className="page closed">
      <h1>Only the review's creator sees this</h1>
      <p>What CodeTortoise found in this change goes to <b>{creator}</b>, who made the review. The review itself is open to you.</p>
      <Link to={to}>Open the review</Link>
    </main>
  );
}
