import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Opens the browser's print window with the page title set to the file name, so "Save as PDF" suggests a good name.
 * Closed "details" sections (rubrics, the consent text) are opened for the print so the PDF holds everything, then put back.
 */
export function openPrintDialog(fileName: string) {
  const oldTitle = document.title;
  const closed = Array.from(document.querySelectorAll("details")).filter((d) => !d.open);
  closed.forEach((d) => { d.open = true; });
  document.title = fileName;
  window.addEventListener("afterprint", () => {
    document.title = oldTitle;
    closed.forEach((d) => { d.open = false; });
  }, { once: true });
  window.print();
}

/**
 * Save as PDF for a page. `save()` switches `printing` on, waits `settleMs` for the page to draw whatever the PDF needs and for animations to
 * finish, then opens the print window. `printing` goes off again when the window closes, whether the person saved or cancelled.
 * Pages use `printing` to show everything (every tab, every row) instead of only what is on screen.
 */
export function useSavePdf(fileName: () => string, settleMs = 120) {
  const [printing, setPrinting] = useState(false);
  const name = useRef(fileName);
  name.current = fileName;

  useEffect(() => {
    const done = () => setPrinting(false);
    window.addEventListener("afterprint", done);
    return () => window.removeEventListener("afterprint", done);
  }, []);

  const save = useCallback(() => {
    setPrinting(true);
    window.setTimeout(() => openPrintDialog(name.current()), settleMs);
  }, [settleMs]);

  return { printing, save };
}
