"use client";
import { ScrollText, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { FilterBar, FilterSearch } from "@/components/FilterBar";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { Badge, EmptyState, Reveal, Spinner, formatWhen } from "@/components/ui";
import { api, ApiError, AuditEntry } from "@/lib/api";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";

const TONE = (a: string): "green" | "red" | "amber" | "brand" | "neutral" =>
  a.endsWith("failed") ? "red" : a.startsWith("auth.") ? "brand" : a.startsWith("user.") ? "amber" : a.startsWith("integrity") || a.startsWith("decision") ? "green" : "neutral";

export default function AuditPage() {
  const [rows, setRows] = useState<AuditEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const { save } = useSavePdf(() => pdfFileName(["Audit-log"]));
  useEffect(() => { api<AuditEntry[]>("/admin/audit?limit=500").then(setRows).catch((e) => setError(e instanceof ApiError && e.status === 403 ? "Only admins can read the audit log." : "Could not load the audit log.")); }, []);
  const shown = useMemo(() => (rows ?? []).filter((r) => (r.actor + r.action + (r.target ?? "") + JSON.stringify(r.detail)).toLowerCase().includes(q.toLowerCase())), [rows, q]);

  if (error) return <div className="card"><EmptyState icon={<ScrollText className="h-7 w-7" />} title="Audit log unavailable">{error}</EmptyState></div>;
  if (!rows) return <div className="flex justify-center py-16"><Spinner className="h-8 w-8" /></div>;
  return (
    <div className="print-wide space-y-6">
      <PrintHeader title="Audit log" subtitle={`${shown.length} entr${shown.length === 1 ? "y" : "ies"}, newest first${q.trim() ? `, matching “${q.trim()}”` : ""}.`} note="Confidential. For administrators only." />
      <Reveal className="print:hidden"><div className="flex flex-wrap items-end justify-between gap-4">
        <div><h1 className="text-3xl font-extrabold">Audit log</h1><p className="mt-1 text-ink-500">Who did what, newest first. Sign-ins, account changes, decisions, rating changes and reinstatements. It cannot be edited.</p></div>
        <SavePdfButton onClick={save} />
      </div></Reveal>
      <FilterBar shown={`${shown.length} of ${rows.length} shown`}>
        <FilterSearch value={q} onChange={setQ} placeholder="Filter by person or action" label="Filter the audit log" />
      </FilterBar>
      <div className="card table-scroll">
        <table className="w-full min-w-[720px] text-left text-sm">
          <thead className="bg-ink-50 text-xs uppercase tracking-wide text-ink-500"><tr><th className="px-4 py-3">When</th><th className="px-4 py-3">Who</th><th className="px-4 py-3">Action</th><th className="px-4 py-3">Details</th></tr></thead>
          <tbody className="divide-y divide-ink-100">
            {shown.map((r) => (
              <tr key={r.id}><td className="whitespace-nowrap px-4 py-2.5 text-ink-500">{formatWhen(r.ts)}</td><td className="px-4 py-2.5 font-medium">{r.actor}</td>
                <td className="px-4 py-2.5"><Badge tone={TONE(r.action)}>{r.action}</Badge></td>
                <td className="max-w-md truncate px-4 py-2.5 text-xs text-ink-500" title={JSON.stringify(r.detail)}>{r.target ? <span className="mr-2 font-mono">{r.target.slice(0, 8)}</span> : null}{Object.keys(r.detail).length ? JSON.stringify(r.detail) : ""}</td></tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={4}><EmptyState icon={<ScrollText className="h-6 w-6" />} title="Nothing matches" /></td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
