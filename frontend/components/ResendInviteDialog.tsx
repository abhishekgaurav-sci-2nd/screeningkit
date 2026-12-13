"use client";
import { CalendarClock, Check, Copy, MailCheck, Timer, TriangleAlert } from "lucide-react";
import { FormEvent, useEffect, useState } from "react";
import { api, ApiError, CandidateRow } from "@/lib/api";
import { istInput, istToIso } from "@/lib/time";
import { LinkModePicker } from "./ChoiceCard";
import { Modal, Spinner } from "./ui";

type Result = { link: string; email: { enabled: boolean; sent: boolean; error: string | null } };

const localInput = (ms: number) => istInput(ms);  // the IST wall clock

/** Send a candidate who did not appear a new link for a new date and time. The old link stops working. */
export function ResendInviteDialog({ row, emailOn, onClose, onDone }: { row: CandidateRow | null; emailOn: boolean; onClose: () => void; onDone: (message: string) => void }) {
  const [slot, setSlot] = useState("");
  const [linkMode, setLinkMode] = useState<"scheduled" | "open">("scheduled");
  const [sendEmail, setSendEmail] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!row) return;
    let t = row.slot_start * 1000;  // the same time of day as before, on the next day that is still ahead of us
    while (t < Date.now() + 3_600_000) t += 86_400_000;
    setSlot(localInput(t)); setLinkMode("scheduled"); setSendEmail(true); setError(null); setResult(null); setCopied(false);
  }, [row?.invitation_id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!row) return;
    setBusy(true); setError(null);
    try {
      setResult(await api<Result>(`/invitations/${row.invitation_id}/reschedule`, { method: "POST", body: JSON.stringify({ link_mode: linkMode, slot_start: linkMode === "scheduled" ? istToIso(slot) : null, send_email: emailOn && sendEmail }) }));
    } catch (err) { setError(err instanceof ApiError ? String(err.detail) : String(err)); } finally { setBusy(false); }
  }
  const copy = async () => { if (result) { await navigator.clipboard.writeText(result.link); setCopied(true); setTimeout(() => setCopied(false), 2000); } };
  const close = () => { if (result && row) onDone(result.email.sent ? `New invite emailed to ${row.name}` : `New invite ready for ${row.name}`); onClose(); };

  return (
    <Modal open={row !== null} onClose={close} title="Resend the invite">
      {row && !result && (
        <form onSubmit={submit} className="space-y-4">
          <p className="text-sm text-ink-600"><strong>{row.name}</strong> ({row.email}) did not join the interview for {row.role_title}. They get a new link, and the old one stops working.</p>
          {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          <LinkModePicker value={linkMode} onChange={setLinkMode} scheduledIcon={<CalendarClock className="h-5 w-5" />} openIcon={<Timer className="h-5 w-5" />} />
          {linkMode === "scheduled" ? (
            <div><label className="label" htmlFor="new-slot">New date and time (IST)</label>
              <input id="new-slot" type="datetime-local" className="input" required value={slot} onChange={(e) => setSlot(e.target.value)} />
              <p className="mt-1 text-xs text-ink-500">The link opens 5 minutes before this time and closes 15 minutes after it.</p></div>
          ) : (
            <p className="rounded-lg bg-brand-50 p-3 text-sm text-brand-800">The new link works from now and expires 24 hours later. The candidate can start at any time in between.</p>
          )}
          {emailOn && (
            <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5 h-4 w-4 accent-brand-600" checked={sendEmail} onChange={(e) => setSendEmail(e.target.checked)} />
              <span>{linkMode === "open" ? "Email the new link to the candidate." : "Email the new link and calendar invite to the candidate. A reminder goes out an hour before."}</span></label>
          )}
          <div className="flex gap-3"><button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
            <button className="btn-primary flex-1" disabled={busy || (linkMode === "scheduled" && !slot)}>{busy && <Spinner className="h-4 w-4 text-white" />} Send new invite</button></div>
        </form>
      )}
      {row && result && (
        <div className="space-y-4">
          {result.email.sent
            ? <p className="flex items-start gap-2 text-sm text-emerald-700"><MailCheck className="mt-0.5 h-4 w-4 shrink-0" />The new invite was emailed to {row.email}.</p>
            : <p className="flex items-start gap-2 text-sm text-amber-800"><TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />{result.email.error ? `The email could not be sent (${result.email.error}). ` : result.email.enabled ? "No email was sent, because you chose not to send one. " : "Email is not set up on this server. "}Share this new link by hand.</p>}
          <div className="flex items-center gap-2 rounded-lg border border-ink-200 bg-ink-50 p-3">
            <code className="min-w-0 flex-1 truncate text-sm text-ink-700">{result.link}</code>
            <button type="button" className="btn-secondary !py-1.5" onClick={copy}>{copied ? <Check className="h-4 w-4 text-emerald-600" /> : <Copy className="h-4 w-4" />}{copied ? "Copied" : "Copy"}</button>
          </div>
          <button className="btn-primary w-full" onClick={close}>Done</button>
        </div>
      )}
    </Modal>
  );
}
