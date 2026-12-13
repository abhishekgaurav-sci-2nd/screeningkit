"use client";
import clsx from "clsx";
import { VideoOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { apiBase, IntegrityOutcome } from "@/lib/api";
import { recorderMimeType } from "@/lib/camera";
import { sessionSeconds } from "@/lib/clock";
import { checkEveryMs, checkFrame } from "@/lib/faceCheck";
import type { FaceDetector } from "@/lib/faceDetector";
import { Baseline, DEFAULT_GAZE, GazeTracker } from "@/lib/gaze";
import { reportIntegrityEvent } from "@/hooks/useIntegrityMonitor";
import { createObjectDetector, ObjectDetector, ObjectSightings } from "@/lib/objectDetector";
import type { SetupResult } from "./SetupCheck";

const CHUNK_MS = 10_000;

/**
 * Runs while the candidate answers: records the camera in 10 second chunks (F35), watches for a face and for looking
 * away (F36), and reports events. Face detection runs in this browser. Only events and the recording are sent.
 */
export function CameraMonitor({ sessionId, setup, onOutcome, minAwaySeconds }: { sessionId: string; setup: SetupResult; onOutcome: (o: IntegrityOutcome) => void; minAwaySeconds?: number }) {
  const video = useRef<HTMLVideoElement>(null);
  const callback = useRef(onOutcome);
  callback.current = onOutcome;
  const [away, setAway] = useState(false);
  const [lost, setLost] = useState(false);
  const stream = setup.stream;

  useEffect(() => {
    if (video.current && stream) { video.current.srcObject = stream; void video.current.play().catch(() => undefined); }
  }, [stream]);

  // Face and gaze monitoring at about 5 frames per second.
  useEffect(() => {
    const detector: FaceDetector | null = setup.detector;
    const baseline: Baseline | null = setup.baseline;
    if (!stream || !detector || !baseline) return;
    const tracker = new GazeTracker(minAwaySeconds === undefined ? DEFAULT_GAZE : { ...DEFAULT_GAZE, minAwaySeconds }, baseline);  // the shortest look away to report comes from the Admin setting
    const id = setInterval(() => {
      if (!video.current) return;
      const events = tracker.update(performance.now() / 1000, detector.detect(video.current));
      setAway(tracker.isAway());
      for (const e of events) void reportIntegrityEvent(sessionId, e.type, e.duration, (o) => callback.current(o));
    }, 200);
    return () => clearInterval(id);
  }, [stream, setup.detector, setup.baseline, sessionId, minAwaySeconds]);

  // Phone, book or second screen on camera, every 2 seconds. Logged for a reviewer only; if the model is missing it is skipped.
  useEffect(() => {
    if (!stream) return;
    let detector: ObjectDetector | null = null;
    let stopped = false;
    const sightings = new ObjectSightings();
    let warned = false;
    const warnOnce = (what: string, e: unknown) => {  // the screening goes on without object checks, but say why in the console
      if (warned) return;
      warned = true;
      console.warn(`Object detection ${what}; phone and book checks are off for this session.`, e);
    };
    createObjectDetector().then((d) => { if (stopped) d.close(); else detector = d; }).catch((e) => warnOnce("could not start", e));
    const id = setInterval(() => {
      if (!detector || !video.current) return;
      try {
        for (const flag of sightings.update(performance.now() / 1000, detector.detect(video.current))) {
          void reportIntegrityEvent(sessionId, `${flag}_detected`, 0, (o) => callback.current(o));
        }
      } catch (e) {  // a failing frame must not become an error every two seconds
        warnOnce("stopped working", e);
        detector?.close();
        detector = null;
      }
    }, 2000);
    return () => { stopped = true; clearInterval(id); detector?.close(); };
  }, [stream, sessionId]);

  // Same-person check: a camera frame every FACE_CHECK_SECONDS (default 30), compared on the server with the reference photo from the setup
  // check. Only when the candidate agreed and the photo was taken. A mismatch is logged for the reviewer, and the candidate
  // sees a gentle reminder (not counted: it never ends the screening).
  useEffect(() => {
    if (!stream || !setup.faceReference) return;
    const id = setInterval(async () => {
      if (!video.current) return;
      const warning = await checkFrame(sessionId, video.current);
      if (warning) callback.current({ type: "different_person", counted: false, count: 0, limit: 0, ended: false, message: warning });
    }, checkEveryMs(setup.faceCheckSeconds));
    return () => clearInterval(id);
  }, [stream, setup.faceReference, setup.faceCheckSeconds, sessionId]);

  // Recording: ordered chunks, each retried until the server has it.
  useEffect(() => {
    const mime = recorderMimeType();
    if (!stream || !mime) return;
    let recorder: MediaRecorder | null = null;
    const start = sessionSeconds();
    const queue: Blob[] = [];
    const part = setup.videoPart ?? 0;  // after a refresh this is a new recording: its own part, numbered from chunk 0
    let seq = 0;
    let sending = false;
    let stopped = false;

    async function drain() {
      if (sending) return;
      sending = true;
      while (queue.length) {
        try {
          const res = await fetch(`${apiBase()}/sessions/${sessionId}/video/${seq}?start=${start.toFixed(2)}&part=${part}`, { method: "PUT", body: queue[0], headers: { "X-Requested-With": "screenkit" } });
          if (res.ok) { queue.shift(); seq += 1; continue; }
          if (res.status === 413 || res.status === 400) { queue.shift(); continue; } // cannot be accepted: drop it, keep recording
          if (res.status === 409) {
            const why = ((await res.json().catch(() => null)) as { detail?: { reason?: string } } | null)?.detail?.reason;
            if (why === "part_closed" || why === "too_many_parts" || why === "session_ended") { queue.length = 0; break; }  // a newer page took over, or the session ended: stop sending
          }
        } catch { /* network problem: retry */ }
        if (stopped && queue.length === 0) break;
        await new Promise((r) => setTimeout(r, 2000));
      }
      sending = false;
    }

    // Started one tick later: in development React runs every effect twice, and starting at once would record twice
    // (and stop the camera under the second recorder). The first, cancelled run never starts a recorder.
    const timer = setTimeout(() => {
      try {
        recorder = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 400_000, audioBitsPerSecond: 32_000 });
        recorder.ondataavailable = (e) => { if (e.data.size > 0) { queue.push(e.data); void drain(); } };
        recorder.start(CHUNK_MS);
      } catch {
        // Recording could not start (for example the camera was taken by another app). The screening goes on, and the
        // reviewer is told there is no video, instead of the page crashing.
        recorder = null;
        void reportIntegrityEvent(sessionId, "camera_lost", 0, (o) => callback.current(o));
      }
    }, 0);
    return () => {
      clearTimeout(timer);
      stopped = true;
      if (recorder && recorder.state !== "inactive") recorder.stop(); // the final chunk arrives through ondataavailable
    };
  }, [stream, sessionId, setup.videoPart]);

  // Camera unplugged or taken by another app.
  useEffect(() => {
    const track = stream?.getVideoTracks()[0];
    if (!track) return;
    const onEnded = () => { setLost(true); void reportIntegrityEvent(sessionId, "camera_lost", 0, (o) => callback.current(o)); };
    track.addEventListener("ended", onEnded);
    return () => track.removeEventListener("ended", onEnded);
  }, [stream, sessionId]);

  // Stop the camera when the screening ends. The stop is delayed a moment and cancelled if this component is set up
  // again straight away (React does that in development), so the camera is not switched off under a live recording.
  const stopTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (stopTimer.current) { clearTimeout(stopTimer.current); stopTimer.current = null; }
    return () => {
      stopTimer.current = setTimeout(() => { stream?.getTracks().forEach((t) => t.stop()); setup.detector?.close(); }, 1000);
    };
  }, [stream, setup.detector]);

  if (!stream) return null;
  return (
    <div className="fixed bottom-2 right-2 z-30 w-24 sm:bottom-4 sm:right-4 sm:w-44 overflow-hidden rounded-xl border-2 border-white bg-ink-900 shadow-lift" aria-label="Your camera">
      <video ref={video} muted playsInline className="aspect-[4/3] w-full -scale-x-100 object-cover" />
      <div className={clsx("flex items-center gap-1.5 px-2 py-1 text-xs font-semibold text-white", lost ? "bg-red-600" : away ? "bg-amber-500" : "bg-ink-800")}>
        {lost ? <><VideoOff className="h-3 w-3" /> Camera lost</> : away ? "Eyes on the screen, please" : <><span className="h-2 w-2 animate-pulse rounded-full bg-red-500" /> Recording</>}
      </div>
    </div>
  );
}
