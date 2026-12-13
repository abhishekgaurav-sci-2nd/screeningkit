"use client";
import clsx from "clsx";
import { Camera, Eye, ImageUp, RotateCcw, Smartphone, UserCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { SetupCheck, SetupResult } from "@/components/SetupCheck";
import { Badge, Reveal } from "@/components/ui";
import type { Session } from "@/lib/api";
import { captureFrame, tryMatch, type TryResult } from "@/lib/faceCheck";
import { Baseline, DEFAULT_GAZE, GazeTracker, isLookingAway, type Metrics } from "@/lib/gaze";
import { createObjectDetector, FLAG_LABEL, ObjectSightings, type ObjectDetector, type ObjectFlag, type Sighting } from "@/lib/objectDetector";

const TEST_SESSION: Session = {
  session_id: "camera-test", camera_required: true, role_title: "Camera test", candidate_name: "Tester",
  answer_window_seconds: 60, warning_seconds: 15, question_count: 0, extra_time_pct: 0, rounds: [], total_minutes: 0,
};

function Bar({ label, value, limit }: { label: string; value: number; limit: number }) {
  const pct = Math.min(100, (Math.abs(value) / (limit * 2)) * 100);
  return (
    <div>
      <div className="flex justify-between text-sm"><span className="font-semibold">{label}</span>
        <span className="tabular-nums text-ink-500">{value.toFixed(3)} (limit {limit})</span></div>
      <div className="relative mt-1 h-2.5 overflow-hidden rounded-full bg-ink-100">
        <div className={clsx("h-full rounded-full transition-all", Math.abs(value) > limit ? "bg-red-500" : "bg-brand-500")} style={{ width: `${pct}%` }} />
        <span className="absolute inset-y-0 left-1/2 w-px bg-ink-400" />
      </div>
    </div>
  );
}

/** Same-person check on yourself: take a reference photo (or upload one), then compare the live camera every 3 seconds.
 *  The pictures go to the server only to be compared and are not stored. Needs FACE_MATCH_ENABLED on the server. */
function FaceMatchTry({ video }: { video: React.RefObject<HTMLVideoElement> }) {
  const [reference, setReference] = useState<Blob | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [live, setLive] = useState(false);
  const [result, setResult] = useState<TryResult | null>(null);
  const [status, setStatus] = useState<"idle" | "off" | "error">("idle");
  const busy = useRef(false);

  function pickReference(blob: Blob) {
    setReference(blob);
    setPreview((old) => { if (old) URL.revokeObjectURL(old); return URL.createObjectURL(blob); });
    setResult(null);
  }

  async function takeReference() {
    if (!video.current) return;
    const blob = await captureFrame(video.current);
    if (blob) pickReference(blob);
  }

  async function compareOnce(ref: Blob) {
    if (busy.current || !video.current) return;
    busy.current = true;
    const frame = await captureFrame(video.current);
    const out = frame ? await tryMatch(frame, ref) : "error";
    busy.current = false;
    if (out === "off" || out === "error") { setStatus(out); setLive(false); return; }
    setStatus("idle");
    setResult(out);
  }

  useEffect(() => {
    if (!live || !reference) return;
    void compareOnce(reference);
    const id = setInterval(() => void compareOnce(reference), 3000);
    return () => clearInterval(id);
  }, [live, reference]); // eslint-disable-line react-hooks/exhaustive-deps

  const tone = result?.same_person === true ? "bg-emerald-50 text-emerald-800" : result?.same_person === false ? "bg-red-50 text-red-800" : "bg-ink-50 text-ink-600";
  return (
    <div className="card space-y-4 p-5 md:col-span-2">
      <h2 className="flex items-center gap-2 font-bold"><UserCheck className="h-4 w-4 text-brand-600" />Same-person check</h2>
      {status === "off" ? (
        <p className="text-sm text-amber-700">Face match is switched off on this server. Start the backend and the AI service with FACE_MATCH_ENABLED=true to try it.</p>
      ) : (<>
        <p className="text-sm text-ink-500">Take a reference photo (or upload one, such as an ID photo), then turn on the live check. Ask someone else to sit in front of the camera to see a different person flagged. Pictures are sent to the server only to be compared and are not stored.</p>
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn-secondary" onClick={takeReference}><Camera className="h-4 w-4" /> Take reference photo</button>
          <label className="btn-secondary cursor-pointer"><ImageUp className="h-4 w-4" /> Upload a photo
            <input type="file" accept="image/jpeg,image/png" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) pickReference(f); }} />
          </label>
          <button className="btn-primary" disabled={!reference} onClick={() => setLive((v) => !v)}>{live ? "Stop live check" : "Start live check"}</button>
          {reference && !live && <button className="text-sm font-semibold text-brand-700 underline" onClick={() => void compareOnce(reference)}>Compare once</button>}
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {/* eslint-disable-next-line @next/next/no-img-element -- a local blob preview */}
          {preview && <img src={preview} alt="Reference" className="h-24 w-32 rounded-lg object-cover" />}
          {result && (
            <div className={clsx("rounded-lg px-4 py-3 text-sm", tone)}>
              <div className="text-lg font-bold">{result.same_person === true ? "Same person" : result.same_person === false ? "Different person" : "No decision"}</div>
              <div>Score {result.score ?? "–"} {result.model ? `(${result.model})` : ""} · {result.reason}</div>
            </div>
          )}
          {status === "error" && <p className="text-sm text-red-600">The check failed. Is the AI service running?</p>}
        </div>
        <p className="text-xs text-ink-400">The model counts 0.36 or more as the same person. In a screening a low score is only a flag for a reviewer, never proof.</p>
      </>)}
    </div>
  );
}

/** Object detection on yourself: the same MediaPipe model and rules as in a screening (every 2 seconds; an object counts
 *  once it is seen in two checks in a row). Runs in this browser; nothing is sent. */
function ObjectTry({ video }: { video: React.RefObject<HTMLVideoElement> }) {
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const [seen, setSeen] = useState<Sighting[]>([]);
  const [log, setLog] = useState<string[]>([]);
  const [checks, setChecks] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let detector: ObjectDetector | null = null;
    let stopped = false;
    let id: ReturnType<typeof setInterval> | undefined;
    const sightings = new ObjectSightings();
    const t0 = performance.now();
    createObjectDetector().then((d) => {
      if (stopped) { d.close(); return; }
      detector = d;
      setState("ready");
      id = setInterval(() => {
        if (!detector || !video.current) return;
        let all: Sighting[];
        try { all = detector.inspect(video.current); setError(null); setChecks((n) => n + 1); }
        catch (e) { setError(e instanceof Error ? e.message : String(e)); return; }
        setSeen(all.filter((s) => s.score >= 0.3).sort((a, b) => b.score - a.score));
        const flags = [...new Set(all.filter((s) => s.flag && s.score >= 0.5).map((s) => s.flag as ObjectFlag))];
        const now = (performance.now() - t0) / 1000;
        for (const f of sightings.update(now, flags)) setLog((l) => [`${now.toFixed(0)} s: ${FLAG_LABEL[f]} on camera`, ...l].slice(0, 12));
      }, 2000);
    }).catch(() => { if (!stopped) setState("failed"); });
    return () => { stopped = true; if (id) clearInterval(id); detector?.close(); };
  }, [video]);

  const flagged = seen.filter((s) => s.flag && s.score >= 0.5);
  return (
    <div className="card space-y-4 p-5 md:col-span-2">
      <h2 className="flex items-center gap-2 font-bold"><Smartphone className="h-4 w-4 text-brand-600" />Object detection</h2>
      <p className="text-sm text-ink-500">Hold a phone, a book or a laptop up to the camera. The screening watches for a phone, book, laptop or second screen every 2 seconds, in the browser (MediaPipe EfficientDet-Lite0). Nothing is sent.</p>
      {state === "loading" && <p className="text-sm text-ink-400">Loading the object model…</p>}
      {state === "failed" && <p className="text-sm text-red-600">The object model could not load. Run <code>node scripts/setup-mediapipe.mjs</code> in the frontend folder (or check that /mediapipe/efficientdet_lite0.tflite is served).</p>}
      {state === "ready" && (
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <div className={clsx("rounded-lg px-4 py-3 text-lg font-bold", flagged.length ? "bg-amber-50 text-amber-800" : "bg-emerald-50 text-emerald-800")}>
              {flagged.length ? [...new Set(flagged.map((s) => FLAG_LABEL[s.flag as ObjectFlag]))].join(", ") + " in view" : "Nothing flagged in view"}
            </div>
            <h3 className="mt-3 text-sm font-bold">What the model sees now</h3>
            <p className="text-xs text-ink-400">Checks run: {checks} (CPU)</p>
            {error && <p className="mt-1 text-sm text-red-600">The object model failed: {error}</p>}
            {seen.length === 0 ? <p className="mt-1 text-sm text-ink-400">Nothing above 30%.</p> : (
              <ul className="mt-1 space-y-1 text-sm">{seen.map((s, i) => (
                <li key={i} className="flex items-center gap-2">
                  <Badge tone={s.flag && s.score >= 0.5 ? "amber" : "neutral"}>{s.label}</Badge>
                  <span className="tabular-nums text-ink-500">{Math.round(s.score * 100)}%</span>
                  {s.flag && <span className="text-xs text-ink-400">watched{s.score < 0.5 ? " (below 50%)" : ""}</span>}
                </li>))}</ul>)}
          </div>
          <div>
            <h3 className="text-sm font-bold">Events the screening would record</h3>
            {log.length === 0 ? <p className="mt-1 text-sm text-ink-400">None yet. Keep an object in view for about 4 seconds.</p>
              : <ul className="mt-1 space-y-1 text-sm">{log.map((l, i) => <li key={i}><Badge tone="amber">{l}</Badge></li>)}</ul>}
            <p className="mt-3 text-xs text-ink-400">An object counts at 50% or more, once seen in two checks in a row, each kind at most once every 30 seconds. It is only logged for a reviewer: never counted, never a warning to the candidate.</p>
          </div>
        </div>
      )}
    </div>
  );
}

/** Live view of what the camera checks see. For staff to try the camera and to tune the thresholds. Nothing is recorded or sent. */
function LiveGaze({ setup, onRestart }: { setup: SetupResult; onRestart: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [m, setM] = useState<Metrics | null>(null);
  const [faces, setFaces] = useState(0);
  const [away, setAway] = useState(false);
  const [log, setLog] = useState<string[]>([]);
  const base = setup.baseline as Baseline | null;

  // Stop the camera and close the face model when this view goes away. The stop is delayed a moment and cancelled if the
  // view is set up again straight away (React does that in development), so the model is never used after it is closed.
  const stopTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (stopTimer.current) { clearTimeout(stopTimer.current); stopTimer.current = null; }
    if (video.current && setup.stream) { video.current.srcObject = setup.stream; void video.current.play().catch(() => undefined); }
    return () => {
      stopTimer.current = setTimeout(() => { setup.stream?.getTracks().forEach((t) => t.stop()); setup.detector?.close(); }, 1000);
    };
  }, [setup]);

  useEffect(() => {
    if (!setup.detector || !base) return;
    const tracker = new GazeTracker(DEFAULT_GAZE, base);
    const t0 = performance.now();
    const id = setInterval(() => {
      if (!video.current || !setup.detector) return;
      const sample = setup.detector.detect(video.current);
      const now = (performance.now() - t0) / 1000;
      setFaces(sample?.faces ?? 0);
      setM(sample?.metrics ?? null);
      setAway(sample?.metrics ? isLookingAway(sample.metrics, base, DEFAULT_GAZE) : false);
      for (const e of tracker.update(now, sample)) setLog((l) => [`${now.toFixed(0)} s: ${e.type.replace("_", " ")} (${e.duration.toFixed(0)} s)`, ...l].slice(0, 12));
    }, 200);
    return () => clearInterval(id);
  }, [setup, base]);

  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div className="card p-5">
        <div className="relative aspect-[4/3] overflow-hidden rounded-xl bg-ink-900">
          <video ref={video} muted playsInline className="h-full w-full -scale-x-100 object-cover" />
          <span className={clsx("absolute left-3 top-3 rounded-full px-3 py-1 text-xs font-bold text-white", faces !== 1 ? "bg-amber-500" : away ? "bg-red-500" : "bg-emerald-500")}>
            {faces === 0 ? "No face" : faces > 1 ? "More than one face" : away ? "Looking away" : "Looking at the screen"}</span>
        </div>
        <button className="btn-secondary mt-4" onClick={onRestart}><RotateCcw className="h-4 w-4" /> Run the setup check again</button>
      </div>
      <div className="card space-y-4 p-5">
        <h2 className="flex items-center gap-2 font-bold"><Eye className="h-4 w-4 text-brand-600" />Live readings, compared with your calibration</h2>
        {m && base ? (<>
          <Bar label="Head turn" value={m.yaw - base.yaw} limit={DEFAULT_GAZE.yaw} />
          <Bar label="Head up or down" value={m.pitch - base.pitch} limit={DEFAULT_GAZE.pitch} />
          {m.irisX !== null && base.irisX !== null ? <Bar label="Eyes left or right" value={m.irisX - base.irisX} limit={DEFAULT_GAZE.iris} /> : <p className="text-sm text-ink-400">Eyes: no reading (blink or eyes closed).</p>}
        </>) : <p className="text-sm text-ink-500">No face in view.</p>}
        <div><h3 className="text-sm font-bold">Events the screening would record</h3>
          {log.length === 0 ? <p className="mt-1 text-sm text-ink-400">None yet. Turn your head away for more than 3 seconds to see one.</p>
            : <ul className="mt-1 space-y-1 text-sm">{log.map((l, i) => <li key={i}><Badge tone={l.includes("looking") ? "amber" : "neutral"}>{l}</Badge></li>)}</ul>}</div>
        <p className="text-xs text-ink-400">Limits are placeholders. A look-away counts after {DEFAULT_GAZE.minAwaySeconds} seconds, and a person reviews anything flagged.</p>
      </div>
      <ObjectTry video={video} />
      <FaceMatchTry video={video} />
    </div>
  );
}

export default function CameraTest() {
  const [setup, setSetup] = useState<SetupResult | null>(null);
  const [run, setRun] = useState(0);
  return (
    <div className="space-y-6">
      <Reveal>
        <h1 className="text-3xl font-extrabold">Camera test</h1>
        <p className="mt-1 text-ink-500">Try the camera checks yourself, or see why a candidate&apos;s setup is failing. Nothing is recorded; only the same-person check sends pictures, to be compared and not stored.</p>
      </Reveal>
      {setup ? <LiveGaze setup={setup} onRestart={() => { setSetup(null); setRun((r) => r + 1); }} />
        : <SetupCheck key={run} session={TEST_SESSION} testMode continueLabel="Show live readings" onReady={setSetup} />}
    </div>
  );
}
