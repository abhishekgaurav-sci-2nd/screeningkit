"use client";
import clsx from "clsx";
import { AudioLines, Mic, Square, Users, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge, Reveal } from "@/components/ui";
import { api, apiBase } from "@/lib/api";
import { LiveListener } from "@/lib/voicePipeline";

// Voice test (staff): try the open-source interviewer voice (Kokoro), live listening (Silero VAD + faster-whisper, with
// the same end-of-answer rules as a screening) and the second-voice check (pyannote) on yourself. Nothing is stored.

type Status = { speech: boolean; listen: boolean; speakers: boolean };
type Sentence = { text: string; pause_after_s: number; speed: number };

const HEADERS = { "Content-Type": "application/json", "X-Requested-With": "screenkit" };
const SAMPLE = "Thanks for joining today. Tell me about a project you are proud of. What was the hardest part, and how did you solve it?";
const CLIPS: [string, string][] = [["okay", "Okay."], ["got_it", "Got it."], ["thanks", "Thanks."], ["alright", "Alright."],
  ["okay_thank_you", "Okay, thank you."], ["still_listening", "Take your time. I'm still listening."]];
const END_REASON: Record<string, string> = {
  silence: "you stopped speaking (2 s of silence)", quick: "a complete answer and a short pause (about 1 s)",
  unfinished: "a long pause after an unfinished sentence (3.5 s)", think: "only \"um\" so far, then silence (6 s)",
  no_response: "nothing was said (no response)", max_time: "the time limit was reached", finished: "you pressed Finish",
  closed: "The connection closed", disconnected: "The connection closed", error: "Listening failed",
};

function playBlob(blob: Blob): Promise<void> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(blob);
    const a = new Audio(url);
    const done = () => { URL.revokeObjectURL(url); resolve(); };
    a.onended = done; a.onerror = done;
    a.play().catch(done);
  });
}

function Off({ what, how }: { what: string; how: string }) {
  return <p className="text-sm text-amber-700">{what} is switched off on this server. {how}</p>;
}

/** Type a question and hear it in the interviewer's voice, sentence by sentence, with the same pauses as a screening. */
function VoiceCard({ on }: { on: boolean }) {
  const [text, setText] = useState(SAMPLE);
  const [plan, setPlan] = useState<Sentence[]>([]);
  const [now, setNow] = useState<number | null>(null);
  const [first, setFirst] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function sentence(i: number): Promise<Blob | null> {
    const res = await fetch(`${apiBase()}/voice-test/speech/${i}`, { method: "POST", headers: HEADERS, body: JSON.stringify({ text }) });
    return res.ok ? res.blob() : null;
  }

  async function speak() {
    setBusy(true); setError(null); setFirst(null); setNow(null);
    const t0 = performance.now();
    try {
      const p = (await api<{ sentences: Sentence[] }>("/voice-test/speech", { method: "POST", body: JSON.stringify({ text }) })).sentences;
      setPlan(p);
      let next = sentence(0);
      for (let i = 0; i < p.length; i++) {
        const blob = await next;
        if (!blob) throw new Error("no audio");
        if (i === 0) setFirst((performance.now() - t0) / 1000);
        next = i + 1 < p.length ? sentence(i + 1) : Promise.resolve(null);  // made while this one plays
        setNow(i);
        await playBlob(blob);
      }
    } catch {
      setError("The voice failed. Is the AI service running with the voice installed?");
    } finally {
      setBusy(false); setNow(null);
    }
  }

  async function clip(name: string) {
    const res = await fetch(`${apiBase()}/voice-test/clip/${name}`, { headers: HEADERS });
    if (res.ok) await playBlob(await res.blob());
  }

  return (
    <div className="card space-y-4 p-5">
      <h2 className="flex items-center gap-2 font-bold"><Volume2 className="h-4 w-4 text-brand-600" />Interviewer voice</h2>
      {!on ? <Off what="The open-source voice" how="Start the backend with VOICE_PIPELINE=open and the AI service with Kokoro installed." /> : (<>
        <p className="text-sm text-ink-500">Type a question and hear it as a candidate would: Kokoro, one sentence at a time, with the pauses and small speed changes of a screening.</p>
        <textarea className="input min-h-24 w-full" maxLength={600} value={text} onChange={(e) => setText(e.target.value)} />
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn-primary" disabled={busy || !text.trim()} onClick={speak}><Volume2 className="h-4 w-4" /> {busy ? "Speaking…" : "Speak"}</button>
          {first !== null && <span className="text-sm text-ink-500">First sound after {first.toFixed(1)} s</span>}
        </div>
        {error && <p className="text-sm text-red-600">{error}</p>}
        {plan.length > 0 && (
          <ol className="space-y-1 text-sm">{plan.map((s, i) => (
            <li key={i} className={clsx("rounded-lg px-3 py-2", now === i ? "bg-brand-50 font-semibold text-brand-800" : "bg-ink-50 text-ink-700")}>
              {s.text} <span className="text-xs font-normal text-ink-400">· pause {s.pause_after_s.toFixed(2)} s · speed {s.speed.toFixed(2)}</span>
            </li>))}</ol>
        )}
        <div>
          <h3 className="text-sm font-bold">Short clips</h3>
          <div className="mt-2 flex flex-wrap gap-2">{CLIPS.map(([name, label]) => (
            <button key={name} className="btn-secondary !px-3 !py-1 text-xs" onClick={() => void clip(name)}>{label}</button>))}</div>
          <p className="mt-1 text-xs text-ink-400">An acknowledgement plays after each answer; &quot;I&apos;m still listening&quot; plays after 20 s of silence.</p>
        </div>
      </>)}
    </div>
  );
}

/** Speak an answer: live captions from Whisper and the end-of-answer decision, exactly as in a screening. */
function ListenCard({ on }: { on: boolean }) {
  const [state, setState] = useState<"idle" | "listening" | "done" | "failed">("idle");
  const [caption, setCaption] = useState("");
  const [log, setLog] = useState<string[]>([]);
  const [limit, setLimit] = useState(60);
  const [level, setLevel] = useState(0);
  const listener = useRef<LiveListener | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const t0 = useRef(0);
  const meter = useRef<{ ctx: AudioContext; raf: number } | null>(null);
  const alive = useRef(true);       // false once the page is left: whatever is still starting must shut itself down
  const startId = useRef(0);        // a second click must not overlap the first start

  const stamp = () => `${((performance.now() - t0.current) / 1000).toFixed(1)} s`;
  const add = (line: string) => setLog((l) => [...l, `${stamp()}: ${line}`]);

  function stopMic() {
    if (meter.current) { cancelAnimationFrame(meter.current.raf); void meter.current.ctx.close().catch(() => undefined); meter.current = null; }
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    setLevel(0);
  }
  useEffect(() => {
    const flags = { alive, startId };  // the refs themselves: the cleanup must see their latest values, not a copy taken now
    flags.alive.current = true;  // React's strict mode (development) mounts, cleans up and mounts again: the flag must come back on
    return () => { flags.alive.current = false; flags.startId.current++; listener.current?.stop(); stopMic(); };
  }, []);

  async function start() {
    const id = ++startId.current;
    const stale = () => !alive.current || id !== startId.current;
    setCaption(""); setLog([]); setState("listening");
    let got: MediaStream;
    try {
      got = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch {
      if (!stale()) { setState("failed"); setLog(["The microphone is blocked. Allow it in the address bar and try again."]); }
      return;
    }
    if (stale()) { got.getTracks().forEach((t) => t.stop()); return; }  // left the page while the permission prompt was open
    stream.current = got;
    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    ctx.createMediaStreamSource(stream.current).connect(analyser);
    const buf = new Uint8Array(analyser.fftSize);
    const tick = () => {
      analyser.getByteTimeDomainData(buf);
      let peak = 0;
      for (const v of buf) peak = Math.max(peak, Math.abs(v - 128) / 128);
      setLevel(peak);
      if (meter.current) meter.current.raf = requestAnimationFrame(tick);
    };
    meter.current = { ctx, raf: requestAnimationFrame(tick) };

    t0.current = performance.now();
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    const l = new LiveListener();
    listener.current = l;
    const ok = await l.start(stream.current, `${scheme}://${window.location.host}${apiBase()}/voice-test/listen?max_seconds=${limit}`, {
      onPartial: (t) => setCaption(t),
      onStillListening: () => {
        add("Nothing heard for a while: \"Take your time. I'm still listening.\"");
        void fetch(`${apiBase()}/voice-test/clip/still_listening`, { headers: HEADERS }).then((r) => (r.ok ? r.blob() : null)).then((b) => b && playBlob(b));
      },
      onEnded: (reason, transcript) => {
        add(`Answer ended: ${END_REASON[reason] ?? reason}`);
        setCaption(transcript);
        setState("done");
        stopMic();
      },
    });
    if (stale()) { l.stop(); stopMic(); return; }  // left the page while the connection was being set up
    if (!ok) { stopMic(); setState("failed"); setLog(["Could not start listening. Is the AI service running with faster-whisper and Silero installed?"]); return; }
    add("Listening. Start speaking.");
  }

  async function finish() {
    await listener.current?.finish();
  }

  return (
    <div className="card space-y-4 p-5">
      <h2 className="flex items-center gap-2 font-bold"><Mic className="h-4 w-4 text-brand-600" />Live listening</h2>
      {!on ? <Off what="Live listening" how="Start the backend with VOICE_PIPELINE=open and the AI service with faster-whisper and Silero installed." /> : (<>
        <p className="text-sm text-ink-500">Answer out loud as a candidate would. Your words appear as you speak. The answer ends when you press Finish or the time runs out, as in a screening.</p>
        <div className="flex flex-wrap items-center gap-3">
          {state === "listening"
            ? <button className="btn-secondary" onClick={finish}><Square className="h-4 w-4" /> Finish</button>
            : <button className="btn-primary" onClick={start}><Mic className="h-4 w-4" /> {state === "idle" ? "Start answering" : "Answer again"}</button>}
          <label className="flex items-center gap-2 text-sm text-ink-500">Longest answer
            <select className="input !w-auto !py-1" value={limit} disabled={state === "listening"} onChange={(e) => setLimit(Number(e.target.value))}>
              {[30, 60, 120].map((s) => <option key={s} value={s}>{s} s</option>)}
            </select>
          </label>
          {state === "listening" && <span className="h-2 w-32 overflow-hidden rounded bg-ink-100"><span className="block h-full bg-brand-500 transition-all" style={{ width: `${Math.min(100, level * 150)}%` }} /></span>}
        </div>
        <div className={clsx("min-h-20 rounded-lg px-4 py-3 text-sm", caption ? "bg-ink-50 text-ink-800" : "bg-ink-50 text-ink-400")}>
          {caption || (state === "listening" ? "Listening…" : "Your words will appear here.")}
        </div>
        {log.length > 0 && <ul className="space-y-1 text-sm">{log.map((l, i) => <li key={i}><Badge tone={l.includes("ended") ? "neutral" : l.includes("still listening") ? "amber" : "neutral"}>{l}</Badge></li>)}</ul>}
        <p className="text-xs text-ink-400">Silence does not end the answer. It ends when you press Finish, or when the longest-answer time runs out, as in a screening. Your words appear as you speak, and nothing said for 20 s plays the &quot;still listening&quot; clip. (The AI service can be told to end answers by silence with LISTEN_AUTO_END=true.)</p>
      </>)}
    </div>
  );
}

/** Record a few seconds and count the voices, as the screening does after each answer. */
function SpeakersCard({ on }: { on: boolean }) {
  const [state, setState] = useState<"idle" | "recording" | "checking" | "done" | "failed">("idle");
  const [result, setResult] = useState<{ speakers: number; seconds: number; talk_seconds?: number[]; min_seconds?: number } | null>(null);
  const [secs, setSecs] = useState(0);
  const [echo, setEcho] = useState(true);
  const rec = useRef<MediaRecorder | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => () => { if (timer.current) clearInterval(timer.current); rec.current?.stream.getTracks().forEach((t) => t.stop()); }, []);

  async function record() {
    setResult(null);
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: echo, noiseSuppression: echo, autoGainControl: true } });
    } catch { setState("failed"); return; }
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t));
    let r: MediaRecorder;
    try {
      r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    } catch {  // no MediaRecorder, or a type it cannot do: do not leave the microphone on
      stream.getTracks().forEach((t) => t.stop());
      setState("failed");
      return;
    }
    const chunks: Blob[] = [];
    r.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    r.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      if (timer.current) clearInterval(timer.current);
      setState("checking");
      try {
        const res = await fetch(`${apiBase()}/voice-test/speakers`, { method: "POST", headers: { "X-Requested-With": "screenkit" }, body: new Blob(chunks, { type: r.mimeType }) });
        if (!res.ok) throw new Error();
        setResult(await res.json()); setState("done");
      } catch { setState("failed"); }
    };
    rec.current = r;
    r.start();
    setSecs(0); setState("recording");
    timer.current = setInterval(() => setSecs((s) => { if (s + 1 >= 30) r.state === "recording" && r.stop(); return s + 1; }), 1000);
  }

  return (
    <div className="card space-y-4 p-5">
      <h2 className="flex items-center gap-2 font-bold"><Users className="h-4 w-4 text-brand-600" />Second voice</h2>
      {!on ? <Off what="The second-voice check" how="Start the backend and the AI service with SECOND_SPEAKER_ENABLED=true (and HF_TOKEN for the AI service)." /> : (<>
        <p className="text-sm text-ink-500">Record 10 to 30 seconds. Speak alone, then try again with someone else talking too (or a video with speech). A voice counts once it talks for 1.5 s in total.</p>
        <div className="flex flex-wrap items-center gap-3">
          {state === "recording"
            ? <button className="btn-secondary" onClick={() => rec.current?.stop()}><Square className="h-4 w-4" /> Stop and check ({secs} s)</button>
            : <button className="btn-primary" disabled={state === "checking"} onClick={record}><Mic className="h-4 w-4" /> {state === "checking" ? "Checking…" : "Record"}</button>}
          <label className="flex items-center gap-2 text-sm text-ink-600">
            <input type="checkbox" checked={echo} disabled={state === "recording"} onChange={(e) => setEcho(e.target.checked)} />
            Echo cancellation (on in screenings)
          </label>
        </div>
        {echo && <p className="text-xs text-amber-700">With echo cancellation on, sound played by this computer (a video, music) is removed from the recording, as in a screening. To test with a video on this computer, turn it off, or use another device or a real person.</p>}
        {result && (
          <div className={clsx("rounded-lg px-4 py-3", result.speakers >= 2 ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-800")}>
            <div className="text-lg font-bold">{result.speakers === 0 ? "No voice heard" : result.speakers === 1 ? "One voice" : `${result.speakers} voices: a screening would flag this`}</div>
            {result.talk_seconds && result.talk_seconds.length > 0 && (
              <ul className="mt-1 text-sm">{result.talk_seconds.map((t, i) => (
                <li key={i}>Voice {i + 1}: talked {t.toFixed(1)} s{t < (result.min_seconds ?? 1.5) ? ` (too short to count: needs ${result.min_seconds ?? 1.5} s)` : ""}</li>))}</ul>
            )}
            <div className="text-sm">Checked in {result.seconds} s (pyannote)</div>
          </div>
        )}
        {state === "failed" && <p className="text-sm text-red-600">The check failed. Is the microphone allowed, and is the AI service running with pyannote and HF_TOKEN?</p>}
        <p className="text-xs text-ink-400">In a screening this runs after each answer is saved. A second voice is only logged for a reviewer: never counted, never a warning to the candidate.</p>
      </>)}
    </div>
  );
}

export default function VoiceTest() {
  const [status, setStatus] = useState<Status | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => { api<Status>("/voice-test/status").then(setStatus, () => setFailed(true)); }, []);
  return (
    <div className="space-y-6">
      <Reveal>
        <h1 className="flex items-center gap-2 text-3xl font-extrabold"><AudioLines className="h-7 w-7 text-brand-600" />Voice test</h1>
        <p className="mt-1 text-ink-500">Try the interviewer&apos;s voice, live listening and the second-voice check on yourself. Use headphones so the voice is not picked up by the microphone. Nothing is recorded or kept.</p>
      </Reveal>
      {failed && <p className="text-sm text-red-600">Could not reach the server.</p>}
      {status && (<>
        <div className="flex flex-wrap gap-2 text-sm">
          <Badge tone={status.speech ? "green" : "neutral"}>Voice (Kokoro): {status.speech ? "on" : "off"}</Badge>
          <Badge tone={status.listen ? "green" : "neutral"}>Listening (Whisper): {status.listen ? "on" : "off"}</Badge>
          <Badge tone={status.speakers ? "green" : "neutral"}>Second voice (pyannote): {status.speakers ? "on" : "off"}</Badge>
        </div>
        <div className="grid gap-6 lg:grid-cols-2">
          <VoiceCard on={status.speech} />
          <ListenCard on={status.listen} />
          <SpeakersCard on={status.speakers} />
        </div>
      </>)}
    </div>
  );
}
