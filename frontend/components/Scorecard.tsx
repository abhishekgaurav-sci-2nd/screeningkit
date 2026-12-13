"use client";
import clsx from "clsx";
import { motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, Info, Pencil, RefreshCw, ThumbsDown, ThumbsUp, PauseCircle, UserRound } from "lucide-react";
import { FormEvent, ReactNode, useState } from "react";
import { api, ApiError, Decision, DecisionKind, Scorecard as ScorecardData, ScoreItem } from "@/lib/api";
import { Badge, EmptyState, Modal, Spinner, Toast, formatWhen } from "./ui";

const BAND: Record<string, { ring: string; badge: "green" | "brand" | "amber" | "red" }> = {
  Strong: { ring: "#10B981", badge: "green" }, Good: { ring: "#00A7CE", badge: "brand" },
  Average: { ring: "#F59E0B", badge: "amber" }, Weak: { ring: "#EF4444", badge: "red" },
};
export const bandTone = (band: string) => BAND[band]?.badge ?? "neutral";

function ScoreRing({ total, band }: { total: number; band: string }) {
  const r = 62, c = 2 * Math.PI * r, color = BAND[band]?.ring ?? "#00A7CE";
  return (
    <div className="relative h-40 w-40">
      <svg viewBox="0 0 150 150" className="h-full w-full -rotate-90" aria-hidden="true">
        <circle cx="75" cy="75" r={r} fill="none" stroke="#EDF2F5" strokeWidth="14" />
        <motion.circle cx="75" cy="75" r={r} fill="none" stroke={color} strokeWidth="14" strokeLinecap="round" strokeDasharray={c}
          initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - total / 100) }} transition={{ duration: 1, ease: "easeOut" }} />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-4xl font-extrabold tabular-nums" aria-label={`Score ${total} out of 100`}>{Math.round(total)}</span>
        <span className="text-xs text-ink-500">out of 100</span>
      </div>
    </div>
  );
}

function Dots({ rating, max }: { rating: number | null; max: number }) {
  const filled = rating === null ? 0 : Math.round(rating);
  return (
    <span className="flex items-center gap-0.5" aria-label={rating === null ? "Not rated" : `Rating ${rating} of ${max}`}>
      {Array.from({ length: max }, (_, i) => i + 1).map((n) => <span key={n} className={clsx("h-2.5 rounded-full", max > 5 ? "w-2.5" : "w-6", n <= filled ? "bg-brand-500" : "bg-ink-200")} />)}
    </span>
  );
}

/** Shows the answer with the verified evidence quotes highlighted. */
function Highlighted({ text, spans }: { text: string; spans: { start: number; end: number }[] }) {
  const sorted = [...spans].sort((a, b) => a.start - b.start);
  const parts: ReactNode[] = [];
  let at = 0;
  sorted.forEach((s, i) => {
    if (s.start < at) return; // skip overlaps
    if (s.start > at) parts.push(text.slice(at, s.start));
    parts.push(<mark key={i} className="rounded bg-brand-100 px-0.5 text-ink-900">{text.slice(s.start, s.end)}</mark>);
    at = s.end;
  });
  parts.push(text.slice(at));
  return <p className="whitespace-pre-wrap leading-relaxed text-ink-700">{parts}</p>;
}

const DECISION_STYLE: Record<DecisionKind, { label: string; icon: ReactNode; cls: string }> = {
  advance: { label: "Advance", icon: <ThumbsUp className="h-4 w-4" />, cls: "bg-emerald-600 text-white hover:bg-emerald-700" },
  hold: { label: "Hold", icon: <PauseCircle className="h-4 w-4" />, cls: "bg-amber-500 text-white hover:bg-amber-600" },
  decline: { label: "Decline", icon: <ThumbsDown className="h-4 w-4" />, cls: "bg-red-600 text-white hover:bg-red-700" },
};

export function Scorecard({ sessionId, card, onChange }: { sessionId: string; card: ScorecardData | null; onChange: (c: ScorecardData) => void }) {
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [adjust, setAdjust] = useState<ScoreItem | null>(null);
  const [deciding, setDeciding] = useState<DecisionKind | null>(null);
  const base = `/sessions/${sessionId}`;

  const fail = (e: unknown) => setToast(e instanceof ApiError ? String(e.detail) : String(e));
  async function post(path: string, body?: unknown, message?: string) {
    setBusy(true);
    try { onChange(await api<ScorecardData>(`${base}${path}`, { method: "POST", body: body ? JSON.stringify(body) : undefined })); if (message) setToast(message); return true; }
    catch (e) { fail(e); return false; } finally { setBusy(false); }
  }

  async function submitAdjust(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!adjust) return;
    const f = new FormData(e.currentTarget);
    if (await post("/scorecard/override", { question_id: adjust.question_id, rating: Number(f.get("rating")), reviewer: f.get("reviewer"), note: f.get("note") }, "Rating updated. The change is recorded with your note.")) setAdjust(null);
  }
  async function submitDecision(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!deciding) return;
    const f = new FormData(e.currentTarget);
    if (await post("/decision", { decision: deciding, reviewer: f.get("reviewer"), note: f.get("note") }, "Decision recorded.")) setDeciding(null);
  }

  if (!card) return <div className="flex justify-center py-12"><Spinner className="h-7 w-7" /></div>;
  if (!card.scored) {
    return (
      <div className="card">
        <EmptyState icon={<CheckCircle2 className="h-7 w-7" />} title="Not scored yet">
          Score the answers against the rubric to build the scorecard.
          <div className="mt-4"><button className="btn-primary" disabled={busy} onClick={() => post("/scorecard/score", undefined, "Scorecard built.")}>
            {busy ? <Spinner className="h-4 w-4 text-white" /> : <RefreshCw className="h-4 w-4" />} Score this candidate</button></div>
        </EmptyState>
        <Toast message={toast} onDone={() => setToast(null)} />
      </div>
    );
  }

  const items = card.items ?? [];
  const latest: Decision | undefined = card.decisions[card.decisions.length - 1];
  return (
    <div className="space-y-5">
      {card.scorer.is_placeholder && (
        <div role="note" className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">
          <Info className="mt-0.5 h-5 w-5 shrink-0" />
          <div className="text-sm"><div className="font-bold">Placeholder scoring</div>
            These ratings come from a simple check of answer length and reasoning words. They are not an AI judgment. Connect a model to replace them. Use the adjust button to correct any rating.</div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-3 print:grid-cols-3">
        <div className="card flex flex-col items-center gap-3 p-6 text-center">
          <ScoreRing total={card.total ?? 0} band={card.band ?? ""} />
          <Badge tone={bandTone(card.band ?? "") as "green" | "brand" | "amber" | "red"}>{card.band}</Badge>
          {card.band_note && <p className={`text-sm font-semibold ${card.band === "Weak" ? "text-red-700" : "text-amber-700"}`}>{card.band_note}</p>}
          <p className="text-xs text-ink-500">Covers {Math.round((card.coverage ?? 0) * (card.dimensions?.length ?? 6))} of {card.dimensions?.length ?? 6} dimensions. {card.interview_answered} of {card.interview_total} scenario questions answered.</p>
          {card.needs_review && <Badge tone="amber"><AlertTriangle className="h-3 w-3" />Needs a person to check</Badge>}
          <button className="btn-ghost !py-1.5 text-xs" disabled={busy} onClick={() => post("/scorecard/score", undefined, "Re-scored. Your adjustments were kept.")}>
            <RefreshCw className={clsx("h-3.5 w-3.5", busy && "animate-spin")} /> Re-score</button>
          <p className="text-xs text-ink-400">Scorer: {card.scorer.name} v{card.scorer.version}</p>
        </div>

        <div className="card p-6 lg:col-span-2 print:col-span-2">
          <h2 className="font-bold">Dimensions</h2>
          <ul className="mt-4 space-y-3.5">
            {(card.dimensions ?? []).map((d) => {
              const v = card.dimension_scores?.[d];
              const max = card.dimension_max ?? 16.67;
              return (
                <li key={d}>
                  <div className="mb-1 flex justify-between text-sm"><span className="font-semibold">{d}</span>
                    <span className="tabular-nums text-ink-500">{v === undefined ? "Not assessed" : `${v.toFixed(1)} of ${max.toFixed(1)}`}</span></div>
                  <div className="h-2.5 overflow-hidden rounded-full bg-ink-100">
                    {v !== undefined && <motion.div className="h-full rounded-full bg-brand-500" initial={{ width: 0 }} animate={{ width: `${(v / max) * 100}%` }} transition={{ duration: 0.8 }} />}
                  </div>
                </li>
              );
            })}
          </ul>
          <p className="mt-4 text-xs text-ink-400">Result bands: 90 and above Strong, 70 to 89 Good, 50 to 69 Average, below 50 Weak. Dimensions without a question are left out of the total.</p>
        </div>
      </div>

      <section>
        <h2 className="mb-3 text-lg font-bold">Evidence by question</h2>
        <div className="space-y-4">
          {items.map((it) => (
            <div key={it.question_id} className="card p-5">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={it.kind === "coding" ? "violet" : "brand"}>{it.dimension}</Badge>
                {it.needs_review && !it.override && <Badge tone="amber"><AlertTriangle className="h-3 w-3" />Check this one</Badge>}
                {it.override && <Badge tone="violet"><UserRound className="h-3 w-3" />Adjusted by {it.override.reviewer}</Badge>}
                {it.weight > 1 && <Badge>Counts double</Badge>}
                <span className="ml-auto flex items-center gap-3"><Dots rating={it.rating} max={it.max_rating ?? 4} />
                  <span className="text-sm font-bold tabular-nums">{it.rating === null ? "Unrated" : `${it.rating} / ${it.max_rating ?? 4}`}</span>
                  <button className="btn-ghost !p-1.5" aria-label="Adjust rating" onClick={() => setAdjust(it)}><Pencil className="h-4 w-4" /></button></span>
              </div>
              <h3 className="mt-3 font-semibold text-ink-900">{it.text}</h3>
              <p className="mt-1 text-sm text-ink-600">{it.rationale || "No rationale."}</p>
              {it.override && <p className="mt-2 rounded-lg bg-violet-50 p-2 text-sm text-violet-900">Model rated {it.override.model_rating ?? "nothing"}. {it.override.reviewer}: “{it.override.note}”</p>}
              {it.answer && (
                <div className="mt-3 rounded-lg border-l-4 border-brand-300 bg-brand-50/40 p-3">
                  <Highlighted text={it.answer} spans={it.evidence} />
                  <p className="mt-2 text-xs text-ink-400">{it.evidence.length} evidence quote{it.evidence.length === 1 ? "" : "s"} highlighted{it.rejected_evidence ? `, ${it.rejected_evidence} not found in the transcript and dropped` : ""}.</p>
                </div>
              )}
              {it.rubric.length > 0 && (
                <details className="mt-3 text-sm"><summary className="cursor-pointer font-semibold text-brand-700">Rubric anchors</summary>
                  <ol className="mt-2 space-y-1 text-ink-600">{it.rubric.map((a, i) => <li key={i} className={clsx(it.rating !== null && Math.round(it.rating) === i + 1 && "font-semibold text-ink-900")}>{i + 1}. {a}</li>)}</ol></details>
              )}
            </div>
          ))}
          {items.length === 0 && <div className="card"><EmptyState icon={<Info className="h-7 w-7" />} title="Nothing scored">No answered questions yet.</EmptyState></div>}
        </div>
      </section>

      <section className="card p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><h2 className="font-bold">Recruiter decision</h2>
            <p className="text-sm text-ink-500">{latest ? <>Latest: <strong className="capitalize">{latest.decision}</strong> by {latest.reviewer}</> : "No decision recorded yet."}</p></div>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(DECISION_STYLE) as DecisionKind[]).map((k) => (
              <button key={k} className={clsx("btn", DECISION_STYLE[k].cls)} onClick={() => setDeciding(k)}>{DECISION_STYLE[k].icon}{DECISION_STYLE[k].label}</button>
            ))}
          </div>
        </div>
        {card.decisions.length > 0 && (
          <ul className="mt-4 divide-y divide-ink-100 text-sm">
            {[...card.decisions].reverse().map((d, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 py-2.5"><Badge tone={d.decision === "advance" ? "green" : d.decision === "hold" ? "amber" : "red"}>{DECISION_STYLE[d.decision].label}</Badge>
                <span className="font-semibold">{d.reviewer}</span><span className="text-ink-500">{d.note}</span>
                <span className="ml-auto text-xs text-ink-400">{formatWhen(d.t)}</span></li>
            ))}
          </ul>
        )}
        <p className="mt-4 text-xs text-ink-400">The tool gives evidence. You decide, combining this with the resume rank and your own conversation with the candidate.</p>
      </section>

      <Modal open={adjust !== null} onClose={() => setAdjust(null)} title="Adjust rating">
        {adjust && (
          <form onSubmit={submitAdjust} className="space-y-4">
            <p className="text-sm text-ink-500">{adjust.text}</p>
            <div><label className="label" htmlFor="rating">Rating (0 to {adjust.max_rating ?? 4})</label>
              <select id="rating" name="rating" className="input" defaultValue={Math.round(adjust.rating ?? 2)}>{Array.from({ length: (adjust.max_rating ?? 4) + 1 }, (_, n) => n).map((n) => <option key={n} value={n}>{n}</option>)}</select></div>
            <div><label className="label" htmlFor="adj-reviewer">Your name <span className="font-normal normal-case text-ink-400">(your sign-in name is recorded)</span></label><input id="adj-reviewer" name="reviewer" className="input" /></div>
            <div><label className="label" htmlFor="adj-note">Why are you changing it?</label><textarea id="adj-note" name="note" className="input" rows={3} required /></div>
            <div className="flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={() => setAdjust(null)}>Cancel</button>
              <button className="btn-primary" disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />}Save rating</button></div>
          </form>
        )}
      </Modal>
      <Modal open={deciding !== null} onClose={() => setDeciding(null)} title={deciding ? `${DECISION_STYLE[deciding].label} this candidate` : ""}>
        <form onSubmit={submitDecision} className="space-y-4">
          <div><label className="label" htmlFor="dec-reviewer">Your name <span className="font-normal normal-case text-ink-400">(your sign-in name is recorded)</span></label><input id="dec-reviewer" name="reviewer" className="input" /></div>
          <div><label className="label" htmlFor="dec-note">Note (shared with the hiring team)</label><textarea id="dec-note" name="note" className="input" rows={3} /></div>
          <div className="flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={() => setDeciding(null)}>Cancel</button>
            <button className="btn-primary" disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />}Record decision</button></div>
        </form>
      </Modal>
      <Toast message={toast} onDone={() => setToast(null)} />
    </div>
  );
}
