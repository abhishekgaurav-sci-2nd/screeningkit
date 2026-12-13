// Every time in the product is Indian Standard Time (IST), whatever time zone the browser is set to.
// India has no daylight saving, so a fixed offset of 5 hours 30 minutes is exact.

export const IST_ZONE = "Asia/Kolkata";
const IST_OFFSET_MS = 5.5 * 3_600_000;

type Parts = { weekday?: "short" | "long"; day?: "numeric"; month?: "short"; year?: "numeric" };

/** For example "3 Dec 2026, 5:00 PM IST". */
export function formatIst(epochSeconds: number, parts: Parts = { day: "numeric", month: "short", year: "numeric" }): string {
  if (!Number.isFinite(epochSeconds) || epochSeconds < 946684800 || epochSeconds > 4102444800) return "date not set";  // years 2000 to 2100; never "Invalid Date"
  const text = new Date(epochSeconds * 1000).toLocaleString("en-IN", { timeZone: IST_ZONE, hour12: true, hour: "numeric", minute: "2-digit", ...parts });
  return `${text.replace(/\b(am|pm)\b/i, (m) => m.toUpperCase())} IST`;
}

/** The value for a datetime-local box, showing the IST wall clock for a moment in time. */
export function istInput(ms: number): string {
  return new Date(ms + IST_OFFSET_MS).toISOString().slice(0, 16);
}

/** What a datetime-local box holds (typed as IST) as a moment in time, for the server. */
export function istToIso(value: string): string {
  return new Date(`${value}:00+05:30`).toISOString();
}
