"use client";
import clsx from "clsx";
import { CalendarClock, Check, CheckCircle2, ChevronDown, Copy, Download, ExternalLink, Library, Plus, Search, Sparkles, Timer, X } from "lucide-react";
import Link from "next/link";
import { FormEvent, ReactNode, useEffect, useState } from "react";
import { CandidatePicker } from "@/components/CandidatePicker";
import { ChoiceCard, LinkModePicker } from "@/components/ChoiceCard";
import { Badge, EmptyState, Reveal, Spinner } from "@/components/ui";
import { api, ApiError, CandidateRecord } from "@/lib/api";
import { levelLabel } from "@/lib/levels";
import { istInput, istToIso } from "@/lib/time";
import { useScope } from "@/lib/scope";

type RoleRow = { id: string; title: string; client_name: string; client_req_number: string; skills: string[]; level: number; invited: number; has_job_description: boolean };
type InviteOut = { invitation_id: string; token: string; link: string; ics: string; email?: { enabled: boolean; sent: boolean; error: string | null } };

const MODES = [
  { id: "bank", title: "Question bank", text: "Random questions from the bank, matched to the role." },
  { id: "adaptive", title: "Adaptive", text: "The AI writes the questions and adjusts to each answer." },
];

/** One numbered section of the invite form. */
function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <section className="card space-y-4 p-5 sm:p-6">
      <h2 className="flex items-center gap-3 text-lg font-bold"><span className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-600 text-sm text-white">{n}</span>{title}</h2>
      {children}
    </section>
  );
}
const PAGE = 5;

const localInput = (offsetMinutes: number) => istInput(Date.now() + offsetMinutes * 60_000);  // the IST wall clock

export default function InvitePage() {
  const { demo, href } = useScope();
  const [roles, setRoles] = useState<RoleRow[] | null>(null);
  const [role, setRole] = useState<RoleRow | null>(null);
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);

  const [candidate, setCandidate] = useState<CandidateRecord | null>(null);  // found or added in step 1
  const [slot, setSlot] = useState(localInput(5));
  const [linkMode, setLinkMode] = useState<"scheduled" | "open">("scheduled");  // a date and time, or a test link valid for 24 hours
  const [extra, setExtra] = useState(0);
  const [mode, setMode] = useState("bank");
  const [candSkills, setCandSkills] = useState<string[]>([]);
  const [candInput, setCandInput] = useState("");
  const [sendEmail, setSendEmail] = useState(true);
  const [emailOn, setEmailOn] = useState<boolean | null>(null);  // the server can email invitations (Amazon SES is set up); null until the server has answered
  const [adaptiveOn, setAdaptiveOn] = useState(false);  // the server can write adaptive questions (Amazon Bedrock is set up)

  const [invite, setInvite] = useState<InviteOut | null>(null);
  const [sentTo, setSentTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const fail = (e: unknown) => setError(e instanceof ApiError ? String(e.detail) : String(e));

  useEffect(() => { api<{ email_enabled?: boolean; adaptive_available?: boolean }>("/settings/defaults").then((d) => { setEmailOn(Boolean(d.email_enabled)); setAdaptiveOn(Boolean(d.adaptive_available)); }).catch(() => { setEmailOn(false); setAdaptiveOn(false); }); }, []);
  useEffect(() => {
    api<{ roles: RoleRow[] }>("/roles").then((d) => {
      setRoles(d.roles);
      const wanted = new URLSearchParams(window.location.search).get("role");  // from a role's "Invite a candidate" button
      const found = wanted ? d.roles.find((r) => r.id === wanted) : undefined;
      if (found) setRole(found);
    }).catch(() => setRoles([]));
  }, []);

  const addSkill = (raw: string) => {
    const x = raw.trim().toLowerCase();
    if (x && !candSkills.includes(x) && candSkills.length < 30) setCandSkills((cur) => [...cur, x]);
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!role || !candidate) return;
    setBusy(true); setError(null);
    try {
      setInvite(await api<InviteOut>(`/roles/${role.id}/invitations`, { method: "POST", body: JSON.stringify({
        candidate_id: candidate.id, link_mode: linkMode, slot_start: linkMode === "scheduled" ? istToIso(slot) : null, extra_time_pct: extra,
        skills: candSkills, send_email: emailOn === true && sendEmail, interview_mode: mode }) }));
      setSentTo(candidate.email);
    } catch (err) { fail(err); } finally { setBusy(false); }
  }

  function another() {  // the same role, a new candidate
    setInvite(null); setCandidate(null); setCandSkills([]); setExtra(0); setSlot(localInput(5)); setLinkMode("scheduled"); setError(null);
  }

  const link = invite ? `${window.location.origin}${demo ? "/demo" : ""}/candidate/${invite.token}` : "";
  const copy = async () => { await navigator.clipboard.writeText(link); setCopied(true); setTimeout(() => setCopied(false), 2000); };
  const downloadIcs = () => {
    if (!invite) return;
    const url = URL.createObjectURL(new Blob([invite.ics], { type: "text/calendar" }));
    const a = document.createElement("a"); a.href = url; a.download = "candidate-screening.ics"; a.click(); URL.revokeObjectURL(url);
  };

  if (!roles) return <div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  // ---- Done ------------------------------------------------------------------------------------
  if (invite && role) {
    return (
      <div className="mx-auto max-w-2xl"><div className="card space-y-5 p-6">
        <div className="flex items-center gap-3">
          <span className="flex h-11 w-11 items-center justify-center rounded-full bg-emerald-100 text-emerald-600"><CheckCircle2 className="h-6 w-6" /></span>
          <div><div className="text-lg font-bold">Invite ready for {role.title}{role.client_name && ` (${role.client_name})`}</div>
            <div className="text-sm text-ink-500">{invite.email?.sent ? `Emailed to ${sentTo}. You can also share this personal link.`
              : invite.email?.error ? `The email could not be sent (${invite.email.error}). Share this personal link by hand.`
              : invite.email?.enabled ? "No email was sent, because you chose not to send one. Share this personal link with the candidate."
              : "Email is not set up on this server, so nothing was sent. Share this personal link with the candidate."}</div></div>
        </div>
        <div className="flex items-center gap-2 rounded-lg border border-ink-200 bg-ink-50 p-3">
          <code className="min-w-0 flex-1 truncate text-sm text-ink-700">{link}</code>
          <button className="btn-secondary !py-1.5" onClick={copy}>{copied ? <Check className="h-4 w-4 text-emerald-600" /> : <Copy className="h-4 w-4" />}{copied ? "Copied" : "Copy"}</button>
        </div>
        <div className="flex flex-wrap gap-3">
          {invite.ics && <button className="btn-secondary" onClick={downloadIcs}><Download className="h-4 w-4" /> Calendar invite (.ics)</button>}
          <button className="btn-secondary" onClick={another}>Invite another candidate</button>
          <Link href={href("/recruiter")} className="btn-ghost"><ExternalLink className="h-4 w-4" /> Back to dashboard</Link>
        </div>
      </div></div>
    );
  }

  // ---- Choose a role -----------------------------------------------------------------------------
  if (!role) {
    const q = query.trim().toLowerCase();
    const matching = roles.filter((r) => !q || r.title.toLowerCase().includes(q) || r.client_name.toLowerCase().includes(q) || r.client_req_number.toLowerCase().includes(q) || r.skills.some((s) => s.includes(q)));
    return (
      <div className="mx-auto max-w-2xl space-y-6">
        <Reveal><h1 className="text-3xl font-extrabold">Invite a candidate</h1>
          <p className="mt-1 text-ink-500">Choose the role first. Then add the candidate, or read their details from a resume.</p></Reveal>
        {roles.length === 0 ? (
          <div className="card"><EmptyState icon={<Search className="h-7 w-7" />} title="No roles yet">Create a role first, then come back to invite a candidate.</EmptyState>
            <div className="pb-6 text-center"><Link href={href("/recruiter/roles/new")} className="btn-primary">New role</Link></div></div>
        ) : (
          <div className="card space-y-3 p-5">
            {roles.length > PAGE && <input className="input" type="search" value={query} onChange={(e) => { setQuery(e.target.value); setLimit(PAGE); }}
              placeholder={`Search ${roles.length} roles by title or skill`} aria-label="Search roles" />}
            <ul className="space-y-2">
              {matching.slice(0, limit).map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-3 rounded-lg border border-ink-100 px-3 py-2">
                  <div className="min-w-0"><div className="flex items-center gap-2"><span className="truncate font-semibold">{r.title}</span>{r.client_name && <Badge tone="violet">{r.client_name}{r.client_req_number && ` · ${r.client_req_number}`}</Badge>}</div>
                    <div className="truncate text-xs text-ink-500">{r.skills.join(", ") || "no skills"} · {levelLabel(r.level)} · {r.invited} invited</div></div>
                  <button type="button" className="btn-secondary !py-1.5" onClick={() => setRole(r)}>Choose</button>
                </li>
              ))}
              {matching.length === 0 && <li className="px-1 text-sm text-ink-500">No role matches &ldquo;{query}&rdquo;.</li>}
            </ul>
            {matching.length > limit && <button type="button" className="btn-ghost !py-1 text-sm" onClick={() => setLimit(limit + 10)}>Show more ({matching.length - limit} more, newest first)</button>}
            <p className="border-t border-ink-100 pt-3 text-sm text-ink-500">Need a new one? <Link className="font-semibold text-brand-700" href={href("/recruiter/roles/new")}>Create a role</Link></p>
          </div>
        )}
      </div>
    );
  }

  // ---- The invitation ----------------------------------------------------------------------------
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <Reveal><h1 className="text-3xl font-extrabold">Invite a candidate</h1>
        <p className="mt-1 text-ink-500">Send a candidate their personal link and calendar invite.</p></Reveal>
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      <div className="card flex flex-wrap items-center justify-between gap-3 p-4">
        <div><div className="text-xs font-semibold uppercase tracking-wide text-ink-400">Role</div>
          <div className="font-bold">{role.title}</div>
          <div className="mt-1 flex flex-wrap gap-1.5">{role.client_name && <Badge tone="violet">Client: {role.client_name}{role.client_req_number && ` · ${role.client_req_number}`}</Badge>}<Badge>{levelLabel(role.level)}</Badge>{role.skills.map((s) => <Badge key={s} tone="brand">{s}</Badge>)}</div></div>
        <div className="flex gap-2">
          <Link href={href(`/recruiter/roles/${role.id}`)} className="btn-ghost !py-1.5">Edit role</Link>
          <button type="button" className="btn-secondary !py-1.5" onClick={() => setRole(null)}>Change role</button>
        </div>
      </div>

      <form onSubmit={submit} className="space-y-5">
        <Step n={1} title="Candidate">
          <CandidatePicker roleId={role.id} value={candidate} onChange={(c) => { setCandidate(c); setCandSkills(c?.skills ?? []); }} />
        </Step>

        <Step n={2} title="When">
          <LinkModePicker value={linkMode} onChange={setLinkMode} scheduledIcon={<CalendarClock className="h-5 w-5" />} openIcon={<Timer className="h-5 w-5" />} />
          {linkMode === "scheduled" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <div><label className="label" htmlFor="slot">Date and time (IST)</label>
                <input id="slot" type="datetime-local" className="input" required value={slot} onChange={(e) => setSlot(e.target.value)} /></div>
              <p className="self-end pb-2 text-sm text-ink-500">The link opens 5 minutes before and closes 15 minutes after the start. It works once.</p>
            </div>
          ) : (
            <p className="rounded-lg bg-brand-50 p-3 text-sm text-brand-800">No date needed. The link works from the moment you create it and expires 24 hours later. It works once.</p>
          )}
        </Step>

        <Step n={3} title="Interview">
          <div className="grid gap-3 sm:grid-cols-2">
            {MODES.map((m) => {
              const blocked = m.id === "adaptive" && (!adaptiveOn || !role.has_job_description);
              return <ChoiceCard key={m.id} icon={m.id === "bank" ? <Library className="h-5 w-5" /> : <Sparkles className="h-5 w-5" />} title={m.title} text={m.text}
                selected={mode === m.id} disabled={blocked} onClick={() => setMode(m.id)} />;
            })}
          </div>
          {!role.has_job_description && <p className="text-xs text-amber-700">Adaptive is off: this role has no job description. <Link className="font-semibold underline" href={href(`/recruiter/roles/${role.id}`)}>Edit the role</Link> to add one.</p>}
          {role.has_job_description && !adaptiveOn && <p className="text-xs text-amber-700">Adaptive is off: the AI question writer (Amazon Bedrock) is not set up on this server.</p>}
          <p className="text-xs text-ink-500">Both modes: 8 knowledge questions in 15 minutes, 3 scenario questions of 5 minutes each, then coding.</p>
        </Step>

        <details className="card group p-5">
          <summary className="flex cursor-pointer list-none items-center justify-between font-semibold text-ink-700">
            <span>More options <span className="font-normal text-ink-400">(extra time, skills on the resume)</span></span>
            <ChevronDown className="h-4 w-4 text-ink-400 transition group-open:rotate-180" /></summary>
          <div className="mt-4 space-y-4">
            <div className="max-w-xs"><label className="label" htmlFor="extra">Extra time (%)</label>
              <input id="extra" type="number" min={0} max={300} className="input" value={extra} onChange={(e) => setExtra(Math.max(0, Number(e.target.value) || 0))} /></div>
            <div>
              <label className="label" htmlFor="cskills">Technologies on the resume</label>
              <div className="flex gap-2">
                <input id="cskills" className="input" value={candInput} onChange={(e) => setCandInput(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addSkill(candInput); setCandInput(""); } }} placeholder="Type a skill and press Enter" />
                <button type="button" className="btn-secondary" onClick={() => { addSkill(candInput); setCandInput(""); }} aria-label="Add skill"><Plus className="h-4 w-4" /></button>
              </div>
              {candSkills.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-2 rounded-lg p-1">
                  {candSkills.map((x) => (
                    <span key={x} className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-3 py-1 text-sm font-semibold text-brand-700">
                      {x}<button type="button" onClick={() => setCandSkills(candSkills.filter((y) => y !== x))} aria-label={`Remove ${x}`}><X className="h-3.5 w-3.5" /></button>
                    </span>
                  ))}
                </div>
              )}
              <p className="mt-1 text-xs text-ink-500">For the reviewer only. The questions follow the role&apos;s skills.</p>
            </div>
          </div>
        </details>

        <div className="card space-y-4 p-5">
          {emailOn === null ? null : emailOn ? (
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={sendEmail} onChange={(e) => setSendEmail(e.target.checked)} />
              <span>{linkMode === "open" ? "Email the candidate their link." : "Email the link and a calendar invite. A reminder goes out an hour before."}</span></label>
          ) : (
            <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800">Email is not set up on this server, so nothing is emailed. You get the link to share by hand.</p>
          )}
          <div className="flex gap-3">
            <Link href={href("/recruiter")} className="btn-secondary">Cancel</Link>
            <button className="btn-primary flex-1" disabled={busy || !candidate}>{busy && <Spinner className="h-4 w-4 text-white" />} Create invite</button>
          </div>
          {!candidate && <p className="-mt-2 text-xs text-ink-500">Choose or add a candidate in step 1 first.</p>}
        </div>
      </form>
    </div>
  );
}
