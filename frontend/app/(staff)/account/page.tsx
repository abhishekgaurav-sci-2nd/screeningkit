"use client";
import { AlertTriangle, Check, Copy, KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { useMe } from "@/components/StaffGate";
import { Badge, Reveal, Spinner, Toast } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useScope } from "@/lib/scope";

const fail = (e: unknown) => (e instanceof ApiError ? e.message_text ?? "That did not work. Please try again." : "That did not work. Please try again.");

export default function AccountPage() {
  const { me, refresh } = useMe();
  const { demo } = useScope();
  const router = useRouter();
  const [reason, setReason] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [pw, setPw] = useState({ current: "", next: "", again: "" });
  const [pwError, setPwError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [mfaError, setMfaError] = useState<string | null>(null);
  const [offPw, setOffPw] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => setReason(new URLSearchParams(window.location.search).get("reason")), []);

  if (demo) {
    return <Reveal><div className="card p-8"><h1 className="text-2xl font-extrabold">Account</h1>
      <p className="mt-2 text-ink-500">The demo sandbox has no accounts. Sign in to the real application to manage your account.</p></div></Reveal>;
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault();
    setPwError(null);
    if (pw.next !== pw.again) return setPwError("The new passwords do not match.");
    setBusy(true);
    try {
      await api("/auth/change-password", { method: "POST", body: JSON.stringify({ current: pw.current, new: pw.next }) });
      setPw({ current: "", next: "", again: "" });
      await refresh();
      setToast("Password changed. Other devices were signed out.");
      if (reason === "password") router.replace(me.mfa_setup_required ? "/account?reason=mfa" : "/recruiter");
    } catch (err) { setPwError(fail(err)); } finally { setBusy(false); }
  }

  async function startSetup() {
    setMfaError(null);
    try { setSetup(await api<{ secret: string; uri: string }>("/auth/mfa/setup", { method: "POST" })); } catch (err) { setMfaError(fail(err)); }
  }
  async function confirmSetup(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setMfaError(null);
    try {
      await api("/auth/mfa/confirm", { method: "POST", body: JSON.stringify({ code }) });
      setSetup(null); setCode(""); await refresh(); setToast("Two-step sign-in is on.");
      if (reason === "mfa") router.replace("/recruiter");
    } catch (err) { setMfaError(fail(err)); } finally { setBusy(false); }
  }
  async function turnOff(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setMfaError(null);
    try { await api("/auth/mfa/disable", { method: "POST", body: JSON.stringify({ password: offPw }) }); setOffPw(""); await refresh(); setToast("Two-step sign-in is off."); }
    catch (err) { setMfaError(fail(err)); } finally { setBusy(false); }
  }
  async function signOut() {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/login");
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <Reveal><h1 className="text-3xl font-extrabold">Account and security</h1>
        <p className="mt-1 text-ink-500">{me.user.name} · {me.user.email} · <Badge tone="brand">{me.user.role}</Badge></p></Reveal>

      {reason === "password" && (
        <div role="alert" className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" /><div className="text-sm"><div className="font-bold">Choose your own password</div>You signed in with a temporary password. Set a new one to continue.</div></div>
      )}
      {reason === "mfa" && (
        <div role="alert" className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0" /><div className="text-sm"><div className="font-bold">Set up two-step sign-in</div>Your role requires it. Add this account to an authenticator app below.</div></div>
      )}

      <form onSubmit={changePassword} className="card space-y-4 p-6">
        <h2 className="flex items-center gap-2 font-bold"><KeyRound className="h-4 w-4 text-brand-600" />Change password</h2>
        <div><label className="label" htmlFor="cur">Current password</label><input id="cur" type="password" autoComplete="current-password" required className="input" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></div>
        <div><label className="label" htmlFor="new">New password</label><input id="new" type="password" autoComplete="new-password" required minLength={12} className="input" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          <p className="mt-1 text-xs text-ink-500">At least 12 characters. A few random words work well. No need for special characters.</p></div>
        <div><label className="label" htmlFor="again">Repeat the new password</label><input id="again" type="password" autoComplete="new-password" required className="input" value={pw.again} onChange={(e) => setPw({ ...pw, again: e.target.value })} /></div>
        {pwError && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{pwError}</p>}
        <button className="btn-primary" disabled={busy}>{busy && <Spinner className="h-4 w-4 text-white" />} Change password</button>
      </form>

      <section className="card space-y-4 p-6">
        <h2 className="flex items-center justify-between font-bold"><span className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-brand-600" />Two-step sign-in</span>
          <Badge tone={me.user.mfa_enabled ? "green" : "neutral"}>{me.user.mfa_enabled ? "On" : "Off"}</Badge></h2>
        {mfaError && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{mfaError}</p>}
        {me.user.mfa_enabled ? (
          <form onSubmit={turnOff} className="space-y-3">
            <p className="text-sm text-ink-500">Sign-in asks for a 6-digit code from your authenticator app. If you lose your phone, an admin can reset this.</p>
            <label className="label" htmlFor="offpw">Password, to turn it off</label>
            <div className="flex gap-2"><input id="offpw" type="password" required className="input" value={offPw} onChange={(e) => setOffPw(e.target.value)} />
              <button className="btn-secondary whitespace-nowrap" disabled={busy}>Turn off</button></div>
          </form>
        ) : setup ? (
          <form onSubmit={confirmSetup} className="space-y-4">
            <ol className="list-decimal space-y-1 pl-5 text-sm text-ink-600">
              <li>Open an authenticator app (Microsoft Authenticator, Google Authenticator, 1Password and similar).</li>
              <li>Scan this code, or type the key in by hand.</li><li>Enter the 6-digit code the app shows.</li></ol>
            <div className="flex flex-wrap items-center gap-6">
              <div className="rounded-xl border border-ink-200 bg-white p-3"><QRCodeSVG value={setup.uri} size={160} /></div>
              <div className="min-w-0"><div className="text-xs font-semibold uppercase tracking-wide text-ink-400">Key</div>
                <code className="block break-all text-sm font-semibold">{setup.secret.match(/.{1,4}/g)?.join(" ")}</code>
                <button type="button" className="btn-ghost !px-2 !py-1 text-xs" onClick={async () => { await navigator.clipboard.writeText(setup.secret); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>
                  {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}{copied ? "Copied" : "Copy key"}</button></div>
            </div>
            <div className="flex gap-2"><input aria-label="6-digit code" inputMode="numeric" autoComplete="one-time-code" maxLength={7} required className="input max-w-[10rem] tracking-widest" placeholder="123456" value={code} onChange={(e) => setCode(e.target.value)} />
              <button className="btn-primary" disabled={busy}>Turn on</button><button type="button" className="btn-ghost" onClick={() => setSetup(null)}>Cancel</button></div>
          </form>
        ) : (
          <div className="space-y-3"><p className="text-sm text-ink-500">Add a second step so a stolen password alone cannot open candidate data.</p>
            <button className="btn-primary" onClick={startSetup}>Set up two-step sign-in</button></div>
        )}
      </section>

      <div className="flex justify-end"><button className="btn-secondary" onClick={signOut}><LogOut className="h-4 w-4" />Sign out</button></div>
      <Toast message={toast} onDone={() => setToast(null)} />
    </div>
  );
}
