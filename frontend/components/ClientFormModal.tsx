"use client";
import { FormEvent, useEffect, useState } from "react";
import { Modal, Spinner } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

export type ClientDraft = { id: string | null; name: string; email: string; status: "active" | "inactive" };
export const EMPTY_CLIENT: ClientDraft = { id: null, name: "", email: "", status: "active" };

/** The Add client and Edit client form. `onSaved(name, another)` runs after a save; with `another` the form stays open and empty. */
export function ClientFormModal({ draft, onClose, onSaved }: { draft: ClientDraft | null; onClose: () => void; onSaved: (name: string, another: boolean) => void }) {
  const [form, setForm] = useState<ClientDraft | null>(draft);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setForm(draft); setError(null); }, [draft]);

  async function save(e: FormEvent | null, another: boolean) {
    e?.preventDefault();
    if (!form) return;
    setBusy(true); setError(null);
    try {
      const body = JSON.stringify({ name: form.name, email: form.email, status: form.status });
      await api(form.id ? `/clients/${form.id}` : "/clients", { method: form.id ? "PUT" : "POST", body });
      const name = form.name.trim();
      if (another && !form.id) setForm({ ...EMPTY_CLIENT });
      onSaved(name, another && !form.id);
    } catch (err) { setError(err instanceof ApiError ? String(err.detail) : "Something went wrong. Try again."); } finally { setBusy(false); }
  }

  return (
    <Modal open={draft !== null} onClose={onClose} title={form?.id ? "Edit client" : "Add client"}>
      {form && (
        <form onSubmit={(e) => save(e, false)} className="space-y-4">
          {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          <div><label className="label" htmlFor="client-name">Account name <span className="text-red-600">*</span></label>
            <input id="client-name" className="input" required autoFocus value={form.name} maxLength={200} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Client A" />
            <p className="mt-1 text-xs text-ink-500">The client&apos;s name, as it will appear everywhere.</p></div>
          <div><label className="label" htmlFor="client-email">Email address <span className="font-normal text-ink-400">(optional)</span></label>
            <input id="client-email" className="input" type="email" value={form.email} maxLength={320} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="name@company.com" />
            <p className="mt-1 text-xs text-ink-500">Primary contact for this client.</p></div>
          <div><label className="label" htmlFor="client-status">Status</label>
            <select id="client-status" className="input" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value as ClientDraft["status"] })}>
              <option value="active">Active</option><option value="inactive">Inactive</option></select>
            <p className="mt-1 text-xs text-ink-500">Only active clients can receive new requirements.</p></div>
          <div className="flex flex-wrap justify-end gap-2 pt-1">
            <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
            {!form.id && <button type="button" className="btn-secondary" disabled={busy || !form.name.trim()} onClick={() => save(null, true)}>Save and add another</button>}
            <button className="btn-primary" disabled={busy || !form.name.trim()}>{busy && <Spinner className="h-4 w-4 text-white" />} Save</button>
          </div>
        </form>
      )}
    </Modal>
  );
}
