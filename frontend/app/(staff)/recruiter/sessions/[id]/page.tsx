"use client";
import clsx from "clsx";
import { AlertTriangle, ArrowLeft, Camera, CheckCircle2, ClipboardPaste, Code2, Eye, ListChecks, MessageSquareText, Mic, Play, ShieldAlert, ShieldCheck, Timer, Trash2, Trophy, UserRound, Video } from "lucide-react";
import { motion } from "framer-motion";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Avatar, Badge, EmptyState, Modal, ProgressBar, Reveal, Spinner, StatusBadge, Tabs, Toast, formatTime, formatWhen, limitColor } from "@/components/ui";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { Scorecard } from "@/components/Scorecard";
import { useMe } from "@/components/StaffGate";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";
import { useScope } from "@/lib/scope";
import { api, ApiError, audioUrl, LANGUAGE_OPTIONS, Scorecard as ScorecardData, SessionDetail, videoUrl } from "@/lib/api";

type Tab = "overview" | "scorecard" | "mcq" | "interview" | "coding" | "integrity";

const EVENT_LABEL: Record<string, string> = {
  looking_away: "Looked away from the screen", tab_switch: "Left the test window", tab_away: "Time away from the test window", paste: "Pasted text",
  keystroke_anomaly: "Unusual typing", no_face: "No face in view", multi_face: "More than one face",
  camera_lost: "Camera lost", connection_lost: "Connection lost",
  phone_detected: "Phone on camera", book_detected: "Book on camera", laptop_detected: "Laptop on camera",
  second_screen_detected: "Second screen on camera", second_voice: "Another voice in an answer", page_reloaded: "Page refreshed during the test (carried on)",
  different_person: "Looked like a different person", id_photo_mismatch: "ID photo did not match",
};

/** The camera recording, with a way to jump to the moment around an event (10 seconds either side). A page refresh during the test starts a
 *  new recording, so there can be several parts: they play one after another, and an event is found in the part that was recording at that time. */
type VideoPart = { n: number; start: number; bytes: number; available: boolean };
function RecordingPlayer({ sessionId, parts, clip }: { sessionId: string; parts: VideoPart[]; clip: { from: number; to: number; nonce: number } | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  const stopAt = useRef<number | null>(null);
  const pending = useRef<{ at: number; stop: number } | null>(null);
  const shown = parts.filter((p) => p.available);
  const [index, setIndex] = useState(0);
  const wantPlay = useRef(false);  // the next part starts by itself when the one before it ends
  const part = shown[Math.min(index, shown.length - 1)];

  // Go to a moment once the right part is loaded (or now, when it already is).
  const apply = () => {
    const v = ref.current;
    const target = pending.current;
    if (!v || !target) return;
    pending.current = null;
    stopAt.current = target.stop;
    v.currentTime = target.at;
    void v.play().catch(() => undefined);
  };

  // MediaRecorder files have no length until they are fully read. Seeking far ahead and back makes the browser work it out.
  const fixDuration = () => {
    const v = ref.current;
    if (!v) return;
    if (v.duration !== Infinity) { apply(); if (wantPlay.current) { wantPlay.current = false; void v.play().catch(() => undefined); } return; }
    const back = () => {
      v.removeEventListener("timeupdate", back);
      v.currentTime = 0;
      apply();
      if (wantPlay.current && !pending.current) { wantPlay.current = false; void v.play().catch(() => undefined); }  // working out the length stopped it: carry on
    };
    v.addEventListener("timeupdate", back);
    v.currentTime = 1e101;
  };

  useEffect(() => {
    if (!clip || shown.length === 0) return;
    let target = 0;
    const at = (clip.from + clip.to) / 2;  // the event itself: the clip is 10 seconds either side, and may start before the part that holds it
    shown.forEach((p, i) => { if (p.start <= at) target = i; });  // the last part that had started recording by then
    const p = shown[target];
    pending.current = { at: Math.max(0, clip.from - p.start), stop: Math.max(0, clip.to - p.start) };
    if (target !== index) setIndex(target);  // the new part loads, then onLoadedMetadata goes to the moment
    else apply();
  }, [clip]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!part) return null;
  return (
    <div>
      <video key={part.n} ref={ref} controls preload="metadata" src={videoUrl(sessionId, part.n)} onLoadedMetadata={fixDuration}
        onEnded={() => { if (index < shown.length - 1) { wantPlay.current = true; setIndex(index + 1); } }}
        onTimeUpdate={(e) => { if (stopAt.current !== null && e.currentTarget.currentTime >= stopAt.current) { e.currentTarget.pause(); stopAt.current = null; } }}
        className="aspect-[4/3] w-full rounded-xl bg-ink-900" />
      {shown.length > 1 && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-ink-600">
          <span>The page was refreshed during the test, so the recording is in {shown.length} parts. They play one after another.</span>
          <span className="flex gap-1">{shown.map((p, i) => (
            <button key={p.n} type="button" className={clsx("rounded-full px-2.5 py-1 font-semibold", i === index ? "bg-brand-700 text-white" : "bg-ink-100 text-ink-700 hover:bg-ink-200")}
              onClick={() => { pending.current = null; wantPlay.current = false; setIndex(i); }}>Part {i + 1} · from {formatTime(p.start)}</button>))}</span>
        </div>
      )}
    </div>
  );
}

function Mini({ label, value, hint, tone }: { label: string; value: string; hint?: string; tone?: "green" | "amber" | "red" }) {
  return (
    <div className="card p-5">
      <div className="text-sm text-ink-500">{label}</div>
      <div className={clsx("mt-1 text-3xl font-bold tabular-nums", tone === "green" && "text-emerald-600", tone === "amber" && "text-amber-600", tone === "red" && "text-red-600")}>{value}</div>
      {hint && <div className="mt-1 text-xs text-ink-500">{hint}</div>}
    </div>
  );
}


type CodingTask = NonNullable<SessionDetail["coding"]>["tasks"][number];

/** One coding question: the code, the hidden-test result and the paste and typing record. */
function CodingTaskView({ t }: { t: CodingTask }) {
  const passedHidden = t.hidden.filter(Boolean).length;
  return (
      <div className="grid gap-5 lg:grid-cols-3 print:grid-cols-3">
              <div className="space-y-4 lg:col-span-2 print:col-span-2">
                <div className="card p-5"><div className="flex items-center justify-between"><h2 className="font-bold">{t.task.title}</h2>
                  {t.auto_submitted && <Badge tone="amber">Submitted automatically at time-out</Badge>}{!t.submitted && <Badge tone="violet">In progress (latest autosave)</Badge>}</div>
                  <p className="mt-1 text-sm text-ink-500">{t.task.prompt}</p></div>
                <div className="print-code overflow-hidden rounded-2xl border border-ink-800 bg-ink-900 shadow-card">
                  <div className="flex items-center justify-between border-b border-ink-700 px-4 py-2 text-xs text-ink-300"><span>{LANGUAGE_OPTIONS.find((l) => l.id === t.task.language)?.file ?? "solution.js"}</span><span>{t.code.split("\n").length} lines</span></div>
                  <pre className="overflow-x-auto p-4 font-mono text-sm leading-6 text-ink-100"><code>{t.code.replace(/\n$/, "").split("\n").map((line, i) => (
                    <div key={i} className="flex"><span className="mr-4 w-6 shrink-0 select-none text-right text-ink-500">{i + 1}</span><span className="whitespace-pre">{line || " "}</span></div>))}</code></pre>
                </div>
              </div>
              <div className="space-y-4">
                <div className="card p-5">
                  <h3 className="font-bold">Hidden tests</h3>
                  {t.submitted ? (<>
                    <div className="mt-2 text-3xl font-bold tabular-nums">{passedHidden} <span className="text-lg text-ink-400">of {t.hidden.length}</span></div>
                    <div className="mt-3 flex gap-2">{t.hidden.map((p, i) => (
                      <motion.span key={i} initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ delay: i * 0.06 }} title={p ? "Passed" : "Failed"}
                        className={clsx("flex h-8 w-8 items-center justify-center rounded-full text-sm font-bold text-white", p ? "bg-emerald-500" : "bg-red-500")}>{p ? "✓" : "✗"}</motion.span>))}</div>
                  </>) : <p className="mt-2 text-sm text-ink-500">Runs when the candidate submits.</p>}
                </div>
                {t.visible.length > 0 && (
                  <div className="card p-5"><h3 className="font-bold">Example tests</h3>
                    <ul className="mt-2 space-y-2 text-sm">{t.visible.map((r) => (
                      <li key={r.index} className="flex items-start gap-2">{r.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 text-emerald-500" /> : <AlertTriangle className="mt-0.5 h-4 w-4 text-red-500" />}
                        <span>Test {r.index + 1}{!r.passed && <span className="text-ink-500"> returned {r.error ?? r.actual}</span>}</span></li>))}</ul></div>
                )}
                <div className="card p-5">
                  <h3 className="font-bold">Paste and typing</h3>
                  <div className="mt-2 grid grid-cols-2 gap-3 text-sm"><div><div className="text-2xl font-bold">{t.typing.paste_count}</div><div className="text-ink-500">pastes</div></div>
                    <div><div className="text-2xl font-bold">{t.typing.pasted_chars}</div><div className="text-ink-500">characters pasted</div></div></div>
                  {t.typing.flags.length === 0 ? <p className="mt-3 text-sm text-emerald-700">No unusual input.</p> : (
                    <ul className="mt-3 space-y-1.5 text-sm">{t.typing.flags.map((f, i) => (
                      <li key={i} className="flex items-center gap-2"><ClipboardPaste className="h-4 w-4 text-amber-600" /><span>{f.type.replace("_", " ")}{f.chars ? `, ${f.chars} characters` : ""}{f.chars_per_second ? `, ${f.chars_per_second} per second` : ""} at {formatTime(f.t)}</span></li>))}</ul>)}
                  <p className="mt-3 text-xs text-ink-400">Only text copied from the test page can be pasted. A paste from outside is blocked and still logged for review.</p>
                </div>
              </div>
            </div>
  );
}

/** The coding tab. When the report is saved as PDF (`all`), every question is shown, not just the selected one. */
function CodingTab({ coding, all }: { coding: NonNullable<SessionDetail["coding"]>; all: boolean }) {
  const [idx, setIdx] = useState(Math.max(0, coding.tasks.findIndex((x) => x.final)));
  const t = coding.tasks[Math.min(idx, coding.tasks.length - 1)];
  return (
    <div className="space-y-4">
      {coding.tasks.length > 1 && (
        <div className="card flex flex-wrap items-center gap-2 p-2" role="tablist" aria-label="Coding questions">
          {coding.tasks.map((x, i) => (
            <button key={x.task.id} role="tab" aria-selected={i === idx} onClick={() => setIdx(i)}
              className={clsx("flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition", i === idx ? "bg-brand-600 text-white" : "text-ink-600 hover:bg-ink-100")}>
              {x.task.title}{x.final ? <span className={clsx("rounded-full px-2 py-0.5 text-xs", i === idx ? "bg-white/20" : "bg-emerald-50 text-emerald-700")}>Final, scored</span> : <span className={clsx("rounded-full px-2 py-0.5 text-xs", i === idx ? "bg-white/20" : "bg-ink-100 text-ink-500")}>Not scored</span>}
            </button>))}
        </div>)}
      {all ? coding.tasks.map((x) => <CodingTaskView key={x.task.id} t={x} />) : <CodingTaskView t={t} />}
    </div>
  );
}

const TAB_TITLE: Record<Tab, string> = { overview: "Overview", scorecard: "Scorecard", mcq: "Knowledge questions", interview: "Scenario answers", coding: "Coding", integrity: "Integrity" };

const MOVE_LABEL: Record<string, string> = { start: "First question", harder: "Harder", deeper: "Deeper", same: "Same level", easier: "Easier", new_topic: "New topic" };

export default function SessionDetailPage() {
  const { demo, href } = useScope();
  const { me } = useMe();
  const router = useRouter();
  const [deleting, setDeleting] = useState(false);
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<SessionDetail | null>(null);
  const [card, setCard] = useState<ScorecardData | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [error, setError] = useState<string | null>(null);
  const [modal, setModal] = useState(false);
  const [clip, setClip] = useState<{ from: number; to: number; nonce: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  // Saving the report as PDF shows every tab, not only the open one. Animations need about a second to finish before the page is printed.
  const { printing, save } = useSavePdf(() => pdfFileName(["Candidate-report", d?.candidate.name, d?.role.title]), 1500);

  const load = useCallback(() => Promise.all([api<SessionDetail>(`/sessions/${id}/detail`), api<ScorecardData>(`/sessions/${id}/scorecard`)])
    .then(([detail, score]) => { setD(detail); setCard(score); })
    .catch((e) => setError(e instanceof ApiError ? String(e.detail) : String(e))), [id]);
  useEffect(() => {
    void load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  async function deleteCandidate() {
    setBusy(true);
    try { await api(`/admin/sessions/${id}`, { method: "DELETE" }); router.replace(href("/recruiter")); }
    catch { setToast("Could not delete. Only admins can do this."); setBusy(false); setDeleting(false); }
  }

  async function reinstate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    try {
      setD(await api<SessionDetail>(`/sessions/${id}/integrity/reinstate`, { method: "POST", body: JSON.stringify({ reviewer: f.get("reviewer"), note: f.get("note") }) }));
      setModal(false);
      setToast("Candidate reinstated. The decision is recorded with your note.");
    } catch (err) { setToast(err instanceof ApiError ? String(err.detail) : String(err)); } finally { setBusy(false); }
  }

  if (error) return <div className="card"><EmptyState icon={<AlertTriangle className="h-7 w-7" />} title="Could not load this candidate">{error}</EmptyState></div>;
  if (!d) return <div className="flex min-h-[40vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  const show = (t: Tab) => printing || tab === t;
  const sectionTitle = (t: Tab) => (printing ? <h2 className="mb-3 mt-8 border-b border-ink-300 pb-1 text-xl font-bold">{TAB_TITLE[t]}</h2> : null);
  const finalTasks = d.coding ? d.coding.tasks.filter((x) => x.final) : [];
  const hiddenPassed = finalTasks.reduce((n, x) => n + x.hidden.filter(Boolean).length, 0);
  const hiddenTotal = finalTasks.reduce((n, x) => n + x.hidden.length, 0);
  const warnings = Object.values(d.integrity.counts).reduce((a, b) => a + b, 0);
  const flags = d.coding?.typing.flags.length ?? 0;  // across every question the candidate worked on
  const reinstated = d.integrity.reinstatements?.length ?? 0;
  const everCounted = d.integrity.events.filter((e) => e.counted).length;  // reinstating resets the running count, but what happened stays on record
  const shownFlags = reinstated > 0 ? everCounted + flags : warnings + flags;
  const words = d.interview.turns.filter((t) => t.transcript).map((t) => t.words);
  const avgWords = words.length ? Math.round(words.reduce((a, b) => a + b, 0) / words.length) : 0;

  return (
    <div className="space-y-6">
      <PrintHeader title="Candidate screening report" note="Internal. For recruiters only. Not for sharing with the client." />
      <Link href={href("/recruiter")} className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-500 hover:text-brand-700 print:hidden"><ArrowLeft className="h-4 w-4" /> Dashboard</Link>

      <Reveal>
        <div className="card flex flex-wrap items-center gap-5 p-6">
          <Avatar name={d.candidate.name} size={64} />
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-extrabold">{d.candidate.name}</h1>
            <p className="text-ink-500">{d.candidate.email} · {d.role.title}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <StatusBadge status={d.status} />
              <Badge>{d.role.mode === "adaptive" ? "Adaptive" : "Question bank"}</Badge>
              {d.candidate.extra_time_pct > 0 && <Badge tone="violet">+{d.candidate.extra_time_pct}% time</Badge>}
              {d.role.skills.map((s) => <Badge key={s} tone="brand">{s}</Badge>)}
            </div>
          </div>
          <SavePdfButton label="Save report as PDF" onClick={save} />
          {d.integrity.ended && <button className="btn-primary" onClick={() => setModal(true)}><ShieldCheck className="h-4 w-4" /> Review and reinstate</button>}
          {!demo && me.user.role === "admin" && <button className="btn-ghost text-red-600 hover:bg-red-50" onClick={() => setDeleting(true)}><Trash2 className="h-4 w-4" /> Delete candidate data</button>}
        </div>
      </Reveal>

      {d.integrity.ended && (
        <div role="alert" className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-red-800">
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" />
          <div><div className="font-bold">Session ended automatically</div>
            <div className="text-sm">{d.integrity.ended_by === "tab_away" ? `The candidate stayed away from the test window for more than ${d.integrity.tab_away_seconds} seconds (see the time away in the Integrity tab).` : `The limit for ${d.integrity.ended_by === "looking_away" ? "looking away" : "leaving the test window"} was reached.`} A human decides what happens next. Check the Integrity tab, then reinstate or decline.</div></div>
        </div>
      )}

      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview", icon: <Eye className="h-4 w-4" /> },
        { id: "scorecard", label: "Scorecard", icon: <Trophy className="h-4 w-4" />, badge: card?.scored ? Math.round(card.total ?? 0) : undefined },
        ...(d.mcq ? [{ id: "mcq" as const, label: "Knowledge questions", icon: <ListChecks className="h-4 w-4" />, badge: d.mcq.submitted && d.mcq.correct !== null ? `${d.mcq.correct}/${d.mcq.mcq_total}` : undefined }] : []),
        { id: "interview", label: "Scenario answers", icon: <Mic className="h-4 w-4" />, badge: d.interview.answered },
        { id: "coding", label: "Coding", icon: <Code2 className="h-4 w-4" /> },
        { id: "integrity", label: "Integrity", icon: <ShieldCheck className="h-4 w-4" />, badge: shownFlags || undefined },
      ]} />

      <motion.div key={tab} className={printing ? "space-y-6" : undefined} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
        {sectionTitle("overview")}
        {show("overview") && (
          <div className="space-y-5">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {d.mcq && <Mini label="Multiple choice" value={d.mcq.submitted && d.mcq.correct !== null ? `${d.mcq.correct} of ${d.mcq.mcq_total}` : `${d.mcq.answered} of ${d.mcq.total} answered`} tone={d.mcq.submitted && d.mcq.correct !== null && d.mcq.mcq_total ? (d.mcq.correct / d.mcq.mcq_total >= 0.7 ? "green" : d.mcq.correct / d.mcq.mcq_total >= 0.4 ? "amber" : "red") : undefined} hint={d.mcq.submitted ? (d.mcq.auto_submitted ? "Submitted automatically at time-out" : `Plus ${d.mcq.theory_total} theoretical answers, rated on the scorecard`) : "In progress"} />}
              <Mini label="Scenario answers" value={`${d.interview.turns.filter((t) => t.transcript !== null).length} of ${d.interview.total_questions}`} hint={d.role.mode === "adaptive" ? "Questions written by the AI" : "Questions from the bank"} />
              <Mini label="Average answer length" value={`${avgWords} words`} hint="From the transcript" />
              <Mini label="Hidden tests passed" value={d.coding?.submitted ? `${hiddenPassed} of ${hiddenTotal}` : "–"} tone={d.coding?.submitted ? (hiddenPassed === hiddenTotal ? "green" : hiddenPassed === 0 ? "red" : "amber") : undefined} hint={d.coding ? (d.coding.submitted ? finalTasks.map((x) => x.task.title).join(", ") : "Coding in progress") : "Coding not started"} />
              <Mini label="Integrity flags" value={String(shownFlags)} tone={d.integrity.ended ? "red" : shownFlags || reinstated ? "amber" : "green"} hint={d.integrity.ended ? "Session ended" : reinstated ? `Reinstated ${reinstated === 1 ? "once" : reinstated + " times"} after it ended: review the Integrity tab` : shownFlags ? "Review the Integrity tab" : "Clear"} />
            </div>
            <div className="card p-5">
              <h2 className="mb-3 flex items-center gap-2 text-base font-bold"><Camera className="h-4 w-4 text-brand-600" />Candidate device check</h2>
              {d.setup === null ? <p className="text-sm text-ink-500">The candidate has not completed the setup check.</p> : (
                <ul className="grid gap-3 text-sm sm:grid-cols-5">
                  {([["Camera", d.setup.camera], ["Face found", d.setup.face_detected], ["Microphone", d.setup.mic], ["Lighting", d.setup.lighting === "good"], ["Calibrated", d.setup.calibrated]] as [string, boolean][]).map(([label, ok]) => (
                    <li key={label} className="flex items-center gap-2">{ok ? <CheckCircle2 className="h-4 w-4 text-emerald-500" /> : <AlertTriangle className="h-4 w-4 text-amber-500" />}{label}</li>))}
                </ul>
              )}
              {d.setup?.note && <p className="mt-3 text-xs text-amber-700">{d.setup.note}</p>}
              <div className="mt-4 rounded-lg border border-ink-100 p-3 text-sm">
                <div className="mb-1 font-semibold">Candidate&apos;s agreement</div>
                {d.consent ? (<>
                  <p>Accepted {formatWhen(d.consent.accepted_at)} · text <code className="rounded bg-ink-50 px-1">{d.consent.version}</code>{d.consent.final ? "" : " (draft wording)"}</p>
                  <details className="mt-1 text-ink-600">
                    <summary className="cursor-pointer text-xs font-semibold text-brand-700">Show the exact text they agreed to</summary>
                    <p className="mt-1 text-xs">{d.consent.text}</p>
                  </details>
                  <p className="mt-1 text-xs text-ink-400">{d.consent.kept_days ? `Kept for ${d.consent.kept_days} days, with this candidate's record.` : "Kept with this candidate's record."}</p>
                </>) : <p className="text-ink-500">No agreement was recorded for this session (it started before agreements were saved).</p>}
              </div>
              {d.identity && d.identity.second_voice && (
                <div className="mt-4 rounded-lg border border-ink-100 p-3 text-sm">
                  <div className="mb-1 font-semibold">Second-voice check <span className="font-normal text-ink-400">(automatic, run after each saved answer)</span></div>
                  <ul className="grid gap-1">
                    {d.identity.second_voice && (
                      <li>
                        Second voice: {d.identity.second_voice.checks} answers checked
                        {d.identity.second_voice.turns.length > 0
                          ? `; another voice was heard in answer${d.identity.second_voice.turns.length === 1 ? "" : "s"} ${d.identity.second_voice.turns.map((t) => t.turn + 1).join(", ")}`
                          : "; no other voice was heard"}.
                      </li>
                    )}
                    {((d.identity.second_voice.skipped ?? 0) + (d.identity.second_voice.errors ?? 0)) > 0 && (
                      <li className="flex items-center gap-2 text-amber-700"><AlertTriangle className="h-4 w-4" />
                        {(d.identity.second_voice.skipped ?? 0) + (d.identity.second_voice.errors ?? 0)} check(s) did not run (the checker was busy or failed), so a missing flag does not mean the answer was clean.
                      </li>
                    )}
                  </ul>
                  <p className="mt-2 text-xs text-ink-400">May be a false alarm: a cold, background noise, a different microphone, a TV or a family member can all trigger these. Listen to the recording; it is not proof.</p>
                </div>
              )}
              {d.identity && (d.identity.reference_at !== null || d.identity.checks > 0 || !d.identity.second_voice) && (
                <div className="mt-4 rounded-lg border border-ink-100 p-3 text-sm">
                  <div className="mb-1 font-semibold">Same-person check <span className="font-normal text-ink-400">({d.identity.model ?? "face match"}, {d.identity.withdrawn_at ? "candidate withdrew consent" : `candidate agreed${d.identity.consent_version ? `, consent text ${d.identity.consent_version}` : ""}`})</span></div>
                  {d.identity.reference_at === null ? <p className="text-ink-500">No reference photo was taken.</p> : (
                    <ul className="grid gap-1 sm:grid-cols-2">
                      <li className="flex items-center gap-2">{d.identity.mismatches === 0 ? <CheckCircle2 className="h-4 w-4 text-emerald-500" /> : <AlertTriangle className="h-4 w-4 text-amber-500" />}
                        {d.identity.mismatches === 0 ? "Same person in every check" : `${d.identity.mismatches} check(s) looked like a different person`}</li>
                      <li>{d.identity.checks} checks{d.identity.no_face ? `, ${d.identity.no_face} with no face in view` : ""}</li>
                      {(d.identity.reference_replaced ?? 0) > 0 && <li className="flex items-center gap-2 text-amber-700"><AlertTriangle className="h-4 w-4" />Reference photo retaken {d.identity.reference_replaced} time(s) during setup</li>}
                      <li>Lowest score: {d.identity.lowest_score ?? "–"} · last: {d.identity.last_score ?? "–"}</li>
                      <li>ID photo: {d.identity.id_photo === null ? "not given" : d.identity.id_photo.score === null ? "no face found in it" :
                        `${d.identity.id_photo.same_person ? "matches" : "does not match"} (score ${d.identity.id_photo.score})`}</li>
                    </ul>
                  )}
                  <p className="mt-2 text-xs text-ink-400">A low score is a reason to watch the recording, not proof. Pictures are not stored.</p>
                </div>
              )}
              <p className="mt-3 text-xs text-ink-400">Recording: {d.video.available ? `${(d.video.bytes / 1e6).toFixed(1)} MB saved` : "none (camera was optional or never started)"}.</p>
            </div>
            <div className="card p-5 text-sm text-ink-600">
              <h2 className="mb-2 text-base font-bold text-ink-900">Evidence, not a verdict</h2>
              The tool records what the candidate said and did, and the Scorecard tab rates each answer against its rubric with the candidate&apos;s own words as evidence. The recruiter decides.
            </div>
          </div>
        )}

        {sectionTitle("scorecard")}
        {show("scorecard") && <Scorecard sessionId={d.session_id} card={card} onChange={setCard} />}

        {d.mcq && sectionTitle("mcq")}
        {show("mcq") && d.mcq && (
          <div className="grid gap-5 lg:grid-cols-3 print:grid-cols-3">
            <div className="space-y-4">
              <div className="card p-5"><h3 className="font-bold">Multiple choice result</h3>
                <div className="mt-2 text-3xl font-bold tabular-nums">{d.mcq.correct ?? "–"} <span className="text-lg text-ink-400">of {d.mcq.mcq_total}</span></div>
                <p className="mt-1 text-sm text-ink-500">{d.mcq.submitted ? (d.mcq.auto_submitted ? "Graded automatically when time ran out." : "Submitted by the candidate.") : `${d.mcq.answered} answered so far. Graded when submitted.`}</p></div>
              {Object.keys(d.mcq.by_skill).length > 0 && <div className="card p-5"><h3 className="font-bold">By skill</h3>
                <ul className="mt-3 space-y-2 text-sm">{Object.entries(d.mcq.by_skill).map(([skill, e]) => (
                  <li key={skill} className="flex items-center justify-between"><span className="font-semibold">{skill}</span><span className="tabular-nums">{e.correct} of {e.total}</span></li>))}</ul></div>}
            </div>
            <div className="space-y-3 lg:col-span-2 print:col-span-2">
              {d.mcq.questions.map((q, i) => (
                <div key={q.id} className="card p-5">
                  <div className="flex items-start justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wide text-ink-400">Question {i + 1} · {q.skill} · Level {q.level}</div>
                    <p className="mt-1 font-semibold">{q.text}</p></div>
                    {q.type === "theory" ? <Badge tone="violet">Theoretical</Badge> : d.mcq!.submitted && (q.is_correct ? <Badge tone="green">Correct</Badge> : <Badge tone="red">{q.chosen.length ? "Wrong" : "No answer"}</Badge>)}</div>
                  {q.type === "theory" ? (
                    <div className="mt-3 space-y-3 text-sm">
                      <div className="whitespace-pre-wrap rounded-lg border border-ink-200 bg-ink-50 p-3">{q.answer_text || <span className="text-ink-400">No answer</span>}</div>
                      <details className="text-ink-500"><summary className="cursor-pointer font-semibold">Rubric (weak to strong)</summary>
                        <ol className="mt-2 list-decimal space-y-1 pl-5">{q.rubric.map((r, k) => <li key={k}>{r}</li>)}</ol></details>
                      <p className="text-xs text-ink-400">Rated on the Scorecard tab.</p>
                    </div>
                  ) : (
                  <ul className="mt-3 space-y-1.5 text-sm">{q.options.map((o) => (
                    <li key={o} className={clsx("rounded-lg border px-3 py-2", q.correct.includes(o) ? "border-emerald-300 bg-emerald-50" : q.chosen.includes(o) ? "border-red-300 bg-red-50" : "border-ink-200")}>
                      {o}{q.chosen.includes(o) && <span className="ml-2 text-xs font-semibold text-ink-500">chosen</span>}{q.correct.includes(o) && <span className="ml-2 text-xs font-semibold text-emerald-700">correct</span>}</li>))}</ul>
                  )}
                </div>))}
            </div>
          </div>
        )}

        {sectionTitle("interview")}
        {show("interview") && (
          <div className="space-y-4">
            {d.interview.turns.length === 0 && <div className="card"><EmptyState icon={<MessageSquareText className="h-7 w-7" />} title="No questions asked yet">The candidate has not started the scenario questions.</EmptyState></div>}
            {d.interview.turns.map((t) => (
              <div key={t.index} className="card p-5">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="brand">Question {t.index + 1}</Badge>
                  {t.adaptive && <Badge tone="violet">{MOVE_LABEL[t.adaptive.move] ?? t.adaptive.move}</Badge>}
                  {t.no_response && <Badge tone="amber">No response</Badge>}
                  {t.transcript && <Badge>{t.words} words</Badge>}
                  {t.source && !t.no_response && <Badge>{t.source === "typed" ? "Typed" : t.source === "transcribe" ? "Transcribed from the recording" : "Spoken"}</Badge>}  {/* speech and whisper are both spoken; an empty answer says "No response" instead */}
                  {t.window_close_reason && <Badge><Timer className="h-3 w-3" />{t.window_close_reason.replace("_", " ")}</Badge>}
                </div>
                <p className="mt-3 font-semibold text-ink-900">{t.text}</p>
                {t.adaptive && t.adaptive.move !== "start" && <p className="mt-1 text-xs text-ink-500">The AI chose this because the last answer was {t.adaptive.assessment}{t.adaptive.reason ? `: ${t.adaptive.reason}` : "."} Difficulty {t.adaptive.difficulty} of 5.</p>}
                {t.transcript !== null ? (
                  <blockquote className="mt-3 border-l-4 border-brand-300 bg-brand-50/50 p-3 text-ink-700">{t.transcript || <em className="text-ink-400">The candidate did not answer.</em>}</blockquote>
                ) : <p className="mt-3 text-sm text-ink-400">Waiting for an answer…</p>}
                {t.has_audio && <audio className="mt-3 w-full" controls preload="none" src={audioUrl(d.session_id, t.index)} />}
              </div>
            ))}
          </div>
        )}

        {sectionTitle("coding")}
        {show("coding") && (
          d.coding === null ? <div className="card"><EmptyState icon={<Code2 className="h-7 w-7" />} title="Coding has not started">The candidate moves to coding after the scenario questions.</EmptyState></div> : (
            <CodingTab coding={d.coding} all={printing} />
          )
        )}

        {sectionTitle("integrity")}
        {show("integrity") && (
          <div className="grid gap-5 lg:grid-cols-3 print:grid-cols-3">
            <div className="space-y-4">
              {(["looking_away", "tab_switch"] as const).map((k) => (
                <div key={k} className="card p-5">
                  <div className="flex items-center justify-between"><h3 className="font-bold">{k === "looking_away" ? "Looking away" : "Left the test window"}</h3>
                    <span className="text-sm font-semibold tabular-nums" style={{ color: limitColor(d.integrity.counts[k] ?? 0, d.integrity.limits[k]) }}>{d.integrity.counts[k] ?? 0} of {d.integrity.limits[k]}</span></div>
                  <div className="mt-3"><ProgressBar tone="limit" value={d.integrity.counts[k] ?? 0} max={d.integrity.limits[k]} /></div>
                  <p className="mt-2 text-xs text-ink-500">{(d.integrity.counts[k] ?? 0) >= d.integrity.limits[k] ? "The limit was reached: the session ended and a human reviews it." : "At the limit the session ends and a human reviews it."}</p>
                </div>
              ))}
              {d.integrity.reinstatements.length > 0 && (
                <div className="card p-5"><h3 className="font-bold">Reinstatements</h3>
                  <ul className="mt-2 space-y-3 text-sm">{d.integrity.reinstatements.map((r, i) => (
                    <li key={i}><div className="flex items-center gap-2 font-semibold"><UserRound className="h-4 w-4 text-brand-600" />{r.reviewer}</div><p className="mt-1 text-ink-600">“{r.note}”</p></li>))}</ul></div>
              )}
            </div>
            <div className="card p-5 lg:col-span-2 print:col-span-2">
              <h3 className="flex items-center gap-2 font-bold"><Video className="h-4 w-4 text-brand-600" />Recording</h3>
              {d.video.available ? (
                <div className="mt-3 max-w-md print:hidden"><RecordingPlayer sessionId={d.session_id} parts={d.video.parts} clip={clip} />
                  <p className="mt-2 text-xs text-ink-400">Use Play clip on an event below to jump to the moment, 10 seconds either side.</p></div>
              ) : <p className="mt-2 text-sm text-ink-500">No recording for this session.</p>}
              {d.video.available && <p className="mt-2 hidden text-sm text-ink-600 print:block">A video recording ({(d.video.bytes / 1e6).toFixed(1)} MB) is kept in the application.</p>}
              <h3 className="mt-6 font-bold">Timeline</h3>
              {d.integrity.events.length === 0 ? <EmptyState icon={<ShieldCheck className="h-7 w-7" />} title="Nothing to review">No warnings or flags were recorded.</EmptyState> : (
                <ol className="mt-4 space-y-4 border-l-2 border-ink-100 pl-5">
                  {d.integrity.events.map((e, i) => (
                    <motion.li key={i} className="relative" initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * 0.05 }}>
                      <span className={clsx("absolute -left-[27px] top-1 h-3 w-3 rounded-full ring-4 ring-white", e.counted ? "bg-amber-500" : "bg-ink-300")} />
                      <div className="flex flex-wrap items-center gap-2"><span className="font-semibold">{EVENT_LABEL[e.type] ?? e.type}</span>
                        <Badge tone={e.counted ? "amber" : "neutral"}>{e.counted ? "Counted" : "Logged only"}</Badge>
                        {e.duration > 0 && <Badge>{e.duration.toFixed(0)} s</Badge>}</div>
                      <div className="flex flex-wrap items-center gap-2 text-sm text-ink-500">At {formatTime(e.t)} into the session · review clip {formatTime(e.clip[0])} to {formatTime(e.clip[1])}
                        {d.video.available && <button className="btn-secondary !px-2.5 !py-1 text-xs" onClick={() => setClip({ from: e.clip[0], to: e.clip[1], nonce: Date.now() })}><Play className="h-3 w-3" />Play clip</button>}</div>
                    </motion.li>))}
                </ol>)}
              <p className="mt-5 rounded-lg bg-ink-50 p-3 text-xs text-ink-500">A looking-away flag means the camera saw the head or eyes turned away from where the candidate calibrated. It can be wrong, for example with glasses glare or low light. Check the clip before acting.</p>
            </div>
          </div>
        )}
      </motion.div>

      <Modal open={modal} onClose={() => setModal(false)} title="Reinstate candidate">
        <form onSubmit={reinstate} className="space-y-4">
          <p className="text-sm text-ink-500">Reinstating gives the candidate a fresh chance and records your decision. A note is required and is saved in the audit trail.</p>
          <div><label className="label" htmlFor="reviewer">Your name <span className="font-normal normal-case text-ink-400">(your sign-in name is recorded)</span></label><input id="reviewer" name="reviewer" className="input" /></div>
          <div><label className="label" htmlFor="note">Note</label><textarea id="note" name="note" className="input" rows={3} required placeholder="What did you see on the clips?" /></div>
          <div className="flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={() => setModal(false)}>Cancel</button>
            <button className="btn-primary" disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />} Reinstate</button></div>
        </form>
      </Modal>
      <Modal open={deleting} onClose={() => setDeleting(false)} title="Delete this candidate's data?">
        <div className="space-y-4">
          <p className="text-sm text-ink-600">This permanently removes <strong>{d.candidate.name}</strong>: the name and email, every answer, the code, the scorecard, decisions and all recordings. It is for deletion requests and cannot be undone. The audit log keeps only that a deletion happened.</p>
          <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={() => setDeleting(false)}>Keep</button>
            <button className="btn-danger" disabled={busy} onClick={deleteCandidate}>{busy && <Spinner className="h-4 w-4 text-white" />}Delete permanently</button></div>
        </div>
      </Modal>
      <Toast message={toast} onDone={() => setToast(null)} />
    </div>
  );
}
