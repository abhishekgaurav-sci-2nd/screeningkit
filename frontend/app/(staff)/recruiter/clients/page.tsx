"use client";
import { Building2, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ClientDraft, ClientFormModal, EMPTY_CLIENT } from "@/components/ClientFormModal";
import { FilterBar, FilterSearch } from "@/components/FilterBar";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { Badge, EmptyState, Modal, Reveal, Spinner, Toast } from "@/components/ui";
import { useMe } from "@/components/StaffGate";
import { api, ApiError, Client } from "@/lib/api";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";
import { useScope } from "@/lib/scope";

export default function ClientsPage() {
  const { href } = useScope();
  const { me } = useMe();
  const [clients, setClients] = useState<Client[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState<ClientDraft | null>(null);  // the add or edit form, when open
  const [removing, setRemoving] = useState<Client | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const clearToast = useCallback(() => setToast(null), []);
  const { save } = useSavePdf(() => pdfFileName(["Clients"]));

  const load = useCallback(() => api<{ clients: Client[] }>("/clients").then((r) => setClients(r.clients)).catch(() => setFailed(true)), []);
  useEffect(() => { void load(); }, [load]);

  const fail = (e: unknown) => setError(e instanceof ApiError ? String(e.detail) : "Something went wrong. Try again.");

  async function remove() {
    if (!removing) return;
    setBusy(true); setError(null);
    try {
      await api(`/clients/${removing.id}`, { method: "DELETE" });
      setToast(`${removing.name} was deleted.`);
      setRemoving(null);
      await load();
    } catch (err) { fail(err); } finally { setBusy(false); }
  }

  if (failed) return <div className="card"><EmptyState icon={<Building2 className="h-7 w-7" />} title="Could not load the clients">Check that the backend is running, then reload the page.</EmptyState></div>;
  if (!clients) return <div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  const q = query.trim().toLowerCase();
  const shown = clients.filter((c) => !q || c.name.toLowerCase().includes(q) || c.email.toLowerCase().includes(q));
  const open = (d: ClientDraft) => { setError(null); setDraft(d); };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PrintHeader title="Clients" subtitle={`${shown.length} client${shown.length === 1 ? "" : "s"}${q ? `, matching “${query.trim()}”` : ""}.`} />
      <Reveal className="print:hidden">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h1 className="text-3xl font-extrabold">Clients</h1>
            <p className="mt-1 text-ink-500">{clients.length} client{clients.length === 1 ? "" : "s"}</p></div>
          <div className="flex gap-2"><SavePdfButton onClick={save} />
            <button className="btn-primary" onClick={() => open({ ...EMPTY_CLIENT })}><Plus className="h-4 w-4" /> Add client</button></div>
        </div>
      </Reveal>

      <FilterBar shown={`${shown.length} of ${clients.length} shown`}>
        <FilterSearch value={query} onChange={setQuery} placeholder="Search by name or email" label="Search clients" />
      </FilterBar>

      <div className="card table-scroll">
        <table className="w-full text-sm">
          <thead className="border-b border-ink-100 text-left text-xs uppercase tracking-wide text-ink-500">
            <tr><th className="px-5 py-3">Account name</th><th className="px-5 py-3">Email address</th><th className="px-5 py-3">Status</th><th className="px-5 py-3 text-right print:hidden">Actions</th></tr></thead>
          <tbody className="divide-y divide-ink-100">
            {shown.map((c) => (
              <tr key={c.id}>
                <td className="px-5 py-4"><Link href={href(`/recruiter/clients/${c.id}`)} className="font-bold text-brand-700 underline" title="Open this client's page">{c.name}</Link>
                  <div className="text-xs text-ink-500">{c.requirements} requirement{c.requirements === 1 ? "" : "s"}</div></td>
                <td className="px-5 py-4 text-ink-700">{c.email || <span className="text-ink-300">–</span>}</td>
                <td className="px-5 py-4"><Badge tone={c.status === "active" ? "green" : "neutral"}>{c.status === "active" ? "Active" : "Inactive"}</Badge></td>
                <td className="px-5 py-4 print:hidden"><div className="flex justify-end gap-2">
                  <button className="btn-secondary !py-1.5" onClick={() => open({ id: c.id, name: c.name, email: c.email, status: c.status })}>Edit</button>
                  {me.user.role === "admin" && <button className="btn-secondary !py-1.5 !border-red-200 !text-red-700 hover:!bg-red-50" onClick={() => { setError(null); setRemoving(c); }}>Delete</button>}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length === 0 && (clients.length === 0
          ? <EmptyState icon={<Building2 className="h-7 w-7" />} title="No clients yet">Add a client, then create requirements for it.</EmptyState>
          : <p className="p-6 text-sm text-ink-500">No client matches &ldquo;{query}&rdquo;.</p>)}
      </div>

      <ClientFormModal draft={draft} onClose={() => setDraft(null)}
        onSaved={(name, another) => { setToast(draft?.id ? "Client saved." : `${name} was added.`); if (!another) setDraft(null); void load(); }} />

      <Modal open={removing !== null} onClose={() => setRemoving(null)} title="Delete client">
        {removing && (
          <div className="space-y-4">
            {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
            <p className="text-sm text-ink-700">Delete <strong>{removing.name}</strong>? This cannot be undone. A client that has requirements cannot be deleted: set it to Inactive instead.</p>
            <div className="flex justify-end gap-2">
              <button className="btn-secondary" onClick={() => setRemoving(null)}>Cancel</button>
              <button className="btn-danger" disabled={busy} onClick={remove}>{busy && <Spinner className="h-4 w-4 text-white" />} Delete</button></div>
          </div>
        )}
      </Modal>
      <Toast message={toast} onDone={clearToast} />
    </div>
  );
}
