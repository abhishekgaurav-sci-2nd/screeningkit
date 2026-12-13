"use client";
import { ArrowRight, Beaker, Camera, Database, LayoutDashboard, PlayCircle, RotateCcw, Settings2, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Reveal, Spinner, Toast } from "@/components/ui";
import { api, Dashboard } from "@/lib/api";

/** The front door of the demo sandbox. Everything behind it is fake and separate from the real application. */
export default function DemoHome() {
  const router = useRouter();
  const [counts, setCounts] = useState<{ candidates: number; roles: number } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const load = () => api<Dashboard>("/dashboard").then((d) => setCounts({ candidates: d.stats.candidates, roles: d.stats.roles })).catch(() => undefined);
  useEffect(() => { void load(); }, []);

  async function run(label: string, fn: () => Promise<unknown>, message: string) {
    setBusy(label);
    try { await fn(); await load(); setToast(message); } catch { setToast("That did not work. Please try again."); } finally { setBusy(null); }
  }
  async function tryCandidate() {
    setBusy("candidate");
    try { const r = await api<{ token: string }>("/sandbox/candidate", { method: "POST" }); router.push(`/demo/candidate/${r.token}`); }
    catch { setToast("Could not start the candidate demo."); setBusy(null); }
  }

  const empty = counts !== null && counts.candidates === 0;
  const cards = [
    { href: "/demo/recruiter", icon: LayoutDashboard, title: "Recruiter dashboard", text: "Pipeline, candidates, scorecards, flags and decisions." },
    { href: "/demo/recruiter/roles", icon: Sparkles, title: "Roles and invitations", text: "Create or edit a role, then invite a candidate and open their link." },
    { href: "/demo/admin", icon: Settings2, title: "Admin settings", text: "Platform defaults and open decisions." },
    { href: "/demo/camera-test", icon: Camera, title: "Camera test", text: "Try the camera and looking-away checks on yourself." },
  ];

  return (
    <div className="space-y-8">
      <Reveal>
        <div className="rounded-2xl bg-gradient-to-br from-amber-100 to-amber-50 p-8">
          <div className="flex items-center gap-3 text-amber-800"><Beaker className="h-6 w-6" /><span className="text-sm font-bold uppercase tracking-wide">Demo sandbox</span></div>
          <h1 className="mt-3 text-3xl font-extrabold text-ink-900">Try Candidate screening with sample data</h1>
          <p className="mt-2 max-w-2xl text-ink-600">Nothing here is real. The sandbox has its own database and recordings, nothing you do in it can reach production data, and it is wiped whenever the server restarts. Anyone with this link can use it.</p>
          <div className="mt-6 flex flex-wrap gap-3">
            <button className="btn-primary" onClick={tryCandidate} disabled={busy !== null}>{busy === "candidate" ? <Spinner className="h-4 w-4 text-white" /> : <PlayCircle className="h-4 w-4" />}Try the candidate experience</button>
            <button className="btn-secondary" disabled={busy !== null} onClick={() => run("seed", () => api("/sandbox/seed", { method: "POST" }), "Sample data loaded")}>{busy === "seed" ? <Spinner className="h-4 w-4" /> : <Database className="h-4 w-4" />}Load sample data</button>
            <button className="btn-ghost" disabled={busy !== null || empty} onClick={() => run("reset", () => api("/sandbox/reset", { method: "POST" }), "Sandbox cleared")}><RotateCcw className="h-4 w-4" />Clear the sandbox</button>
          </div>
          <p className="mt-4 text-sm text-ink-500">{counts === null ? "Checking the sandbox…" : empty ? "The sandbox is empty. Load sample data to see every dashboard state." : `${counts.candidates} sample candidates in ${counts.roles} roles.`}</p>
        </div>
      </Reveal>
      <section className="grid gap-5 md:grid-cols-2">
        {cards.map(({ href, icon: Icon, title, text }, i) => (
          <Reveal key={href} delay={i * 0.06}>
            <Link href={href} className="card group flex h-full items-start gap-4 p-6 transition hover:-translate-y-1 hover:border-brand-300 hover:shadow-lift">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600"><Icon className="h-5 w-5" /></span>
              <span className="flex-1"><span className="block text-base font-bold">{title}</span><span className="mt-1 block text-sm text-ink-500">{text}</span></span>
              <ArrowRight className="mt-1 h-5 w-5 text-ink-300 transition group-hover:translate-x-1 group-hover:text-brand-600" />
            </Link>
          </Reveal>
        ))}
      </section>
      <Toast message={toast} onDone={() => setToast(null)} />
    </div>
  );
}
