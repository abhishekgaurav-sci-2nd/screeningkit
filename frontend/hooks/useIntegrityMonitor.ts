"use client";
import { useEffect, useRef } from "react";
import { api, IntegrityOutcome } from "@/lib/api";
import { sessionSeconds } from "@/lib/clock";

/** Sends one integrity event to the server and passes a counted outcome (warning or session end) to the caller. */
export function reportIntegrityEvent(sessionId: string, type: string, duration: number, onOutcome: (o: IntegrityOutcome) => void) {
  return api<IntegrityOutcome>(`/sessions/${sessionId}/events`, {
    method: "POST",
    body: JSON.stringify({ type, t: sessionSeconds(), duration }),
  })
    .then((o) => o.counted && onOutcome(o))
    .catch(() => undefined);
}

/** Used until the session says how long away from the window ends the test (the Admin setting). The server decides. */
const DEFAULT_AWAY_LIMIT_SECONDS = 10;

/**
 * Reports tab and window switches (F38) and paste events (F33, logged not blocked) to the server. The server owns
 * the counts and the decision to end the session. Camera events (looking away, no face) use the same endpoint.
 */
export function useIntegrityMonitor(sessionId: string | null, active: boolean, onOutcome: (o: IntegrityOutcome) => void, awayLimitSeconds: number = DEFAULT_AWAY_LIMIT_SECONDS) {
  const callback = useRef(onOutcome);
  callback.current = onOutcome;

  useEffect(() => {
    if (!sessionId || !active) return;
    const post = (type: string) => void reportIntegrityEvent(sessionId, type, 0, (o) => callback.current(o));

    // Leaving counts one switch at once. The time away is reported when the candidate returns, and if they are
    // still away after awayLimitSeconds the server ends the session (it makes the decision from the duration).
    let awaySince: number | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const report = (type: string, duration: number) => void reportIntegrityEvent(sessionId, type, duration, (o) => callback.current(o));
    const onAway = () => {
      if (awaySince !== null) return;  // visibilitychange and blur often fire together: one switch
      awaySince = Date.now();
      report("tab_switch", 0);
      timer = setTimeout(() => report("tab_away", awayLimitSeconds), awayLimitSeconds * 1000);
    };
    const onBack = () => {
      if (awaySince === null || document.visibilityState === "hidden") return;
      const seconds = (Date.now() - awaySince) / 1000;
      awaySince = null;
      clearTimeout(timer);
      report("tab_away", Math.round(seconds * 10) / 10);
    };
    const onVisibility = () => (document.visibilityState === "hidden" ? onAway() : onBack());
    const onPaste = () => post("paste");

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", onAway);
    window.addEventListener("focus", onBack);
    document.addEventListener("paste", onPaste);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", onAway);
      window.removeEventListener("focus", onBack);
      document.removeEventListener("paste", onPaste);
    };
  }, [sessionId, active, awayLimitSeconds]);
}
