"use client";
import { AlertCircle, Clock, Code2, Mic, ShieldCheck, SlidersHorizontal, Trophy } from "lucide-react";
import { ReactNode, useEffect, useState } from "react";
import { useMe } from "@/components/StaffGate";
import { Badge, Reveal, Spinner } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

type Settings = {
  scenario_count: number; scenario_window_seconds: number; mcq_count: number; theory_count: number; mcq_seconds: number; answer_window_seconds: number; warning_seconds: number;
  pause_max_seconds: number; looking_away_limit: number; looking_away_min_seconds: number; tab_switch_limit: number; tab_away_seconds: number;
  reinstate_allowed: boolean; camera_required: boolean; coding_round_seconds: number; coding_round_warning_seconds: number; join_early_seconds: number;
  join_late_seconds: number; open_link_seconds: number; dimensions: string[]; bands: [number, string][];
  band_notes: Record<string, string>; editable: Record<string, { min?: number; max?: number; toggle?: boolean }>;
};

const mins = (s: number) => (s % 60 === 0 ? `${s / 60} min` : `${s} s`);

/** The result bands as ranges, from the thresholds: [90, 70, 50, 0] gives 90 and above, 70 to 89, 50 to 69, below 50. */
function bandRange(bands: [number, string][], i: number): string {
  const low = bands[i][0];
  if (i === 0) return `${low} and above`;
  if (i === bands.length - 1) return `below ${bands[i - 1][0]}`;
  return `${low} to ${bands[i - 1][0] - 1}`;
}
const BAND_BADGE: Record<string, "green" | "brand" | "amber" | "red"> = { Strong: "green", Good: "brand", Average: "amber", Weak: "red" };

/** How each editable setting is shown: the unit, and how many seconds make one unit (the server keeps times in seconds). */
const EDITABLE: Record<string, { unit: string; one: string; factor: number; step: number; note?: string }> = {
  looking_away_limit: { unit: "warnings", one: "warning", factor: 1, step: 1 },
  looking_away_min_seconds: { unit: "s", one: "s", factor: 1, step: 0.5 },
  tab_switch_limit: { unit: "warnings", one: "warning", factor: 1, step: 1 },
  tab_away_seconds: { unit: "s", one: "s", factor: 1, step: 1,
    note: "The consent text candidates agree to also states this number, so it changes with it. Ask Legal to look at the new wording." },
  join_early_seconds: { unit: "min", one: "min", factor: 60, step: 1, note: "Applies to links opened from now on." },
  join_late_seconds: { unit: "min", one: "min", factor: 60, step: 1, note: "Applies to invitations made after you save. Earlier ones keep their time." },
  open_link_seconds: { unit: "hours", one: "hour", factor: 3600, step: 1, note: "Counted from the time the link is sent. Applies to links made after you save." },
};
const shown = (v: number, key: string) => { const c = EDITABLE[key]; const n = Math.round((v / c.factor) * 100) / 100; return `${n} ${n === 1 ? c.one : c.unit}`; };

/** A setting the admin can change: shows the value, and an Edit button that turns it into a number box with Save and Cancel. */
function EditableRow({ label, name, value, min, max, onSave }: {
  label: string; name: string; value: number; min: number; max: number; onSave: (n: number) => Promise<void>;
}) {
  const c = EDITABLE[name];
  const lo = Math.ceil((min / c.factor) * 100) / 100, hi = Math.floor((max / c.factor) * 100) / 100;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const n = Number(draft);
  const seconds = Math.round(n * c.factor * 100) / 100;
  const valid = draft.trim() !== "" && Number.isFinite(n) && n >= lo && n <= hi && (c.step < 1 || Number.isInteger(seconds));
  async function save() {
    setBusy(true); setError(null);
    try { await onSave(seconds); setEditing(false); } catch (e) { setError(e instanceof ApiError ? String(e.detail) : "That did not save. Try again."); } finally { setBusy(false); }
  }
  return (
    <div className="py-2.5">
      <div className="flex items-center justify-between gap-3">
        <dt className="text-ink-600">{label}</dt>
        <dd className="flex items-center gap-2 text-right font-semibold text-ink-900">
          {editing ? (
            <>
              <input type="number" min={lo} max={hi} step={c.step} value={draft} aria-label={label} autoFocus
                className="input !w-20 !py-1 text-right" onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && valid && !busy) void save(); if (e.key === "Escape") setEditing(false); }} />
              <span className="whitespace-nowrap font-normal text-ink-500">{c.unit}</span>
              <button className="btn-primary !px-3 !py-1 text-xs" disabled={!valid || busy} onClick={() => void save()}>Save</button>
              <button className="btn-ghost !px-2 !py-1 text-xs" disabled={busy} onClick={() => { setEditing(false); setError(null); }}>Cancel</button>
            </>
          ) : (
            <>
              <span className="whitespace-nowrap">{shown(value, name)}</span>
              <button className="btn-secondary !px-3 !py-1 text-xs" onClick={() => { setDraft(String(Math.round((value / c.factor) * 100) / 100)); setError(null); setEditing(true); }}>Edit</button>
            </>
          )}
        </dd>
      </div>
      {editing && <p className="mt-1 text-right text-xs text-ink-500">From {lo} to {hi} {c.unit}. {c.note ?? "Applies to tests that start after you save. A test already under way keeps its value."}</p>}
      {error && <p role="alert" className="mt-1 text-right text-xs font-semibold text-red-700">{error}</p>}
    </div>
  );
}

/** A yes or no setting: the two choices are buttons, and the change is saved as soon as one is pressed. */
function ToggleRow({ label, value, onSave, note }: { label: string; value: boolean; onSave: (v: boolean) => Promise<void>; note?: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function pick(v: boolean) {
    if (v === value || busy) return;
    setBusy(true); setError(null);
    try { await onSave(v); } catch (e) { setError(e instanceof ApiError ? String(e.detail) : "That did not save. Try again."); } finally { setBusy(false); }
  }
  return (
    <div className="py-2.5">
      <div className="flex items-center justify-between gap-3">
        <dt className="text-ink-600">{label}</dt>
        <dd className="inline-flex overflow-hidden rounded-lg border border-ink-200 text-xs font-semibold" role="group" aria-label={label}>
          {[true, false].map((v) => (
            <button key={String(v)} type="button" aria-pressed={v === value} disabled={busy} onClick={() => void pick(v)}
              className={v === value ? "bg-brand-600 px-3 py-1 text-white" : "bg-white px-3 py-1 text-ink-600 hover:bg-ink-50"}>{v ? "Yes" : "No"}</button>))}
        </dd>
      </div>
      {note && <p className="mt-1 text-right text-xs text-ink-500">{note}</p>}
      {error && <p role="alert" className="mt-1 text-right text-xs font-semibold text-red-700">{error}</p>}
    </div>
  );
}

function Group({ icon, title, children, delay }: { icon: ReactNode; title: string; children: ReactNode; delay: number }) {
  return (
    <Reveal delay={delay}>
      <div className="card h-full p-5">
        <h2 className="flex items-center gap-2 text-base font-bold text-ink-900"><span className="text-brand-600">{icon}</span>{title}</h2>
        <dl className="mt-3 divide-y divide-ink-100 text-sm">{children}</dl>
      </div>
    </Reveal>
  );
}
function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2.5">
      <dt className="text-ink-600">{label}</dt>
      <dd className="text-right font-semibold text-ink-900">{value}</dd>
    </div>
  );
}

const OPEN = [
  ["Browsers and devices", "Desktop Chrome, Safari and Edge, and mobile."],
  ["Target concurrent sessions", "50 at once."],
  ["Report contents (transcripts, clips, both)", "Transcript plus integrity data, internal to recruiters."],
  ["Retention owner", "Admin. Recordings are kept 60 days and other records 365 days, as in the consent text Legal confirmed."],
  ["Product name", "Candidate screening."],
];

export default function AdminPage() {
  const { me } = useMe();
  const canEdit = me.user.role === "admin";  // a recruiter reads the same rules, without the Edit buttons (the server refuses their changes too)
  const [s, setS] = useState<Settings | null>(null);
  useEffect(() => { api<Settings>("/settings/defaults").then(setS).catch(() => undefined); }, []);
  const saveSetting = async (key: string, value: number | boolean) => setS(await api<Settings>("/settings/defaults", { method: "PUT", body: JSON.stringify({ [key]: value }) }));
  const edit = (name: string, label: string) => s && (!canEdit ? <Row key={name} label={label} value={shown((s as unknown as Record<string, number>)[name], name)} /> : <EditableRow key={name} label={label} name={name} value={(s as unknown as Record<string, number>)[name]}
    min={s.editable[name]?.min ?? 0} max={s.editable[name]?.max ?? 0} onSave={(n) => saveSetting(name, n)} />);
  if (!s) return <div className="flex min-h-[40vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  return (
    <div className="space-y-6">
      <Reveal>
        <h1 className="text-3xl font-extrabold">{canEdit ? "Admin settings" : "Platform rules"}</h1>
        <p className="mt-1 text-ink-500">{canEdit
          ? "Platform defaults that every role starts from. Settings with an Edit button can be changed here; more will follow. Everything else is set in the code for now."
          : "The rules every test follows. They are shown here so you can answer candidates' questions. Only an admin can change them."}</p>
      </Reveal>
      <div className="grid gap-5 md:grid-cols-2">
        <Group delay={0} icon={<Mic className="h-5 w-5" />} title="Scenario-based interview (spoken)">
          <Row label="Interview mode" value="Chosen for each candidate when inviting" />
          <Row label="Knowledge round" value={`${s.mcq_count} multiple choice and ${s.theory_count} theoretical, ${mins(s.mcq_seconds)}`} />
          <Row label="Scenario questions per test" value={`${s.scenario_count}, ${mins(s.scenario_window_seconds)} each`} />
          <Row label="Warning before window ends" value={`${s.warning_seconds} s`} />
          <Row label="Grace period" value="None" />
        </Group>
        <Group delay={0.05} icon={<ShieldCheck className="h-5 w-5" />} title="Integrity rules">
          {edit("looking_away_limit", "Looking-away limit")}
          {edit("looking_away_min_seconds", "Counts after looking away for")}
          {edit("tab_switch_limit", "Tab switch limit")}
          {edit("tab_away_seconds", "Session ends after being away from the test window for")}
          {canEdit
            ? <ToggleRow label="Reviewer can reinstate" value={s.reinstate_allowed} onSave={(v) => saveSetting("reinstate_allowed", v)} note="Applies at once, also to tests under way." />
            : <Row label="Reviewer can reinstate" value={s.reinstate_allowed ? "Yes" : "No"} />}
          <Row label="Camera required" value={s.camera_required ? "Yes, video is mandatory" : "No"} />
          <Row label="Face and gaze checks" value="In the browser, 5 times a second" />
          <Row label="Pausing" value={s.pause_max_seconds > 0 ? `Up to ${mins(s.pause_max_seconds)}` : "Not allowed"} />
        </Group>
        <Group delay={0.1} icon={<Code2 className="h-5 w-5" />} title="Coding step">
          <Row label="Time allowed" value={mins(s.coding_round_seconds)} />
          <Row label="Warning before the end" value={mins(s.coding_round_warning_seconds)} />
          <Row label="Paste and keystrokes" value="Only text copied from the test page can be pasted. Other pastes are blocked. All are logged." />
          <Row label="Hidden tests" value="Run on submit, kept on the server" />
        </Group>
        <Group delay={0.15} icon={<Clock className="h-5 w-5" />} title="Candidate link">
          {edit("join_early_seconds", "Scheduled link opens before the slot")}
          {edit("join_late_seconds", "Scheduled link closes after the slot")}
          {edit("open_link_seconds", "Test link valid for (from the time it is sent)")}
          <Row label="Use" value="Single use, no account" />
        </Group>
        <Group delay={0.2} icon={<Trophy className="h-5 w-5" />} title="Scoring">
          <Row label="Dimensions" value={<span className="flex flex-wrap justify-end gap-1">{s.dimensions.map((d) => <Badge key={d} tone="brand">{d}</Badge>)}</span>} />
          {s.bands.map(([, label], i) => (
            <Row key={label} label={`${label} (${bandRange(s.bands, i)})`} value={
              <span className="flex flex-wrap items-center justify-end gap-2"><Badge tone={BAND_BADGE[label] ?? "neutral"}>{label}</Badge>
                <span className="font-normal text-ink-600">{s.band_notes[label] ?? ""}</span></span>} />
          ))}
        </Group>
        {canEdit && <Reveal delay={0.25}>
          <div className="card h-full p-5">
            <h2 className="flex items-center gap-2 text-base font-bold"><span className="text-amber-600"><AlertCircle className="h-5 w-5" /></span>Decisions</h2>
            <ul className="mt-3 divide-y divide-ink-100 text-sm">
              {OPEN.map(([q, a]) => <li key={q} className="py-2.5"><div className="font-semibold text-ink-900">{q}</div><div className="text-ink-500">{a}</div></li>)}
            </ul>
          </div>
        </Reveal>}
      </div>
      <p className="flex items-center gap-2 text-xs text-ink-400"><SlidersHorizontal className="h-3.5 w-3.5" />Source of truth: the backend. Changes made here are saved, recorded in the audit log, and kept when the server restarts.</p>
    </div>
  );
}
