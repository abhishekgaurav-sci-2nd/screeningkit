// Gaze and presence logic for the camera checks (features F36 and F37). Pure functions and a small state machine,
// so it is unit tested without a camera. The face landmarks come from MediaPipe Face Landmarker (478 points, with irises).
//
// What this can and cannot do: webcam gaze estimation tells "looking at the screen" from "looking well away".
// It cannot tell which word someone is reading. Thresholds are PLACEHOLDERS to tune on pilot data. Every
// look-away is sent to the server as an event. The server counts it, warns the candidate, and a person reviews.

export type Point = { x: number; y: number; z?: number };

export type Metrics = {
  yaw: number; // 0 when the head faces the camera, grows as it turns
  pitch: number; // position of the nose between the eye line and the chin
  irisX: number | null; // 0.5 when the irises are centred in the eyes, null when the iris points are missing
};

export type Sample = { faces: number; metrics: Metrics | null } | null; // null: nothing detected

export type GazeConfig = {
  yaw: number; // allowed head-turn change from the calibrated baseline
  pitch: number; // allowed head up/down change
  iris: number; // allowed iris shift, as a share of eye width
  minAwaySeconds: number; // a look-away shorter than this is ignored
  repeatSeconds: number; // while still away, report again this often
  graceSeconds: number; // a brief return (a blink or a flicker) does not end the episode
  noFaceSeconds: number;
  smoothing: number; // number of samples averaged
};

export const DEFAULT_GAZE: GazeConfig = {
  yaw: 0.14, pitch: 0.12, iris: 0.12, minAwaySeconds: 3, repeatSeconds: 10, graceSeconds: 0.6, noFaceSeconds: 3, smoothing: 4,
};

export type TrackerEvent = { type: "looking_away" | "no_face" | "multi_face"; duration: number };

// MediaPipe face mesh indices (the same layout is used by Face Landmarker).
const NOSE = 1, CHEEK_L = 234, CHEEK_R = 454, CHIN = 152;
const R_EYE = { left: 33, right: 133, iris: 468 }; // the person's right eye is on the image left
const L_EYE = { left: 362, right: 263, iris: 473 };
const R_EYE_TOP = 159, R_EYE_BOTTOM = 145, L_EYE_TOP = 386, L_EYE_BOTTOM = 374;

export function computeMetrics(lm: Point[]): Metrics | null {
  if (lm.length < 468) return null;
  const width = lm[CHEEK_R].x - lm[CHEEK_L].x;
  const eyeMidY = (lm[R_EYE.left].y + lm[R_EYE.right].y + lm[L_EYE.left].y + lm[L_EYE.right].y) / 4;
  const faceDrop = lm[CHIN].y - eyeMidY;
  if (Math.abs(width) < 1e-6 || Math.abs(faceDrop) < 1e-6) return null;
  const yaw = (lm[NOSE].x - (lm[CHEEK_L].x + lm[CHEEK_R].x) / 2) / width;
  const pitch = (lm[NOSE].y - eyeMidY) / faceDrop;

  let irisX: number | null = null;
  if (lm.length >= 478) {
    const ratio = (eye: { left: number; right: number; iris: number }) => (lm[eye.iris].x - lm[eye.left].x) / (lm[eye.right].x - lm[eye.left].x);
    const openness = (top: number, bottom: number, eye: { left: number; right: number }) => (lm[bottom].y - lm[top].y) / Math.abs(lm[eye.right].x - lm[eye.left].x);
    // Skip frames where an eye is nearly closed (a blink), because the iris position is unreliable then.
    const open = openness(R_EYE_TOP, R_EYE_BOTTOM, R_EYE) > 0.12 && openness(L_EYE_TOP, L_EYE_BOTTOM, L_EYE) > 0.12;
    if (open) irisX = (ratio(R_EYE) + ratio(L_EYE)) / 2;
  }
  return { yaw, pitch, irisX };
}

export type Baseline = { yaw: number; pitch: number; irisX: number | null };

const median = (values: number[]) => {
  const s = [...values].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

/** Calibration: the median of samples taken while the candidate looks at the screen. Needs enough single-face frames. */
export function calibrate(samples: Sample[], minSamples = 8): Baseline | null {
  const good = samples.filter((s): s is { faces: number; metrics: Metrics } => !!s && s.faces === 1 && s.metrics !== null).map((s) => s.metrics);
  if (good.length < minSamples) return null;
  const iris = good.map((m) => m.irisX).filter((v): v is number => v !== null);
  return { yaw: median(good.map((m) => m.yaw)), pitch: median(good.map((m) => m.pitch)), irisX: iris.length >= minSamples / 2 ? median(iris) : null };
}

export function isLookingAway(m: Metrics, b: Baseline, cfg: GazeConfig): boolean {
  if (Math.abs(m.yaw - b.yaw) > cfg.yaw) return true;
  if (Math.abs(m.pitch - b.pitch) > cfg.pitch) return true;
  if (m.irisX !== null && b.irisX !== null && Math.abs(m.irisX - b.irisX) > cfg.iris) return true;
  return false;
}

export class GazeTracker {
  private window: Metrics[] = [];
  private awaySince: number | null = null;
  private lastSeenAway: number | null = null;
  private nextReportAt = 0;
  private reports = 0;
  private noFaceSince: number | null = null;
  private noFaceReported = false;
  private multiSince: number | null = null;
  private multiReported = false;

  private cfg: GazeConfig;
  private baseline: Baseline;

  constructor(cfg: GazeConfig, baseline: Baseline) {
    this.cfg = cfg;
    this.baseline = baseline;
  }

  /** Feed one sample (time in seconds). Returns the events that became due. */
  update(now: number, sample: Sample): TrackerEvent[] {
    const events: TrackerEvent[] = [];
    const faces = sample?.faces ?? 0;

    // Nobody in view: log it, and do not count it as looking away.
    if (faces === 0 || !sample?.metrics) {
      this.window = [];
      this.endAway();
      this.noFaceSince ??= now;
      if (!this.noFaceReported && now - this.noFaceSince >= this.cfg.noFaceSeconds) {
        this.noFaceReported = true;
        events.push({ type: "no_face", duration: now - this.noFaceSince });
      }
      this.multiSince = null;
      this.multiReported = false;
      return events;
    }
    this.noFaceSince = null;
    this.noFaceReported = false;

    // More than one face.
    if (faces > 1) {
      this.multiSince ??= now;
      if (!this.multiReported && now - this.multiSince >= this.cfg.noFaceSeconds) {
        this.multiReported = true;
        events.push({ type: "multi_face", duration: now - this.multiSince });
      }
    } else {
      this.multiSince = null;
      this.multiReported = false;
    }

    // Gaze: average a few samples to remove jitter, then compare with the calibrated baseline.
    this.window.push(sample.metrics);
    if (this.window.length > this.cfg.smoothing) this.window.shift();
    const irisValues = this.window.map((m) => m.irisX).filter((v): v is number => v !== null);
    const avg: Metrics = {
      yaw: this.window.reduce((a, m) => a + m.yaw, 0) / this.window.length,
      pitch: this.window.reduce((a, m) => a + m.pitch, 0) / this.window.length,
      irisX: irisValues.length ? irisValues.reduce((a, v) => a + v, 0) / irisValues.length : null,
    };

    if (isLookingAway(avg, this.baseline, this.cfg)) {
      this.lastSeenAway = now;
      if (this.awaySince === null) {
        this.awaySince = now;
        this.nextReportAt = now + this.cfg.minAwaySeconds;
        this.reports = 0;
      }
      if (now >= this.nextReportAt) {
        // First report once the look-away lasts minAwaySeconds, then again every repeatSeconds while it continues.
        events.push({ type: "looking_away", duration: this.reports === 0 ? this.cfg.minAwaySeconds : this.cfg.repeatSeconds });
        this.reports += 1;
        this.nextReportAt += this.cfg.repeatSeconds;
      }
    } else if (this.awaySince !== null && this.lastSeenAway !== null && now - this.lastSeenAway > this.cfg.graceSeconds) {
      this.endAway(); // looked back at the screen for longer than the grace period
    }
    return events;
  }

  private endAway() {
    this.awaySince = null;
    this.lastSeenAway = null;
    this.reports = 0;
  }

  isAway(): boolean {
    return this.awaySince !== null;
  }
}
