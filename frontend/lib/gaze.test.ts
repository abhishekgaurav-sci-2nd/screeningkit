import assert from "node:assert/strict";
import { test } from "node:test";
import { calibrate, computeMetrics, DEFAULT_GAZE, GazeTracker, isLookingAway, type Baseline, type Point, type Sample } from "./gaze.ts";

// A synthetic face. All shifts are relative to a face looking straight at the camera.
function face({ yaw = 0, pitch = 0, iris = 0, blink = false } = {}): Point[] {
  const lm: Point[] = Array.from({ length: 478 }, () => ({ x: 0, y: 0 }));
  lm[234] = { x: 0.3, y: 0.5 }; lm[454] = { x: 0.7, y: 0.5 }; // cheeks, width 0.4
  lm[33] = { x: 0.36, y: 0.42 }; lm[133] = { x: 0.46, y: 0.42 }; lm[362] = { x: 0.54, y: 0.42 }; lm[263] = { x: 0.64, y: 0.42 };
  lm[152] = { x: 0.5, y: 0.8 }; // chin
  lm[1] = { x: 0.5 + yaw * 0.4, y: 0.42 + 0.38 * (0.45 + pitch) }; // nose tip
  lm[468] = { x: 0.41 + iris * 0.1, y: 0.42 }; lm[473] = { x: 0.59 + iris * 0.1, y: 0.42 };
  const lid = blink ? 0.005 : 0.02;
  lm[159] = { x: 0.41, y: 0.42 - lid / 2 }; lm[145] = { x: 0.41, y: 0.42 + lid / 2 };
  lm[386] = { x: 0.59, y: 0.42 - lid / 2 }; lm[374] = { x: 0.59, y: 0.42 + lid / 2 };
  return lm;
}

const sampleOf = (opts = {}, faces = 1): Sample => ({ faces, metrics: computeMetrics(face(opts)) });
const BASE: Baseline = { yaw: 0, pitch: 0.45, irisX: 0.5 };

/** Runs a tracker at 10 samples per second. Returns [time, event type, duration] for every event. */
function run(tracker: GazeTracker, plan: (t: number) => Sample, seconds: number) {
  const out: [number, string, number][] = [];
  for (let i = 0; i <= seconds * 10; i++) {
    const t = i / 10;
    for (const e of tracker.update(t, plan(t))) out.push([t, e.type, e.duration]);
  }
  return out;
}
const AWAY = { yaw: 0.3 };
const between = (t: number, a: number, b: number) => t >= a && t < b;

test("a face looking at the camera measures as centred", () => {
  const m = computeMetrics(face())!;
  assert.ok(Math.abs(m.yaw) < 1e-9);
  assert.ok(Math.abs(m.irisX! - 0.5) < 1e-9);
  assert.ok(Math.abs(m.pitch - 0.45) < 1e-9);
});

test("turning the head, tilting it and moving the irises change the measurements", () => {
  assert.ok(Math.abs(computeMetrics(face({ yaw: 0.2 }))!.yaw - 0.2) < 1e-9);
  assert.ok(Math.abs(computeMetrics(face({ pitch: 0.2 }))!.pitch - 0.65) < 1e-9);
  assert.ok(Math.abs(computeMetrics(face({ iris: 0.2 }))!.irisX! - 0.7) < 1e-9);
});

test("a blink drops the iris reading instead of reporting a false gaze", () => {
  assert.equal(computeMetrics(face({ blink: true }))!.irisX, null);
  assert.equal(computeMetrics(face().slice(0, 100)), null); // too few landmarks
});

test("calibration uses the median of single-face samples and needs enough of them", () => {
  const good = Array.from({ length: 10 }, (_, i) => sampleOf({ yaw: i === 0 ? 0.3 : 0.01 })); // one outlier
  const b = calibrate(good)!;
  assert.ok(Math.abs(b.yaw - 0.01) < 1e-9);
  assert.equal(calibrate(good.slice(0, 3)), null);
  assert.equal(calibrate([...good.slice(0, 5), null, null, sampleOf({}, 2), sampleOf({}, 2), sampleOf({}, 2)]), null); // only 5 usable
});

test("small movements are not looking away, large ones are", () => {
  const m = (o: object) => computeMetrics(face(o))!;
  assert.equal(isLookingAway(m({ yaw: 0.05, pitch: 0.03, iris: 0.04 }), BASE, DEFAULT_GAZE), false);
  assert.equal(isLookingAway(m({ yaw: 0.3 }), BASE, DEFAULT_GAZE), true);
  assert.equal(isLookingAway(m({ pitch: 0.25 }), BASE, DEFAULT_GAZE), true);
  assert.equal(isLookingAway(m({ iris: 0.25 }), BASE, DEFAULT_GAZE), true);
  assert.equal(isLookingAway({ yaw: 0, pitch: 0.45, irisX: null }, BASE, DEFAULT_GAZE), false); // no iris data: head only
});

test("a candidate who keeps looking at the screen produces no events", () => {
  assert.deepEqual(run(new GazeTracker(DEFAULT_GAZE, BASE), () => sampleOf(), 60), []);
});

test("a short glance (under 3 seconds) is ignored", () => {
  const events = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => sampleOf(between(t, 5, 7.5) ? AWAY : {}), 20);
  assert.deepEqual(events, []);
});

test("looking away for more than 3 seconds is reported once, with a 3 second duration", () => {
  const events = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => sampleOf(between(t, 5, 9) ? AWAY : {}), 20);
  assert.equal(events.length, 1);
  assert.equal(events[0][1], "looking_away");
  assert.equal(events[0][2], 3);
  assert.ok(events[0][0] >= 8 && events[0][0] <= 8.5, `reported at ${events[0][0]}`);
});

test("a long look-away is reported again every 10 seconds", () => {
  const events = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => sampleOf(t >= 5 ? AWAY : {}), 30);
  assert.deepEqual(events.map((e) => e[2]), [3, 10, 10]);
  assert.ok(Math.abs(events[1][0] - events[0][0] - 10) < 0.2);
});

test("a brief return inside the grace period does not restart the clock", () => {
  const cfg = { ...DEFAULT_GAZE, smoothing: 1 };
  const events = run(new GazeTracker(cfg, BASE), (t) => sampleOf(between(t, 6.5, 6.8) ? {} : t >= 5 ? AWAY : {}), 12);
  assert.equal(events.length, 1);
  assert.ok(events[0][0] < 8.5, `reported at ${events[0][0]}`);
});

test("looking back for longer than the grace period starts a new episode", () => {
  const cfg = { ...DEFAULT_GAZE, smoothing: 1 };
  // 2.9 s away, 1 s back, 2.9 s away: neither stretch reaches 3 seconds
  const split = run(new GazeTracker(cfg, BASE), (t) => sampleOf(between(t, 5, 7.9) || between(t, 8.9, 11.8) ? AWAY : {}), 15);
  assert.deepEqual(split, []);
});

test("no face for 3 seconds is logged once and is not counted as looking away", () => {
  const events = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => (between(t, 5, 12) ? null : sampleOf()), 20);
  assert.deepEqual(events.map((e) => e[1]), ["no_face"]);
  const again = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => (between(t, 2, 6) || between(t, 10, 14) ? null : sampleOf()), 20);
  assert.deepEqual(again.map((e) => e[1]), ["no_face", "no_face"]);
});

test("a second face for 3 seconds is logged once", () => {
  const events = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => sampleOf({}, between(t, 4, 12) ? 2 : 1), 20);
  assert.deepEqual(events.map((e) => e[1]), ["multi_face"]);
});

test("coming back after a look-away allows the next one to be reported", () => {
  const events = run(new GazeTracker(DEFAULT_GAZE, BASE), (t) => sampleOf(between(t, 2, 6) || between(t, 12, 16) ? AWAY : {}), 25);
  assert.deepEqual(events.map((e) => e[1]), ["looking_away", "looking_away"]);
});
