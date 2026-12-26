import { Fragment } from "react";
import { Link } from "react-router-dom";
import { at } from "../workspace/address";
import { useWs } from "../workspace/context";

/** The address of a batch on this page. */
export const useBatchLink = () => {
  const ws = useWs();
  return (n: number) => ws.link(at({ kind: "guided", batch: n }));
};

/** "batch 2", "batches 2, 4", each a link to it. */
export function BatchLinks({ ns, capital = false }: { ns: number[]; capital?: boolean }) {
  const to = useBatchLink(), word = `${capital ? "B" : "b"}atch`;
  if (ns.length === 1) return <Link to={to(ns[0])}>{word} {ns[0]}</Link>;
  return <>{word}es {ns.map((n, i) => <Fragment key={n}>{i > 0 && ", "}<Link to={to(n)} aria-label={`Batch ${n}`}>{n}</Link></Fragment>)}</>;
}
