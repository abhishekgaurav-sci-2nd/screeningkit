/**
 * A safe, readable file name for a saved PDF (the browser uses the page title as the default name in its Save as PDF window).
 * Parts are joined with underscores, spaces become hyphens, characters that file systems refuse are dropped, and the date goes last,
 * for example "Candidate-report_Jane-Doe_Backend-Engineer_2026-12-07".
 */
export function pdfFileName(parts: (string | null | undefined)[], date: Date = new Date()): string {
  const clean = parts
    .map((p) => (p ?? "").replace(/[\\/:*?"<>|\u0000-\u001f]/g, "").trim().replace(/\s+/g, "-"))
    .filter(Boolean);
  const pad = (n: number) => String(n).padStart(2, "0");
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  const name = clean.join("_").slice(0, 100).replace(/[-_]+$/, "");  // long names are cut so the date always stays
  return name ? `${name}_${day}` : day;
}
