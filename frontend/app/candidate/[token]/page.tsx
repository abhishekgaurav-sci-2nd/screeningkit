"use client";
import clsx from "clsx";
import { AnimatePresence, motion } from "framer-motion";
import { Check, CheckCircle2, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { CameraMonitor } from "@/components/CameraMonitor";
import { CandidateResume, CandidateWelcome } from "@/components/CandidateWelcome";
import { CodingRoundPanel } from "@/components/CodingRoundPanel";
import { InterviewPanel } from "@/components/InterviewPanel";
import { McqPanel } from "@/components/McqPanel";
import { SetupCheck, SetupResult } from "@/components/SetupCheck";
import { Logo, Spinner } from "@/components/ui";
import { startSessionClock } from "@/lib/clock";
import { useIntegrityMonitor } from "@/hooks/useIntegrityMonitor";
import { api, ApiError, ConsentInfo, IntegrityOutcome, Session } from "@/lib/api";
import { formatIst } from "@/lib/time";

type LinkProblem = { title: string; text: string };
type LinkDetail = { reason?: string; slot_start?: number; opens_at?: number; closes_at?: number };

const at = (epochSeconds: number) => formatIst(epochSeconds, { weekday: "short", day: "numeric", month: "short" });

/** What to tell a candidate whose link cannot be opened. Times are in Indian Standard Time. */
function linkProblem(d: LinkDetail | undefined): LinkProblem {
  switch (d?.reason) {
    case "expired":
      return { title: "This link has expired",
        text: `${d.slot_start && d.closes_at ? `Your interview was scheduled for ${at(d.slot_start)}, and the link stopped working at ${at(d.closes_at)}. ` : ""}Please contact your recruiter to arrange a new time. They can send you a new link.` };
    case "too_early":
      return { title: "Your session has not opened yet",
        text: `${d.opens_at ? `The link opens at ${at(d.opens_at)}, 5 minutes before your scheduled time${d.slot_start ? ` of ${at(d.slot_start)}` : ""}. ` : ""}Please come back then and open this same link.` };
    case "already_used":
      return { title: "This test has already been started", text: "The test was started with this link, and it can be taken only once. If something went wrong, such as a lost connection or a power cut, please contact your recruiter. They will tell you what happens next." };
    case "invalid":
      return { title: "This link is not valid", text: "If you were sent a newer invitation, please use the link in your newest email. Otherwise please contact your recruiter." };
    default:
      return { title: "We could not open your session", text: "Something went wrong. Please try again in a moment, or contact your recruiter." };
  }
}

type Stage = "welcome" | "setup" | "mcq" | "interview" | "coding" | "done";

/** Where the server says this candidate is. Asked every time the page opens, so a refresh carries on from the right place. */
type Progress = { stage: "welcome" | "mcq" | "interview" | "coding" | "done" | "ended"; consented: boolean; ended: boolean; photo_on_file: boolean; video_parts: number; elapsed_seconds: number };

/** The steps shown in the header, from the plan this candidate was given. */
function stepsFor(session: Session | null): { stage: Stage; label: string }[] {
  const rounds = session?.rounds ?? [];
  const steps: { stage: Stage; label: string }[] = [{ stage: "welcome", label: "Welcome" }, { stage: "setup", label: "Setup" }];
  if (rounds.some((r) => r.id === "mcq")) steps.push({ stage: "mcq", label: "Knowledge questions" });
  steps.push({ stage: "interview", label: "Scenario questions" });
  steps.push({ stage: "coding", label: "Coding" }, { stage: "done", label: "Done" });
  return steps;
}

// The link is single-use and React strict mode runs effects twice in development,
// so share one in-flight redeem request per token.
const redeemRequests = new Map<string, Promise<Session>>();

function Shell({ stage, children, wide, session, cameraShown }: { stage: Stage; children: React.ReactNode; wide?: boolean; session?: Session | null; cameraShown?: boolean }) {
  const STEPS = stepsFor(session ?? null);
  const current = STEPS.findIndex((x) => x.stage === stage);
  return (
    <div className="min-h-screen bg-page">
      <header className="border-b border-brand-100/60 bg-white">
        <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3 sm:px-6">
          <Logo size={40} />
          <span className="ml-auto text-sm font-semibold text-ink-600 sm:hidden">Step {Math.max(current, 0) + 1} of {STEPS.length}</span>
          <ol className="ml-auto hidden items-center gap-2 text-sm sm:flex" aria-label="Progress">
            {STEPS.map(({ label }, i) => (
              <li key={label} className="flex items-center gap-2">
                <span className={clsx("flex h-7 w-7 items-center justify-center rounded-full text-xs font-bold transition",
                  i < current ? "bg-brand-600 text-white" : i === current ? "bg-brand-800 text-white ring-4 ring-brand-100" : "bg-ink-100 text-ink-400")}>
                  {i < current ? <Check className="h-4 w-4" /> : i + 1}
                </span>
                <span className={clsx("hidden font-semibold md:inline", i === current ? "text-ink-900" : "text-ink-400")}>{label}</span>
                {i < STEPS.length - 1 && <span className={clsx("h-0.5 w-5 rounded sm:w-8", i < current ? "bg-brand-500" : "bg-ink-200")} />}
              </li>
            ))}
          </ol>
        </div>
      </header>
      <main className={clsx("mx-auto px-4 py-8 sm:px-6", wide ? "max-w-6xl" : stage === "welcome" ? "max-w-5xl" : "max-w-3xl", cameraShown && "pb-32 sm:pb-44")}>{children}</main>
    </div>
  );
}

export default function CandidateSession() {
  const { token } = useParams<{ token: string }>();
  const [session, setSession] = useState<Session | null>(null);
  const [problem, setProblem] = useState<LinkProblem | null>(null);
  const [consented, setConsented] = useState(false);
  const [ended, setEnded] = useState(false);
  const [promptOpen, setPromptOpen] = useState(false);
  const [stage, setStage] = useState<Stage>("welcome");
  const [progress, setProgress] = useState<Progress | null>(null);
  const [progressAt, setProgressAt] = useState(0);  // when progress was received, to carry the session clock on from there
  const [resumeAt, setResumeAt] = useState<Stage | null>(null);  // the round to carry on in after the setup check, when the page was refreshed mid-test
  const [notice, setNotice] = useState<IntegrityOutcome | null>(null);
  const [camera, setCamera] = useState<SetupResult | null>(null);
  const [consentInfo, setConsentInfo] = useState<ConsentInfo | null>(null);  // the consent text, as kept on the server
  const [consentProblem, setConsentProblem] = useState<string | null>(null);
  const [savingConsent, setSavingConsent] = useState(false);
  const [result, setResult] = useState<{ visiblePassed: number; visibleTotal: number; auto: boolean } | null>(null);

  // sessionStorage covers page refreshes after the link has been used.
  useEffect(() => {
    const key = `session:${token}`;
    const cached = sessionStorage.getItem(key);
    if (cached) return setSession(JSON.parse(cached));
    let pending = redeemRequests.get(token);
    if (!pending) {
      pending = api<Session>("/candidate/redeem", { method: "POST", body: JSON.stringify({ token }) });
      redeemRequests.set(token, pending);
    }
    pending
      .then((s) => {
        sessionStorage.setItem(key, JSON.stringify(s));
        setSession(s);
      })
      .catch((err: unknown) => {
        setProblem(linkProblem(err instanceof ApiError ? (err.detail as LinkDetail) : undefined));
      });
  }, [token]);

  // The server refused something because the session has ended (for example a request that was already on its way): show the ended screen.
  useEffect(() => {
    const onEnded = () => setEnded(true);
    window.addEventListener("screenkit:session-ended", onEnded);
    return () => window.removeEventListener("screenkit:session-ended", onEnded);
  }, []);

  // Where the candidate is on the server. A refresh in the middle of the test must not start over: it asks first, then carries on.
  useEffect(() => {
    if (!session) return;
    api<Progress>(`/sessions/${session.session_id}/progress`).then((p) => {
      setProgress(p);
      setProgressAt(performance.now());
      if (p.ended || p.stage === "ended") setEnded(true);
      if (p.stage === "done") setStage("done");
    }).catch(() => setProgress({ stage: "welcome", consented: false, ended: false, photo_on_file: false, video_parts: 0, elapsed_seconds: 0 }));  // if it cannot be asked, start as a new session
  }, [session?.session_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // The consent text comes from the server (one text, one version), so what is shown is exactly what gets recorded.
  useEffect(() => {
    if (!session) return;
    api<ConsentInfo>(`/sessions/${session.session_id}/consent`).then(setConsentInfo)
      .catch(() => setConsentProblem("We could not load the text you are asked to agree to. Reload the page and try again."));
  }, [session?.session_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Tab and paste monitoring runs while the candidate answers, not during setup (permission prompts take focus).
  const answering = stage === "mcq" || stage === "interview" || stage === "coding";
  useIntegrityMonitor(session?.session_id ?? null, consented && answering && !promptOpen, setNotice, session?.tab_away_seconds);
  const integrity = notice;
  useEffect(() => {
    if (notice?.ended) setEnded(true);
  }, [notice]);

  if (problem) {
    return (
      <Shell stage="welcome">
        <div role="alert" className="card mx-auto max-w-lg p-10 text-center">
          <Logo size={64} className="mx-auto" />
          <h1 className="mt-5 text-xl font-bold">{problem.title}</h1>
          <p className="mt-2 text-ink-500">{problem.text}</p>
        </div>
      </Shell>
    );
  }
  if (!session || !progress) return <Shell stage="welcome"><div className="flex justify-center py-24"><Spinner className="h-9 w-9" /></div></Shell>;
  const running = progress.stage === "mcq" || progress.stage === "interview" || progress.stage === "coding";  // refreshed while the test was running

  // The session clock counts from the first time the candidate agreed. After a refresh it carries on from there, so event times and the
  // recording parts stay on one timeline.
  const clockElapsed = () => (progress?.consented ? progress.elapsed_seconds + (performance.now() - progressAt) / 1000 : 0);

  // Agreeing is saved on the server (which text, when) before the screening starts; if it cannot be saved the candidate is told and stays here.
  async function start() {
    if (!session || !consentInfo) return;
    setSavingConsent(true);
    setConsentProblem(null);
    try {
      await api(`/sessions/${session.session_id}/consent`, { method: "POST", body: JSON.stringify({ version: consentInfo.version }) });
      startSessionClock(clockElapsed());
      setConsented(true);
      setStage("setup");
    } catch (e) {
      const reason = e instanceof ApiError ? (e.detail as { reason?: string } | undefined)?.reason : undefined;
      setConsentProblem(reason === "consent_changed" ? "The text you are asked to agree to has changed. Reload the page and read it again."
        : "We could not save your agreement. Check your connection and try again.");
    } finally {
      setSavingConsent(false);
    }
  }

  // The test is already running: no new agreement and no new photo. The camera is checked again, then the candidate carries on in the same round.
  function resume() {
    if (!progress) return;
    startSessionClock(clockElapsed());
    setConsented(true);
    setResumeAt(progress.stage as Stage);
    setStage("setup");
  }

  return (
    <Shell stage={stage} wide={stage === "coding" || stage === "mcq"} session={session} cameraShown={Boolean(camera && answering && !ended)}>
      {integrity && !integrity.ended && stage !== "done" && (
        <motion.p role="alert" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} className="mb-5 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />{integrity.message}
        </motion.p>
      )}

      <AnimatePresence mode="wait">
        {stage === "welcome" && ended && (
          <motion.div key="ended" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="card mx-auto max-w-lg p-10 text-center">
            <Logo size={64} className="mx-auto" />
            <h1 className="mt-5 text-xl font-bold">This session has ended</h1>
            <p className="mt-2 text-ink-500">Your session was ended, so it cannot be continued. Please contact your recruiter, who will tell you what happens next.</p>
          </motion.div>
        )}

        {stage === "welcome" && !ended && running && (
          <motion.div key="resume" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            <CandidateResume session={session} onContinue={resume} />
          </motion.div>
        )}

        {stage === "welcome" && !ended && !running && (
          <motion.div key="welcome" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            <CandidateWelcome session={session} consentInfo={consentInfo} consented={consented} onConsent={setConsented}
              problem={consentProblem} saving={savingConsent} onStart={() => void start()} />
          </motion.div>
        )}

        {stage === "setup" && (
          <motion.div key="setup" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            <SetupCheck session={session} photoOnFile={progress.photo_on_file}
              onReady={(r) => { setCamera({ ...r, videoPart: progress.video_parts }); setStage(resumeAt ?? (session.rounds.some((x) => x.id === "mcq") ? "mcq" : "interview")); }} />
          </motion.div>
        )}

        {stage === "mcq" && (
          <motion.div key="mcq" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <McqPanel session={session} sessionEnded={ended} onComplete={() => setStage("interview")} />
          </motion.div>
        )}

        {stage === "interview" && (
          <motion.div key="interview" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <InterviewPanel session={session} sessionEnded={ended} onPermissionPrompt={setPromptOpen} onComplete={() => setStage("coding")} />
          </motion.div>
        )}

        {stage === "coding" && (
          <motion.div key="coding" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <CodingRoundPanel session={session} sessionEnded={ended} onSubmitted={(r) => { setResult(r); setStage("done"); }} />
          </motion.div>
        )}

        {stage === "done" && (
          <motion.div key="done" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} className="card mx-auto max-w-xl p-10 text-center">
            <motion.div initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ type: "spring", delay: 0.15 }}
              className="mx-auto flex h-20 w-20 items-center justify-center rounded-full bg-emerald-100"><CheckCircle2 className="h-11 w-11 text-emerald-600" /></motion.div>
            <h1 className="mt-6 text-2xl font-extrabold">Thank you, you are all done</h1>
            <p className="mt-3 text-ink-500">
              Your answers and code are saved{result?.auto ? " (your code was submitted automatically when time ran out)" : ""}.
              {result && ` Your code passed ${result.visiblePassed} of ${result.visibleTotal} example tests. Additional hidden tests are checked by your recruiter.`}
            </p>
            <p className="mt-3 text-ink-500">Your recruiter will share the next steps. You can close this window.</p>
            <Logo size={44} className="mx-auto mt-8 opacity-90" />
          </motion.div>
        )}
      </AnimatePresence>
      {camera && answering && !ended && (
        <CameraMonitor sessionId={session.session_id} setup={camera} onOutcome={setNotice} minAwaySeconds={session.looking_away_min_seconds} />
      )}
    </Shell>
  );
}
