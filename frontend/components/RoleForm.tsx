"use client";
import { QUESTION_TYPE_LABEL } from "@/lib/questionTypes";
import clsx from "clsx";
import { AlertTriangle, Briefcase, CheckCircle2, Plus, Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, KeyboardEvent, useEffect, useState } from "react";
import { ClientPicker } from "@/components/ClientPicker";
import { EmptyState, Modal, Reveal, Spinner } from "@/components/ui";
import { api, ApiError, Client, LANGUAGE_OPTIONS } from "@/lib/api";
import { LEVELS, levelLabel, levelRangeText } from "@/lib/levels";
import { useScope } from "@/lib/scope";

type RoleOut = { id: string; title: string; coverage_gaps: string[]; coding_available?: number | null; coding_needed?: number };
type RoleDetail = { id: string; title: string; status: "open" | "closed"; skills: string[]; secondary_skills: string[]; client_id: string | null; client_req_number: string; level: number; notes: string; job_description: string; coding_languages: string[]; invited: number };
type BankSummary = { skills: { skill: string; cluster: string; types: Record<string, number>; levels: Record<string, number> }[] };
type Coverage = { skills: { skill: string; mcq: number; theory: number; scenario: number; coding: number }[]; gaps: string[] };

/** Create a role, or (with roleId) edit one. The interview mode is not set here: it is chosen for each candidate when inviting. */
export function RoleForm({ roleId }: { roleId?: string }) {
  const { href } = useScope();
  const router = useRouter();
  const [loading, setLoading] = useState(Boolean(roleId));
  const [notFound, setNotFound] = useState(false);  // the address names a role that does not exist
  const [createdId, setCreatedId] = useState<string | null>(null);  // the role this form already made: from then on it saves changes to it, never a second copy
  const [savedKind, setSavedKind] = useState<"created" | "saved">("created");
  const roleKey = roleId ?? createdId;
  const [title, setTitle] = useState("");
  const [clients, setClients] = useState<Client[]>([]);
  const [clientId, setClientId] = useState(useSearchParams().get("client") ?? "");  // from "New requirement" on a client's page
  const [reqStatus, setReqStatus] = useState<"open" | "closed">("open");
  const [clientReq, setClientReq] = useState("");
  const [skills, setSkills] = useState<string[]>([]);  // primary: about 70% of the questions
  const [secondary, setSecondary] = useState<string[]>([]);  // optional: about 30%
  const [notes, setNotes] = useState("");
  const [level, setLevel] = useState(2);
  const [language, setLanguage] = useState("any");  // "any": the candidate chooses on each coding question
  const [jd, setJd] = useState("");
  const [invited, setInvited] = useState(0);
  const [bank, setBank] = useState<BankSummary | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [saved, setSaved] = useState<RoleOut | null>(null);
  const [usedNumbers, setUsedNumbers] = useState<{ number: string; role_id: string; title: string; status: string }[]>([]);  // this client's requirement numbers already in use
  const [showUsed, setShowUsed] = useState(false);
  const [confirmGaps, setConfirmGaps] = useState<string[] | null>(null);  // skills with no questions: asked about before anything is saved
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fail = (e: unknown) => setError(e instanceof ApiError ? String(e.detail) : String(e));

  useEffect(() => {
    if (!roleId) return;
    api<RoleDetail>(`/roles/${roleId}`).then((r) => {
      setTitle(r.title); setSkills(r.skills); setSecondary(r.secondary_skills ?? []); setClientId(r.client_id ?? ""); setClientReq(r.client_req_number ?? ""); setReqStatus(r.status ?? "open"); setLevel(r.level); setNotes(r.notes); setJd(r.job_description ?? ""); setInvited(r.invited);
      setLanguage(r.coding_languages.length === 1 ? r.coding_languages[0] : "any");
    }).catch((e) => { if (e instanceof ApiError && e.status === 404) setNotFound(true); else fail(e); }).finally(() => setLoading(false));
  }, [roleId]);
  useEffect(() => { api<{ clients: Client[] }>("/clients").then((r) => setClients(r.clients)).catch(() => setClients([])); }, []);
  useEffect(() => {
    if (!clientId) { setUsedNumbers([]); return; }
    let live = true;
    api<{ numbers: typeof usedNumbers }>(`/clients/${clientId}/requirement-numbers${roleKey ? `?exclude_role=${roleKey}` : ""}`)
      .then((r) => { if (live) setUsedNumbers(r.numbers); }).catch(() => { if (live) setUsedNumbers([]); });
    return () => { live = false; };
  }, [clientId, roleKey]);
  useEffect(() => { api<BankSummary>("/question-bank/summary").then(setBank).catch(() => setBank(null)); }, []);
  useEffect(() => {
    const all = [...skills, ...secondary];
    if (all.length === 0) { setCoverage(null); return; }
    api<Coverage>(`/question-bank/coverage?skills=${encodeURIComponent(all.join(","))}&level=${level}`).then(setCoverage).catch(() => setCoverage(null));
  }, [skills, secondary, level]);

  async function suggest() {
    setError(null);
    try {
      const r = await api<{ skills: string[] }>("/question-bank/suggest-skills", { method: "POST", body: JSON.stringify({ text: jd }) });
      setSkills((cur) => Array.from(new Set([...cur, ...r.skills.filter((x) => !secondary.includes(x))])));
    } catch (err) { fail(err); }
  }

  const reqKey = (v: string) => v.split(/\s+/).filter(Boolean).join(" ").toLowerCase();
  const duplicate = clientReq.trim() ? usedNumbers.find((n) => reqKey(n.number) === reqKey(clientReq)) : undefined;  // same client, same number

  function submit(e: FormEvent) {
    e.preventDefault();
    if (duplicate) return;
    const gaps = coverage?.gaps ?? [];
    if (gaps.length > 0) { setConfirmGaps(gaps); return; }  // nothing is saved until the person agrees
    void save();
  }

  async function save() {
    setConfirmGaps(null);
    const creating = !roleKey;
    setBusy(true); setError(null); setSaved(null);
    try {
      const body = JSON.stringify({ title, client_id: clientId, client_req_number: clientReq.trim(), status: reqStatus, skills, secondary_skills: secondary, level, notes, job_description: jd.trim(), overrides: { coding_languages: language === "any" ? LANGUAGE_OPTIONS.map((l) => l.id) : [language] } });
      const out = await api<RoleOut>(roleKey ? `/roles/${roleKey}` : "/roles", { method: roleKey ? "PUT" : "POST", body });
      if (creating) setCreatedId(out.id);  // pressing the button again saves changes to this role, it does not make another
      const codingShort = out.coding_available != null && out.coding_needed != null && out.coding_available < out.coding_needed;
      if (codingShort) {  // candidates cannot start this role: stay here so the warning is read, with the way on
        setSaved(out);
        setSavedKind(creating ? "created" : "saved");
        window.scrollTo({ top: 0, behavior: "smooth" });
      } else {
        try { sessionStorage.setItem("roles-flash", JSON.stringify({ message: `${creating ? "Role created" : "Changes saved"}: ${out.title}`, id: out.id })); } catch { /* the message is optional */ }
        router.push(href("/recruiter/roles"));
      }
    } catch (err) { fail(err); } finally { setBusy(false); }
  }

  if (loading) return <div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;
  if (notFound) return (
    <div className="mx-auto max-w-2xl card">
      <EmptyState icon={<Briefcase className="h-7 w-7" />} title="This role does not exist">
        It may have been removed, or the address is wrong. <Link href={href("/recruiter/roles")} className="font-semibold text-brand-700 underline">Back to roles</Link>
      </EmptyState>
    </div>
  );

  // What is still missing before the button works: said out loud, not left as a grey button.
  const missing = [!title.trim() && "a role title", !clientId && "a client", skills.length === 0 && "at least one primary skill",
    jd.trim().length < 20 && "a job description of at least 20 characters", duplicate && "a requirement number that is not already used"].filter(Boolean) as string[];

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Reveal>
        <h1 className="text-3xl font-extrabold">{roleId ? "Edit role" : "New role"}</h1>
        <p className="mt-1 text-ink-500">
          {roleId ? "Changes apply to candidates who have not started yet. A candidate who has started keeps the settings they were given."
            : "Set up what the role tests. You invite candidates to it afterwards, as many as you like."}
        </p>
        {roleId && invited > 0 && <p className="mt-1 text-sm text-ink-500">{invited} candidate{invited === 1 ? "" : "s"} invited to this role so far.</p>}
      </Reveal>

      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      {saved && (
        <div className="card space-y-3 p-5">
          <div className="flex items-start gap-3"><CheckCircle2 className="mt-0.5 h-6 w-6 shrink-0 text-emerald-500" />
            <div><div className="text-lg font-bold text-emerald-700">{savedKind === "created" ? "Role created" : "Changes saved"}</div>
              <div className="text-ink-600">{saved.title}</div></div></div>
          {saved.coding_available != null && saved.coding_needed != null && saved.coding_available < saved.coding_needed && (
            <p className="flex items-start gap-2 rounded-lg bg-red-50 p-3 text-sm text-red-800"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              The coding bank has {saved.coding_available} approved question{saved.coding_available === 1 ? "" : "s"} for this role and each test needs {saved.coding_needed}. Candidates cannot start until an admin imports more (Admin, Question bank, Coding questions).</p>
          )}
          <div className="flex flex-wrap gap-3">
            <Link href={href(`/recruiter/invite?role=${saved.id}`)} className="btn-primary">Invite a candidate</Link>
            <Link href={href("/recruiter/roles")} className="btn-secondary">Back to roles</Link>
          </div>
        </div>
      )}

      <form onSubmit={submit} className="card space-y-5 p-6">
        <p className="text-xs text-ink-500"><span className="text-red-600" aria-hidden="true">*</span> Required</p>
        <div><label className="label" htmlFor="title">Role title <span className="text-red-600" aria-hidden="true">*</span></label>
          <input id="title" className="input" required aria-required="true" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Backend engineer" /></div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div><label className="label" htmlFor="client">Client <span className="text-red-600">*</span></label>
            <ClientPicker id="client" clients={clients} value={clientId} onChange={setClientId} />
            <p className="mt-1 text-xs text-ink-500">Only active clients are listed. <Link href={href("/recruiter/clients")} className="font-semibold text-brand-700 underline">Manage clients</Link></p></div>
          <div><label className="label" htmlFor="client-req">Client requirement number</label>
            <input id="client-req" className={clsx("input", duplicate && "!border-red-500 focus:!ring-red-300")} value={clientReq} maxLength={60} onChange={(e) => setClientReq(e.target.value)}
              placeholder="Optional, for example REQ-1042" aria-invalid={duplicate ? true : undefined} aria-describedby="client-req-help" />
            <div id="client-req-help">
              {duplicate ? (
                <p role="alert" className="mt-1 flex items-start gap-1.5 text-sm font-semibold text-red-700"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  {duplicate.number} is already added for this client, on the role &ldquo;{duplicate.title}&rdquo;. Use a different number.</p>
              ) : <p className="mt-1 text-xs text-ink-500">The client&apos;s own reference for this requirement. It must be different for each role of the same client.</p>}
              {clientId && (
                <div className="mt-1">
                  <button type="button" className="text-xs font-semibold text-brand-700 underline" aria-expanded={showUsed} onClick={() => setShowUsed(!showUsed)}>
                    {showUsed ? "Hide" : "See"} the requirement numbers already used for this client ({usedNumbers.length})</button>
                  {showUsed && (usedNumbers.length === 0
                    ? <p className="mt-1 text-xs text-ink-500">None yet. Any number is free.</p>
                    : <ul className="mt-1 max-h-40 divide-y divide-ink-100 overflow-y-auto rounded-lg border border-ink-200 text-sm">
                        {usedNumbers.map((n) => (
                          <li key={n.role_id} className="flex items-center justify-between gap-3 px-3 py-1.5">
                            <span className="font-semibold">{n.number}</span>
                            <span className="truncate text-ink-500">{n.title}{n.status === "closed" ? " (closed)" : ""}</span></li>))}
                      </ul>)}
                </div>
              )}
            </div></div>
        </div>
        <div><label className="label" htmlFor="jd">Job description <span className="text-red-600" aria-hidden="true">*</span></label>
          <textarea id="jd" className="input" rows={6} required minLength={20} value={jd} onChange={(e) => setJd(e.target.value)}
            placeholder="Paste the job description: what the person will do, the technologies, the level of responsibility" />
          <p className="mt-1 text-xs text-ink-500">Required. In adaptive mode the AI writes every question from this description, the hiring manager&apos;s notes and the role&apos;s level. It also suggests the skills below.</p>
          {jd.trim().length > 0 && jd.trim().length < 20 && <p role="alert" className="mt-1 text-xs font-semibold text-amber-700">The job description needs at least 20 characters. It has {jd.trim().length} now.</p>}
          <button type="button" className="btn-secondary mt-2" disabled={!jd.trim()} onClick={suggest}><Sparkles className="h-4 w-4" /> Suggest skills from the description</button></div>
        <div>
          <div className="grid gap-5 sm:grid-cols-2">
            <SkillBox id="skills" label="Primary skills" required hint="About 70% of the questions. At least one is needed." skills={skills} onChange={setSkills} other={secondary} />
            <SkillBox id="secondary-skills" label="Secondary skills" hint="Optional. About 30% of the questions." skills={secondary} onChange={setSecondary} other={skills} />
          </div>
          {bank && bank.skills.length > 0 && (
            <div className="mt-3"><div className="text-xs font-semibold uppercase tracking-wide text-ink-400">In the question bank (adds to primary skills)</div>
              <div className="mt-1 flex flex-wrap gap-2">
                {bank.skills.filter((b) => b.skill !== "general" && !skills.includes(b.skill) && !secondary.includes(b.skill)).map((b) => (
                  <button type="button" key={b.skill} onClick={() => setSkills([...skills, b.skill])}
                    className="rounded-full border border-ink-200 px-3 py-1 text-sm text-ink-600 transition hover:border-brand-400 hover:text-brand-700">+ {b.skill}</button>
                ))}
              </div></div>
          )}
          {coverage && (
            <div className="mt-3 overflow-hidden rounded-lg border border-ink-200 text-sm">
              <div className="table-scroll"><table className="w-full"><thead className="bg-ink-50 text-left text-xs uppercase tracking-wide text-ink-500">
                <tr><th className="px-3 py-2">Skill</th>{(["mcq", "theory", "scenario", "coding"] as const).map((k) => <th key={k} className="px-3 py-2 align-bottom">{QUESTION_TYPE_LABEL[k]}</th>)}</tr></thead>
                <tbody>{coverage.skills.map((r) => (
                  <tr key={r.skill} className="border-t border-ink-100"><td className="px-3 py-2 font-semibold">{r.skill}</td>
                    {[r.mcq, r.theory, r.scenario, r.coding].map((n, i) => <td key={i} className={clsx("px-3 py-2", n === 0 && "text-ink-300")}>{n}</td>)}</tr>))}</tbody></table></div>
              <p className="border-t border-ink-100 bg-ink-50 px-3 py-2 text-xs text-ink-500">Approved questions at {levelRangeText(level)}.</p>
            </div>
          )}</div>
        {roleId && (
          <div><label className="label" htmlFor="req-status">Requirement status</label>
            <select id="req-status" className="input" value={reqStatus} onChange={(e) => setReqStatus(e.target.value as "open" | "closed")}>
              <option value="open">Open</option><option value="closed">Closed</option></select>
            <p className="mt-1 text-xs text-ink-500">Close a requirement when the client no longer needs the role filled. It stays on the client&apos;s page.</p></div>
        )}
        <div><label className="label" htmlFor="level">Role level</label>
          <select id="level" className="input" value={level} onChange={(e) => setLevel(Number(e.target.value))}>
            {LEVELS.map((l) => <option key={l} value={l}>{levelLabel(l)}</option>)}
          </select>
          <p className="mt-1 text-xs text-ink-500">Questions closest to this level are asked first.</p></div>
        <div><label className="label" htmlFor="lang">Coding language</label>
          <select id="lang" className="input" value={language} onChange={(e) => setLanguage(e.target.value)}>
            <option value="any">Candidate chooses on each question (recommended)</option>
            {LANGUAGE_OPTIONS.map((l) => <option key={l.id} value={l.id}>Only {l.label}</option>)}
          </select>
          <p className="mt-1 text-xs text-ink-500">By default the candidate picks the programming language on the question page, from the languages installed in the code sandbox. Choose one language to fix it for this role.</p></div>
        <div><label className="label" htmlFor="notes">Hiring manager notes (optional)</label>
          <textarea id="notes" className="input" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="What matters most for this role? Adaptive interviews use these notes too." /></div>
        <div className="flex gap-3">
          <Link href={href("/recruiter/roles")} className="btn-secondary">{createdId ? "Back to roles" : "Cancel"}</Link>
          <button className="btn-primary flex-1" disabled={busy || missing.length > 0}>{busy && <Spinner className="h-4 w-4 text-white" />} {roleKey ? "Save changes" : "Create role"}</button>
        </div>
        {missing.length > 0 && <p className="mt-2 text-sm text-ink-500" role="status">To {roleKey ? "save" : "create the role"}, add {missing.join(", ")}.</p>}
      </form>

      <Modal open={confirmGaps !== null} onClose={() => setConfirmGaps(null)} title="Some skills have no questions yet">
        <p className="flex items-start gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-800"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>The question bank has no questions for <strong>{(confirmGaps ?? []).join(", ")}</strong> at {levelRangeText(level)}. The interview will use general questions for these skills (debugging, system design, teamwork) instead of questions about them. Add approved questions to the question bank if you want them tested directly. This does not stop you sending an invite.</span></p>
        <p className="mt-3 text-sm text-ink-600">{roleId ? "Save the changes anyway, or go back to change the skills or the level." : "Create the role anyway, or go back to change the skills or the level."}</p>
        <div className="mt-5 flex flex-wrap justify-end gap-3">
          <button type="button" className="btn-secondary" onClick={() => setConfirmGaps(null)}>Go back</button>
          <button type="button" className="btn-primary" onClick={() => void save()} disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />} {roleId ? "Save anyway" : "Create role anyway"}</button>
        </div>
      </Modal>
    </div>
  );
}

/** A box of skill tags: type a skill and press Enter. A skill cannot be in both the primary and the secondary box. */
function SkillBox({ id, label, hint, required, skills, onChange, other }: { id: string; label: string; hint: string; required?: boolean; skills: string[]; onChange: (s: string[]) => void; other: string[] }) {
  const [input, setInput] = useState("");
  const add = () => {
    const s = input.trim().toLowerCase();
    if (s && !skills.includes(s) && !other.includes(s)) onChange([...skills, s]);
    setInput("");
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } };
  return (
    <div>
      <label className="label" htmlFor={id}>{label} {required && <span className="text-red-600">*</span>}</label>
      <p className="mb-1 text-xs text-ink-500">{hint}</p>
      <div className="flex gap-2">
        <input id={id} className="input" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} placeholder="Type a skill and press Enter" />
        <button type="button" className="btn-secondary" onClick={add} aria-label={`Add ${label.toLowerCase()}`}><Plus className="h-4 w-4" /></button>
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        {skills.map((s) => (
          <span key={s} className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-3 py-1 text-sm font-semibold text-brand-700">
            {s}<button type="button" onClick={() => onChange(skills.filter((x) => x !== s))} aria-label={`Remove ${s}`}><X className="h-3.5 w-3.5" /></button>
          </span>
        ))}
      </div>
    </div>
  );
}
