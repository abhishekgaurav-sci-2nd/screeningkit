"use client";
import clsx from "clsx";
import { ArrowRight, Camera, CheckCircle2, Clock, Code2, Laptop, ListChecks, Lock, Mic, VolumeX, Wifi } from "lucide-react";
import type { ReactNode } from "react";
import type { ConsentInfo, Session } from "@/lib/api";

/** The first screen a candidate sees: what the screening is, what to have ready, and the agreement. Two panels on a laptop, stacked on a phone. */

type Step = { icon: typeof Mic; title: string; text: string };

/** The rounds this candidate was given, in plain words. */
function steps(session: Session): Step[] {
  const by = (id: string) => session.rounds.find((r) => r.id === id);
  const mcq = by("mcq"), scenario = by("scenario"), coding = by("coding");
  const out: Step[] = [];
  if (mcq) out.push({ icon: ListChecks, title: "Knowledge questions",
    text: `${mcq.count} questions in ${mcq.minutes} minutes${mcq.theory ? `: ${mcq.mcq} multiple choice and ${mcq.theory} written` : ""}. Move between questions and change answers until you submit.` });
  if (scenario) out.push({ icon: Mic, title: "Scenario questions",
    text: `${scenario.count} questions, about ${Math.max(1, Math.round(scenario.minutes / scenario.count))} minutes each. An AI interviewer asks aloud and you answer by voice.` });
  if (coding) out.push({ icon: Code2, title: "Coding",
    text: `${coding.count} questions in ${coding.minutes} minutes. ${coding.choose_language ? "Choose your programming language on each question. " : ""}Move freely between them and mark ${coding.pick ?? coding.count} as your final answers.` });
  return out;
}

/** The dark panel on the left: the greeting, then whatever `children` says. */
function Hero({ eyebrow, title, subtitle, children }: { eyebrow: string; title: string; subtitle: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col bg-gradient-to-br from-brand-900 via-brand-800 to-brand-700 p-7 text-white sm:p-9">
      <p className="text-sm font-medium text-brand-100/80">{eyebrow}</p>
      <h1 className="mt-1 text-3xl font-extrabold tracking-tight sm:text-4xl">{title}</h1>
      <p className="mt-2 text-brand-50/90">{subtitle}</p>
      <div className="mt-7 flex flex-1 flex-col">{children}</div>
    </div>
  );
}

const firstName = (name: string) => name.split(" ")[0];

export function CandidateWelcome({ session, consentInfo, consented, onConsent, problem, saving, onStart }: {
  session: Session; consentInfo: ConsentInfo | null; consented: boolean; onConsent: (v: boolean) => void;
  problem: string | null; saving: boolean; onStart: () => void;
}) {
  const total = session.total_minutes || 60;
  const ready: { icon: typeof Mic; text: string }[] = [
    { icon: Laptop, text: "A laptop with Chrome" },
    { icon: Camera, text: session.camera_required ? "Camera and microphone" : "Microphone (camera is optional)" },
    { icon: VolumeX, text: "A quiet room, alone" },
    { icon: Wifi, text: "A steady internet connection" },
  ];
  return (
    <div className="grid overflow-hidden rounded-2xl bg-white shadow-lift lg:grid-cols-[5fr_6fr]">
      <Hero eyebrow="Technical screening" title={`Hello, ${firstName(session.candidate_name)}`}
        subtitle={<>You are interviewing for <strong className="font-semibold text-white">{session.role_title}</strong>.</>}>
        <ol className="space-y-5">
          {steps(session).map(({ icon: Icon, title, text }) => (
            <li key={title} className="flex gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white/10"><Icon className="h-[18px] w-[18px] text-brand-100" /></span>
              <div><div className="font-semibold">{title}</div><p className="text-sm text-brand-50/80">{text}</p></div>
            </li>
          ))}
        </ol>
        <div className="mt-auto pt-7">
          <p className="flex items-center gap-2 border-t border-white/15 pt-4 text-sm text-brand-50/90">
            <Clock className="h-4 w-4 shrink-0" />About {total} minutes in one sitting. Each timer is shown on screen.
          </p>
        </div>
      </Hero>

      <div className="p-7 sm:p-9">
        <h2 className="flex items-center gap-2 text-lg font-bold text-ink-900"><Lock className="h-4 w-4 text-brand-700" />Before you start</h2>
        <p className="mt-4 text-xs font-semibold uppercase tracking-wide text-ink-500">Have ready</p>
        <ul className="mt-2 grid gap-2 sm:grid-cols-2">
          {ready.map(({ icon: Icon, text }) => (
            <li key={text} className="flex items-center gap-2 rounded-lg bg-brand-50 px-3 py-2 text-sm text-brand-900"><Icon className="h-4 w-4 shrink-0 text-brand-700" />{text}</li>
          ))}
        </ul>

        <div className="mt-5 rounded-xl border border-ink-200 p-4">
          <label className="flex cursor-pointer items-start gap-3 text-sm text-ink-700">
            <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-brand-700" checked={consented} onChange={(e) => onConsent(e.target.checked)} />
            <span>{consentInfo ? consentInfo.text : (problem ?? "Loading…")}</span>
          </label>
          <p className="mt-3 text-sm">
            <a href={consentInfo?.privacy_url ?? "/privacy"} target="_blank" rel="noopener noreferrer" className="font-semibold text-brand-700 underline">Read the privacy notice</a>
            <span className="text-ink-400"> (opens in a new tab)</span>
          </p>
          {problem && consentInfo && <p role="alert" className="mt-2 text-sm text-red-600">{problem}</p>}
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-3">
          <button className="btn-primary !px-8 !py-3 text-base" disabled={!consented || !consentInfo || saving} onClick={onStart}>
            {saving ? "Saving…" : <>Start my screening<ArrowRight className="h-4 w-4" /></>}
          </button>
          <span className="text-sm text-ink-500">{!consentInfo ? "Loading the agreement…" : !consented ? "Tick the box above to agree, then you can start." : <>Next: a camera and microphone check{session.face_match ? ", then a photo of your face" : ""}.</>}</span>
        </div>
      </div>
    </div>
  );
}

/** Shown when the page was refreshed or reopened while the test was running. */
export function CandidateResume({ session, onContinue }: { session: Session; onContinue: () => void }) {
  const points: { icon: typeof Mic; title: string; text: string }[] = [
    { icon: CheckCircle2, title: "Your answers are saved", text: "Everything you submitted so far is kept." },
    { icon: Clock, title: "The timers kept running", text: "Time did not stop while the page was closed." },
    { icon: Camera, title: "A quick camera check", text: "You do not need to agree again or take your photo again." },
  ];
  return (
    <div className="grid overflow-hidden rounded-2xl bg-white shadow-lift lg:grid-cols-[5fr_6fr]">
      <Hero eyebrow="Your screening is in progress" title={`Welcome back, ${firstName(session.candidate_name)}`}
        subtitle={<>Your screening for <strong className="font-semibold text-white">{session.role_title}</strong> is waiting for you.</>}>
        <ol className="space-y-5">
          {points.map(({ icon: Icon, title, text }) => (
            <li key={title} className="flex gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white/10"><Icon className="h-[18px] w-[18px] text-brand-100" /></span>
              <div><div className="font-semibold">{title}</div><p className="text-sm text-brand-50/80">{text}</p></div>
            </li>
          ))}
        </ol>
      </Hero>
      <div className="flex flex-col justify-center p-7 sm:p-9">
        <h2 className="text-lg font-bold text-ink-900">Pick up where you left off</h2>
        <p className="mt-2 text-ink-700">You refreshed or reopened the page, and that is fine. You carry on from the question you were on. The refresh is noted for your recruiter.</p>
        <div className={clsx("mt-6")}>
          <button className="btn-primary !px-8 !py-3 text-base" onClick={onContinue}>Continue my screening<ArrowRight className="h-4 w-4" /></button>
        </div>
      </div>
    </div>
  );
}
