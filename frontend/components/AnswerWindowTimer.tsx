"use client";
import clsx from "clsx";
import { useEffect, useState } from "react";
import { formatTime } from "./ui";

type Props = {
  deadline: number; // server epoch seconds
  serverTime: number; // server epoch seconds when the deadline was issued
  duration: number;
  warningSeconds: number;
  onClosed: () => void;
  size?: number;
};

/**
 * Ring timer. The server decides when time is up. This component only displays the time left, using the
 * server clock offset so a wrong laptop clock cannot change what the candidate sees.
 */
export function AnswerWindowTimer({ deadline, serverTime, duration, warningSeconds, onClosed, size = 168 }: Props) {
  const [offset] = useState(() => serverTime - Date.now() / 1000);
  const [remaining, setRemaining] = useState(duration);

  useEffect(() => {
    const id = setInterval(() => {
      const left = Math.max(0, deadline - (Date.now() / 1000 + offset));
      setRemaining(left);
      if (left <= 0) {
        clearInterval(id);
        onClosed();
      }
    }, 250);
    return () => clearInterval(id);
  }, [deadline, offset, onClosed]);

  const r = 70;
  const c = 2 * Math.PI * r;
  const fraction = Math.max(0, Math.min(1, remaining / duration));
  const warning = remaining <= warningSeconds;

  return (
    <div role="timer" aria-live={warning ? "assertive" : "off"} className="flex flex-col items-center gap-2">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox="0 0 168 168" aria-hidden="true">
          <circle cx="84" cy="84" r={r} fill="none" stroke="#EDF2F5" strokeWidth="12" />
          <circle cx="84" cy="84" r={r} fill="none" strokeWidth="12" strokeLinecap="round" transform="rotate(-90 84 84)"
            stroke={warning ? "#DC2626" : "#00A7CE"} strokeDasharray={c} strokeDashoffset={c * (1 - fraction)}
            style={{ transition: "stroke 0.3s" }} />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className={clsx("text-3xl font-extrabold tabular-nums", warning ? "text-red-600" : "text-ink-900")}>{formatTime(Math.ceil(remaining))}</span>
          <span className="text-xs text-ink-500">remaining</span>
        </div>
      </div>
      {warning && remaining > 0 && <p className="text-sm font-semibold text-red-600">{Math.ceil(remaining)} seconds left</p>}
    </div>
  );
}
