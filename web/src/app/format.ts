const pad = (n: number) => String(n).padStart(2, "0");

/** "2026-12-03 06:00 UTC" from an ISO timestamp. */
export function formatUtc(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const date = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
  return `${date} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

/** Solve time: "0.02 s", "1.8 s", "12 s". */
export function formatSolveTime(ms: number): string {
  const s = ms / 1000;
  if (s < 0.1) return `${s.toFixed(2)} s`;
  if (s < 10) return `${s.toFixed(1)} s`;
  return `${Math.round(s)} s`;
}
