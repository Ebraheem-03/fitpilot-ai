/** Plain formatting for the system-health page. `null` (no data) is always an en dash. */

export const NONE = "–";

export function ms(value: number | null): string {
  if (value === null) return NONE;
  if (value >= 1000) return `${(value / 1000).toFixed(value >= 10_000 ? 0 : 1)} s`;
  return `${Math.round(value)} ms`;
}

export function percent(value: number | null): string {
  return value === null ? NONE : `${Math.round(value * 100)}%`;
}

/** Errors as a share of requests, e.g. "1 (8%)". */
export function countWithShare(count: number, total: number): string {
  if (total === 0 || count === 0) return String(count);
  return `${count} (${Math.round((count / total) * 100)}%)`;
}

export function usd(value: number): string {
  if (value === 0) return "$0";
  return value < 0.01 ? `$${value.toFixed(5)}` : `$${value.toFixed(2)}`;
}

export function duration(seconds: number): string {
  const s = Math.floor(seconds);
  const d = Math.floor(s / 86_400);
  const h = Math.floor((s % 86_400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return `${d} d ${h} h`;
  if (h > 0) return `${h} h ${m} min`;
  if (m > 0) return `${m} min`;
  return `${s} s`;
}

export function codes(byCode: Record<string, number>): string {
  const entries = Object.entries(byCode);
  if (entries.length === 0) return NONE;
  return entries
    .sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
    .map(([code, n]) => `${code.replaceAll("_", " ")} ${n}`)
    .join(", ");
}
