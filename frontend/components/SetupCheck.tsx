"use client";
import clsx from "clsx";
import { Camera, CheckCircle2, Circle, IdCard, Loader2, Mic, ScanFace, Sun, Target, UserCheck, Video, XCircle } from "lucide-react";
import { ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, Session } from "@/lib/api";
import { brightness, lightingLabel, Lighting, openCamera, recorderMimeType } from "@/lib/camera";
import { captureFrame, sendIdPhoto, sendReference, withdrawReference } from "@/lib/faceCheck";
import { createFaceDetector, FaceDetector } from "@/lib/faceDetector";
import { Baseline, calibrate, Sample } from "@/lib/gaze";
import { Spinner } from "./ui";

export type SetupResult = { stream: MediaStream | null; detector: FaceDetector | null; baseline: Baseline | null; faceReference?: boolean;
  faceCheckSeconds?: number;
  videoPart?: number };  // which recording part this page sends: 0 the first time, then 1, 2... after each refresh
type Step = "pending" | "ok" | "failed";

function Row({ icon, title, state, children }: { icon: ReactNode; title: string; state: Step | "working"; children?: ReactNode }) {
  return (
    <li className="flex items-start gap-3 py-3">
      <span className={clsx("mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
        state === "ok" ? "bg-emerald-100 text-emerald-600" : state === "failed" ? "bg-red-100 text-red-600" : "bg-ink-100 text-ink-500")}>{icon}</span>
      <div className="min-w-0 flex-1"><div className="font-semibold">{title}</div><div className="text-sm text-ink-500">{children}</div></div>
      {state === "ok" ? <CheckCircle2 className="h-5 w-5 text-emerald-500" /> : state === "failed" ? <XCircle className="h-5 w-5 text-red-500" />
        : state === "working" ? <Loader2 className="h-5 w-5 animate-spin text-brand-600" /> : <Circle className="h-5 w-5 text-ink-300" />}
    </li>
  );
}

/**
 * Setup check (F20): camera, face in view, lighting, microphone, and a short calibration of where the candidate looks
 * when reading the screen. The camera stream and face detector are handed to the monitor so nothing is requested twice.
 */
export function SetupCheck({ session, onReady, testMode = false, continueLabel = "Continue to the questions", photoOnFile = false }: {
  session: Session; onReady: (r: SetupResult) => void; testMode?: boolean; continueLabel?: string;
  photoOnFile?: boolean;  // the setup photo was already taken (the page was refreshed): it stays, and is not asked for again
}) {
  const required = session.camera_required;
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const detector = useRef<FaceDetector | null>(null);
  const handedOff = useRef(false);
  const collecting = useRef<Sample[] | null>(null);
  const stableFaces = useRef(0);

  const [camera, setCamera] = useState<Step>("pending");
  const [model, setModel] = useState<"loading" | "ready" | "failed">("loading");
  const [faceOk, setFaceOk] = useState(false);
  const [faces, setFaces] = useState(0);
  const [light, setLight] = useState<Lighting>("unknown");
  const [mic, setMic] = useState<"idle" | "testing" | "ok" | "skipped">("idle");
  const [micLevel, setMicLevel] = useState(0);
  const [calib, setCalib] = useState<"idle" | "running" | "ok" | "failed">("idle");
  const [baseline, setBaseline] = useState<Baseline | null>(null);
  const [cameraError, setCameraError] = useState<string | null>(null);
  // Same-person check (only when the server switched it on): consent, a reference photo, an optional ID photo.
  const faceCheck = !!session.face_match && !testMode;
  const [consent, setConsent] = useState(photoOnFile);
  const [reference, setReference] = useState<"idle" | "sending" | "ok" | "failed">(photoOnFile ? "ok" : "idle");
  const [referenceError, setReferenceError] = useState<string | null>(null);
  const [idPhoto, setIdPhoto] = useState<"idle" | "sending" | "ok" | "failed">("idle");
  const startCamera = useCallback(async () => {
    setCameraError(null);
    setCamera("pending");
    try {
      stream.current?.getTracks().forEach((t) => t.stop());
      stream.current = await openCamera();
      if (video.current) { video.current.srcObject = stream.current; await video.current.play().catch(() => undefined); }
      setCamera("ok");
    } catch {
      setCamera("failed");
      setCameraError("We could not open your camera. Allow camera access in the address bar, close other apps that use the camera, then try again.");
    }
  }, []);

  useEffect(() => {
    void startCamera();
    createFaceDetector().then((d) => { detector.current = d; setModel("ready"); }).catch(() => setModel("failed"));
    return () => {
      if (!handedOff.current) { stream.current?.getTracks().forEach((t) => t.stop()); detector.current?.close(); }
    };
  }, [startCamera]);

  // Look at the picture a few times a second: is there exactly one face, is the light good, and gather calibration samples.
  useEffect(() => {
    if (camera !== "ok") return;
    let tick = 0;
    const id = setInterval(() => {
      const v = video.current;
      if (!v) return;
      tick++;
      if (tick % 4 === 0) setLight(lightingLabel(brightness(v)));
      if (!detector.current) return;
      const sample = detector.current.detect(v);
      const n = sample?.faces ?? 0;
      setFaces(n);
      stableFaces.current = n === 1 ? stableFaces.current + 1 : 0;
      setFaceOk(stableFaces.current >= 4);
      collecting.current?.push(sample);
    }, 250);
    return () => clearInterval(id);
  }, [camera]);

  async function runCalibration() {
    setCalib("running");
    collecting.current = [];
    await new Promise((r) => setTimeout(r, 3500));
    const result = calibrate(collecting.current ?? []);
    collecting.current = null;
    setBaseline(result);
    setCalib(result ? "ok" : "failed");
  }

  async function testMic() {
    setMic("testing");
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = new AudioContext();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      ctx.createMediaStreamSource(s).connect(analyser);
      const data = new Uint8Array(analyser.fftSize);
      let loud = 0;
      let finished = false;
      const finish = () => {  // runs once: when sound was heard, or when the 15 seconds are up. A closed audio context cannot be closed again.
        if (finished) return;
        finished = true;
        clearInterval(id); clearTimeout(giveUp);
        s.getTracks().forEach((t) => t.stop());
        if (ctx.state !== "closed") void ctx.close().catch(() => undefined);
      };
      const id = setInterval(() => {
        analyser.getByteTimeDomainData(data);
        const rms = Math.sqrt(data.reduce((a, v) => a + ((v - 128) / 128) ** 2, 0) / data.length);
        setMicLevel(Math.min(1, rms * 6));
        loud = rms > 0.03 ? loud + 1 : 0;
        if (loud >= 3) { finish(); setMic("ok"); }
      }, 100);
      const giveUp = setTimeout(() => { finish(); setMic((m) => (m === "testing" ? "idle" : m)); }, 15000);
    } catch {
      setMic("idle");
    }
  }

  async function takeReference() {
    const v = video.current;
    if (!v) return;
    setReference("sending");
    setReferenceError(null);
    const photo = await captureFrame(v);
    const error = photo ? await sendReference(session.session_id, photo) : "The camera picture is not ready yet. Try again.";
    setReference(error ? "failed" : "ok");
    setReferenceError(error);
  }

  async function withdraw() {  // taking consent back: the server drops the photo, and the check does not run
    if (await withdrawReference(session.session_id)) {
      setReference("idle");
      setIdPhoto("idle");
      setConsent(false);
      setReferenceError(null);
    } else {
      setReferenceError("We could not remove it just now. Try again.");
    }
  }

  async function uploadId(file: File | undefined) {
    if (!file) return;
    setIdPhoto("sending");
    setIdPhoto((await sendIdPhoto(session.session_id, file)) ? "ok" : "failed");
  }

  const detectorUnavailable = model === "failed";
  const [canRecord, setCanRecord] = useState<boolean | null>(null);  // can this browser record video? (null until the page is in the browser)
  useEffect(() => setCanRecord(recorderMimeType() !== null), []);
  const cameraReady = camera === "ok" && canRecord !== false && (detectorUnavailable || (faceOk && calib === "ok"));
  const photoDone = !faceCheck || reference === "ok";  // with the same-person check on, the setup photo is required
  const canContinue = (required ? cameraReady : true) && photoDone;
  // Why Continue is grey, in the order the candidate does things.
  const blockers = [
    required && camera !== "ok" && "Allow the camera.",
    required && camera === "ok" && canRecord === false && "This browser cannot record video. Use Chrome on a laptop.",
    required && camera === "ok" && canRecord !== false && !detectorUnavailable && !faceOk && "Get your face in view.",
    required && camera === "ok" && canRecord !== false && !detectorUnavailable && faceOk && calib !== "ok" && "Do the 3-second look-at-the-screen step.",
    !photoDone && "Take your photo.",
  ].filter(Boolean) as string[];

  async function proceed() {
    handedOff.current = true;
    const result: SetupResult = { stream: camera === "ok" ? stream.current : null, detector: detector.current, baseline,
      faceReference: faceCheck && reference === "ok", faceCheckSeconds: session.face_check_seconds };
    if (!testMode) void api(`/sessions/${session.session_id}/setup`, { method: "POST", body: JSON.stringify({
      camera: camera === "ok", face_detected: faceOk, mic: mic === "ok", lighting: light, calibrated: calib === "ok",
      note: [detectorUnavailable ? "Face detection could not load on this device" : "",
        faceCheck && reference !== "ok" ? "Same-person photo not taken" : ""].filter(Boolean).join(". ") }) }).catch(() => undefined);
    onReady(result);
  }

  return (
    <div className="card overflow-hidden">
      <div className="bg-gradient-to-br from-brand-800 to-brand-600 px-8 py-8 text-white">
        <h1 className="text-2xl font-extrabold">Quick setup check</h1>
        <p className="mt-1 text-brand-50">About a minute. Your camera stays on during the screening, and a person reviews anything flagged.</p>
      </div>
      <div className="grid gap-6 p-6 md:grid-cols-5">
        <div className="md:col-span-2">
          <div className="relative aspect-[4/3] overflow-hidden rounded-xl bg-ink-900">
            <video ref={video} muted playsInline className="h-full w-full -scale-x-100 object-cover" />
            {camera !== "ok" && <div className="absolute inset-0 flex items-center justify-center text-sm text-ink-300">{camera === "failed" ? "No camera" : <Spinner className="text-white" />}</div>}
            {camera === "ok" && (
              <span className={clsx("absolute left-3 top-3 rounded-full px-3 py-1 text-xs font-bold text-white", faceOk ? "bg-emerald-500" : "bg-amber-500")}>
                {faces === 0 ? "No face found" : faces > 1 ? "More than one face" : faceOk ? "Face found" : "Hold still…"}
              </span>
            )}
          </div>
        </div>
        <ul className="divide-y divide-ink-100 md:col-span-3">
          <Row icon={<Camera className="h-4 w-4" />} title="Camera" state={camera === "pending" ? "working" : camera}>
            {camera === "ok" ? "Working." : cameraError ?? "Waiting for permission…"}
            {camera === "failed" && <button className="btn-secondary ml-2 !px-3 !py-1 text-xs" onClick={startCamera}>Try again</button>}
          </Row>
          <Row icon={<Video className="h-4 w-4" />} title="Video recording" state={canRecord === null ? "working" : canRecord ? "ok" : required ? "failed" : "pending"}>
            {canRecord === null ? "Checking…" : canRecord ? "This browser can record." : required
              ? "This browser cannot record video, so the screening cannot run here. Open your link in the latest Chrome, Edge or Safari."
              : "This browser cannot record video. Video is optional for this role."}
          </Row>
          <Row icon={<ScanFace className="h-4 w-4" />} title="Your face" state={detectorUnavailable ? "failed" : faceOk ? "ok" : camera === "failed" ? "pending" : model === "loading" || camera !== "ok" ? "working" : "pending"}>
            {detectorUnavailable ? "Face detection could not load here. You can continue, and a person will review your video." : camera !== "ok" ? "Needs the camera first." : faceOk ? "One face in view." : model === "loading" ? "Loading face detection…" : "Sit so your whole face is in the picture, and make sure you are alone."}
          </Row>
          <Row icon={<Sun className="h-4 w-4" />} title="Lighting" state={light === "good" ? "ok" : light === "dim" ? "failed" : "pending"}>
            {light === "good" ? "Good." : light === "dim" ? "It is a bit dark. Face a light or a window if you can." : "Checking…"}
          </Row>
          <Row icon={<Mic className="h-4 w-4" />} title="Microphone" state={mic === "ok" ? "ok" : mic === "testing" ? "working" : "pending"}>
            {mic === "ok" ? "Heard you." : mic === "testing" ? <span className="flex items-center gap-2">Say a few words<span className="h-2 w-24 overflow-hidden rounded bg-ink-100"><span className="block h-full bg-brand-500" style={{ width: `${micLevel * 100}%` }} /></span></span>
              : <span>Optional now. <button className="font-semibold text-brand-700 underline" onClick={testMic}>Test microphone</button>{mic === "skipped" ? "" : ""}</span>}
          </Row>
          <Row icon={<Target className="h-4 w-4" />} title="Look at the screen" state={calib === "ok" ? "ok" : calib === "failed" ? "failed" : calib === "running" ? "working" : "pending"}>
            {calib === "ok" ? "Saved how you read the screen." : calib === "running" ? "Look at the middle of the screen and hold still…"
              : calib === "failed" ? "We could not get a steady picture. Check the light and try again." : "Takes 3 seconds."}
            {calib !== "ok" && calib !== "running" && <button className="btn-secondary ml-2 !px-3 !py-1 text-xs" disabled={!faceOk || detectorUnavailable} onClick={runCalibration}>{calib === "failed" ? "Try again" : "Start"}</button>}
            {calib !== "ok" && calib !== "running" && !detectorUnavailable && !faceOk && <span className="mt-1 block text-xs text-amber-700">Available once your face is found.</span>}
          </Row>
          {faceCheck && (
            <Row icon={<UserCheck className="h-4 w-4" />} title="Same-person check" state={reference === "ok" ? "ok" : reference === "sending" ? "working" : reference === "failed" ? "failed" : "pending"}>
              {reference === "ok" ? (
                <span>
                  <span className="flex flex-wrap items-center gap-2">
                    <IdCard className="h-4 w-4" />
                    {idPhoto === "ok" ? "ID photo received." : idPhoto === "sending" ? "Sending…" : (
                      <label className="cursor-pointer font-semibold text-brand-700 underline">
                        Optional: add a photo of your ID
                        <input type="file" accept="image/jpeg,image/png" className="hidden" onChange={(e) => void uploadId(e.target.files?.[0])} />
                      </label>
                    )}
                    {idPhoto === "failed" && <span className="text-red-600">Could not send it. Try a JPEG or PNG under 5 MB.</span>}
                  </span>
                  {!photoOnFile && (
                    <button className="mt-2 block text-xs font-semibold text-ink-500 underline" onClick={() => void withdraw()}>
                      Remove my photo and take it again
                    </button>
                  )}
                </span>
              ) : (
                <span>
                  <label className="mt-1 flex items-start gap-2">
                    <input type="checkbox" className="mt-1" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                    <span>I agree that a photo of my face is taken now and compared with my camera picture during the screening to
                      confirm it is me. If I choose to add a photo of my ID document, that photo is compared with it too. The photos are
                      compared on the server and are not saved; only the result is kept for the reviewer. I can remove my photo and take it again at any time.</span>
                  </label>
                  {referenceError && <span className="mt-1 block text-red-600">{referenceError}</span>}
                  <button className="btn-secondary mt-2 !px-3 !py-1 text-xs" disabled={!consent || (!faceOk && !detectorUnavailable) || reference === "sending"} onClick={takeReference}>
                    {reference === "failed" ? "Try again" : "Take my photo"}
                  </button>
                  <span className="ml-2 text-xs font-semibold text-ink-600">Required: you cannot continue without your photo.</span>
                </span>
              )}
            </Row>
          )}
        </ul>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-ink-100 bg-ink-50 px-6 py-4">
        <p className="text-sm text-ink-500">{canContinue ? (required ? "All set." : "Video is optional for this role.") : blockers.join(" ")}</p>
        <button className="btn-primary !px-8 !py-3" disabled={!canContinue} onClick={proceed}>{continueLabel}</button>
      </div>
    </div>
  );
}
