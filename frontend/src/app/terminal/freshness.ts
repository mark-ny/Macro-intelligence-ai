type Bar = { datetime: string; close: number };
type Frame = "5m" | "15m" | "1h" | "4h";
const minutes = { "5m": 5, "15m": 15, "1h": 60, "4h": 240 };

export function ageLabel(ms: number) {
  const m = Math.floor(ms / 60000);
  if (m < 1) return Math.floor(ms / 1000) + "s ago";
  if (m < 60) return m + "m ago";
  if (m < 1440) return Math.floor(m / 60) + "h " + m % 60 + "m ago";
  return Math.floor(m / 1440) + "d ago";
}

export function utc(ms: number) {
  return new Date(ms).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

export function completed(bar: Bar | undefined, frame: Frame, now: number) {
  if (!bar || !Number.isFinite(bar.close) || bar.close <= 0) return null;
  const end = Date.parse(bar.datetime) + minutes[frame] * 60000;
  if (!Number.isFinite(end) || end > now) return null;
  const age = now - end;
  const stale = age > Math.max(15, minutes[frame] * 2) * 60000;
  return { frame, end, price: bar.close, stale,
    label: frame + " close · " + utc(end) + " · " + ageLabel(age) + (stale ? " · Stale" : "") };
}

export function latestClose(series: Record<"5m" | "15m", Bar[]> | undefined, now: number) {
  const quarter = completed(series?.["15m"]?.at(-1), "15m", now);
  const five = completed(series?.["5m"]?.at(-1), "5m", now);
  return five && (!quarter || five.end > quarter.end) ? five : quarter;
}

export function chartLabel(bar: Bar | undefined, frame: Frame | "daily" | "weekly" | "monthly", now: number) {
  if (frame === "daily" || frame === "weekly" || frame === "monthly") {
    return bar ? "Last completed " + frame + " bar · " + bar.datetime.slice(0,10) : "No completed " + frame + " bars";
  }
  return completed(bar, frame, now)?.label ?? "No verified " + frame + " bars";
}

export function radarReady(model: { fresh: boolean; observed_at: string | null } | undefined, now: number) {
  if (!model?.fresh || !model.observed_at) return false;
  const age = now - Date.parse(model.observed_at);
  return age >= 0 && age <= 30 * 60000;
}

export type Bid = { bid: number; timestamp: string; fresh: boolean };
export function liveBid(quote: Bid | null | undefined, now: number) {
  if (quote?.fresh !== true || !Number.isFinite(quote.bid) || quote.bid <= 0) return null;
  const stamp = Date.parse(quote.timestamp);
  const age = now - stamp;
  return age >= 0 && age <= 30000 ? { price: quote.bid, label: "Live MT5 bid · " + utc(stamp) + " · " + ageLabel(age) } : null;
}
