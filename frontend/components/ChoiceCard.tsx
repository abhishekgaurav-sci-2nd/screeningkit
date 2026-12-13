"use client";
import clsx from "clsx";
import { Check } from "lucide-react";
import { ReactNode } from "react";

/** One of a few equal-sized choices (for example scheduled or 24-hour link). All cards in a group have the same height and layout. */
export function ChoiceCard({ icon, title, text, selected, disabled, onClick }: { icon: ReactNode; title: string; text: string; selected: boolean; disabled?: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={selected} disabled={disabled}
      className={clsx("relative flex h-full items-start gap-3 rounded-xl border-2 p-4 text-left transition",
        disabled ? "cursor-not-allowed border-ink-100 bg-ink-50 opacity-60" : selected ? "border-brand-500 bg-brand-50 shadow-sm" : "border-ink-200 bg-white hover:border-brand-300")}>
      <span className={clsx("flex h-10 w-10 shrink-0 items-center justify-center rounded-lg", selected && !disabled ? "bg-brand-600 text-white" : "bg-ink-100 text-ink-500")}>{icon}</span>
      <span className="min-w-0 flex-1"><span className="block font-bold leading-tight">{title}</span><span className="mt-0.5 block text-sm text-ink-500">{text}</span></span>
      {selected && !disabled && <Check className="h-5 w-5 shrink-0 text-brand-600" aria-hidden />}
    </button>
  );
}

/** The two ways to invite: a date and time, or a test link that works for 24 hours. Used when inviting and when resending. */
export function LinkModePicker({ value, onChange, scheduledIcon, openIcon }: { value: "scheduled" | "open"; onChange: (v: "scheduled" | "open") => void; scheduledIcon: ReactNode; openIcon: ReactNode }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2" role="group" aria-label="How to invite">
      <ChoiceCard icon={scheduledIcon} title="Scheduled" text="Pick a date and time" selected={value === "scheduled"} onClick={() => onChange("scheduled")} />
      <ChoiceCard icon={openIcon} title="24-hour link" text="Valid for 24 hours from now" selected={value === "open"} onClick={() => onChange("open")} />
    </div>
  );
}
