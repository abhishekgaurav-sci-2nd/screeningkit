"use client";
import clsx from "clsx";
import { AlertTriangle, FileText, FileUp, UserCheck, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Modal, Spinner } from "@/components/ui";
import { api, ApiError, CandidateRecord, resumeUrl } from "@/lib/api";

const MAX_SKILLS = 30;
export const MAX_RESUME_BYTES = 5 * 1024 * 1024;
const RESUME_EXT = /\.(pdf|docx?|DOCX?|PDF)$/;
type Parsed = { name: string; email: string; phone: string; skills: string[]; other_technologies: string[]; warnings: string[] };
type Lookup = { candidate: CandidateRecord | null; on_requirement: boolean };

/** Why a file cannot be used as a resume, or null when it can. */
export function resumeProblem(file: File): string | null {
  if (!RESUME_EXT.test(file.name)) return "Only PDF, DOC or DOCX files are accepted.";
  if (file.size > MAX_RESUME_BYTES) return "The file is larger than 5 MB.";
  if (file.size === 0) return "The file is empty.";
  return null;
}

async function uploadResume(candidateId: string, file: File): Promise<CandidateRecord> {
  return api<CandidateRecord>(`/candidates/${candidateId}/resume?filename=${encodeURIComponent(file.name)}`,
    { method: "POST", body: file, headers: { "Content-Type": "application/octet-stream" } });
}

const detailText = (e: unknown) => (e instanceof ApiError ? (e.message_text ?? (typeof e.detail === "string" ? e.detail : "Something went wrong. Try again.")) : "Something went wrong. Try again.");

/**
 * Add a candidate (first name, last name, email and contact number are all required; the resume is optional), or correct one.
 * Typing an email that already exists shows who owns it and offers "Use this candidate" instead of making a second record.
 * `roleId`: the requirement the person is being added to, so someone already on it is flagged.
 */
export function CandidateFormModal({ open, candidate, roleId, onClose, onSaved, onUse }: {
  open: boolean; candidate: CandidateRecord | null; roleId?: string; onClose: () => void;
  onSaved: (c: CandidateRecord, note?: string) => void; onUse?: (c: CandidateRecord) => void;
}) {
  const editing = candidate !== null;
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [removeResume, setRemoveResume] = useState(false);
  const [owner, setOwner] = useState<Lookup | null>(null);  // who the typed email belongs to
  const [skills, setSkills] = useState<string[]>([]);  // technologies on the resume, kept with the candidate for the reviewer
  const [others, setOthers] = useState<string[]>([]);  // technologies the resume names that the question bank does not cover (suggestions)
  const [skillInput, setSkillInput] = useState("");
  const [filled, setFilled] = useState(false);  // the fields were read from a resume and nobody has checked them yet
  const [checked, setChecked] = useState(false);
  const [reading, setReading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setFirst(candidate?.first_name ?? ""); setLast(candidate?.last_name ?? ""); setEmail(candidate?.email ?? ""); setPhone(candidate?.phone ?? ""); setSkills(candidate?.skills ?? []); setOthers([]); setSkillInput("");
    setFile(null); setFileError(null); setRemoveResume(false); setOwner(null); setFilled(false); setChecked(false); setError(null);
  }, [open, candidate]);

  useEffect(() => {  // who owns this email? (not for the candidate's own, unchanged email)
    const e = email.trim().toLowerCase();
    if (!open || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e) || e === candidate?.email) { setOwner(null); return; }
    const t = setTimeout(() => api<Lookup>(`/candidates/lookup?email=${encodeURIComponent(e)}${roleId ? `&role_id=${roleId}` : ""}`).then(setOwner).catch(() => setOwner(null)), 300);
    return () => clearTimeout(t);
  }, [email, open, candidate, roleId]);

  function choose(f: File | undefined) {
    if (!f) return;
    const problem = resumeProblem(f);
    setFileError(problem); setFile(problem ? null : f); setRemoveResume(false);
    if (input.current) input.current.value = "";
    if (!problem) void fill(f, !editing);  // adding: the details are filled in as soon as the file is chosen. Editing: only the technologies, so details already saved are not overwritten
  }

  const addSkill = (raw: string) => {
    const x = raw.trim().toLowerCase();
    if (x && x.length <= 40 && !skills.includes(x) && skills.length < MAX_SKILLS) setSkills((cur) => [...cur, x]);
  };

  /** Read the file: the name, email and number (when `details`), and always the technologies, for the recruiter to check. */
  async function fill(f: File | null = file, details = true) {
    if (!f) return;
    setReading(true); setError(null);
    try {
      const d = await api<Parsed>("/resume/parse", { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream" } });
      if (details) {
        const [first1, ...rest] = d.name.trim().split(/\s+/);
        if (first1) { setFirst(first1); setLast(rest.join(" ")); }
        if (d.email) setEmail(d.email);
        if (d.phone) setPhone(d.phone);
        setFilled(true); setChecked(false);
      }
      setSkills((cur) => Array.from(new Set([...cur, ...d.skills])).slice(0, MAX_SKILLS));
      setOthers(d.other_technologies ?? []);
      if (d.warnings?.length) setError(d.warnings.join(" "));
    } catch (e) { setError(detailText(e)); } finally { setReading(false); }
  }

  const taken = owner?.candidate ?? null;
  const ready = first.trim() && last.trim() && email.trim() && phone.trim() && !taken && (!filled || checked);

  async function save() {
    setBusy(true); setError(null);
    let saved: CandidateRecord | null = null;
    try {
      const body = JSON.stringify({ first_name: first, last_name: last, email, phone, skills });
      let revoked = 0;
      if (editing) {
        const r = await api<CandidateRecord & { links_revoked: number }>(`/candidates/${candidate.id}`, { method: "PUT", body });
        saved = r; revoked = r.links_revoked;
      } else saved = await api<CandidateRecord>("/candidates", { method: "POST", body });
      if (file) saved = await uploadResume(saved.id, file);
      else if (editing && removeResume && candidate.resume) saved = await api<CandidateRecord>(`/candidates/${saved.id}/resume`, { method: "DELETE" });
      onSaved(saved, revoked > 0 ? `Their ${revoked === 1 ? "unused invitation link was" : "unused invitation links were"} cancelled because the email changed. Send a new invite.` : undefined);
    } catch (e) {
      if (e instanceof ApiError && e.reason === "email_exists") {
        const c = (e.detail as { candidate: CandidateRecord }).candidate;
        setOwner({ candidate: c, on_requirement: false });
      } else if (saved) {  // the candidate was saved but the resume was not
        setError(`The candidate was saved, but the resume was not: ${detailText(e)}`);
        onSaved(saved);
        return;
      } else setError(detailText(e));
    } finally { setBusy(false); }
  }

  const currentResume = editing && candidate.resume && !removeResume && !file ? candidate.resume.name : null;
  return (
    <Modal wide open={open} onClose={onClose} title={editing ? "Edit candidate" : "Add candidate"}>
      <form onSubmit={(e) => { e.preventDefault(); e.stopPropagation(); if (ready) void save(); }} className="space-y-4">  {/* stopPropagation: the invite page has its own form, and this save must not reach it */}
        {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        <div className="grid gap-3 sm:grid-cols-2">
          <div><label className="label" htmlFor="cf-first">First name <span className="text-red-600">*</span></label>
            <input id="cf-first" className={clsx("input", filled && !checked && "ring-2 ring-amber-300")} required autoFocus={!editing} value={first} maxLength={100} onChange={(e) => setFirst(e.target.value)} /></div>
          <div><label className="label" htmlFor="cf-last">Last name <span className="text-red-600">*</span></label>
            <input id="cf-last" className={clsx("input", filled && !checked && "ring-2 ring-amber-300")} required value={last} maxLength={100} onChange={(e) => setLast(e.target.value)} /></div>
        </div>
        <div><label className="label" htmlFor="cf-email">Email <span className="text-red-600">*</span></label>
          <input id="cf-email" type="email" className={clsx("input", filled && !checked && "ring-2 ring-amber-300")} required value={email} maxLength={320} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.com" />
          {taken && (
            <div role="status" className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
              <span className="flex items-start gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><span>
                {editing ? <>This email already belongs to <strong>{taken.name}</strong>. Use a different email.</>
                  : owner?.on_requirement ? <><strong>{taken.name}</strong> already has this email and is already on this requirement. Nothing is added.</>
                  : <>This email already belongs to <strong>{taken.name}</strong>{taken.phone ? ` (${taken.phone})` : ""}. A second record is not made.</>}</span></span>
              {!editing && !owner?.on_requirement && onUse && <button type="button" className="btn-secondary !py-1.5" onClick={() => onUse(taken)}><UserCheck className="h-4 w-4" /> Use this candidate</button>}
            </div>)}
        </div>
        <div><label className="label" htmlFor="cf-phone">Contact number <span className="text-red-600">*</span></label>
          <input id="cf-phone" type="tel" className={clsx("input", filled && !checked && "ring-2 ring-amber-300")} required value={phone} maxLength={30} onChange={(e) => setPhone(e.target.value)} placeholder="+91 98765 43210" />
          <p className="mt-1 text-xs text-ink-500">7 to 15 digits. A leading + and spaces are fine.</p></div>

        <div>
          <span className="label">Resume (optional)</span>
          <input ref={input} id="cf-resume" type="file" accept=".pdf,.doc,.docx" className="sr-only" onChange={(e) => choose(e.target.files?.[0])} />
          {file || currentResume ? (
            <div className="flex items-center justify-between gap-3 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-sm">
              <span className="flex min-w-0 items-center gap-2"><FileText className="h-4 w-4 shrink-0 text-ink-500" />
                {file ? <span className="truncate font-semibold">{file.name}</span>
                  : <a className="truncate font-semibold text-brand-700 hover:underline" href={resumeUrl(candidate!.id)} target="_blank" rel="noreferrer">{currentResume}</a>}</span>
              <span className="flex shrink-0 gap-3">
                {file && <button type="button" className="font-semibold text-brand-700 disabled:opacity-50" disabled={reading} onClick={() => void fill(file, true)}>{reading ? "Reading…" : "Fill in the details again"}</button>}
                <label htmlFor="cf-resume" className="cursor-pointer font-semibold text-brand-700">Replace</label>
                <button type="button" aria-label="Remove the resume" className="text-ink-500" onClick={() => { setFile(null); setRemoveResume(true); }}><X className="h-4 w-4" /></button></span>
            </div>
          ) : (
            <label htmlFor="cf-resume" className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border-2 border-dashed border-ink-200 px-4 py-4 text-sm font-semibold text-ink-600 transition hover:border-brand-400 hover:text-brand-700">
              <FileUp className="h-5 w-5" /> Attach a resume <span className="font-normal text-ink-400">(PDF, DOC or DOCX, up to 5 MB)</span></label>
          )}
          {fileError && <p role="alert" className="mt-1 text-sm text-red-700">{fileError}</p>}
          {reading && <p className="mt-1 flex items-center gap-2 text-sm text-ink-600"><Spinner className="h-4 w-4" /> Reading the resume…</p>}
          <p className="mt-1 text-xs text-ink-500">Kept privately with the candidate. Only signed-in staff can open it. The name, email, number and technologies are read from it when you choose a file.</p>
        </div>

        <div>
          <label className="label" htmlFor="cf-skills">Technologies on the resume <span className="font-normal text-ink-400">(optional, for the reviewer)</span></label>
          <input id="cf-skills" className="input" value={skillInput} maxLength={40} placeholder="Type a technology and press Enter"
            onChange={(e) => setSkillInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addSkill(skillInput); setSkillInput(""); } }} />
          {skills.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">{skills.map((x) => (
              <span key={x} className="inline-flex items-center gap-1 rounded-full bg-brand-50 px-2.5 py-1 text-xs font-semibold text-brand-700">
                {x}<button type="button" aria-label={`Remove ${x}`} onClick={() => setSkills(skills.filter((y) => y !== x))}><X className="h-3.5 w-3.5" /></button></span>))}</div>)}
          {others.filter((t) => !skills.includes(t.toLowerCase())).length > 0 && (
            <div className="mt-2 text-xs text-ink-500">Also on the resume, not covered by the question bank (click to add):
              <div className="mt-1 flex flex-wrap gap-1.5">{others.filter((t) => !skills.includes(t.toLowerCase())).map((t) => (
                <button type="button" key={t} onClick={() => addSkill(t)} className="rounded-full border border-ink-200 px-2.5 py-1 text-ink-600 hover:border-brand-400 hover:text-brand-700">+ {t}</button>))}</div></div>)}
          <p className={clsx("mt-1 text-xs", skills.length >= MAX_SKILLS ? "font-semibold text-amber-700" : "text-ink-500")}>{skills.length >= MAX_SKILLS ? `That is the most (${MAX_SKILLS}). Remove one to add another.` : `The questions follow the role's skills. These are shown to the reviewer. ${skills.length} of ${MAX_SKILLS}.`}</p>
        </div>

        {filled && (
          <label className={clsx("flex items-start gap-2 rounded-lg p-3 text-sm", checked ? "bg-emerald-50" : "bg-amber-50")}>
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
            <span><strong>I have checked the name, email and number against the resume.</strong> They were filled in automatically and can be wrong.</span></label>)}

        <div className="sticky -bottom-6 -mx-6 -mb-6 flex justify-end gap-2 border-t border-ink-100 bg-white px-6 py-4">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-primary" disabled={busy || !ready}>{busy && <Spinner className="h-4 w-4 text-white" />} {editing ? "Save changes" : "Save candidate"}</button>
        </div>
      </form>
    </Modal>
  );
}
