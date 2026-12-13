"use client";
import clsx from "clsx";
import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, Mic, MicOff, Quote, Sparkles } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, apiBase, InterviewState, Session } from "@/lib/api";
import { usePasteGuard } from "@/lib/pasteGuard";
import { speakQuestion, speechRecognitionSupported, startRecognition, stopSpeaking, Recognizer } from "@/lib/speech";
import { afterAck, LiveListener, listenUrl, MIC_DELAY_MS, playAck, playClip, preloadClips, speakSentences, stopPipelineSpeech } from "@/lib/voicePipeline";
import { AnswerWindowTimer } from "./AnswerWindowTimer";
import { Modal, Spinner } from "./ui";

type Props = {
  session: Session;
  sessionEnded: boolean;
  /** Called with true while a browser permission prompt is open, so its focus change is not counted as leaving the window. */
  onPermissionPrompt?: (open: boolean) => void;
  /** Called once when all spoken questions are answered. */
  onComplete?: () => void;
};

/**
 * Spoken question loop (F22 to F26): the AI asks aloud with live captions and the candidate answers inside a timed
 * window. The microphone is switched on when the interview starts and stays on until it ends. Only what is said
 * inside the answer window is recorded and transcribed, and the transcript is saved once.
 * The server owns the clock and the sequence. This component only presents and records.
 *
 * With the open-source voice pipeline (iv.voice_pipeline === "open"), the server's Kokoro voice reads the question
 * sentence by sentence, the microphone opens 0.3 s later, and the answer streams to the server (Silero VAD +
 * faster-whisper), which shows live captions and ends the answer by itself. Any failure falls back to the browser's
 * voice and speech recognition, so the interview always continues.
 */
const GET_READY_SECONDS = 5;  // pause between the end of the question and the start of the answer window

export function InterviewPanel({ session, sessionEnded, onPermissionPrompt, onComplete }: Props) {
  const guard = usePasteGuard();  // the typed fallback takes only text copied from this page
  const base = `/sessions/${session.session_id}/interview`;
  const [iv, setIv] = useState<InterviewState | null>(null);
  const [mic, setMic] = useState<"closed" | "open">("closed"); // is the microphone switched on
  const [recording, setRecording] = useState(false); // is an answer being captured right now
  const [micAvailable, setMicAvailable] = useState(true);
  const [countdown, setCountdown] = useState<number | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmFinish, setConfirmFinish] = useState(false);  // asking the candidate to confirm before an early finish
  const [speaking, setSpeaking] = useState(false);
  const [spokenIndex, setSpokenIndex] = useState<number | null>(null);  // the question that has been read aloud (or could not be)
  const speakToken = useRef(0);
  const startedFor = useRef<number | null>(null);  // the question whose countdown has already begun
  const mounted = useRef(true);

  const stream = useRef<MediaStream | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const recognizer = useRef<Recognizer | null>(null);
  const listener = useRef<LiveListener | null>(null);
  const [liveText, setLiveText] = useState("");          // live captions of the answer (open pipeline)
  const [pipelineListening, setPipelineListening] = useState(false);
  const finishRef = useRef<() => Promise<void>>(async () => undefined);
  const finishing = useRef(false);
  const resumedFor = useRef<number | null>(null);  // the answer window this page picked up after a refresh
  const typedRef = useRef("");
  typedRef.current = typed;

  const turnIndex = iv?.turn?.index ?? null;
  const interviewDone = iv?.phase === "done";
  const openPipeline = iv?.voice_pipeline === "open";

  useEffect(() => {
    if (!interviewDone) return;
    let live = true;
    // After the last answer, let the closing "Thanks." be heard in full (and a short pause) before the screen moves on to the coding step.
    void afterAck(500).then(() => { if (live) onComplete?.(); });
    return () => { live = false; };
  }, [interviewDone]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    api<InterviewState>(`${base}/start`, { method: "POST" }).then(setIv).catch((e) => setError(String(e)));
    void openMic();
    return () => { stopSpeaking(); stopPipelineSpeech(); listener.current?.stop(); releaseMic(); };
  }, [base]); // eslint-disable-line react-hooks/exhaustive-deps

  // Open pipeline: fetch the acknowledgement clips once, so one plays the instant each answer ends.
  useEffect(() => { if (openPipeline) void preloadClips(`${apiBase()}${base}`); }, [openPipeline, base]);

  // Keep the microphone on for the whole interview. If the browser ends the stream, ask for it again.
  useEffect(() => {
    if (mic !== "open" || !stream.current) return;
    const track = stream.current.getAudioTracks()[0];
    if (!track) return;
    const lost = () => { stream.current = null; setMic("closed"); setRecording(false); };
    track.addEventListener("ended", lost);
    return () => track.removeEventListener("ended", lost);
  }, [mic]);

  // Read each new question aloud. Captions are always on, so speech is a bonus, never the only channel.
  useEffect(() => {
    if (iv?.phase === "asking" && iv.turn) {
      const token = ++speakToken.current;  // only the latest reading counts (development runs effects twice)
      const index = iv.turn.index;
      setSpeaking(true);
      const text = iv.turn.text;
      const fallback = () => speakQuestion(text, iv.voice ? `${apiBase()}${base}/voice/${index}` : null);
      const reading = iv.voice_pipeline === "open"
        ? speakSentences(`${apiBase()}${base}`, index).then((ok) => (ok || token !== speakToken.current ? undefined : fallback()))
        : fallback();
      void reading.finally(() => {
        if (token !== speakToken.current) return;
        setSpeaking(false);
        setSpokenIndex(index);
      });
    }
  }, [iv?.phase, iv?.turn?.index]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  // Adaptive mode: the answer is saved and the AI is writing the next question. If the first try failed, ask again every few seconds.
  const [waits, setWaits] = useState(0);
  useEffect(() => {
    if (iv?.phase !== "preparing" || waits >= 8) return;
    const timer = setTimeout(async () => {
      try { setIv(await api<InterviewState>(`${base}/next`, { method: "POST" })); } catch { /* the next try will do */ }
      if (mounted.current) setWaits((n) => n + 1);
    }, waits === 0 ? 1500 : 4000);
    return () => clearTimeout(timer);
  }, [iv?.phase, waits]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (iv?.phase !== "preparing") setWaits(0); }, [iv?.phase]);

  // No "ready" button: once the question has been read, a short countdown runs and the answer window opens by itself.
  useEffect(() => {
    if (iv?.phase === "asking" && turnIndex !== null && spokenIndex === turnIndex && startedFor.current !== turnIndex && !iv.session_ended && !sessionEnded) {
      startedFor.current = turnIndex;
      void beginAnswer();
    }
  }, [iv?.phase, turnIndex, spokenIndex]); // eslint-disable-line react-hooks/exhaustive-deps

  // The page was refreshed or reopened while an answer window was already open (this page did not open it). Start capturing again for the
  // time that is left. The words said before the refresh are kept by the server, and are joined to what is said now.
  useEffect(() => {
    if (iv?.phase !== "answering" || !iv.window || turnIndex === null) return;
    if (startedFor.current === turnIndex || resumedFor.current === turnIndex) return;
    if (recorder.current || listener.current || recognizer.current) return;
    resumedFor.current = turnIndex;
    void (async () => {
      const available = await openMic();
      if (available && mounted.current && stream.current) await startCapture(turnIndex);
    })();
  }, [iv?.phase, turnIndex]); // eslint-disable-line react-hooks/exhaustive-deps

  // The window ran out while this page was not there to send the answer (a refresh): save it now. The server keeps the words it heard.
  useEffect(() => {
    if (iv?.phase === "awaiting_answer" && turnIndex !== null && !finishing.current) void finishRef.current();
  }, [iv?.phase, turnIndex]);

  const releaseMic = useCallback(() => {
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    setMic("closed");
    setRecording(false);
  }, []);

  /** Switch the microphone on (once per interview). Returns whether it is on. */
  const opening = useRef<Promise<boolean> | null>(null);
  function openMic(): Promise<boolean> {
    if (stream.current?.active) return Promise.resolve(true);
    if (opening.current) return opening.current;  // one request at a time (development runs effects twice)
    onPermissionPrompt?.(true);
    opening.current = navigator.mediaDevices.getUserMedia({ audio: true })
      .then((s) => { stream.current = s; setMic("open"); setMicAvailable(true); return true; })
      .catch(() => { setMicAvailable(false); return false; })
      .finally(() => {
        opening.current = null;
        // Focus can return a moment after the prompt closes, so keep counting paused briefly.
        setTimeout(() => onPermissionPrompt?.(false), 1500);
      });
    return opening.current;
  }

  const finish = useCallback(async () => {
    if (finishing.current || turnIndex === null) return;
    finishing.current = true;
    setConfirmFinish(false);  // the answer is being saved (by the candidate or because time ran out)
    setSaving(true);
    try {
      // Stop capture first: nothing said after this point is recorded (no grace period).
      let heard = recognizer.current?.stop() ?? "";
      recognizer.current = null;
      const live = listener.current;
      listener.current = null;
      if (live) {
        heard = live.isEnded ? live.transcript : await live.finish();  // the server also keeps these words
        setPipelineListening(false);
        void playAck();  // "Okay." / "Got it." straight away, while the answer is saved
      }
      const rec = recorder.current;
      let blob: Blob | null = null;
      if (rec && rec.state !== "inactive") {
        blob = await new Promise<Blob>((resolve) => {
          rec.onstop = () => resolve(new Blob(chunks.current, { type: rec.mimeType || "audio/webm" }));
          rec.stop();
        });
      }
      recorder.current = null;
      setRecording(false);  // the microphone itself stays on

      if (blob && blob.size > 0) {
        await fetch(`${apiBase()}${base}/audio/${turnIndex}`, { method: "PUT", body: blob, headers: { "X-Requested-With": "screenkit" } }).catch(() => undefined);
      }
      const transcript = heard || typedRef.current;
      const source = heard || !typedRef.current ? "speech" : "typed";  // nothing typed: the server's own words (what it heard) are used
      setIv(await api<InterviewState>(`${base}/answer`, { method: "POST", body: JSON.stringify({ transcript, source }) }));
      setTyped("");
      setLiveText("");
    } catch (e) {
      setError(String(e));
    } finally {
      finishing.current = false;
      setSaving(false);
    }
  }, [base, turnIndex]);
  finishRef.current = finish;

  /** Start recording and listening for the answer window that is open now. Used when the window opens, and again when the page is opened
   *  inside a window that is already running (a refresh): without it the screen would say it is listening while nothing is captured. */
  async function startCapture(index: number | null) {
    if (!stream.current) return;
    chunks.current = [];
    const r = new MediaRecorder(stream.current);
    r.ondataavailable = (e) => e.data.size > 0 && chunks.current.push(e.data);
    r.start(1000);
    recorder.current = r;
    setRecording(true);
    let streaming = false;
    if (openPipeline && index !== null) {
      const l = new LiveListener();
      streaming = await l.start(stream.current, listenUrl(`${apiBase()}${base}`, index), {
        onPartial: (text) => mounted.current && setLiveText(text),
        onStillListening: () => void playClip("still_listening"),
        onEnded: () => void finishRef.current(),  // the server decided the answer is over
        onLost: () => {  // the connection dropped mid-answer: keep listening with the browser's own recognition, do not submit
          listener.current = null;
          setPipelineListening(false);
          if (mounted.current && stream.current && !recognizer.current) recognizer.current = startRecognition();
        },
      });
      if (streaming) { listener.current = l; setPipelineListening(true); }
    }
    if (!streaming) recognizer.current = startRecognition();  // fallback: the browser's own speech recognition
  }

  async function beginAnswer() {
    setError(null);
    const available = await openMic();
    for (let n = GET_READY_SECONDS; n >= 1; n--) {  // the same 5 second countdown in every mode, then the answer window opens
      if (!mounted.current) return;
      setCountdown(n);
      await new Promise((r) => setTimeout(r, 1000));
    }
    setCountdown(null);
    if (openPipeline) await new Promise((r) => setTimeout(r, MIC_DELAY_MS));  // a moment for the room echo to die down before listening
    if (!mounted.current) return;
    try {
      const next = await api<InterviewState>(`${base}/window`, { method: "POST" });
      setIv(next);
      if (available && stream.current) await startCapture(turnIndex);
    } catch (e) {
      setError(String(e));
    }
  }

  if (error) return <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-700">{error}</p>;
  if (!iv) return <div className="flex justify-center py-16"><Spinner className="h-8 w-8" /></div>;
  if (sessionEnded || iv.session_ended) {
    return (
      <div role="alert" className="card p-8 text-center">
        <h2 className="text-xl font-bold">This session has ended</h2>
        <p className="mt-2 text-ink-500">A reviewer will look at it and your recruiter will be in touch. You do not need to do anything else.</p>
      </div>
    );
  }
  if (iv.phase === "done") {
    if (stream.current) releaseMic();
    return <div className="card flex flex-col items-center gap-3 p-10 text-center"><CheckCircle2 className="h-10 w-10 text-emerald-500" /><h2 className="text-xl font-bold">Scenario answers saved</h2><p className="text-ink-500">Moving on to the coding step…</p></div>;
  }

  if (iv.phase === "preparing" || !iv.turn) {
    return (
      <div className="card flex flex-col items-center gap-3 p-10 text-center">
        <Spinner className="h-8 w-8" />
        <h2 className="text-xl font-bold">Preparing your next question</h2>
        <p className="max-w-md text-ink-500">Your answer is saved. The interviewer is writing the next question from what you said, which takes a few seconds.</p>
        {waits >= 8 && <button className="btn-primary" onClick={() => setWaits(0)}>Try again</button>}
      </div>
    );
  }
  const turn = iv.turn;
  const answering = iv.phase === "answering" && iv.window !== null;
  const recognitionOk = micAvailable && (pipelineListening || speechRecognitionSupported());

  return (
    <section className="space-y-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2" aria-label={`Question ${iv.question_number} of ${iv.total_questions}`}>
          {Array.from({ length: iv.total_questions }, (_, i) => (
            <span key={i} className={clsx("h-2 rounded-full transition-all", i + 1 < iv.question_number ? "w-6 bg-emerald-500" : i + 1 === iv.question_number ? "w-10 bg-brand-500" : "w-6 bg-ink-200")} />
          ))}
        </div>
        <span className="text-sm font-semibold text-ink-500">Question {iv.question_number} of {iv.total_questions}</span>
      </div>

      <AnimatePresence mode="wait">
        <motion.div key={turn.index} initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -16 }} className="card overflow-hidden">
          <div className="flex items-center gap-3 border-b border-ink-100 bg-gradient-to-r from-brand-50 to-white px-6 py-4">
            <div className="relative flex h-11 w-11 items-center justify-center rounded-full bg-brand-600 text-white">
              {speaking && <span className="absolute inset-0 animate-pulseRing rounded-full bg-brand-400" />}
              <Sparkles className="relative h-5 w-5" />
            </div>
            <div className="flex-1"><div className="font-bold">AI interviewer</div>
              <div className="text-xs text-ink-500">{speaking ? "Speaking…" : countdown !== null ? "Get ready…" : answering ? "Listening" : "Starting"}</div></div>
            {speaking && <div className="flex h-6 items-end gap-0.5" aria-hidden="true">{[0, 1, 2, 3].map((i) => <span key={i} className="w-1 animate-bounce rounded bg-brand-500" style={{ height: 8 + ((i * 7) % 14), animationDelay: `${i * 0.12}s` }} />)}</div>}
          </div>
          <blockquote aria-live="polite" className="relative px-6 py-7">
            <Quote className="absolute left-5 top-5 h-6 w-6 text-brand-100" />
            <p className="pl-6 text-xl font-medium leading-relaxed text-ink-900">{turn.text}</p>
            <p className="mt-3 pl-6 text-xs uppercase tracking-wide text-ink-400">Live captions</p>
            {pipelineListening && liveText && <p className="mt-4 border-t border-ink-100 pl-6 pt-4 text-base text-ink-600" aria-live="polite"><span className="font-semibold text-ink-500">You: </span>{liveText}</p>}
          </blockquote>
        </motion.div>
      </AnimatePresence>

      <div className="card flex flex-wrap items-center justify-between gap-6 p-6">
        <div className="flex items-center gap-4">
          <div className="relative">
            {recording && <span className="absolute inset-0 animate-pulseRing rounded-full bg-red-400" />}
            <div className={clsx("relative flex h-14 w-14 items-center justify-center rounded-full text-white transition", recording ? "bg-red-500" : mic === "open" ? "bg-emerald-500" : "bg-ink-300")}>
              {mic === "open" ? <Mic className="h-6 w-6" /> : <MicOff className="h-6 w-6" />}
            </div>
          </div>
          <div aria-live="polite"><div className="font-bold">Microphone: {mic === "open" ? "on" : "off"}</div>
            <div className="text-sm text-ink-500">{recording ? (pipelineListening ? "Listening. Take the time you need. Press Finish early when you are done, or your answer is submitted when the time runs out." : "Recording your answer. Speak now.") : mic === "open" ? (openPipeline ? "The microphone stays on during the interview. After each question there is a short countdown, then the timer starts and your answer is recorded. Press Finish early when you are done." : "The microphone stays on during the interview. After each question there is a short countdown, then the timer starts and your answer is recorded.") : micAvailable ? "Allow the microphone when your browser asks." : "The browser blocked the microphone. Allow it in the address bar (lock icon), then press Turn on microphone."}</div></div>
        </div>

        {mic === "closed" && iv.phase === "asking" && countdown === null && (
          <button className="btn-secondary" onClick={() => void openMic()}><Mic className="h-4 w-4" /> Turn on microphone</button>
        )}
        {iv.phase === "asking" && countdown === null && !speaking && <span className="flex items-center gap-2 text-sm text-ink-500"><Spinner className="h-4 w-4" /> Getting ready…</span>}
        {countdown !== null && <span className="text-sm font-semibold text-ink-600">Your answer window opens in {countdown}…</span>}
        <AnimatePresence>
          {countdown !== null && (
            <motion.div key={countdown} initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 1.6, opacity: 0 }}
              className="flex h-20 w-20 items-center justify-center rounded-full bg-brand-600 text-4xl font-extrabold text-white" aria-live="assertive">{countdown}</motion.div>
          )}
        </AnimatePresence>
        {answering && iv.window && (
          <AnswerWindowTimer key={turn.index} deadline={iv.window.deadline} serverTime={iv.window.server_time}
            duration={iv.window.duration} warningSeconds={session.warning_seconds} onClosed={finish} size={140} />
        )}
        {iv.phase === "awaiting_answer" && <span className="flex items-center gap-2 text-ink-500"><Spinner className="h-4 w-4" /> Saving your answer…</span>}
      </div>

      {answering && (
        <div className="space-y-3">
          {!recognitionOk && (
            <div className="card p-5">
              <label className="label" htmlFor="typed">Speech recognition is not available here, so type your answer</label>
              <textarea id="typed" className="input" rows={5} value={typed} onChange={(e) => setTyped(e.target.value)} onPaste={guard.onPaste} onDrop={guard.onDrop} placeholder="Type your answer…" />
              {guard.notice && <p role="alert" className="mt-2 rounded-lg border border-amber-300 bg-amber-100 px-3 py-2 text-xs font-semibold text-amber-900">{guard.notice}</p>}
              <p className="mt-1 text-xs text-ink-400">Fallback for testing and accessibility.</p>
            </div>
          )}
          <div className="flex justify-end"><button className="btn-secondary" onClick={() => setConfirmFinish(true)} disabled={saving}>Finish early</button></div>
        </div>
      )}
      <Modal open={confirmFinish} onClose={() => setConfirmFinish(false)} title="Submit this answer now?">
        <p className="text-sm text-ink-500">Your answer is submitted as it is. You cannot add anything or change it afterwards, and you cannot come back to this question.</p>
        <div className="mt-5 flex justify-end gap-2">
          <button className="btn-ghost" onClick={() => setConfirmFinish(false)}>Keep answering</button>
          <button className="btn-primary" onClick={() => void finish()} disabled={saving}>Submit answer</button>
        </div>
      </Modal>
    </section>
  );
}
