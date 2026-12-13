"use client";
import clsx from "clsx";
import { AlertTriangle, Check, CheckCircle2, Circle, ClipboardPaste, Play, Send } from "lucide-react";
import { motion } from "framer-motion";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, CodingRoundState, InputEventOut, RunResult, Session } from "@/lib/api";
import { AnswerWindowTimer } from "./AnswerWindowTimer";
import { CodeEditor } from "./CodeEditor";
import { ExampleTest } from "./ExampleTest";
import { Modal, Spinner } from "./ui";

type Props = {
  session: Session;
  sessionEnded: boolean;
  /** Called when the round has been handed in (by the candidate or by the timer). */
  onSubmitted?: (result: { visiblePassed: number; visibleTotal: number; auto: boolean }) => void;
};

/**
 * Coding round of the 60-minute plan: several questions, one shared timer, free movement between them.
 * The candidate marks exactly `pick` questions as final, and only those are graded. Code is kept per question.
 */
export function CodingRoundPanel({ session, sessionEnded, onSubmitted }: Props) {
  const base = `/sessions/${session.session_id}/coding`;
  const [state, setState] = useState<CodingRoundState | null>(null);
  const [codes, setCodes] = useState<Record<string, string>>({});
  const [active, setActive] = useState<string>("");
  const [final, setFinal] = useState<string[]>([]);
  const [results, setResults] = useState<Record<string, RunResult[]>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const startedAt = useRef(Date.now());
  const codesRef = useRef<Record<string, string>>({});
  const savedRef = useRef<Record<string, string>>({});
  const finalRef = useRef<string[]>([]);
  const activeRef = useRef("");
  const submitting = useRef(false);
  codesRef.current = codes; finalRef.current = final; activeRef.current = active;

  useEffect(() => {
    api<CodingRoundState>(`${base}/start`, { method: "POST" })
      .then((s) => {
        setState(s);
        const c = Object.fromEntries(s.tasks.map((t) => [t.id, t.saved_code]));
        setCodes(c); savedRef.current = { ...c };
        setActive(s.tasks[0]?.id ?? ""); setFinal(s.final);
        startedAt.current = Date.now() - (s.window.duration - s.window.remaining) * 1000;
      })
      .catch((e) => setMessage(e instanceof ApiError ? String(e.detail) : String(e)));
  }, [base]);

  const submitted = state?.submitted ?? false;
  useEffect(() => {
    if (submitted && state) {
      const graded = state.tasks.filter((t) => t.submission);
      onSubmitted?.({ visiblePassed: graded.reduce((n, t) => n + (t.submission?.visible_passed ?? 0), 0),
        visibleTotal: graded.reduce((n, t) => n + (t.submission?.visible_total ?? 0), 0), auto: state.auto_submitted });
    }
  }, [submitted]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveTask = useCallback(async (id: string) => {
    const code = codesRef.current[id];
    if (code === undefined || code === savedRef.current[id]) return;
    try {
      await api(`${base}/code`, { method: "PUT", body: JSON.stringify({ task_id: id, code }) });
      savedRef.current[id] = code;
    } catch { /* the next save or the final submit retries */ }
  }, [base]);

  // Autosave the open question every 10 seconds, so a closed timer can still be graded from the latest code.
  useEffect(() => {
    if (!state || submitted) return;
    const id = setInterval(() => void saveTask(activeRef.current), 10_000);
    return () => clearInterval(id);
  }, [state, submitted, saveTask]);

  const sendEvents = useCallback((events: InputEventOut[]) => {
    void api(`${base}/input`, { method: "POST", body: JSON.stringify({ task_id: active, events }) }).catch(() => undefined);
  }, [base, active]);

  async function switchTo(id: string) {
    if (id === active) return;
    await saveTask(active);  // nothing is lost when moving between questions
    setActive(id); setMessage(null);
  }

  // Choose the language for one question. The code written so far is kept for the old language and the question shows the
  // code for the new one (its starter the first time), so switching back and forth loses nothing.
  async function changeLanguage(id: string, languageId: string) {
    if (!state) return;
    setMessage(null);
    try {
      const r = await api<{ language: string; language_label: string; saved_code: string }>(`${base}/language`,
        { method: "PUT", body: JSON.stringify({ task_id: id, language: languageId, code: codesRef.current[id] }) });
      savedRef.current[id] = r.saved_code;
      setCodes((cur) => ({ ...cur, [id]: r.saved_code }));
      setResults((cur) => { const next = { ...cur }; delete next[id]; return next; });  // the old results belong to the old language
      setState((cur) => cur && { ...cur, tasks: cur.tasks.map((t) => (t.id === id ? { ...t, language: r.language, language_label: r.language_label } : t)) });
    } catch (e) { setMessage(e instanceof ApiError ? String(e.detail) : String(e)); }
  }

  async function toggleFinal(id: string) {
    if (!state) return;
    const next = final.includes(id) ? final.filter((x) => x !== id) : [...final, id];
    if (next.length > state.pick) { setMessage(`You can mark ${state.pick} question${state.pick === 1 ? "" : "s"} as final. Unmark one first.`); return; }
    setFinal(next); setMessage(null);
    try { await api(`${base}/final`, { method: "PUT", body: JSON.stringify({ task_ids: next }) }); }
    catch (e) { setFinal(final); setMessage(e instanceof ApiError ? String(e.detail) : String(e)); }
  }

  async function run() {
    setRunning(true); setMessage(null);
    try {
      const r = await api<{ results: RunResult[] }>(`${base}/run`, { method: "POST", body: JSON.stringify({ task_id: active, code: codes[active] }) });
      setResults((cur) => ({ ...cur, [active]: r.results }));
      savedRef.current[active] = codes[active];
    } catch (e) { setMessage(e instanceof ApiError ? String(e.detail) : String(e)); } finally { setRunning(false); }
  }

  // Hand in the round. At time-up whatever is marked is sent, and the server tops it up if fewer than required.
  const submit = useCallback(async () => {
    if (submitting.current) return;
    submitting.current = true;
    setConfirm(false);
    try {
      setState(await api<CodingRoundState>(`${base}/submit`, { method: "POST",
        body: JSON.stringify({ task_id: activeRef.current, code: codesRef.current[activeRef.current], task_ids: finalRef.current }) }));
    } catch (e) { setMessage(e instanceof ApiError ? String(e.detail) : String(e)); } finally { submitting.current = false; }
  }, [base]);

  if (sessionEnded || state?.session_ended) {
    return <div role="alert" className="card p-8 text-center"><h2 className="text-xl font-bold">This session has ended</h2>
      <p className="mt-2 text-ink-500">A reviewer will look at it and your recruiter will be in touch.</p></div>;
  }
  if (!state) return <div className="flex justify-center py-16">{message ? <p role="alert" className="text-red-600">{message}</p> : <Spinner className="h-8 w-8" />}</div>;
  if (state.submitted) return <div className="flex justify-center py-16"><Spinner className="h-8 w-8" /></div>;

  const task = state.tasks.find((t) => t.id === active) ?? state.tasks[0];
  const res = results[task.id];
  const passedCount = res?.filter((r) => r.passed).length ?? 0;
  const isFinal = final.includes(task.id);
  const ready = final.length === state.pick;
  return (
    <section className="space-y-5">
      <div className="card flex flex-wrap items-center gap-2 p-2" role="tablist" aria-label="Coding questions">
        {state.tasks.map((t, i) => (
          <button key={t.id} role="tab" aria-selected={t.id === task.id} onClick={() => switchTo(t.id)}
            className={clsx("flex items-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold transition", t.id === task.id ? "bg-brand-600 text-white" : "text-ink-600 hover:bg-ink-100")}>
            <span>Question {i + 1}</span>
            {final.includes(t.id) && <span className={clsx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs", t.id === task.id ? "bg-white/20" : "bg-emerald-50 text-emerald-700")}><Check className="h-3 w-3" />Final</span>}
          </button>
        ))}
        <span className={clsx("ml-auto mr-2 text-sm font-semibold", ready ? "text-emerald-600" : "text-amber-600")}>{final.length} of {state.pick} marked final</span>
      </div>

      <div className="grid gap-5 lg:grid-cols-5">
        <div className="space-y-5 lg:col-span-2">
          <div className="card p-6">
            <div className="flex items-center justify-between"><span className="text-xs font-bold uppercase tracking-wide text-brand-600">Coding question</span>
              {state.languages.length > 1 ? (
                <label className="flex items-center gap-2 text-xs font-semibold text-ink-500">Language
                  <select className="input !w-auto !py-1 !pl-2 !pr-8 text-sm font-bold text-ink-800" value={task.language} onChange={(e) => void changeLanguage(task.id, e.target.value)} aria-label="Programming language">
                    {state.languages.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
                  </select></label>
              ) : <span className="rounded-full bg-ink-100 px-2.5 py-0.5 text-xs font-bold text-ink-700" aria-label="Language">{task.language_label}</span>}</div>
            <h2 className="mt-1 text-xl font-bold">{task.title}</h2>
            <p className="mt-2 leading-relaxed text-ink-600">{task.prompt}</p>
            <button onClick={() => toggleFinal(task.id)} aria-pressed={isFinal}
              className={clsx("mt-4 flex w-full items-center justify-center gap-2 rounded-xl border-2 px-4 py-2.5 text-sm font-semibold transition",
                isFinal ? "border-emerald-500 bg-emerald-50 text-emerald-700" : "border-ink-200 text-ink-700 hover:border-brand-400")}>
              {isFinal ? <CheckCircle2 className="h-4 w-4" /> : <Circle className="h-4 w-4" />}{isFinal ? "Marked as final. Click to unmark" : "Mark as final answer"}
            </button>
          </div>
          <div className="card flex justify-center p-5">
            <AnswerWindowTimer deadline={state.window.deadline} serverTime={state.window.server_time} duration={state.window.duration}
              warningSeconds={state.window.warning_seconds} onClosed={submit} />
          </div>
          <div className="card p-6">
            <div className="flex items-center justify-between"><h3 className="font-bold">Example tests</h3>
              {res && <span className={clsx("text-sm font-semibold", passedCount === res.length ? "text-emerald-600" : "text-amber-600")}>{passedCount} of {res.length} passing</span>}</div>
            <ul className="mt-3 space-y-2.5 text-sm">
              {task.visible_tests.map((t, i) => {
                const r = res?.find((x) => x.index === i);
                return (
                  <motion.li key={i} layout className="flex items-start gap-2.5">
                    {r ? (r.passed ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-500" /> : <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-red-500" />) : <Circle className="mt-0.5 h-5 w-5 shrink-0 text-ink-300" />}
                    <span className="min-w-0 break-words">
                      <ExampleTest test={t} functionName={task.function_name} />
                      {r && !r.passed && <span className="mt-1 block whitespace-pre-wrap font-medium text-red-600">{r.error ? `Error: ${r.error}` : `Got ${r.actual}`}</span>}
                    </span>
                  </motion.li>
                );
              })}
            </ul>
            <p className="mt-4 flex items-start gap-2 rounded-lg bg-ink-50 p-3 text-xs text-ink-500"><ClipboardPaste className="mt-0.5 h-4 w-4 shrink-0" />
              {task.hidden_test_count} more hidden tests run on the questions you mark final when you submit. You can paste only text copied from this page (the question or your own code). Pasting is logged.{task.mode === "stdio" ? " Read the input from standard input and print the answer." : ""}</p>
          </div>
        </div>

        <div className="space-y-4 lg:col-span-3">
          <CodeEditor key={`${task.id}:${task.language}`} value={codes[task.id] ?? ""} onChange={(c) => setCodes((cur) => ({ ...cur, [task.id]: c }))} onInputEvents={sendEvents} startedAt={startedAt.current} />
          {message && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{message}</p>}
          <div className="flex flex-wrap justify-end gap-3">
            <button className="btn-secondary" onClick={run} disabled={running}>{running ? <Spinner className="h-4 w-4" /> : <Play className="h-4 w-4" />} Run example tests</button>
            <button className="btn-primary" onClick={() => (ready ? setConfirm(true) : setMessage(`Mark ${state.pick} question${state.pick === 1 ? "" : "s"} as final before you submit (${final.length} marked).`))}><Send className="h-4 w-4" /> Submit coding round</button>
          </div>
        </div>
      </div>

      <Modal open={confirm} onClose={() => setConfirm(false)} title="Submit your coding round?">
        <p className="text-sm text-ink-500">Only these questions are checked and scored: <strong>{state.tasks.filter((t) => final.includes(t.id)).map((t) => t.title).join(" and ")}</strong>. You cannot change anything after you submit.</p>
        <div className="mt-5 flex justify-end gap-2"><button className="btn-ghost" onClick={() => setConfirm(false)}>Keep working</button><button className="btn-primary" onClick={submit}>Submit now</button></div>
      </Modal>
    </section>
  );
}
