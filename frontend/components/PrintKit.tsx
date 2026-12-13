"use client";
import clsx from "clsx";
import { FileDown } from "lucide-react";
import { useEffect, useState } from "react";
import { PRODUCT_NAME } from "@/lib/api";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";

/** The Save as PDF button. It opens the browser's print window, where "Save as PDF" is chosen as the destination. Never shown on paper. */
export function SavePdfButton({ onClick, label = "Save as PDF", className }: { onClick: () => void; label?: string; className?: string }) {
  return (
    <button type="button" onClick={onClick} className={clsx("btn-secondary", className)}
      title="Opens your browser's print window. Choose “Save as PDF” as the destination.">
      <FileDown className="h-4 w-4" />{label}
    </button>
  );
}

/** A Save as PDF button that needs no page code: for pages with nothing to expand first (the privacy notice). */
export function SavePdfPageButton({ name, className }: { name: string; className?: string }) {
  const { save } = useSavePdf(() => pdfFileName([name]));
  return <SavePdfButton onClick={save} className={className} />;
}

/**
 * The heading of a saved PDF: product name, what the document is, who or what it covers, and when it was saved (India time).
 * It shows only on paper. The page's own heading and buttons are hidden there, so nothing is said twice.
 */
export function PrintHeader({ title, subtitle, note }: { title: string; subtitle?: string; note?: string }) {
  const [saved, setSaved] = useState("");
  useEffect(() => {
    const stamp = () => setSaved(`${new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" }).format(new Date())} IST`);
    stamp();
    window.addEventListener("beforeprint", stamp);
    return () => window.removeEventListener("beforeprint", stamp);
  }, []);
  return (
    <div className="mb-4 hidden print:block">
      <div className="flex items-baseline justify-between border-b-2 border-ink-800 pb-2">
        <div className="text-base font-bold text-ink-900">{PRODUCT_NAME}</div>
        <div className="text-xs text-ink-600">Saved {saved}</div>
      </div>
      <h1 className="mt-3 text-2xl font-extrabold text-ink-900">{title}</h1>
      {subtitle && <p className="mt-1 text-sm text-ink-700">{subtitle}</p>}
      {note && <p className="mt-2 text-xs font-semibold text-ink-700">{note}</p>}
    </div>
  );
}
