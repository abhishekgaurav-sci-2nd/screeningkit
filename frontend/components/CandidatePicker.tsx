"use client";
import { AlertTriangle, FileText, Pencil, Search, UserPlus } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CandidateFormModal } from "@/components/CandidateFormModal";
import { formatWhen, Spinner } from "@/components/ui";
import { api, CandidateRecord } from "@/lib/api";
import { useScope } from "@/lib/scope";

/** Find a candidate we already have (by first name, last name, email or number), or add a new one. People already on the requirement are not offered. */
export function CandidatePicker({ roleId, value, onChange }: { roleId: string; value: CandidateRecord | null; onChange: (c: CandidateRecord | null) => void }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<CandidateRecord[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [form, setForm] = useState<{ edit: boolean } | null>(null);
  const { href } = useScope();

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) { setResults(null); return; }
    setSearching(true);
    const t = setTimeout(() => api<{ candidates: CandidateRecord[] }>(`/candidates/search?q=${encodeURIComponent(q)}&role_id=${roleId}`)
      .then((r) => setResults(r.candidates)).catch(() => setResults([])).finally(() => setSearching(false)), 250);
    return () => clearTimeout(t);
  }, [query, roleId]);

  const modal = (
    <CandidateFormModal open={form !== null} candidate={form?.edit ? value : null} roleId={roleId} onClose={() => setForm(null)}
      onSaved={(c) => { setForm(null); onChange(c); setQuery(""); }} onUse={(c) => { setForm(null); onChange(c); setQuery(""); }} />
  );

  if (value) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-brand-200 bg-brand-50/60 p-4">
        <div className="min-w-0"><div className="font-bold">{value.name}</div>
          <div className="truncate text-sm text-ink-600">{value.email} · {value.phone}</div>
          {value.resume && <div className="mt-1 flex items-center gap-1 text-xs text-ink-500"><FileText className="h-3.5 w-3.5" />{value.resume.name}</div>}</div>
        <div className="flex gap-2">
          <button type="button" className="btn-ghost !py-1.5" onClick={() => setForm({ edit: true })}><Pencil className="h-4 w-4" /> Edit</button>
          <button type="button" className="btn-secondary !py-1.5" onClick={() => onChange(null)}>Change candidate</button></div>
        {modal}
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" />
        <input className="input pl-9" type="search" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Find a candidate"
          placeholder="Find a candidate by name, email or number" />
        {searching && <Spinner className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2" />}</div>
      {query.trim().length === 1 && <p className="text-sm text-ink-500">Type at least 2 characters to search.</p>}
      {results !== null && results.length > 0 && (
        <ul className="divide-y divide-ink-100 rounded-lg border border-ink-200">
          {results.map((c) => c.on_requirement ? (
            <li key={c.id} className="bg-amber-50/70 px-3 py-2.5">
              <div className="min-w-0"><div className="truncate font-semibold">{c.name}</div><div className="truncate text-xs text-ink-500">{c.email} · {c.phone}</div></div>
              <div role="status" className="mt-2 flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-100 px-3 py-2 text-sm text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span><strong>Already on this requirement. Cannot be invited again.</strong>{" "}
                  Current status: <strong>{c.requirement_status_label}</strong>
                  {c.invited_at ? <>, invited {formatWhen(c.invited_at)}</> : null}
                  {c.open_link ? " with a 24-hour link" : c.test_at ? <>, test slot {formatWhen(c.test_at)}</> : null}.{" "}
                  To send a new link or time, use Resend invite on the <Link className="font-semibold underline" href={href("/recruiter")}>dashboard</Link>.</span>
              </div>
            </li>
          ) : (
            <li key={c.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <div className="min-w-0"><div className="truncate font-semibold">{c.name}</div><div className="truncate text-xs text-ink-500">{c.email} · {c.phone}</div></div>
              <button type="button" className="btn-secondary !py-1.5" onClick={() => onChange(c)}>Add to this requirement</button>
            </li>))}
        </ul>)}
      {results !== null && results.length === 0 && !searching && <p className="text-sm text-ink-500">No candidate matches. You can add a new one.</p>}
      <button type="button" className="btn-secondary" onClick={() => setForm({ edit: false })}><UserPlus className="h-4 w-4" /> Add a new candidate</button>
      {modal}
    </div>
  );
}
