// Spots a phone, book, laptop or second screen on the candidate's camera with MediaPipe Object Detector
// (EfficientDet-Lite0, Apache 2.0). Runs in the browser like the face detector, so the video never leaves the device.
// A sighting is a logged-only signal for a reviewer, never a warning. The same labels are used by ai/objects/detector.py.

import { silenceMediapipeInfo } from "./quietMediapipe.ts";

export type ObjectFlag = "phone" | "book" | "laptop" | "second_screen";
// A TV remote, a calculator or a mouse must not become "phone on camera", so only the phone class counts as a phone.
const WATCHED: Record<string, ObjectFlag> = { "cell phone": "phone", book: "book", laptop: "laptop", tv: "second_screen" };

/** One thing the model saw, for the camera test page: its label, our flag when it is watched, and the score (0-1). */
export type Sighting = { label: string; flag: ObjectFlag | null; score: number };

export type ObjectDetector = {
  detect: (video: HTMLVideoElement) => ObjectFlag[];
  /** Everything seen (watched or not), for the camera test page. */
  inspect: (video: HTMLVideoElement) => Sighting[];
  close: () => void;
};

export const FLAG_LABEL: Record<ObjectFlag, string> = { phone: "Phone", book: "Book", laptop: "Laptop", second_screen: "Second screen" };

export async function createObjectDetector(threshold = 0.5): Promise<ObjectDetector> {
  silenceMediapipeInfo();
  const { ObjectDetector: MPObjectDetector, FilesetResolver } = await import("@mediapipe/tasks-vision");
  const fileset = await FilesetResolver.forVisionTasks("/mediapipe/wasm");
  // CPU only: with the GPU delegate EfficientDet-Lite0 loads but returns no detections in Chrome (checked: the same
  // phone photo gives nothing on GPU and "cell phone" 74% on CPU). It is small, and runs every 2 seconds, so CPU is fine.
  // The model keeps sightings from 30% so the camera test page can show near misses; detect() applies `threshold`.
  const detector = await MPObjectDetector.createFromOptions(fileset, {
    baseOptions: { modelAssetPath: "/mediapipe/efficientdet_lite0.tflite", delegate: "CPU" },
    runningMode: "VIDEO", maxResults: 10, scoreThreshold: Math.min(0.3, threshold),
  });
  let last = 0;
  function inspect(video: HTMLVideoElement): Sighting[] {
    if (video.readyState < 2 || !video.videoWidth) return [];
    const ts = Math.max(performance.now(), last + 1);
    last = ts;
    const out: Sighting[] = [];
    for (const d of detector.detectForVideo(video, ts).detections) {
      const c = d.categories[0];
      if (c) out.push({ label: c.categoryName, flag: WATCHED[c.categoryName] ?? null, score: c.score });
    }
    return out;
  }
  return {
    inspect,
    detect(video) {
      const found = new Set<ObjectFlag>();
      for (const s of inspect(video)) if (s.flag && s.score >= threshold) found.add(s.flag);
      return [...found];
    },
    close() { detector.close(); },
  };
}

/**
 * Reports an object only after it is seen in two checks in a row, and then ONCE for as long as it stays in view: it is reported again
 * only after it has been out of view for ABSENT_CHECKS checks (about 6 s), and at most MAX_PER_KIND times in a session. Without this, a
 * book on the desk would fill the reviewer's list with one event every 30 seconds.
 */
export const ABSENT_CHECKS = 3;
export const MAX_PER_KIND = 5;

export class ObjectSightings {
  private seenLast = new Set<ObjectFlag>();
  private inView = new Set<ObjectFlag>();           // kinds already reported during their current stretch in view
  private absent = new Map<ObjectFlag, number>();   // consecutive checks without the kind
  private reports = new Map<ObjectFlag, number>();  // reports so far this session

  update(_now: number, flags: ObjectFlag[]): ObjectFlag[] {
    const report: ObjectFlag[] = [];
    for (const f of flags) {
      this.absent.set(f, 0);
      if (this.seenLast.has(f) && !this.inView.has(f) && (this.reports.get(f) ?? 0) < MAX_PER_KIND) {
        report.push(f);
        this.inView.add(f);
        this.reports.set(f, (this.reports.get(f) ?? 0) + 1);
      }
    }
    for (const f of [...this.inView]) {
      if (flags.includes(f)) continue;
      const n = (this.absent.get(f) ?? 0) + 1;
      this.absent.set(f, n);
      if (n >= ABSENT_CHECKS) this.inView.delete(f);
    }
    this.seenLast = new Set(flags);
    return report;
  }
}
