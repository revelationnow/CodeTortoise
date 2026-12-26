import { Fragment } from "react";
import { prose } from "./text";

/** A sentence of the read, with what stands between backticks as code: always text, never markup. */
export default function Prose({ text }: { text: string }) {
  return <>{prose(text).map((p, i) => (p.code ? <code key={i}>{p.text}</code> : <Fragment key={i}>{p.text}</Fragment>))}</>;
}
