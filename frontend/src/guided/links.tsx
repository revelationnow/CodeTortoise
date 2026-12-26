import { Fragment } from "react";
import { Link } from "react-router-dom";
import { at } from "../workspace/address";
import { useWs } from "../workspace/context";

/** The address of a batch on this page, or of a place, a question, a row or a comment in it; null: of a comment that is in none. */
export const useBatchLink = () => {
  const ws = useWs();
  return (n: number | null, spot?: string) => ws.link(at({ kind: "guided", ...(n === null ? {} : { batch: n }), spot }));
};

/** The element an address of a chapter's place, question or row leads to; batch 0: the end of the page. */
export const spotId = (n: number, at: string) => `batch-${n}-${at}`;

/** "batch 2", "batches 2, 4", each a link to it. */
export function BatchLinks({ ns, capital = false }: { ns: number[]; capital?: boolean }) {
  const to = useBatchLink(), word = `${capital ? "B" : "b"}atch`;
  if (ns.length === 1) return <Link to={to(ns[0])}>{word} {ns[0]}</Link>;
  return <>{word}es {ns.map((n, i) => <Fragment key={n}>{i > 0 && <span className="comma">, </span>}<Link to={to(n)} aria-label={`Batch ${n}`}>{n}</Link></Fragment>)}</>;
}
