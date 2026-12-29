/** A time of the server in the reader's own time zone, as the app writes dates. `zone`: for the tests. */
function parts(iso: string, zone?: string): Record<string, string> | null {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return null;
  return Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(at).map((p) => [p.type, p.value]));
}
/** "2026-12-28" */
export function dayOf(iso: string, zone?: string): string {
  const p = parts(iso, zone);
  return p ? `${p.year}-${p.month}-${p.day}` : iso.slice(0, 10);
}
/** "2026-12-28 18:05" */
export function minuteOf(iso: string, zone?: string): string {
  const p = parts(iso, zone);
  return p ? `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}` : iso.replace("T", " ").slice(0, 16);
}
