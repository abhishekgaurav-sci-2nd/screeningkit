"use client";
import clsx from "clsx";
import { ChevronLeft, ChevronRight, Send } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, McqQuestion, McqState, Session } from "@/lib/api";
import { usePasteGuard } from "@/lib/pasteGuard";
import { AnswerWindowTimer } from "./AnswerWindowTimer";
import { Modal, Spinner } from "./ui";

type Props = {
  session: Session;
  sessionEnded: boolean;
  /** Called once when the round has been submitted (by the candidate or by the timer). */
  onComplete?: () => void;
};

/**
 * Knowledge round: multiple-choice questions and short typed theory answers. One shared timer, free movement between
 * questions, every answer saved on the server as it is given. The browser never receives the correct answers, and the
 * options are already shuffled for this candidate.
 */
const MAX_TEXT = 4000;
const isAnswered = (q: McqQuestion) => (q.type === "theory" ? q.answer_text.trim().length > 0 : q.selected.length > 0);

export function McqPanel({ session, sessionEnded, onComplete }: Props) {
  const guard = usePasteGuard();  // typed answers take only text copied from this page
  const base = `/sessions/${session.session_id}/mcq`;
  const [state, setState] = useState<McqState | null>(null);
  const [questions, setQuestions] = useState<McqQuestion[]>([]);
  const [current, setCurrent] = useState(0);
  const [confirm, setConfirm] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const submitting = useRef(false);
  const typing = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pending = useRef<{ id: string; text: string } | null>(null);

  useEffect(() => {
    api<McqState>(`${base}/start`, { method: "POST" })
      .then((s) => { setState(s); setQuestions(s.questions ?? []); })
      .catch((e) => setMessage(e instanceof ApiError ? String(e.detail) : String(e)));
  }, [base]);

  const submitted = state?.submitted ?? false;
  useEffect(() => { if (submitted) onComplete?.(); }, [submitted]); // eslint-disable-line react-hooks/exhaustive-deps

  async function choose(q: McqQuestion, position: number) {
    const picked = q.multi ? (q.selected.includes(position) ? q.selected.filter((p) => p !== position) : [...q.selected, position]) : (q.selected.includes(position) ? [] : [position]);
    setQuestions((qs) => qs.map((x) => (x.id === q.id ? { ...x, selected: picked } : x)));  // shown at once, saved right after
    setSaving(true); setMessage(null);
    try {
      await api(`${base}/answer`, { method: "PUT", body: JSON.stringify({ question_id: q.id, choices: picked }) });
    } catch (e) {
      setMessage(e instanceof ApiError ? String(e.detail) : "Your answer could not be saved. Check your connection and try again.");
      setQuestions((qs) => qs.map((x) => (x.id === q.id ? { ...x, selected: q.selected } : x)));
    } finally { setSaving(false); }
  }

  const saveText = useCallback(async (id: string, text: string) => {
    setSaving(true); setMessage(null);
    try {
      await api(`${base}/answer`, { method: "PUT", body: JSON.stringify({ question_id: id, text }) });
      if (pending.current?.id === id && pending.current.text === text) pending.current = null;
    } catch (e) {
      setMessage(e instanceof ApiError ? String(e.detail) : "Your answer could not be saved. Check your connection; it will be sent again as you type.");
    } finally { setSaving(false); }
  }, [base]);

  // Typed answers are saved about a second after the candidate stops typing, and before any submit.
  function typeAnswer(q: McqQuestion, text: string) {
    const clipped = text.slice(0, MAX_TEXT);
    setQuestions((qs) => qs.map((x) => (x.id === q.id ? { ...x, answer_text: clipped } : x)));
    pending.current = { id: q.id, text: clipped };
    if (typing.current) clearTimeout(typing.current);
    typing.current = setTimeout(() => { void saveText(q.id, clipped); }, 900);
  }
  async function flushText() {
    if (typing.current) { clearTimeout(typing.current); typing.current = null; }
    if (pending.current) await saveText(pending.current.id, pending.current.text);
  }

  const submit = useCallback(async () => {
    if (submitting.current) return;
    submitting.current = true;
    setConfirm(false);
    if (typing.current) { clearTimeout(typing.current); typing.current = null; }
    try {
      if (pending.current) await saveText(pending.current.id, pending.current.text);
      setState(await api<McqState>(`${base}/submit`, { method: "POST" }));
    } catch (e) {
      setMessage(e instanceof ApiError ? String(e.detail) : String(e));
    } finally { submitting.current = false; }
  }, [base, saveText]);

  if (sessionEnded || state?.session_ended) {
    return (
      <div role="alert" className="card p-8 text-center">
        <h2 className="text-xl font-bold">This session has ended</h2>
        <p className="mt-2 text-ink-500">A reviewer will look at it and your recruiter will be in touch.</p>
      </div>
    );
  }
  if (!state) return <div className="flex justify-center py-16">{message ? <p role="alert" className="text-red-600">{message}</p> : <Spinner className="h-8 w-8" />}</div>;
  if (state.submitted) return <div className="card p-10 text-center"><h2 className="text-xl font-bold">Answers saved</h2><p className="mt-2 text-ink-500">Moving on to the scenario questions…</p></div>;

  const q = questions[current];
  const answered = questions.filter(isAnswered).length;
  return (
    <section className="grid gap-5 lg:grid-cols-4">
      <aside className="space-y-5 lg:col-span-1">
        <div className="card flex justify-center p-5">
          <AnswerWindowTimer deadline={state.window.deadline} serverTime={state.window.server_time} duration={state.window.duration}
            warningSeconds={state.window.warning_seconds} onClosed={submit} size={150} />
        </div>
        <div className="card p-5">
          <div className="flex items-center justify-between text-sm"><span className="font-bold">Questions</span><span className="text-ink-500">{answered} of {questions.length} answered</span></div>
          <div className="mt-3 grid grid-cols-4 gap-2" role="group" aria-label="Question navigator">
            {questions.map((x, i) => (
              <button key={x.id} onClick={() => { void flushText(); setCurrent(i); }} aria-label={`Question ${i + 1}${isAnswered(x) ? ", answered" : ""}${x.type === "theory" ? ", theoretical question" : ""}`} aria-current={i === current}
                className={clsx("h-10 rounded-lg text-sm font-bold transition", i === current ? "ring-2 ring-brand-500 ring-offset-2" : "",
                  isAnswered(x) ? "bg-brand-600 text-white" : "bg-ink-100 text-ink-600 hover:bg-ink-200")}>{i + 1}</button>
            ))}
          </div>
          <p className="mt-3 text-xs text-ink-500">You can go back and change an answer until you submit or time runs out.</p>
        </div>
      </aside>

      <div className="space-y-4 lg:col-span-3">
        {q && (
          <div className="card p-6">
            <div className="flex items-center justify-between"><span className="text-xs font-bold uppercase tracking-wide text-brand-600">Question {current + 1} of {questions.length}</span>
              <span className="text-xs text-ink-400">{q.type === "theory" ? "Theoretical: type your answer" : q.multi ? "Choose all that apply" : "Choose one"}</span></div>
            <h2 className="mt-2 text-xl font-bold leading-snug">{q.text}</h2>
            {q.type === "theory" ? (
              <div className="mt-5">
                <label htmlFor="theory" className="label">Your answer</label>
                <textarea id="theory" className="input" rows={8} value={q.answer_text} onChange={(e) => typeAnswer(q, e.target.value)} onPaste={guard.onPaste} onDrop={guard.onDrop}
                  placeholder="Explain in a few clear sentences. Give an example if it helps." />
                {guard.notice && <p role="alert" className="mt-2 rounded-lg border border-amber-300 bg-amber-100 px-3 py-2 text-xs font-semibold text-amber-900">{guard.notice}</p>}
                <div className="mt-1 flex justify-between text-xs text-ink-400"><span>A few sentences is enough. Saved as you type.</span><span>{q.answer_text.length} / {MAX_TEXT}</span></div>
              </div>
            ) : (
            <ul className="mt-5 space-y-3" role={q.multi ? "group" : "radiogroup"} aria-label="Answer options">
              {q.options.map((o, i) => {
                const on = q.selected.includes(i);
                return (
                  <li key={i}>
                    <button onClick={() => choose(q, i)} role={q.multi ? "checkbox" : "radio"} aria-checked={on}
                      className={clsx("flex w-full items-center gap-3 rounded-xl border-2 p-4 text-left transition", on ? "border-brand-500 bg-brand-50" : "border-ink-200 hover:border-brand-300")}>
                      <span className={clsx("flex h-6 w-6 shrink-0 items-center justify-center border-2 text-xs font-bold", q.multi ? "rounded-md" : "rounded-full", on ? "border-brand-600 bg-brand-600 text-white" : "border-ink-300 text-ink-400")}>
                        {String.fromCharCode(65 + i)}
                      </span>
                      <span className="text-ink-900">{o}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
            )}
          </div>
        )}
        {message && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{message}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex gap-2">
            <button className="btn-secondary" disabled={current === 0} onClick={() => { void flushText(); setCurrent(current - 1); }}><ChevronLeft className="h-4 w-4" /> Previous</button>
            <button className="btn-secondary" disabled={current >= questions.length - 1} onClick={() => { void flushText(); setCurrent(current + 1); }}>Next <ChevronRight className="h-4 w-4" /></button>
          </div>
          <div className="flex items-center gap-3">
            {saving && <span className="flex items-center gap-1.5 text-xs text-ink-400"><Spinner className="h-3.5 w-3.5" /> Saving…</span>}
            <button className="btn-primary" onClick={() => setConfirm(true)}><Send className="h-4 w-4" /> Submit answers</button>
          </div>
        </div>
      </div>

      <Modal open={confirm} onClose={() => setConfirm(false)} title="Submit your answers?">
        <p className="text-sm text-ink-500">
          {questions.length - answered > 0 ? `You have ${questions.length - answered} unanswered question${questions.length - answered === 1 ? "" : "s"}. ` : "All questions are answered. "}
          You cannot change your answers after you submit.</p>
        <div className="mt-5 flex justify-end gap-2"><button className="btn-ghost" onClick={() => setConfirm(false)}>Keep working</button><button className="btn-primary" onClick={submit}>Submit now</button></div>
      </Modal>
    </section>
  );
}
