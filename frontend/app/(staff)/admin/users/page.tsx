"use client";
import { Check, Copy, KeyRound, Plus, ShieldOff, UserCheck, UserX } from "lucide-react";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/StaffGate";
import { Avatar, Badge, EmptyState, Modal, Reveal, Spinner, Toast, formatSlot } from "@/components/ui";
import { api, ApiError, StaffRole, StaffUser } from "@/lib/api";

const ROLES: { id: StaffRole; label: string; text: string }[] = [
  { id: "admin", label: "Admin", text: "Everything: settings, users, the audit log, the question bank, and deleting clients and candidate data" },
  { id: "recruiter", label: "Recruiter", text: "Hiring work: clients, roles, invitations, candidates, scorecards and decisions. Reads the platform rules, cannot change them" },
  { id: "sme", label: "SME", text: "Subject-matter expert. Reads the question bank and approves drafts. No candidate data and nothing else" },
];

export default function UsersPage() {
  const { me } = useMe();
  const [users, setUsers] = useState<StaffUser[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ email: string; password: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(() => api<StaffUser[]>("/admin/users").then(setUsers).catch((e) => setError(e instanceof ApiError && e.status === 403 ? "Only admins can manage users." : "Could not load users.")), []);
  useEffect(() => { void load(); }, [load]);

  const run = async (fn: () => Promise<unknown>, done: string) => {
    try { await fn(); await load(); setToast(done); } catch (e) { setToast(e instanceof ApiError ? e.message_text ?? "That did not work." : "That did not work."); }
  };

  async function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    try {
      const r = await api<{ user: StaffUser; temporary_password: string }>("/admin/users", { method: "POST", body: JSON.stringify({ email: f.get("email"), name: f.get("name"), role: f.get("role") }) });
      setAdding(false); setSecret({ email: r.user.email, password: r.temporary_password }); await load();
    } catch (err) { setToast(err instanceof ApiError ? err.message_text ?? "Could not create the user." : "Could not create the user."); } finally { setBusy(false); }
  }

  if (error) return <div className="card"><EmptyState icon={<UserX className="h-7 w-7" />} title="Users unavailable">{error}</EmptyState></div>;
  if (!users) return <div className="flex justify-center py-16"><Spinner className="h-8 w-8" /></div>;

  return (
    <div className="space-y-6">
      <Reveal><div className="flex flex-wrap items-end justify-between gap-4">
        <div><h1 className="text-3xl font-extrabold">Users</h1><p className="mt-1 text-ink-500">Everyone who can sign in to the staff pages. New people get a temporary password they must change.</p></div>
        <button className="btn-primary" onClick={() => setAdding(true)}><Plus className="h-4 w-4" />Add a person</button></div></Reveal>

      <div className="card table-scroll">
        <table className="w-full min-w-[760px] text-left text-sm">
          <thead className="bg-ink-50 text-xs uppercase tracking-wide text-ink-500"><tr><th className="px-4 py-3">Person</th><th className="px-4 py-3">Role</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Two-step</th><th className="px-4 py-3">Last sign-in</th><th className="px-4 py-3 text-right">Actions</th></tr></thead>
          <tbody className="divide-y divide-ink-100">
            {users.map((u) => {
              const self = u.id === me.user.id;
              return (
                <tr key={u.id} className={u.active ? "" : "opacity-60"}>
                  <td className="px-4 py-3"><div className="flex items-center gap-3"><Avatar name={u.name} /><div><div className="font-semibold">{u.name}{self && <span className="ml-2 text-xs text-ink-400">you</span>}</div><div className="text-xs text-ink-500">{u.email}</div></div></div></td>
                  <td className="px-4 py-3"><select aria-label={`Role of ${u.name}`} className="input !w-auto !py-1.5" value={u.role} onChange={(e) => run(() => api(`/admin/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ role: e.target.value }) }), "Role updated")}>
                    {ROLES.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</select></td>
                  <td className="px-4 py-3">{u.active ? <Badge tone="green">Active</Badge> : <Badge tone="red">Disabled</Badge>}{u.must_change_password && <Badge tone="amber">Temporary password</Badge>}</td>
                  <td className="px-4 py-3">{u.mfa_enabled ? <Badge tone="green">On</Badge> : <span className="text-ink-400">Off</span>}</td>
                  <td className="whitespace-nowrap px-4 py-3 text-ink-500">{u.last_login_at ? formatSlot(u.last_login_at) : "Never"}</td>
                  <td className="px-4 py-3"><div className="flex justify-end gap-1">
                    <button className="btn-ghost !p-2" title={u.active ? "Disable" : "Enable"} aria-label={u.active ? `Disable ${u.name}` : `Enable ${u.name}`} disabled={self && u.active}
                      onClick={() => run(() => api(`/admin/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ active: !u.active }) }), u.active ? "Disabled and signed out" : "Enabled")}>{u.active ? <UserX className="h-4 w-4" /> : <UserCheck className="h-4 w-4" />}</button>
                    <button className="btn-ghost !p-2" title="Reset password" aria-label={`Reset password for ${u.name}`}
                      onClick={async () => { if (!confirm(`Reset the password for ${u.name}? They will be signed out.`)) return; try { const r = await api<{ temporary_password: string }>(`/admin/users/${u.id}/reset-password`, { method: "POST" }); setSecret({ email: u.email, password: r.temporary_password }); await load(); } catch { setToast("Could not reset the password."); } }}><KeyRound className="h-4 w-4" /></button>
                    <button className="btn-ghost !p-2" title="Reset two-step sign-in" aria-label={`Reset two-step sign-in for ${u.name}`} disabled={!u.mfa_enabled}
                      onClick={() => confirm(`Turn off two-step sign-in for ${u.name}? Use this for a lost phone.`) && run(() => api(`/admin/users/${u.id}/reset-mfa`, { method: "POST" }), "Two-step sign-in reset")}><ShieldOff className="h-4 w-4" /></button>
                  </div></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <Modal open={adding} onClose={() => setAdding(false)} title="Add a person">
        <form onSubmit={create} className="space-y-4">
          <div><label className="label" htmlFor="u-name">Name</label><input id="u-name" name="name" className="input" required /></div>
          <div><label className="label" htmlFor="u-email">Email</label><input id="u-email" name="email" type="email" className="input" required /></div>
          <div><label className="label" htmlFor="u-role">Role</label><select id="u-role" name="role" className="input" defaultValue="recruiter">{ROLES.map((r) => <option key={r.id} value={r.id}>{r.label}: {r.text}</option>)}</select></div>
          <div className="flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button><button className="btn-primary" disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />}Create</button></div>
        </form>
      </Modal>

      <Modal open={secret !== null} onClose={() => setSecret(null)} title="Temporary password">
        {secret && (<div className="space-y-4">
          <p className="text-sm text-ink-600">Give this to <strong>{secret.email}</strong> through a secure channel. <strong>It is shown only once.</strong> They must choose their own password when they sign in.</p>
          <div className="flex items-center gap-2 rounded-lg border border-ink-200 bg-ink-50 p-3"><code className="min-w-0 flex-1 break-all text-base font-semibold">{secret.password}</code>
            <button className="btn-secondary !py-1.5" onClick={async () => { await navigator.clipboard.writeText(secret.password); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>{copied ? <Check className="h-4 w-4 text-emerald-600" /> : <Copy className="h-4 w-4" />}{copied ? "Copied" : "Copy"}</button></div>
          <div className="flex justify-end"><button className="btn-primary" onClick={() => setSecret(null)}>Done</button></div></div>)}
      </Modal>
      <Toast message={toast} onDone={() => setToast(null)} />
    </div>
  );
}
