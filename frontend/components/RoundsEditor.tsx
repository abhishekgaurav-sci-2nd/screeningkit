"use client";
import { ArrowDown, ArrowUp, Plus, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Modal, Spinner } from "@/components/ui";
import { api, ApiError, ClientRound } from "@/lib/api";

type Draft = { id: string | null; name: string; active: boolean; used: boolean };

/** Edit a client's hiring rounds: rename, reorder, add, and remove. A removed round keeps its candidates and shows as deactivated. */
export function RoundsEditor({ open, clientId, clientName, rounds, usedRounds, onClose, onSaved }: {
  open: boolean; clientId: string; clientName: string; rounds: ClientRound[]; usedRounds: Set<string>; onClose: () => void; onSaved: () => void;
}) {
  const [items, setItems] = useState<Draft[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) { setItems(rounds.map((r) => ({ id: r.id, name: r.name, active: r.active, used: usedRounds.has(r.id) }))); setError(null); }
  }, [open, rounds, usedRounds]);

  const move = (i: number, d: number) => setItems((cur) => { const next = [...cur]; [next[i], next[i + d]] = [next[i + d], next[i]]; return next; });
  const change = (i: number, patch: Partial<Draft>) => setItems((cur) => cur.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const activeCount = items.filter((x) => x.active).length;

  async function save() {
    setBusy(true); setError(null);
    try {
      await api(`/clients/${clientId}/rounds`, { method: "PUT", body: JSON.stringify({ rounds: items.map((x) => ({ id: x.id, name: x.name, active: x.active })) }) });
      onSaved();
    } catch (err) { setError(err instanceof ApiError ? String(err.detail) : "Something went wrong. Try again."); } finally { setBusy(false); }
  }

  return (
    <Modal open={open} onClose={onClose} title={`${clientName} hiring rounds`}>
      <div className="space-y-4">
        <p className="text-sm text-ink-600">These are the rounds every candidate of this client goes through, in order. Removing a round only affects <strong>future</strong> candidates:
          candidates who already reached it stay counted, and the round shows as deactivated.</p>
        {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        <ol className="space-y-2">
          {items.map((x, i) => (
            <li key={x.id ?? `new-${i}`} className={`flex items-center gap-2 rounded-lg border p-2 ${x.active ? "border-ink-200 bg-white" : "border-dashed border-ink-300 bg-ink-50"}`}>
              <span className="w-6 text-center text-xs font-bold text-ink-400">{i + 1}</span>
              <input className="input !py-1.5" value={x.name} maxLength={40} disabled={!x.active} aria-label={`Round ${i + 1} name`} onChange={(e) => change(i, { name: e.target.value })} />
              {!x.active && <span className="whitespace-nowrap text-xs font-semibold text-ink-500">Deactivated</span>}
              <button className="btn-ghost !p-1.5" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up"><ArrowUp className="h-4 w-4" /></button>
              <button className="btn-ghost !p-1.5" disabled={i === items.length - 1} onClick={() => move(i, 1)} aria-label="Move down"><ArrowDown className="h-4 w-4" /></button>
              {x.active
                ? <button className="btn-ghost !p-1.5 text-red-600" disabled={activeCount <= 1} onClick={() => (x.id === null ? setItems(items.filter((_, j) => j !== i)) : change(i, { active: false }))}
                    aria-label={`Remove ${x.name}`} title={x.used ? "Candidates are already at this round. They stay counted." : "Remove"}><Trash2 className="h-4 w-4" /></button>
                : <button className="btn-ghost !p-1.5" onClick={() => change(i, { active: true })} aria-label={`Bring back ${x.name}`} title="Bring back"><RotateCcw className="h-4 w-4" /></button>}
            </li>
          ))}
        </ol>
        <button className="btn-secondary" onClick={() => setItems([...items, { id: null, name: "", active: true, used: false }])}><Plus className="h-4 w-4" /> Add a round</button>
        <div className="flex justify-end gap-2 border-t border-ink-100 pt-4">
          <button className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-primary" disabled={busy || items.some((x) => x.active && !x.name.trim())} onClick={save}>{busy && <Spinner className="h-4 w-4 text-white" />} Save rounds</button>
        </div>
      </div>
    </Modal>
  );
}
