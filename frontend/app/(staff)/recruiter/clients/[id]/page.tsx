"use client";
import { SearchSelect } from "@/components/SearchSelect";
import clsx from "clsx";
import { Building2, CalendarClock, ChevronRight, Info, Pencil, PlusCircle, Settings2, Users } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ClientFormModal } from "@/components/ClientFormModal";
import { FilterBar, FilterSearch } from "@/components/FilterBar";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { RoundsEditor } from "@/components/RoundsEditor";
import { Avatar, Badge, EmptyState, Reveal, Spinner, StatCard, Toast, formatSlot, formatWhen } from "@/components/ui";
import { api, ApiError, ClientOverview, ClientRound, ClientStatusId, JourneyRow, JourneyState } from "@/lib/api";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";
import { useScope } from "@/lib/scope";

const RESULT_BUTTONS: { id: Exclude<JourneyState, "" | "skipped">; label: string }[] = [
  { id: "scheduled", label: "Scheduled" }, { id: "cleared", label: "Cleared" }, { id: "selected", label: "Selected" }, { id: "rejected", label: "Rejected" },
  { id: "withdrew", label: "Withdrew" }, { id: "backed_out", label: "Backed out" }, { id: "another_selected", label: "Another selected" },
];

const CHIP: Record<JourneyState, { style: string; mark: string }> = {
  "": { style: "border-dashed border-ink-300 bg-white text-ink-500", mark: "–" },
  skipped: { style: "border-ink-200 bg-ink-50 text-ink-500", mark: "»" },
  scheduled: { style: "border-sky-300 bg-sky-50 text-sky-800", mark: "◷" },
  cleared: { style: "border-emerald-300 bg-emerald-50 text-emerald-800", mark: "✓" },
  selected: { style: "border-emerald-500 bg-emerald-100 text-emerald-900 font-bold", mark: "★" },
  rejected: { style: "border-red-300 bg-red-50 text-red-800", mark: "✕" },
  withdrew: { style: "border-amber-300 bg-amber-50 text-amber-800", mark: "↩" },
  backed_out: { style: "border-orange-300 bg-orange-50 text-orange-800", mark: "↩" },
  another_selected: { style: "border-violet-300 bg-violet-50 text-violet-800", mark: "⇄" },
};

const TILE: Record<ClientStatusId, { box: string; hint: string; round: string }> = {
  selected: { box: "border-emerald-300 bg-emerald-50", hint: "Round the selection happened at.", round: "border-emerald-200" },
  rejected: { box: "border-red-200 bg-white", hint: "Round they were rejected at.", round: "border-red-100" },
  withdrawn: { box: "border-amber-200 bg-white", hint: "Round the candidate withdrew at.", round: "border-amber-100" },
  backed_out: { box: "border-orange-200 bg-white", hint: "Round the candidate backed out at, including after being selected.", round: "border-orange-100" },
  another_selected: { box: "border-violet-200 bg-white", hint: "Round the client chose someone else at (a candidate from another vendor).", round: "border-violet-100" },
  other: { box: "border-ink-200 bg-white", hint: "Still in progress, or no round recorded yet.", round: "border-ink-100" },
};

const STATUS_BADGE: Record<ClientStatusId, "green" | "red" | "amber" | "violet" | "neutral"> = {
  selected: "green", rejected: "red", withdrawn: "amber", backed_out: "amber", another_selected: "violet", other: "neutral",
};

const BAND_TONE: Record<string, "green" | "brand" | "amber" | "red"> = { Strong: "green", Good: "brand", Average: "amber", Weak: "red" };

const toLocalInput = (epoch: number | null) => {
  if (!epoch) return "";
  const d = new Date(epoch * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

export default function ClientPage() {
  const { id } = useParams<{ id: string }>();
  const { href } = useScope();
  const [data, setData] = useState<ClientOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [roleId, setRoleId] = useState("");
  const [filter, setFilter] = useState<"all" | "selected" | "not">("all");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<{ invitation: string; round: string } | null>(null);  // the chip whose results are showing
  const [when, setWhen] = useState("");
  const [editingClient, setEditingClient] = useState(false);
  const [editingRounds, setEditingRounds] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const clearToast = useCallback(() => setToast(null), []);
  const { save } = useSavePdf(() => pdfFileName([data?.client.name, "hiring-report"]));

  const load = useCallback(() => api<ClientOverview>(`/clients/${id}/overview${roleId ? `?role_id=${roleId}` : ""}`).then(setData)
    .catch((e) => setError(e instanceof ApiError && e.status === 404 ? "This client does not exist." : "Could not load this client. Check that the backend is running.")), [id, roleId]);
  useEffect(() => { void load(); }, [load]);

  const roundName = useMemo(() => new Map((data?.rounds ?? []).map((r) => [r.id, r.name])), [data]);
  const usedRounds = useMemo(() => {  // rounds that have at least one candidate: a deactivated round is only shown while it is used
    const used = new Set<string>();
    data?.candidates.forEach((c) => Object.entries(c.journey).forEach(([rid, j]) => { if (j.state && j.state !== "skipped") used.add(rid); }));
    return used;
  }, [data]);

  if (error) return <div className="card"><EmptyState icon={<Building2 className="h-7 w-7" />} title={error}><Link href={href("/recruiter/clients")} className="btn-secondary mt-3">Back to clients</Link></EmptyState></div>;
  if (!data) return <div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  const { client, rounds, stats, tiles } = data;
  const shownRounds = (rs: ClientRound[]) => rs.filter((r) => r.active || usedRounds.has(r.id));
  const q = query.trim().toLowerCase();
  const rows = data.candidates.filter((c) => (filter === "all" || (filter === "selected") === (c.client_status === "selected")) && (!q || c.name.toLowerCase().includes(q) || c.email.toLowerCase().includes(q)));
  const selectedCount = data.candidates.filter((c) => c.client_status === "selected").length;

  async function mark(row: JourneyRow, roundId: string, result: string | null) {
    try {
      await api(`/invitations/${row.invitation_id}/journey/${roundId}`, { method: "PUT", body: JSON.stringify({ result, when_at: result === "scheduled" && when ? new Date(when).getTime() / 1000 : null }) });
      setOpen(null);
      await load();
    } catch (e) { setToast(e instanceof ApiError ? String(e.detail) : "Could not save. Try again."); }
  }

  return (
    <div className="print-wide mx-auto max-w-6xl space-y-8">
      <PrintHeader title={`${client.name}: hiring report`} subtitle={`${roleId ? `Requirement: ${data.requirements.find((r) => r.id === roleId)?.title ?? "selected"}` : "All requirements"}. ${rows.length} of ${data.candidates.length} candidates${filter === "all" ? "" : filter === "selected" ? ", selected only" : ", not selected only"}${q ? `, matching “${query.trim()}”` : ""}.`} note="Contains personal data. Handle as confidential." />
      <Reveal className="print:hidden">
        <nav aria-label="Breadcrumb" className="text-sm text-ink-500"><Link href={href("/recruiter/clients")} className="font-semibold text-brand-700 hover:underline">Clients</Link> / {client.name}</nav>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-3 text-3xl font-extrabold">{client.name}<Badge tone={client.status === "active" ? "green" : "neutral"}>{client.status === "active" ? "Active" : "Inactive"}</Badge></h1>
            {client.email && <p className="mt-1 text-ink-500">{client.email}</p>}
          </div>
          <div className="flex gap-2">
            <SavePdfButton onClick={save} label="Save report as PDF" />
            <button className="btn-secondary" onClick={() => setEditingClient(true)}><Pencil className="h-4 w-4" /> Edit client</button>
            <Link href={href(`/recruiter/roles/new?client=${client.id}`)} className="btn-primary"><PlusCircle className="h-4 w-4" /> New requirement</Link>
          </div>
        </div>
      </Reveal>

      <section className="card p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><h2 className="font-bold">{client.name} hiring process</h2>
            <p className="mt-0.5 text-sm text-ink-500">The rounds every candidate of this client goes through, in order. A candidate can still skip ahead to any round in the table below.</p></div>
          <button className="btn-secondary" onClick={() => setEditingRounds(true)}><Settings2 className="h-4 w-4" /> Edit rounds</button>
        </div>
        <ol className="mt-4 flex flex-wrap items-center gap-1.5">
          {shownRounds(rounds).map((r, i) => (
            <li key={r.id} className="flex items-center gap-1.5">
              {i > 0 && <ChevronRight className="h-4 w-4 text-ink-300" />}
              <span className={clsx("rounded-full px-3 py-1 text-sm font-semibold", r.active ? "bg-brand-50 text-brand-700" : "border border-dashed border-ink-300 bg-ink-50 text-ink-400 line-through")}
                title={r.active ? undefined : "Removed from the process. Candidates who reached it stay counted."}>{r.name}</span>
            </li>
          ))}
        </ol>
      </section>

      <div className="flex flex-wrap items-end justify-between gap-4 print:hidden">
        <div><label className="label" htmlFor="role-filter">Role or requirement</label>
          <SearchSelect id="role-filter" className="min-w-[16rem]" label="Role or requirement" searchLabel="Search roles" value={roleId} onChange={setRoleId}
            options={[{ value: "", label: "All roles" }, ...data.requirements.map((r) => ({ value: r.id, label: r.title, hint: r.client_req_number ? `Requirement ${r.client_req_number}` : undefined }))]} /></div>
      </div>

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 print:grid-cols-4">
        <StatCard label="Open requirements" value={stats.open_requirements} icon={<Building2 className="h-5 w-5" />} />
        <StatCard label="Test links sent" value={stats.test_links_sent} icon={<CalendarClock className="h-5 w-5" />} />
        <StatCard label="Finished the test" value={stats.attended} icon={<CalendarClock className="h-5 w-5" />} tone="amber" />
        <StatCard label="Our selections" value={stats.selections} icon={<Building2 className="h-5 w-5" />} tone="green" />
      </section>
      <p className="-mt-5 text-xs text-ink-500">{stats.open_requirements} open of {stats.total_requirements} requirements. Test links sent: candidates we invited. Finished the test: completed the whole test{stats.opened_not_finished > 0 && `; another ${stats.opened_not_finished} opened it but did not finish`}. Our selections: selected by the client after our test.</p>

      <section className="print:break-before-page">
        <h2 className="text-xl font-bold">{client.name} status{roleId ? "" : " (all roles)"}</h2>
        <p className="mt-0.5 text-sm text-ink-500">Each candidate has one status and, where it applies, the round it happened at, so these add up to {data.candidates.length}.</p>
        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4 print:grid-cols-3">
          {tiles.map((t) => (
            <div key={t.status} className={clsx("break-inside-avoid rounded-xl border p-4", TILE[t.status].box)}>
              <div className="text-sm font-semibold text-ink-700">{t.status === "another_selected" ? "Another candidate selected" : t.label}</div>
              <div className="mt-1 flex items-baseline gap-2"><span className="text-3xl font-extrabold tabular-nums">{t.count}</span><span className="text-xs text-ink-500">{t.percent}%</span></div>
              {t.status !== "other" && (
                <div className="mt-3 grid grid-cols-3 gap-2">
                  {shownRounds(rounds).map((r) => (
                    <div key={r.id} className={clsx("rounded-lg border px-2 py-1.5 text-center", r.active ? clsx("bg-white", TILE[t.status].round) : "border-dashed border-ink-300 bg-ink-50 text-ink-500")}
                      title={r.active ? undefined : "Deactivated round: removed from the process, but these candidates reached it."}>
                      <div className="truncate text-xs font-semibold text-ink-500">{r.name}{!r.active && " (off)"}</div>
                      <div className="text-lg font-bold tabular-nums">{t.rounds[r.id] ?? 0}</div>
                    </div>
                  ))}
                </div>
              )}
              <p className="mt-3 text-xs text-ink-500">{TILE[t.status].hint}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="card p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700"><Users className="h-5 w-5" /></span>
            <div>
              <h2 className="text-xl font-bold">Candidates submitted to {client.name}</h2>
              <p className="mt-0.5 text-sm text-ink-500 print:hidden">Everyone we sent a test link to. Click a round to set its result. Earlier rounds you leave unmarked are skipped for you.</p>
            </div>
          </div>
          <span className="rounded-full bg-ink-100 px-3 py-1 text-sm font-semibold text-ink-700 print:hidden">{rows.length} of {data.candidates.length} shown</span>
        </div>
        <div className="mt-4 print:hidden">
          <FilterBar bare>
            <FilterSearch value={query} onChange={setQuery} placeholder="Name or email" label="Search candidates" className="sm:w-72" />
            <div className="inline-flex rounded-lg bg-ink-200/70 p-1" role="group" aria-label="Show">
              {([["all", `All ${data.candidates.length}`], ["selected", `Selected ${selectedCount}`], ["not", `Not selected ${data.candidates.length - selectedCount}`]] as const).map(([k, label]) => (
                <button key={k} onClick={() => setFilter(k)} aria-pressed={filter === k}
                  className={clsx("rounded-md px-4 py-1.5 text-sm font-semibold transition", filter === k ? "bg-white text-ink-900 shadow-sm" : "text-ink-600 hover:text-ink-900")}>{label}</button>
              ))}
            </div>
          </FilterBar>
        </div>

        <div className="mt-4 table-scroll">
          <table className="w-full min-w-[56rem] text-sm">
            <thead className="border-b border-ink-100 text-left text-xs uppercase tracking-wide text-ink-500">
              <tr><th className="py-2 pr-3">Candidate</th><th className="px-3 py-2">Our score</th><th className="px-3 py-2">Submitted</th><th className="px-3 py-2">Journey (click a round)</th><th className="px-3 py-2">{client.name} status</th><th className="py-2 pl-3">Updated</th></tr></thead>
            <tbody className="divide-y divide-ink-100">
              {rows.map((c) => (
                <tr key={c.invitation_id} className="align-top">
                  <td className="py-3 pr-3">
                    <div className="flex items-center gap-3"><Avatar name={c.name} size={36} />
                      <div className="min-w-0">
                        {c.session_id ? <Link href={href(`/recruiter/sessions/${c.session_id}`)} className="font-bold text-brand-700 hover:underline">{c.name}</Link> : <span className="font-bold">{c.name}</span>}
                        <div className="text-sm text-ink-500">{c.role_title}{c.client_req_number && ` · ${c.client_req_number}`}</div></div></div></td>
                  <td className="whitespace-nowrap px-3 py-3">{c.score ? <span className="flex items-center gap-2"><span className="text-lg font-extrabold tabular-nums">{Math.round(c.score.total)}</span><Badge tone={BAND_TONE[c.score.band] ?? "neutral"}>{c.score.band}</Badge>{c.score.band_note && <span className="text-xs font-semibold text-ink-600">{c.score.band_note}</span>}</span> : <span className="text-xs text-ink-400">Not scored yet</span>}</td>
                  <td className="whitespace-nowrap px-3 py-3 text-ink-600">{formatSlot(c.submitted_at)}</td>
                  <td className="px-3 py-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {shownRounds(rounds).filter((r) => r.active || (c.journey[r.id]?.state && c.journey[r.id].state !== "skipped")).map((r) => {
                        const j = c.journey[r.id] ?? { state: "" as JourneyState, when_at: null };
                        const isOpen = open?.invitation === c.invitation_id && open.round === r.id;
                        return (
                          <span key={r.id} className="flex items-center gap-1">
                            <button disabled={!r.active} aria-expanded={isOpen}
                              onClick={() => { setOpen(isOpen ? null : { invitation: c.invitation_id, round: r.id }); setWhen(toLocalInput(j.when_at)); }}
                              className={clsx("print-keep rounded-lg border px-2.5 py-1.5 text-sm font-semibold transition hover:shadow-sm", CHIP[j.state].style, !r.active && "border-dashed opacity-70", isOpen && "ring-2 ring-brand-500")}
                              title={r.active ? undefined : "Deactivated round"}>{r.name} {CHIP[j.state].mark}</button>
                          </span>
                        );
                      })}
                    </div>
                    {open?.invitation === c.invitation_id && (
                      <div className="mt-2 rounded-lg border border-ink-200 bg-ink-50 p-3 print:hidden">
                        <div className="mb-2 text-xs font-semibold text-ink-600">{roundName.get(open.round)} result</div>
                        <div className="flex flex-wrap gap-1.5">
                          {RESULT_BUTTONS.map((b) => (
                            <button key={b.id} onClick={() => mark(c, open.round, b.id)}
                              className={clsx("rounded-md border px-2.5 py-1 text-xs font-semibold", CHIP[b.id].style, c.journey[open.round]?.state === b.id && "ring-2 ring-brand-500")}>{b.label}</button>
                          ))}
                          <button onClick={() => mark(c, open.round, "skipped")} className={clsx("rounded-md border px-2.5 py-1 text-xs font-semibold", CHIP.skipped.style)}>Skipped</button>
                          <button onClick={() => mark(c, open.round, null)} className="rounded-md border border-ink-300 bg-white px-2.5 py-1 text-xs font-semibold text-ink-700">Reset</button>
                        </div>
                        <label className="mt-3 block text-xs text-ink-600">When (only for Scheduled, optional)
                          <input type="datetime-local" className="input mt-1 max-w-[16rem] !py-1.5" value={when} onChange={(e) => setWhen(e.target.value)} /></label>
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-3">
                    <Badge tone={STATUS_BADGE[c.client_status]}>{c.client_status === "another_selected" ? "Another candidate selected" : c.client_status === "other" ? "In progress" : tiles.find((t) => t.status === c.client_status)?.label}</Badge>
                    {c.client_status_round && <div className="mt-1 text-sm text-ink-500">at {roundName.get(c.client_status_round)}</div>}
                    {c.journey && Object.values(c.journey).some((j) => j.state === "scheduled" && j.when_at) && (
                      <div className="mt-1 text-xs text-sky-700">Interview {formatWhen(Math.max(...Object.values(c.journey).filter((j) => j.state === "scheduled" && j.when_at).map((j) => j.when_at as number)))}</div>)}
                  </td>
                  <td className="whitespace-nowrap py-3 pl-3 text-ink-500">{formatSlot(c.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 && <p className="p-6 text-center text-sm text-ink-500">{data.candidates.length === 0 ? `No candidate has been invited for ${client.name} yet. Invite one from the Invite candidate page.` : "No candidate matches."}</p>}
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-x-2 gap-y-2 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2.5 print:hidden">
          <span className="mr-1 flex items-center gap-1.5 font-label text-xs font-semibold uppercase tracking-wider text-ink-600"><Info className="h-3.5 w-3.5" />Key</span>
          <ul className="flex flex-wrap gap-2" aria-label="What the round marks mean">
            {([["cleared", "Cleared"], ["selected", "Selected"], ["scheduled", "Scheduled"], ["rejected", "Rejected"], ["withdrew", "Withdrew"], ["another_selected", "Another selected"], ["skipped", "Skipped"], ["", "Not reached"]] as [JourneyState, string][]).map(([k, label]) => (
              <li key={label} className="flex items-center gap-1.5 rounded-md border border-ink-200 bg-white py-1 pl-1 pr-2.5 text-sm font-semibold text-ink-800">
                <span className={clsx("inline-flex h-6 min-w-[1.5rem] items-center justify-center rounded border px-1 text-sm font-bold", CHIP[k].style)}>{CHIP[k].mark}</span>{label}
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="card table-scroll">
        <h2 className="px-5 pt-5 text-lg font-bold">Requirements</h2>
        <table className="mt-3 w-full text-sm">
          <thead className="border-b border-ink-100 text-left text-xs uppercase tracking-wide text-ink-500">
            <tr><th className="px-5 py-2">Role</th><th className="px-3 py-2">Client req no.</th><th className="px-3 py-2">Our ID</th><th className="px-3 py-2">Status</th><th className="px-5 py-2 text-right">Candidates</th></tr></thead>
          <tbody className="divide-y divide-ink-100">
            {data.requirements.map((r) => (
              <tr key={r.id}>
                <td className="px-5 py-3"><Link href={href(`/recruiter/roles/${r.id}`)} className="font-bold text-brand-700 hover:underline">{r.title}</Link></td>
                <td className="px-3 py-3 text-ink-700">{r.client_req_number || "–"}</td>
                <td className="px-3 py-3 font-mono text-xs text-ink-600">{r.req_no}</td>
                <td className="px-3 py-3"><Badge tone={r.status === "open" ? "green" : "neutral"}>{r.status === "open" ? "Open" : "Closed"}</Badge></td>
                <td className="px-5 py-3 text-right tabular-nums">{r.candidates}</td>
              </tr>))}
          </tbody>
        </table>
        {data.requirements.length === 0 && <p className="p-6 text-center text-sm text-ink-500">No requirements yet. Use New requirement to add the first.</p>}
      </section>

      <ClientFormModal draft={editingClient ? { id: client.id, name: client.name, email: client.email, status: client.status } : null}
        onClose={() => setEditingClient(false)} onSaved={() => { setEditingClient(false); setToast("Client saved."); void load(); }} />
      <RoundsEditor open={editingRounds} clientId={client.id} clientName={client.name} rounds={rounds} usedRounds={usedRounds} onClose={() => setEditingRounds(false)}
        onSaved={() => { setEditingRounds(false); setToast("Rounds saved. They apply to future candidates; earlier results are kept."); void load(); }} />
      <Toast message={toast} onDone={clearToast} />
    </div>
  );
}
