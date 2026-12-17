export function formatExactNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return Math.trunc(value).toLocaleString("en-US");
}

export function formatCompactNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const n = Math.trunc(value);
  const abs = Math.abs(n);
  if (abs < 1000) return String(n);
  if (abs < 1_000_000) {
    const k = n / 1000;
    const str = k.toFixed(1).replace(/\.0$/, "");
    return `${str}K`;
  }
  if (abs < 1_000_000_000) {
    const m = n / 1_000_000;
    const str = m.toFixed(1).replace(/\.0$/, "");
    return `${str}M`;
  }
  const b = n / 1_000_000_000;
  const str = b.toFixed(1).replace(/\.0$/, "");
  return `${str}B`;
}

export function formatRelativeAsOf(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "Never";
  const sec = Math.max(0, Math.floor(ms / 1000));
  if (sec < 60) return "just now";
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`;
  return `${Math.floor(sec / 86400)}d ago`;
}
