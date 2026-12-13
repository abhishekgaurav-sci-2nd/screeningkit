"use client";
import { QUESTION_TYPE_LABEL } from "@/lib/questionTypes";
import clsx from "clsx";
import { BookOpen, CheckCircle2, Download, FileUp, RotateCcw, Search, Trash2, Upload } from "lucide-react";
import { ChangeEvent, useCallback, useEffect, useMemo, useState } from "react";
import { FilterBar, FilterSearch } from "@/components/FilterBar";
import { useMe } from "@/components/StaffGate";
import { Badge, EmptyState, Modal, Reveal, Spinner, Toast, formatWhen } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { LEVELS, levelLabel } from "@/lib/levels";

type Q = { id: string; type: "mcq" | "theory" | "scenario"; skill: string; cluster: string; level: number; minutes: number; status: string; text: string; options?: string[]; answer?: string[]; rubric?: string[]; uploaded_at?: number; updated_at?: number };
/** "Uploaded 3 Nov 2026, 10:15" and, when the question changed after that, "Updated ..." under it. */
function When({ uploaded, updated }: { uploaded?: number; updated?: number }) {
  if (!uploaded) return <span className="text-ink-300">-</span>;
  return (
    <div className="whitespace-nowrap text-xs text-ink-500">
      <div>Uploaded {formatWhen(uploaded)}</div>
      {updated && updated - uploaded > 1 && <div className="text-ink-400">Updated {formatWhen(updated)}</div>}
    </div>
  );
}

type Listing = { total: number; questions: Q[] };
type CodingQ = { uploaded_at?: number; updated_at?: number; id: string; title: string; skill: string; level: number; status: string; prompt: string; visible_count: number; hidden_count: number;
  visible_tests: { input: string; expected: string }[]; hidden_tests: { input: string; expected: string }[] };
type CodingListing = { total: number; bank_total: number; status_counts: Record<string, number>; questions: CodingQ[] };
const STATUS_ORDER = ["approved", "draft", "in_review", "retired"];
const countsLine = (c: Record<string, number>) => STATUS_ORDER.filter((s) => (c[s] ?? 0) > 0).map((s) => `${c[s]} ${s.replace("_", " ")}`).join(" · ");
type Summary = { skills: { skill: string; cluster: string; types: Record<string, number>; levels: Record<string, number> }[]; levels: number[]; types: string[]; statuses: string[]; status_counts: Record<string, Record<string, number>>; skills_by_status: Record<string, number> };
type ImportResult = { valid: number; created: number; updated: number; unchanged: number; dry_run: boolean; errors: { row: number; id: string; message: string }[] };

const TYPE_LABEL: Record<string, string> = { mcq: QUESTION_TYPE_LABEL.mcq, theory: QUESTION_TYPE_LABEL.theory, scenario: QUESTION_TYPE_LABEL.scenario };
const STATUS_TONE: Record<string, "green" | "amber" | "neutral" | "red"> = { approved: "green", in_review: "amber", draft: "neutral", retired: "red" };

/** The level of a question. Admins and SMEs can change it from the list (the status stays as it is); everyone else just reads it. */
function LevelCell({ level, editable, onChange }: { level: number; editable: boolean; onChange: (l: number) => void }) {
  if (!editable) return <>{levelLabel(level)}</>;
  const options = LEVELS.includes(level) ? LEVELS : [level, ...LEVELS];  // an older question may carry a level that no longer exists: it stays selectable until corrected
  return (
    <select className="input !w-auto !py-1.5 text-sm" value={level} onChange={(e) => onChange(Number(e.target.value))} aria-label="Level">
      {options.map((l) => <option key={l} value={l}>{levelLabel(l)}</option>)}
    </select>
  );
}

export default function QuestionBankPage() {
  const { me } = useMe();
  const isAdmin = me.user.role === "admin";
  const isSme = me.user.role === "sme";  // a subject-matter expert: reads every question and approves drafts, nothing else (the server enforces it)
  const canApprove = isAdmin || isSme;
  const waiting = (q: { status: string }) => q.status === "draft" || (!isSme && q.status === "in_review");  // what the Approve all button covers
  const [data, setData] = useState<Listing | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [type, setType] = useState("");
  const [skill, setSkill] = useState("");
  const [level, setLevel] = useState("");
  const [status, setStatus] = useState("");
  const [query, setQuery] = useState("");
  const [codingLevel, setCodingLevel] = useState("");  // the coding tab keeps its own filters, apart from the questions tab
  const [codingStatus, setCodingStatusFilter] = useState("");
  const [codingQuery, setCodingQuery] = useState("");
  const [open, setOpen] = useState<Q | null>(null);
  const [view, setView] = useState<"questions" | "coding">("questions");
  const [coding, setCoding] = useState<CodingListing | null>(null);
  const questionTotals = useMemo(() => {
    const byStatus: Record<string, number> = {};
    Object.values(summary?.status_counts ?? {}).forEach((c) => Object.entries(c).forEach(([s, n]) => { byStatus[s] = (byStatus[s] ?? 0) + n; }));
    return { total: Object.values(byStatus).reduce((a, b) => a + b, 0), line: countsLine(byStatus) };
  }, [summary]);
  const [codingOpen, setCodingOpen] = useState<CodingQ | null>(null);
  const [importing, setImporting] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    const p = new URLSearchParams({ limit: "500" });
    if (type) p.set("type", type); if (skill) p.set("skill", skill); if (level) p.set("level", level); if (status) p.set("status", status); if (query.trim()) p.set("q", query.trim());
    return Promise.all([api<Listing>(`/question-bank?${p}`), api<Summary>("/question-bank/summary")])
      .then(([d, s]) => { setData(d); setSummary(s); }).catch(() => setError("Could not load the question bank."));
  }, [type, skill, level, status, query]);
  useEffect(() => { const t = setTimeout(() => void load(), 200); return () => clearTimeout(t); }, [load]);

  const loadCoding = useCallback(() => {
    const p = new URLSearchParams({ limit: "500" });
    if (codingLevel) p.set("level", codingLevel); if (codingStatus) p.set("status", codingStatus); if (codingQuery.trim()) p.set("q", codingQuery.trim());
    return api<CodingListing>(`/question-bank/coding?${p}`).then(setCoding).catch(() => setError("Could not load the coding questions."));
  }, [codingLevel, codingStatus, codingQuery]);
  useEffect(() => { if (view !== "coding") return; const t = setTimeout(() => void loadCoding(), 200); return () => clearTimeout(t); }, [view, loadCoding]);

  async function setCodingStatus(q: CodingQ, next: string) {
    try { await api(`/question-bank/coding/${encodeURIComponent(q.id)}/status`, { method: "POST", body: JSON.stringify({ status: next }) }); await loadCoding(); setToast(next === "retired" ? "Coding question retired" : q.status === "retired" ? "Coding question restored" : "Coding question approved"); }
    catch (e) { setToast(e instanceof ApiError ? e.message_text ?? "That did not work." : "That did not work."); }
  }
  async function exportCoding(format: "json" | "csv") {
    const r = await api<{ content: string }>(`/question-bank/coding/export?format=${format}`);
    const url = URL.createObjectURL(new Blob([r.content], { type: format === "json" ? "application/json" : "text/csv" }));
    const a = document.createElement("a"); a.href = url; a.download = `coding-questions.${format}`; a.click(); URL.revokeObjectURL(url);
  }

  async function changeQuestionLevel(q: Q, level: number) {
    try { await api(`/question-bank/${encodeURIComponent(q.id)}/level`, { method: "PUT", body: JSON.stringify({ level }) }); await load(); setToast(`Level changed to ${levelLabel(level)}`); }
    catch (e) { setToast(e instanceof ApiError ? e.message_text ?? "That did not work." : "That did not work."); }
  }
  async function changeCodingLevel(q: CodingQ, level: number) {
    try { await api(`/question-bank/coding/${encodeURIComponent(q.id)}/level`, { method: "PUT", body: JSON.stringify({ level }) }); await loadCoding(); setToast(`Level changed to ${levelLabel(level)}`); }
    catch (e) { setToast(e instanceof ApiError ? e.message_text ?? "That did not work." : "That did not work."); }
  }
  async function setQuestionStatus(q: Q, next: string) {
    try { await api(`/question-bank/${encodeURIComponent(q.id)}/status`, { method: "POST", body: JSON.stringify({ status: next }) }); await load(); setToast(next === "retired" ? "Question retired" : q.status === "retired" ? "Question restored" : "Question approved"); }
    catch (e) { setToast(e instanceof ApiError ? e.message_text ?? "That did not work." : "That did not work."); }
  }
  async function approveAll(coding: boolean, ids: string[]) {
    if (!window.confirm(`Approve ${ids.length} ${coding ? "coding " : ""}question${ids.length === 1 ? "" : "s"}? Approved questions are used in candidate tests.`)) return;
    try {
      const r = await api<{ changed: number }>(coding ? "/question-bank/coding/bulk-status" : "/question-bank/bulk-status", { method: "POST", body: JSON.stringify({ ids, status: "approved" }) });
      await (coding ? loadCoding() : load());
      setToast(`${r.changed} approved`);
    } catch (e) { setToast(e instanceof ApiError ? e.message_text ?? "That did not work." : "That did not work."); }
  }
  async function exportBank(format: "json" | "csv") {
    const r = await api<{ content: string }>(`/question-bank/export?format=${format}`);
    const url = URL.createObjectURL(new Blob([r.content], { type: format === "json" ? "application/json" : "text/csv" }));
    const a = document.createElement("a"); a.href = url; a.download = `question-bank.${format}`; a.click(); URL.revokeObjectURL(url);
  }

  if (error) return <div className="card"><EmptyState icon={<BookOpen className="h-7 w-7" />} title="Question bank unavailable">{error}</EmptyState></div>;
  if (!data || !summary) return <div className="flex justify-center py-16"><Spinner className="h-8 w-8" /></div>;

  return (
    <div className="space-y-6">
      <Reveal><div className="flex flex-wrap items-end justify-between gap-4">
        <div><h1 className="text-3xl font-extrabold">Question bank</h1>
          <p className="mt-1 text-ink-500">Every question has a type, a skill, a level (1 for freshers, 2 for 3 to 5 years, 3 for 6+ years) and a status. Only approved questions reach candidates.</p>
          {isSme && <p className="mt-1 text-sm font-semibold text-brand-700">You can read every question and approve the ones in draft. Anything else is done by an admin.</p>}</div>
        {isAdmin && <div className="flex flex-wrap gap-2">
          <button className="btn-secondary" onClick={() => (view === "coding" ? exportCoding("csv") : exportBank("csv"))}><Download className="h-4 w-4" />Export CSV</button>
          <button className="btn-secondary" onClick={() => (view === "coding" ? exportCoding("json") : exportBank("json"))}><Download className="h-4 w-4" />Export JSON</button>
          <button className="btn-primary" onClick={() => setImporting(true)}><Upload className="h-4 w-4" />Import {view === "coding" ? "coding questions" : "questions"}</button></div>}
      </div></Reveal>

      <div className="flex gap-1 border-b border-ink-200" role="tablist" aria-label="Kind of question">
        {([["questions", "Questions"], ["coding", "Coding questions"]] as const).map(([id, label]) => (
          <button key={id} role="tab" aria-selected={view === id} onClick={() => setView(id)}
            className={clsx("-mb-px border-b-2 px-4 py-2.5 text-sm font-semibold transition", view === id ? "border-brand-600 text-brand-700" : "border-transparent text-ink-500 hover:text-ink-800")}>{label}</button>))}
      </div>

      {view === "coding" && (
        <div className="card space-y-4 p-4">
          <p className="text-sm text-ink-500">Coding questions work in every language: the program reads the input and prints the answer. Each has example tests the candidate sees and hidden tests that are graded. Three are picked for each candidate by their skills and the role&apos;s level.</p>
          <FilterBar bare shown={coding ? `${coding.questions.length} shown` : undefined}>
            <FilterSearch value={codingQuery} onChange={setCodingQuery} placeholder="Search title, id or text" label="Search coding questions" className="sm:w-64" />
            <select className="input !w-auto" value={codingLevel} onChange={(e) => setCodingLevel(e.target.value)} aria-label="Level"><option value="">All levels</option>{LEVELS.map((l) => <option key={l} value={l}>{levelLabel(l)}</option>)}</select>
            <select className="input !w-auto" value={codingStatus} onChange={(e) => setCodingStatusFilter(e.target.value)} aria-label="Status"><option value="">Active</option>{["draft", "in_review", "approved", "retired"].map((x) => <option key={x} value={x}>{x.replace("_", " ")}</option>)}</select>
          </FilterBar>
          {coding && coding.status_counts && <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <div className="card border-brand-200 p-4"><div className="text-2xl font-extrabold">{coding.bank_total ?? coding.total}</div><div className="text-sm text-ink-500">Total coding questions</div></div>
            {STATUS_ORDER.map((s) => <div key={s} className="card p-4"><div className="text-2xl font-extrabold">{coding.status_counts[s] ?? 0}</div><div className="text-sm text-ink-500 capitalize">{s.replace("_", " ")}</div></div>)}</div>}
          {canApprove && coding && coding.questions.some(waiting) && (
            <div className="flex items-center justify-between gap-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
              <span>{coding.questions.filter(waiting).length} coding questions shown are waiting for approval.</span>
              <button className="btn-secondary" onClick={() => approveAll(true, coding.questions.filter(waiting).map((q) => q.id))}><CheckCircle2 className="h-4 w-4" />Approve all shown</button></div>)}
          {!coding ? <div className="flex justify-center py-8"><Spinner className="h-6 w-6" /></div> : (
            <div className="table-scroll">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead className="bg-ink-50 text-xs uppercase tracking-wide text-ink-500"><tr><th className="px-3 py-2">Question</th><th className="px-3 py-2">Skill</th><th className="px-3 py-2">Level</th><th className="px-3 py-2">Tests</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Uploaded</th>{isAdmin && <th className="px-3 py-2 text-right">Actions</th>}</tr></thead>
                <tbody className="divide-y divide-ink-100">
                  {coding.questions.length === 0 && <tr><td colSpan={7}><EmptyState icon={<Search className="h-6 w-6" />} title="No coding questions match">Try other filters{isAdmin ? ", or import a file." : "."}</EmptyState></td></tr>}
                  {coding.questions.map((q) => (
                    <tr key={q.id} className={clsx("hover:bg-ink-50", q.status === "retired" && "opacity-60")}>
                      <td className="max-w-md px-3 py-2"><button className="text-left font-medium text-ink-900 hover:text-brand-700" onClick={() => setCodingOpen(q)}>{q.title}</button><div className="text-xs text-ink-400">{q.id}</div></td>
                      <td className="px-3 py-2 font-semibold">{q.skill}</td><td className="px-3 py-2"><LevelCell level={q.level} editable={canApprove} onChange={(l) => changeCodingLevel(q, l)} /></td>
                      <td className="px-3 py-2 text-ink-500">{q.visible_count} shown, {q.hidden_count} hidden</td>
                      <td className="px-3 py-2"><Badge tone={STATUS_TONE[q.status] ?? "neutral"}>{q.status.replace("_", " ")}</Badge>{isSme && q.status === "draft" && <button className="btn-ghost ml-2 !py-0.5 text-emerald-700" onClick={() => setCodingStatus(q, "approved")}><CheckCircle2 className="h-4 w-4" />Approve</button>}</td>
                      <td className="px-3 py-2"><When uploaded={q.uploaded_at} updated={q.updated_at} /></td>
                      {isAdmin && <td className="whitespace-nowrap px-3 py-2 text-right">{q.status === "retired"
                        ? <button className="btn-ghost !py-1" onClick={() => setCodingStatus(q, "approved")}><RotateCcw className="h-4 w-4" />Restore</button>
                        : <>{q.status !== "approved" && <button className="btn-ghost !py-1 text-emerald-700" onClick={() => setCodingStatus(q, "approved")}><CheckCircle2 className="h-4 w-4" />Approve</button>}
                          <button className="btn-ghost !py-1 text-red-600" onClick={() => setCodingStatus(q, "retired")}><Trash2 className="h-4 w-4" />Retire</button></>}</td>}
                    </tr>))}
                </tbody>
              </table>
            </div>)}
          <p className="text-xs text-ink-500">Showing {coding?.questions.length ?? 0} of {coding?.total ?? 0}.</p>
        </div>
      )}
      <Modal open={codingOpen !== null} onClose={() => setCodingOpen(null)} title={codingOpen ? `${codingOpen.title} · ${codingOpen.skill} · ${levelLabel(codingOpen.level)}` : ""}>
        {codingOpen && <div className="space-y-3 text-sm">
          <p className="whitespace-pre-wrap">{codingOpen.prompt}</p>
          <div className="text-xs font-semibold uppercase tracking-wide text-ink-400">Tests the candidate sees</div>
          {codingOpen.visible_tests.map((t, i) => <div key={i} className="rounded-lg bg-ink-50 p-2 font-mono text-xs"><div>Input: <span className="whitespace-pre-wrap">{JSON.stringify(t.input)}</span></div><div>Expected: {JSON.stringify(t.expected)}</div></div>)}
          <div className="text-xs font-semibold uppercase tracking-wide text-ink-400">Hidden tests ({codingOpen.hidden_tests.length})</div>
          {codingOpen.hidden_tests.map((t, i) => <div key={i} className="rounded-lg bg-ink-50 p-2 font-mono text-xs"><div className="truncate">Input: {JSON.stringify(t.input)}</div><div>Expected: {JSON.stringify(t.expected)}</div></div>)}
        </div>}
      </Modal>

      {view === "questions" && <>
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="card border-brand-200 p-4"><div className="text-2xl font-extrabold">{questionTotals.total}</div><div className="text-sm text-ink-500">Total questions</div>
          {questionTotals.line && <div className="mt-1 text-xs text-ink-500">{questionTotals.line}</div>}</div>
        {[...["mcq", "theory", "scenario"].map((t) => ({ label: TYPE_LABEL[t], counts: summary.status_counts?.[t] ?? {} })),
          { label: "Skills", counts: summary.skills_by_status ?? {} }].map(({ label, counts }) => {
          const waiting = ["draft", "in_review"].map((s) => [s, counts[s] ?? 0] as const).filter(([, n]) => n > 0);
          return (
            <div key={label} className="card p-4"><div className="text-2xl font-extrabold">{counts.approved ?? 0}</div><div className="text-sm text-ink-500">{label} (approved)</div>
              {waiting.length > 0 && <div className="mt-1 text-xs font-semibold text-amber-700">{waiting.map(([s, n]) => `${n} ${s.replace("_", " ")}`).join(" · ")}</div>}</div>);
        })}
      </div>

      <div className="card space-y-4 p-4">
        <FilterBar bare shown={`${data.questions.length} shown`}>
          <FilterSearch value={query} onChange={setQuery} placeholder="Search text or id" label="Search questions" className="sm:w-64" />
          <select className="input !w-auto max-w-[10rem]" value={type} onChange={(e) => setType(e.target.value)} aria-label="Type"><option value="">All types</option>{summary.types.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}</select>
          <select className="input !w-auto max-w-[10rem]" value={skill} onChange={(e) => setSkill(e.target.value)} aria-label="Skill"><option value="">All skills</option>{summary.skills.map((s) => <option key={s.skill} value={s.skill}>{s.skill}</option>)}</select>
          <select className="input !w-auto max-w-[11rem]" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Level"><option value="">All levels</option>{summary.levels.map((l) => <option key={l} value={l}>{levelLabel(l)}</option>)}</select>
          <select className="input !w-auto" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="">Active</option>{summary.statuses.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select>
        </FilterBar>
        {canApprove && data.questions.some(waiting) && (
          <div className="flex items-center justify-between gap-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
            <span>{data.questions.filter(waiting).length} questions shown are waiting for approval. Filter by status, type, skill or level first to approve a group.</span>
            <button className="btn-secondary" onClick={() => approveAll(false, data.questions.filter(waiting).map((q) => q.id))}><CheckCircle2 className="h-4 w-4" />Approve all shown</button></div>)}
        <div className="table-scroll">
          <table className="w-full min-w-[820px] text-left text-sm">
            <thead className="bg-ink-50 text-xs uppercase tracking-wide text-ink-500"><tr><th className="px-3 py-2">Question</th><th className="px-3 py-2">Type</th><th className="px-3 py-2">Skill</th><th className="px-3 py-2">Level</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Uploaded</th>{isAdmin && <th className="px-3 py-2 text-right">Actions</th>}</tr></thead>
            <tbody className="divide-y divide-ink-100">
              {data.questions.length === 0 && <tr><td colSpan={7}><EmptyState icon={<Search className="h-6 w-6" />} title="No questions match">Try other filters{isAdmin ? ", or import a file." : "."}</EmptyState></td></tr>}
              {data.questions.map((q) => (
                <tr key={q.id} className={clsx("hover:bg-ink-50", q.status === "retired" && "opacity-60")}>
                  <td className="max-w-md px-3 py-2"><button className="text-left font-medium text-ink-900 hover:text-brand-700" onClick={() => setOpen(q)}>{q.text}</button><div className="text-xs text-ink-400">{q.id}{q.cluster ? ` · ${q.cluster}` : ""}</div></td>
                  <td className="px-3 py-2">{TYPE_LABEL[q.type]}</td><td className="px-3 py-2 font-semibold">{q.skill}</td><td className="px-3 py-2"><LevelCell level={q.level} editable={canApprove} onChange={(l) => changeQuestionLevel(q, l)} /></td>
                  <td className="px-3 py-2"><Badge tone={STATUS_TONE[q.status] ?? "neutral"}>{q.status.replace("_", " ")}</Badge>{isSme && q.status === "draft" && <button className="btn-ghost ml-2 !py-0.5 text-emerald-700" onClick={() => setQuestionStatus(q, "approved")}><CheckCircle2 className="h-4 w-4" />Approve</button>}</td>
                  <td className="px-3 py-2"><When uploaded={q.uploaded_at} updated={q.updated_at} /></td>
                  {isAdmin && <td className="whitespace-nowrap px-3 py-2 text-right">{q.status === "retired"
                    ? <button className="btn-ghost !py-1" onClick={() => setQuestionStatus(q, "approved")}><RotateCcw className="h-4 w-4" />Restore</button>
                    : <>{q.status !== "approved" && <button className="btn-ghost !py-1 text-emerald-700" onClick={() => setQuestionStatus(q, "approved")}><CheckCircle2 className="h-4 w-4" />Approve</button>}
                      <button className="btn-ghost !py-1 text-red-600" onClick={() => setQuestionStatus(q, "retired")}><Trash2 className="h-4 w-4" />Retire</button></>}</td>}
                </tr>))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-ink-500">Showing {data.questions.length} of {data.total}.</p>
      </div>
      </>}

      <Modal open={open !== null} onClose={() => setOpen(null)} title={open ? `${TYPE_LABEL[open.type]} · ${open.skill} · ${levelLabel(open.level)}` : ""}>
        {open && <div className="space-y-3 text-sm">
          <p className="text-base font-medium">{open.text}</p>
          {open.options && <ul className="space-y-1">{open.options.map((o) => <li key={o} className={clsx("rounded-lg border p-2", open.answer?.includes(o) ? "border-emerald-300 bg-emerald-50" : "border-ink-200")}>{o}{open.answer?.includes(o) && <span className="ml-2 text-xs font-semibold text-emerald-700">correct</span>}</li>)}</ul>}
          {open.rubric && <ol className="space-y-1">{open.rubric.map((r, i) => <li key={i} className="rounded-lg bg-ink-50 p-2"><span className="font-semibold">{i + 1}.</span> {r}</li>)}</ol>}
          <p className="text-xs text-ink-500">Suggested time: {open.minutes ? `${open.minutes} minutes` : "round default"}</p>
        </div>}
      </Modal>
      {importing && <ImportModal coding={view === "coding"} onClose={() => setImporting(false)} onDone={(m) => { setImporting(false); setToast(m); void load(); void loadCoding(); }} />}
      <Toast message={toast} onDone={() => setToast(null)} />
    </div>
  );
}

function ImportModal({ onClose, onDone, coding = false }: { onClose: () => void; onDone: (message: string) => void; coding?: boolean }) {
  const root = coding ? "/question-bank/coding" : "/question-bank";
  const [format, setFormat] = useState<"csv" | "json">("csv");
  const [content, setContent] = useState("");
  const [fileName, setFileName] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function pick(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0]; if (!f) return;
    setFileName(f.name); setFormat(f.name.toLowerCase().endsWith(".json") ? "json" : "csv"); setContent(await f.text()); setResult(null); setProblem(null);
  }
  async function template(kind: "csv" | "json" = "csv") {
    const t = await api<{ csv?: string; json?: string }>(`${root}/template`);
    const text = (kind === "json" ? t.json : t.csv) ?? "";
    const url = URL.createObjectURL(new Blob([text], { type: kind === "json" ? "application/json" : "text/csv" }));
    const a = document.createElement("a"); a.href = url; a.download = `${coding ? "coding-question" : "question"}-template.${kind}`; a.click(); URL.revokeObjectURL(url);
  }
  async function run(dry: boolean) {
    setBusy(true); setProblem(null);
    try {
      const r = await api<ImportResult>(`${root}/import`, { method: "POST", body: JSON.stringify({ format, content, dry_run: dry }) });
      setResult(r);
      if (!dry && r.errors.length === 0) onDone(`${r.created} added, ${r.updated} updated, ${r.unchanged} unchanged`);
    } catch (e) { setProblem(e instanceof ApiError ? String(e.detail) : "That did not work."); } finally { setBusy(false); }
  }

  return (
    <Modal open onClose={onClose} title={coding ? "Import coding questions" : "Import questions"}>
      <div className="space-y-4 text-sm">
        {coding && <p className="rounded-lg bg-ink-50 p-3 text-xs text-ink-600">CSV: one row per test. Type the id, title, skill, level and prompt on the first row of a question, then add a row for each test with <b>test_type</b> set to <b>example</b> (the candidate sees it) or <b>hidden</b> (used for grading), plus the <b>input</b> and the <b>expected</b> output. Rows with the same id belong to one question. A cell can hold several lines (in Excel, press Alt+Enter).</p>}
        {!coding && <div className="rounded-lg bg-ink-50 p-3 text-xs text-ink-600">
          <div className="font-semibold text-ink-700">Use one of these in the <b>type</b> column</div>
          <ul className="mt-1 space-y-0.5">
            <li><b>mcq</b>: {QUESTION_TYPE_LABEL.mcq}. Needs <b>options</b> and <b>answer</b>, separated by |.</li>
            <li><b>theory</b>: {QUESTION_TYPE_LABEL.theory}. Needs 4 <b>rubric</b> anchors, separated by |.</li>
            <li><b>scenario</b>: {QUESTION_TYPE_LABEL.scenario}. Needs 4 <b>rubric</b> anchors, separated by |.</li>
          </ul>
          <p className="mt-1">{QUESTION_TYPE_LABEL.coding} questions use their own file: open the Coding tab and import there. An older file that says <b>spoken</b> is read as <b>scenario</b>.</p>
        </div>}
        <p className="text-ink-500">Upload a CSV or JSON file. New questions are saved as drafts, then approved here. A question with the same id that you changed in the file is updated and goes back to draft; one you did not change is left as it is, approval included. Rows with a problem are listed and skipped; the rest are saved.</p>
        <div className="flex flex-wrap items-center gap-3">
          <label className="btn-secondary cursor-pointer"><FileUp className="h-4 w-4" />Choose a file<input type="file" accept=".csv,.json" className="hidden" onChange={pick} /></label>
          <button className="btn-ghost" onClick={() => template("csv")}><Download className="h-4 w-4" />Download a CSV template</button>
          {coding && <button className="btn-ghost" onClick={() => template("json")}><Download className="h-4 w-4" />JSON template</button>}
          {fileName && <span className="text-ink-500">{fileName} ({format.toUpperCase()})</span>}
        </div>
        <textarea className="input font-mono text-xs" rows={6} value={content} onChange={(e) => { setContent(e.target.value); setResult(null); }} placeholder="…or paste the file contents here" aria-label="File contents" />
        {problem && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">{problem}</p>}
        {result && <div className={clsx("rounded-lg p-3", result.errors.length ? "bg-amber-50 text-amber-900" : "bg-emerald-50 text-emerald-800")}>
          <div className="font-semibold">{result.dry_run ? "Check complete" : "Import complete"}: {result.valid} valid{result.dry_run ? "" : `, ${result.created} added, ${result.updated} updated (back to draft), ${result.unchanged} unchanged`}, {result.errors.length} with problems.</div>
          {result.errors.length > 0 && <ul className="mt-2 max-h-40 list-disc space-y-1 overflow-auto pl-5">{result.errors.map((er) => <li key={er.row}>Row {er.row}{er.id ? ` (${er.id})` : ""}: {er.message}</li>)}</ul>}</div>}
        <div className="flex justify-end gap-3">
          <button className="btn-ghost" onClick={onClose}>Close</button>
          <button className="btn-secondary" disabled={busy || !content.trim()} onClick={() => run(true)}>Check only</button>
          <button className="btn-primary" disabled={busy || !content.trim()} onClick={() => run(false)}>{busy && <Spinner className="h-4 w-4 text-white" />}Import</button>
        </div>
      </div>
    </Modal>
  );
}
