"use client";
import clsx from "clsx";
import { AlertTriangle, CheckCircle2, Database, Pencil, PlayCircle, PlusCircle, RotateCcw, Search, SlidersHorizontal, UserPlus, Users, Activity } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { Avatar, Badge, EmptyState, ProgressBar, Reveal, Spinner, STATUS_COLOR, StatCard, StatusBadge, Toast, formatSlot, formatWhen, statusLabel } from "@/components/ui";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { ResendInviteDialog } from "@/components/ResendInviteDialog";
import { api, CandidateRow, Dashboard, Status } from "@/lib/api";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";
import { useScope } from "@/lib/scope";

const FILTERS: { id: "all" | Status; label: string }[] = [
  { id: "all", label: "All" }, { id: "invited", label: "Invited" }, { id: "opened", label: "Link opened" }, { id: "mcq", label: "Knowledge questions" },
  { id: "interview", label: "In interview" }, { id: "coding", label: "Coding" }, { id: "completed", label: "Completed" }, { id: "incomplete", label: "Not completed" },
  { id: "ended", label: "Ended" }, { id: "no_show", label: "Did not appear" },
];

function IntegrityCell({ row }: { row: CandidateRow }) {
  const { warnings, ended, typing_flags } = row.integrity;
  if (!row.session_id) return <span className="text-ink-300">–</span>;
  if (ended) return <Badge tone="red"><AlertTriangle className="h-3 w-3" />Ended</Badge>;
  if (warnings + typing_flags === 0) return <Badge tone="green"><CheckCircle2 className="h-3 w-3" />Clear</Badge>;
  return <Badge tone="amber"><AlertTriangle className="h-3 w-3" />{warnings + typing_flags} flag{warnings + typing_flags === 1 ? "" : "s"}</Badge>;
}

export default function RecruiterDashboard() {
  const router = useRouter();
  const { demo, href } = useScope();
  const [data, setData] = useState<Dashboard | null>(null);
  const [filter, setFilter] = useState<"all" | Status>("all");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);
  const [roleQuery, setRoleQuery] = useState("");
  const [roleLimit, setRoleLimit] = useState(6);
  const [resending, setResending] = useState<CandidateRow | null>(null);  // a candidate who did not appear, being sent a new time
  const [emailOn, setEmailOn] = useState(false);
  const { save } = useSavePdf(() => pdfFileName(["Dashboard", filter === "all" ? "" : FILTERS.find((f) => f.id === filter)?.label]));  // the PDF is the candidate table only

  const [loadError, setLoadError] = useState(false);
  const load = useCallback(() => api<Dashboard>("/dashboard").then((d) => { setData(d); setLoadError(false); }).catch(() => setLoadError(true)), []);
  useEffect(() => {
    setMounted(true);
    void load();
    api<{ email_enabled?: boolean }>("/settings/defaults").then((d) => setEmailOn(Boolean(d.email_enabled))).catch(() => setEmailOn(false));
    const id = setInterval(load, 5000); // live refresh
    return () => clearInterval(id);
  }, [load]);

  async function run(label: string, fn: () => Promise<unknown>, message: string) {
    setBusy(label);
    try { await fn(); await load(); setToast(message); } catch (e) { setToast(String(e)); } finally { setBusy(null); }
  }

  const rows = useMemo(() => (data?.candidates ?? []).filter((r) =>
    (filter === "all" || r.status === filter) &&
    (r.name + r.email + r.role_title).toLowerCase().includes(query.toLowerCase())), [data, filter, query]);

  if (!data && loadError) return <div className="card"><EmptyState icon={<AlertTriangle className="h-7 w-7" />} title="Could not load the dashboard">The server did not answer correctly. Check that the backend is running and its database is up to date, then reload the page.</EmptyState></div>;
  if (!data) return <div className="flex min-h-[40vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;
  const rq = roleQuery.trim().toLowerCase();
  const matchingRoles = data.roles.slice().reverse().filter((r) => !rq || r.title.toLowerCase().includes(rq) || r.skills.some((x) => x.includes(rq)));  // newest first
  const shownRoles = matchingRoles.slice(0, roleLimit);
  const empty = data.stats.candidates === 0;
  const chartStatuses = data.status_breakdown;
  const pie = chartStatuses.filter((s) => s.count > 0);

  return (
    <div className="print-wide space-y-8">
      <PrintHeader title="Candidates" subtitle={`${rows.length} candidate${rows.length === 1 ? "" : "s"}. Filter: ${FILTERS.find((f) => f.id === filter)?.label ?? "All"}${query.trim() ? `, matching “${query.trim()}”` : ""}.`} note="Contains personal data. Handle as confidential." />
      <Reveal className="print:hidden">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-extrabold">Recruiter dashboard</h1>
            <p className="mt-1 flex items-center gap-2 text-ink-500">
              <span className="relative flex h-2.5 w-2.5"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" /><span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" /></span>
              Live. Updates every few seconds.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {demo && (
              <button className="btn-secondary" disabled={busy !== null} onClick={() => run("seed", () => api("/sandbox/seed", { method: "POST" }), "Sample data loaded")}>
                {busy === "seed" ? <Spinner className="h-4 w-4" /> : <Database className="h-4 w-4" />} Load sample data
              </button>
            )}
            <Link href={href("/recruiter/roles/new")} className="btn-secondary"><PlusCircle className="h-4 w-4" /> New role</Link>
            <Link href={href("/recruiter/invite")} className="btn-primary"><UserPlus className="h-4 w-4" /> Invite candidate</Link>
          </div>
        </div>
      </Reveal>

      {empty ? (
        <div className="card">
          <EmptyState icon={<Users className="h-7 w-7" />} title="No candidates yet">
            {demo ? "Load sample data to see every dashboard state, or create a role and invite a candidate." : "Create a role and invite your first candidate."}
            <div className="mt-4 flex justify-center gap-2">
              {demo && <button className="btn-primary" onClick={() => run("seed", () => api("/sandbox/seed", { method: "POST" }), "Sample data loaded")}>Load sample data</button>}
              <Link href={href("/recruiter/roles/new")} className="btn-secondary">New role</Link>
              <Link href={href("/recruiter/invite")} className={demo ? "btn-secondary" : "btn-primary"}>Invite candidate</Link>
            </div>
          </EmptyState>
        </div>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 print:hidden">
            <StatCard label="Candidates" value={data.stats.candidates} icon={<Users className="h-6 w-6" />} delay={0} />
            <StatCard label="Completed" value={data.stats.completed} icon={<CheckCircle2 className="h-6 w-6" />} tone="green" delay={0.05} />
            <StatCard label="In progress" value={data.stats.in_progress} icon={<Activity className="h-6 w-6" />} delay={0.1} />
            <StatCard label="Flagged for review" value={data.stats.flagged} icon={<AlertTriangle className="h-6 w-6" />} tone="amber" delay={0.15} />
          </div>

          <div className="print:hidden">
            <Reveal delay={0.1}>
              <div className="card h-full p-5">
                <h2 className="font-bold">Pipeline</h2>
                <div className="mt-2 flex items-center gap-4">
                  <div className="h-44 w-44 shrink-0">
                    {mounted && (
                      <ResponsiveContainer width="100%" height="100%">
                        <PieChart>
                          <Pie data={pie} dataKey="count" nameKey="status" innerRadius={48} outerRadius={78} paddingAngle={2} stroke="none">
                            {pie.map((s) => <Cell key={s.status} fill={STATUS_COLOR[s.status]} />)}
                          </Pie>
                          <Tooltip />
                        </PieChart>
                      </ResponsiveContainer>
                    )}
                  </div>
                  <ul className="grid flex-1 gap-x-10 gap-y-1.5 text-sm sm:grid-cols-2">
                    {chartStatuses.map((s) => (
                      <li key={s.status} className="flex items-center justify-between">
                        <span className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: STATUS_COLOR[s.status] }} />{statusLabel(s.status)}</span>
                        <span className="font-semibold tabular-nums">{s.count}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </Reveal>
          </div>

          <Reveal delay={0.2}>
            <div className="card overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ink-100 p-4 print:hidden">
                <h2 className="text-lg font-bold">Candidates</h2>
                <SavePdfButton onClick={save} label="Save list as PDF" />
              </div>
              <div className="space-y-3 border-b border-ink-100 bg-ink-50/80 px-4 py-3.5 print:hidden">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <span className="flex w-24 shrink-0 items-center gap-2 font-label text-xs font-semibold uppercase tracking-wider text-ink-500"><SlidersHorizontal className="h-4 w-4" />Filters</span>
                  <div className="relative w-full sm:w-80">
                    <Search className="absolute left-3 top-3 h-4 w-4 text-ink-400" />
                    <input className="input pl-9" placeholder="Search name, email or role" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search candidates" />
                  </div>
                  <span className="ml-auto text-sm text-ink-500" aria-live="polite">{rows.length} shown</span>
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <span className="w-24 shrink-0 font-label text-xs font-semibold uppercase tracking-wider text-ink-500">Status</span>
                  <div role="group" aria-label="Filter by status" className="flex flex-1 flex-wrap items-center gap-2">
                    {FILTERS.map((f) => (
                      <button key={f.id} onClick={() => setFilter(f.id)}
                        className={clsx("whitespace-nowrap rounded-full px-3.5 py-1.5 text-sm font-semibold transition",
                          filter === f.id ? "bg-brand-700 text-white" : "bg-white text-ink-600 ring-1 ring-ink-200 hover:bg-brand-50 hover:text-brand-700")}>
                        {f.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
              <div className="table-scroll">
                <table className="w-full min-w-[1100px] text-left text-sm">
                  <thead className="bg-ink-50 text-xs uppercase tracking-wide text-ink-500">
                    <tr>
                      <th className="px-4 py-3">Candidate</th><th className="px-4 py-3">Role</th><th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Scenario questions</th><th className="px-4 py-3">Coding</th>
                      <th className="px-4 py-3">Score</th><th className="px-4 py-3">Integrity</th><th className="px-4 py-3">Slot (IST)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ink-100">
                    {rows.map((r) => (
                      <tr key={r.invitation_id} onClick={() => r.session_id && router.push(href(`/recruiter/sessions/${r.session_id}`))}
                        className={clsx("transition", r.session_id ? "cursor-pointer hover:bg-brand-50/60" : "")}>
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-3"><Avatar name={r.name} />
                            <div><div className="font-semibold text-ink-900">{r.name}</div><div className="text-xs text-ink-500">{r.email}</div></div></div>
                        </td>
                        <td className="px-4 py-3 text-ink-700">{r.role_title}</td>
                        <td className="px-4 py-3">
                          <StatusBadge status={r.status} />
                          {r.status === "no_show" && (
                            <div className="mt-1.5 space-y-1 text-xs text-ink-500">
                              <div>{r.invite_sent_at ? `Invite sent ${formatWhen(r.invite_sent_at)}` : "Link was not emailed"}</div>
                              <div>Link expired {formatWhen(r.link_closes_at)}</div>
                              <button className="font-semibold text-brand-700 hover:underline" onClick={(e) => { e.stopPropagation(); setResending(r); }}>Resend invite</button>
                            </div>
                          )}
                        </td>
                        <td className="w-36 px-4 py-3">
                          {r.interview ? (<div><div className="mb-1 text-xs text-ink-500">{r.interview.answered} of {r.interview.total}</div>
                            <ProgressBar value={r.interview.answered} max={r.interview.total} tone={r.interview.answered === r.interview.total ? "green" : "brand"} /></div>) : <span className="text-ink-300">–</span>}
                        </td>
                        <td className="px-4 py-3">
                          {r.coding ? (r.coding.submitted ? <span className="font-semibold tabular-nums">{r.coding.hidden_passed} / {r.coding.hidden_total}</span>
                            : <Badge tone="violet">In progress</Badge>) : <span className="text-ink-300">–</span>}
                        </td>
                        <td className="px-4 py-3">
                          {r.score ? (<div className="flex flex-col items-start gap-1">
                            <span className="font-bold tabular-nums">{Math.round(r.score.total)} <span className="text-xs font-semibold text-ink-500">{r.score.band}{r.score.is_placeholder ? " (placeholder)" : ""}</span></span>
                            {r.decision && <Badge tone={r.decision === "advance" ? "green" : r.decision === "hold" ? "amber" : "red"}>{r.decision}</Badge>}
                          </div>) : <span className="text-ink-300">–</span>}
                        </td>
                        <td className="px-4 py-3"><IntegrityCell row={r} /></td>
                        <td className="whitespace-nowrap px-4 py-3 text-ink-500">{r.open_link ? <span title="A test link valid for 24 hours, made on this date">24-hour link<span className="block text-xs">{formatSlot(r.slot_start)}</span></span> : formatSlot(r.slot_start)}</td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td colSpan={8}><EmptyState icon={<Search className="h-6 w-6" />} title="No candidates match">Try a different filter or search.</EmptyState></td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          </Reveal>

          <section className="print:hidden">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-bold">Roles <span className="text-sm font-normal text-ink-500">({data.roles.length})</span></h2>
              {data.roles.length > 6 && (
                <input className="input !w-64" type="search" value={roleQuery} onChange={(e) => { setRoleQuery(e.target.value); setRoleLimit(6); }}
                  placeholder="Search roles by title or skill" aria-label="Search roles" />
              )}
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              {shownRoles.map((r, i) => (
                <Reveal key={r.id} delay={i * 0.05}>
                  <div className="card p-5">
                    <div className="flex items-start justify-between gap-3">
                      <div><div className="font-bold">{r.title}</div>
                        <div className="mt-2 flex flex-wrap gap-1.5">{r.skills.map((s) => <Badge key={s} tone="brand">{s}</Badge>)}</div></div>
                    </div>
                    <div className="mt-4 flex gap-6 text-sm text-ink-500">
                      <span><strong className="text-ink-900">{r.candidates}</strong> candidate{r.candidates === 1 ? "" : "s"}</span>
                      <span><strong className="text-ink-900">{r.completed}</strong> completed</span>
                      <span><strong className="text-ink-900">{r.question_count}</strong> scenario questions</span>
                    </div>
                    <div className="mt-4 flex gap-2">
                      <Link href={href(`/recruiter/invite?role=${r.id}`)} className="btn-secondary !py-1.5"><UserPlus className="h-4 w-4" /> Invite a candidate</Link>
                      <Link href={href(`/recruiter/roles/${r.id}`)} className="btn-ghost !py-1.5"><Pencil className="h-4 w-4" /> Edit</Link>
                    </div>
                  </div>
                </Reveal>
              ))}
            </div>
            {shownRoles.length === 0 && <p className="text-sm text-ink-500">No role matches &ldquo;{roleQuery}&rdquo;.</p>}
            {matchingRoles.length > roleLimit && (
              <button className="btn-secondary mt-4" onClick={() => setRoleLimit(roleLimit + 12)}>Show more ({matchingRoles.length - roleLimit} more, newest first)</button>
            )}
          </section>

          {demo && (
            <div className="flex justify-end print:hidden">
              <button className="btn-ghost text-ink-500" onClick={() => run("reset", () => api("/sandbox/reset", { method: "POST" }), "Sandbox cleared")}>
                <RotateCcw className="h-4 w-4" /> Clear the sandbox
              </button>
            </div>
          )}
        </>
      )}
      <Toast message={toast} onDone={() => setToast(null)} />
      <ResendInviteDialog row={resending} emailOn={emailOn} onClose={() => setResending(null)} onDone={(m) => { setToast(m); void load(); }} />
    </div>
  );
}
