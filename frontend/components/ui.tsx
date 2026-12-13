"use client";
import clsx from "clsx";
import { formatIst } from "@/lib/time";
import { animate, AnimatePresence, motion, useMotionValue, useTransform } from "framer-motion";
import { Loader2, X } from "lucide-react";
import Image from "next/image";
import { ReactNode, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { Status } from "@/lib/api";

export function Logo({ size = 36, className }: { size?: number; className?: string }) {
  return (
    <Image
      src="/screenkit-logo.png"
      alt="ScreenKit"
      width={size}
      height={size}
      priority
      className={clsx("rounded-lg", className)}
    />
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx("h-5 w-5 animate-spin text-brand-600", className)} aria-label="Loading" />;
}

/** Fades and lifts children in. Use for pages and cards. */
export function Reveal({ children, delay = 0, className }: { children: ReactNode; delay?: number; className?: string }) {
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, delay, ease: "easeOut" }}
    >
      {children}
    </motion.div>
  );
}

/** Number that counts up to its value. */
export function CountUp({ value }: { value: number }) {
  const mv = useMotionValue(0);
  const rounded = useTransform(mv, (v) => Math.round(v));
  const [text, setText] = useState("0");
  useEffect(() => {
    const unsub = rounded.on("change", (v) => setText(String(v)));
    const controls = animate(mv, value, { duration: 0.8, ease: "easeOut" });
    return () => {
      unsub();
      controls.stop();
    };
  }, [value, mv, rounded]);
  return <span>{text}</span>;
}

export function StatCard({ label, value, icon, tone = "brand", delay = 0 }: {
  label: string; value: number; icon: ReactNode; tone?: "brand" | "green" | "amber" | "red"; delay?: number;
}) {
  const tones = {
    brand: "bg-brand-50 text-brand-700",
    green: "bg-emerald-50 text-emerald-700",
    amber: "bg-amber-50 text-amber-700",
    red: "bg-red-50 text-red-700",
  };
  return (
    <Reveal delay={delay}>
      <div className="card flex items-center gap-4 p-5 transition hover:-translate-y-0.5 hover:shadow-lift">
        <div className={clsx("flex h-12 w-12 items-center justify-center rounded-xl", tones[tone])}>{icon}</div>
        <div>
          <div className="text-3xl font-bold tabular-nums text-ink-900"><CountUp value={value} /></div>
          <div className="text-sm text-ink-500">{label}</div>
        </div>
      </div>
    </Reveal>
  );
}

const STATUS_STYLE: Record<Status, { label: string; cls: string }> = {
  invited: { label: "Invited", cls: "bg-ink-100 text-ink-600" },
  opened: { label: "Link opened", cls: "bg-sky-50 text-sky-700" },
  mcq: { label: "Knowledge questions", cls: "bg-amber-50 text-amber-700" },
  interview: { label: "In interview", cls: "bg-brand-50 text-brand-700" },
  coding: { label: "Coding", cls: "bg-violet-50 text-violet-700" },
  completed: { label: "Completed", cls: "bg-emerald-50 text-emerald-700" },
  ended: { label: "Session ended", cls: "bg-red-50 text-red-700" },
  incomplete: { label: "Not completed", cls: "bg-yellow-50 text-yellow-800" },
  no_show: { label: "Did not appear", cls: "bg-orange-50 text-orange-700" },
};
export const statusLabel = (status: Status) => STATUS_STYLE[status].label;
export const STATUS_COLOR: Record<Status, string> = {
  invited: "#B7C6CF", opened: "#38BDF8", mcq: "#F59E0B", interview: "#00A7CE", coding: "#8B5CF6", completed: "#10B981", incomplete: "#EAB308", ended: "#EF4444", no_show: "#F97316",
};

export function StatusBadge({ status }: { status: Status }) {
  const s = STATUS_STYLE[status];
  return <span className={clsx("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold", s.cls)}>
    <span className="h-1.5 w-1.5 rounded-full bg-current" />{s.label}
  </span>;
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "brand" | "green" | "amber" | "red" | "violet" }) {
  const tones = {
    neutral: "bg-ink-100 text-ink-600", brand: "bg-brand-50 text-brand-700", green: "bg-emerald-50 text-emerald-700",
    amber: "bg-amber-50 text-amber-700", red: "bg-red-50 text-red-700", violet: "bg-violet-50 text-violet-700",
  };
  return <span className={clsx("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold", tones[tone])}>{children}</span>;
}

export function Avatar({ name, size = 36 }: { name: string; size?: number }) {
  const initials = name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  return (
    <div style={{ width: size, height: size }}
      className="flex shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-brand-400 to-brand-700 text-xs font-bold text-white">
      {initials}
    </div>
  );
}

const LIMIT_STOPS: [number, [number, number, number]][] = [  // how full the bar is, and its colour: blue, then amber as the limit nears, then red at the limit
  [0, [0, 167, 206]], [0.55, [0, 167, 206]], [0.6, [245, 158, 11]], [0.8, [249, 115, 22]], [1, [239, 68, 68]],
];

/** The colour for a count against its limit: it stays blue while there is room, turns amber as the limit approaches, and red once it is reached. */
export function limitColor(value: number, max: number): string {
  const r = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  let i = 1;
  while (i < LIMIT_STOPS.length - 1 && r > LIMIT_STOPS[i][0]) i++;
  const [r0, c0] = LIMIT_STOPS[i - 1];
  const [r1, c1] = LIMIT_STOPS[i];
  const t = r1 === r0 ? 1 : (r - r0) / (r1 - r0);
  const [rr, gg, bb] = c0.map((c, k) => Math.round(c + (c1[k] - c) * t));
  return `rgb(${rr}, ${gg}, ${bb})`;
}

export function ProgressBar({ value, max, tone = "brand" }: { value: number; max: number; tone?: "brand" | "green" | "limit" }) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  const color = tone === "limit" ? limitColor(value, max) : undefined;
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-ink-100" role="progressbar" aria-valuenow={value} aria-valuemax={max}>
      <motion.div className={clsx("h-full rounded-full", !color && (tone === "green" ? "bg-emerald-500" : "bg-brand-500"))}
        initial={{ width: 0, ...(color ? { backgroundColor: color } : {}) }} animate={{ width: `${pct}%`, ...(color ? { backgroundColor: color } : {}) }}
        transition={{ duration: 0.6, ease: "easeOut" }} />
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; icon?: ReactNode; badge?: string | number }[]; value: T; onChange: (id: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-ink-200">
      {tabs.map((t) => {
        const active = t.id === value;
        return (
          <button key={t.id} role="tab" aria-selected={active} onClick={() => onChange(t.id)}
            className={clsx("relative flex items-center gap-2 whitespace-nowrap px-4 py-3 text-sm font-semibold transition",
              active ? "text-brand-700" : "text-ink-500 hover:text-ink-800")}>
            {t.icon}{t.label}
            {t.badge !== undefined && <span className="rounded-full bg-ink-100 px-1.5 text-xs text-ink-600">{t.badge}</span>}
            {active && <motion.span layoutId="tab-underline" className="absolute inset-x-0 -bottom-px h-0.5 bg-brand-600" />}
          </button>
        );
      })}
    </div>
  );
}

/** A dialog that never grows past the screen: the title stays put and the content scrolls when it is long. `wide` is for long forms. */
export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  if (typeof document === "undefined") return null;
  return createPortal(  // drawn on the page body, so a dialog opened from inside a form is never a form inside a form
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 flex items-center justify-center bg-ink-900/50 p-4 backdrop-blur-sm"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose}>
          <motion.div role="dialog" aria-modal="true" aria-label={title} className={clsx("card flex max-h-[calc(100dvh-2rem)] w-full flex-col overflow-hidden", wide ? "max-w-xl" : "max-w-md")}
            initial={{ y: 20, scale: 0.97 }} animate={{ y: 0, scale: 1 }} exit={{ y: 10, opacity: 0 }}
            onClick={(e) => e.stopPropagation()}>
            <div className="flex shrink-0 items-center justify-between px-6 pb-4 pt-6">
              <h2 className="text-lg font-bold">{title}</h2>
              <button onClick={onClose} className="btn-ghost !p-1.5" aria-label="Close"><X className="h-5 w-5" /></button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6">{children}</div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-50 text-brand-600">{icon}</div>
      <h3 className="text-base font-semibold text-ink-800">{title}</h3>
      {children && <div className="max-w-sm text-sm text-ink-500">{children}</div>}
    </div>
  );
}

/** Small toast shown at the bottom of the screen. */
export function Toast({ message, onDone }: { message: string | null; onDone: () => void }) {
  useEffect(() => {
    if (!message) return;
    const id = setTimeout(onDone, 3500);
    return () => clearTimeout(id);
  }, [message, onDone]);
  return (
    <AnimatePresence>
      {message && (
        <motion.div role="status" className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-xl bg-ink-900 px-5 py-3 text-sm font-medium text-white shadow-lift"
          initial={{ y: 30, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 20, opacity: 0 }}>
          {message}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function formatTime(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

/** A full date and time with the year, for records that live a long time (for example when a question was uploaded). */
export function formatWhen(epochSeconds: number): string {
  return formatIst(epochSeconds);
}

export function formatSlot(epochSeconds: number): string {
  return formatIst(epochSeconds, { day: "numeric", month: "short", year: "numeric" });
}
