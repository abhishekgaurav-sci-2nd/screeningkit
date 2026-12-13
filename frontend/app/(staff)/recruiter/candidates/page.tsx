"use client";
import { FilterBar, FilterSearch } from "@/components/FilterBar";
import { SearchSelect } from "@/components/SearchSelect";
import { FileText, Pencil, UserPlus, Users } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CandidateFormModal } from "@/components/CandidateFormModal";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { Badge, EmptyState, Reveal, Spinner, Toast, formatWhen } from "@/components/ui";
import { api, CandidateEntry, resumeUrl } from "@/lib/api";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";
import { useScope } from "@/lib/scope";

type Tone = "neutral" | "brand" | "green" | "amber" | "red" | "violet";
const TONE: Record<string, Tone> = {
  not_invited: "neutral", invited: "brand", no_show: "neutral", link_opened: "brand", in_test: "amber", not_finished: "red", test_done: "brand", test_ended: "red", interview_scheduled: "amber", in_process: "brand",
  selected: "green", rejected: "red", withdrawn: "amber", backed_out: "amber", another_selected: "violet",
};

type Payload = { candidates: CandidateEntry[]; statuses: { id: string; label: string }[]; clients: string[] };

export default function CandidatesPage() {
  const { href } = useScope();
  const [data, setData] = useState<Payload | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [client, setClient] = useState("");
  const [status, setStatus] = useState("");
  const [form, setForm] = useState<{ candidate: CandidateEntry | null } | null>(null);  // the add or edit form, when open
  const [toast, setToast] = useState<string | null>(null);
  const clearToast = useCallback(() => setToast(null), []);
  const { save } = useSavePdf(() => pdfFileName(["Candidates", client, status]));

  const load = useCallback(() => api<Payload>("/candidates").then(setData).catch(() => setFailed(true)), []);
  useEffect(() => {
    void load();
    const t = setInterval(load, 15000);  // statuses change as people are marked on the client pages
    return () => clearInterval(t);
  }, [load]);

  if (failed) return <div className="card"><EmptyState icon={<Users className="h-7 w-7" />} title="Could not load the candidates">Check that the backend is running, then reload the page.</EmptyState></div>;
  if (!data) return <div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  const q = query.trim().toLowerCase();
  const rows = data.candidates.filter((c) => (!q || c.name.toLowerCase().includes(q) || c.email.toLowerCase().includes(q))
    && (!client || c.clients.includes(client)) && (!status || c.status === status));

  return (
    <div className="print-wide mx-auto max-w-6xl space-y-6">
      <PrintHeader title="Candidates" subtitle={`${rows.length} of ${data.candidates.length} candidates${client ? `, client ${client}` : ""}${status ? `, status ${data.statuses.find((s) => s.id === status)?.label ?? status}` : ""}${q ? `, matching “${query.trim()}”` : ""}.`} note="Contains personal data. Handle as confidential." />
      <Reveal className="print:hidden">
        <h1 className="text-3xl font-extrabold">Candidates</h1>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <p className="text-ink-500">{data.candidates.length} candidate{data.candidates.length === 1 ? "" : "s"}. Each email is one candidate, whatever number of requirements they are on.</p>
          <div className="flex gap-2"><SavePdfButton onClick={save} />
            <button className="btn-primary" onClick={() => setForm({ candidate: null })}><UserPlus className="h-4 w-4" /> Add candidate</button></div>
        </div>
      </Reveal>
      <FilterBar shown={`${rows.length} of ${data.candidates.length} shown`}>
        <FilterSearch value={query} onChange={setQuery} placeholder="Search by name or email" label="Search candidates" />
        <SearchSelect className="min-w-[12rem]" label="Client" searchLabel="Search clients" value={client} onChange={setClient}
          options={[{ value: "", label: "All clients" }, ...data.clients.map((c) => ({ value: c, label: c }))]} />
        <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
          <option value="">All statuses</option>{data.statuses.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
      </FilterBar>
      <div className="card table-scroll">
        <table className="w-full min-w-[44rem] text-sm">
          <thead className="border-b border-ink-100 text-left text-xs uppercase tracking-wide text-ink-500">
            <tr><th className="px-5 py-3">Candidate</th><th className="px-3 py-3">Client</th><th className="px-3 py-3">Role</th><th className="px-3 py-3">Status</th><th className="px-3 py-3">Test / interview</th><th className="px-5 py-3 text-right print:hidden">Actions</th></tr></thead>
          <tbody className="divide-y divide-ink-100">
            {rows.map((c) => (
              <tr key={c.email}>
                <td className="px-5 py-3">{c.session_id ? <Link href={href(`/recruiter/sessions/${c.session_id}`)} className="font-bold text-brand-700 hover:underline">{c.name}</Link> : <span className="font-bold">{c.name}</span>}
                  <div className="text-xs text-ink-500">{c.email}</div><div className="text-xs text-ink-500">{c.phone}</div></td>
                <td className="px-3 py-3">{c.clients.join(", ") || "–"}</td>
                <td className="px-3 py-3" title={c.roles.map((r) => `${r.title} (${r.client})`).join(", ")}>{c.roles.length === 0 ? "–" : c.roles.length === 1 ? c.roles[0].title : `${c.roles.length} roles`}</td>
                <td className="px-3 py-3"><Badge tone={TONE[c.status] ?? "neutral"}>{c.status_label}</Badge></td>
                <td className="px-3 py-3 text-ink-600">{c.status === "interview_scheduled" && c.interview_at ? `Interview: ${formatWhen(c.interview_at)}` : c.test_at ? `Test: ${formatWhen(c.test_at)}` : "–"}</td>
                <td className="px-5 py-3 print:hidden"><div className="flex items-center justify-end gap-2">
                  {c.resume && <a className="btn-ghost !p-1.5" href={resumeUrl(c.id)} target="_blank" rel="noreferrer" title={`Resume: ${c.resume.name}`} aria-label={`Open the resume of ${c.name}`}><FileText className="h-4 w-4" /></a>}
                  <button className="btn-secondary !py-1.5" onClick={() => setForm({ candidate: c })}><Pencil className="h-4 w-4" /> Edit</button></div></td>
              </tr>))}
          </tbody>
        </table>
        {rows.length === 0 && (data.candidates.length === 0
          ? <EmptyState icon={<Users className="h-7 w-7" />} title="No candidates yet">Add a candidate here, or invite one to a role, and they will appear in this list.</EmptyState>
          : <p className="p-6 text-sm text-ink-500">No candidate matches.</p>)}
      </div>
      <CandidateFormModal open={form !== null} candidate={form?.candidate ?? null} onClose={() => setForm(null)}
        onSaved={(c, note) => { setForm(null); setToast(note ?? `${c.name} was saved.`); void load(); }} />
      <Toast message={toast} onDone={clearToast} />
    </div>
  );
}
