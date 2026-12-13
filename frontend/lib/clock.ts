// One clock for the whole candidate session, in seconds since the candidate agreed to start.
// Integrity events and the camera recording both use it, so a recruiter can jump from an event to the matching
// moment in the video.
let t0: number | null = null;

/** Starts the clock. After a page refresh pass how many seconds of the session had already passed, so event times and the recording keep
 *  one timeline across the refresh. */
export function startSessionClock(alreadyElapsedSeconds = 0): void {
  if (t0 === null) t0 = performance.now() - Math.max(0, alreadyElapsedSeconds) * 1000;
}

export function sessionSeconds(): number {
  return t0 === null ? 0 : (performance.now() - t0) / 1000;
}
