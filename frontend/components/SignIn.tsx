"use client";
import { motion } from "framer-motion";
import { ArrowRight, BarChart3, Beaker, Eye, EyeOff, Mic, ShieldCheck, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { Spinner } from "@/components/ui";
import { api, ApiError, Me, PRODUCT_NAME } from "@/lib/api";
import { landing, useSignedInRedirect } from "@/lib/session";

const MESSAGES: Record<string, string> = {
  invalid_credentials: "That email and password do not match. After several wrong tries the account is locked for a while.",
  too_many_attempts: "Too many sign-in attempts. Wait a few minutes and try again.",
  auth_disabled: "Sign-in is switched off on this server (development mode).",
};

/** The staff sign-in screen. It is the home page ("/") and also answers at "/login". Someone already signed in is sent on to their own page. */
export function SignIn() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [next, setNext] = useState<string | null>(null);

  useEffect(() => setNext(new URLSearchParams(window.location.search).get("next")), []);

  // Already signed in? Go straight on, without showing this form first.
  const checking = useSignedInRedirect();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>("/auth/login", { method: "POST", body: JSON.stringify({ email, password, otp: needCode ? otp : undefined }) });
      if (me.user.must_change_password) router.replace("/account?reason=password");
      else if (me.mfa_setup_required) router.replace("/account?reason=mfa");
      else router.replace(landing(me, next));
    } catch (err) {
      const reason = err instanceof ApiError ? err.reason : undefined;
      if (reason === "mfa_required") {
        setNeedCode(true);
        setError("Enter the 6-digit code from your authenticator app.");
      } else {
        setError(needCode && reason === "invalid_credentials"
          ? "That code or password did not work. Wait for the next code in your app and try again."
          : MESSAGES[reason ?? ""] ?? "We could not sign you in. Please try again.");
        if (needCode) setOtp("");
      }
    } finally {
      setBusy(false);
    }
  }

  const [showPassword, setShowPassword] = useState(false);
  const label = "mb-2 block font-label text-xs uppercase tracking-wider text-ink-500";
  const field = "w-full rounded-lg border border-ink-200 bg-white/60 px-4 py-3.5 text-base text-ink-900 placeholder:text-ink-400 transition focus:border-brand-700 focus:bg-white";

  if (checking) return <div className="flex min-h-screen items-center justify-center bg-page"><Spinner className="h-8 w-8" /></div>;

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-gradient-to-br from-brand-900 via-brand-800 to-brand-600 p-14 text-white lg:flex">
        <div className="flex items-center gap-2.5 font-label text-base font-semibold uppercase tracking-widest"><span className="inline-block h-3.5 w-3.5 rotate-45 bg-brand-400" />{PRODUCT_NAME}</div>
        <div>
          <h2 className="max-w-xl text-5xl font-extrabold leading-[1.1] tracking-tight">One desk for every screening, from invite to decision.</h2>
          <p className="mt-5 max-w-lg text-lg leading-relaxed text-ink-300">Invite candidates, run the AI interview, and review scored, recorded results in one role-secured workspace.</p>
          <ul className="mt-12 max-w-lg divide-y divide-white/10">
            {[
              { icon: Users, title: "Clients, roles and candidates", text: "Keep every requirement, candidate and invite in one place." },
              { icon: Mic, title: "Adaptive AI interviews", text: "Spoken questions, coding rounds and live integrity checks." },
              { icon: BarChart3, title: "Scorecards and recommendations", text: "Reviewers see evidence, scores and a clear recommendation." },
            ].map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-4 py-6">
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-white/10 text-brand-300"><Icon className="h-6 w-6" /></span>
                <div><div className="text-lg font-semibold">{title}</div><div className="mt-1 text-base text-ink-300">{text}</div></div>
              </li>
            ))}
          </ul>
        </div>
        <div className="flex items-center gap-2 border-t border-white/10 pt-5 text-base text-ink-300"><ShieldCheck className="h-5 w-5 text-brand-300" />Built for hiring teams.</div>
      </aside>

      <main className="flex items-center justify-center bg-page p-6">
        <motion.form onSubmit={submit} initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-lg">
          <div className="mb-8 flex items-center gap-2 font-label text-base font-semibold uppercase tracking-widest text-ink-900 lg:hidden"><span className="inline-block h-3 w-3 rotate-45 bg-brand-600" />{PRODUCT_NAME}</div>
          <h1 className="text-4xl font-extrabold tracking-tight text-ink-900">Welcome back</h1>
          <p className="mt-3 text-lg text-ink-500">Enter your credentials to access your workspace.</p>

          <label className={`${label} mt-10`} htmlFor="email">Email address</label>
          <input id="email" type="email" autoComplete="username" required autoFocus placeholder="Enter your email" className={field} value={email} onChange={(e) => setEmail(e.target.value)} />

          <label className={`${label} mt-5`} htmlFor="password">Password</label>
          <div className="relative">
            <input id="password" type={showPassword ? "text" : "password"} autoComplete="current-password" required placeholder="Enter your password" className={`${field} pr-12`} value={password} onChange={(e) => setPassword(e.target.value)} />
            <button type="button" onClick={() => setShowPassword((v) => !v)} aria-label={showPassword ? "Hide password" : "Show password"} className="absolute right-3 top-3.5 text-ink-400 hover:text-ink-700">
              {showPassword ? <EyeOff className="h-6 w-6" /> : <Eye className="h-6 w-6" />}
            </button>
          </div>

          {needCode && (
            <>
              <label className={`${label} mt-5`} htmlFor="otp">Authenticator code</label>
              <input id="otp" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]*" maxLength={7} required autoFocus className={`${field} tracking-widest`} value={otp} onChange={(e) => setOtp(e.target.value)} />
            </>
          )}

          {error && <p role="alert" className="mt-5 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          <button className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-brand-700 px-4 py-4 text-base font-semibold text-white transition hover:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-50" disabled={busy}>
            {busy ? <Spinner className="h-4 w-4 text-white" /> : null}Sign in<ArrowRight className="h-4 w-4" />
          </button>

          <div className="mt-8 space-y-2.5 border-t border-ink-200 pt-6 text-base text-ink-500">
            <p>Forgotten your password? Ask an admin to reset it.</p>
            <p>Candidate? Open the personal link from your invitation email.</p>
            <Link href="/demo" className="inline-flex items-center gap-1.5 font-semibold text-ink-900 hover:underline"><Beaker className="h-5 w-5" />Explore the demo sandbox</Link>
          </div>
        </motion.form>
      </main>
    </div>
  );
}
