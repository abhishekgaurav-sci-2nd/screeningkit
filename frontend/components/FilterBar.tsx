import clsx from "clsx";
import { Search, SlidersHorizontal } from "lucide-react";
import { ReactNode } from "react";

/** The bar above a list that holds its filters (`bare`: inside a card already, so no card of its own): a "Filters" label, the controls, and how many rows are showing. Never printed. */
export function FilterBar({ shown, children, bare }: { shown?: string; children: ReactNode; bare?: boolean }) {
  return (
    <div role="search" className={clsx("flex flex-wrap items-center gap-x-4 gap-y-3 bg-ink-50/80 px-4 py-3 print:hidden", bare ? "rounded-xl border border-ink-200" : "card")}>
      <span className="flex items-center gap-2 font-label text-xs font-semibold uppercase tracking-wider text-ink-500"><SlidersHorizontal className="h-4 w-4" />Filters</span>
      {children}
      {shown && <span className="ml-auto text-sm text-ink-500" aria-live="polite">{shown}</span>}
    </div>
  );
}

/** The search box inside a FilterBar. */
export function FilterSearch({ value, onChange, placeholder, label, className }: { value: string; onChange: (v: string) => void; placeholder: string; label: string; className?: string }) {
  return (
    <div className={clsx("relative w-full sm:w-80", className)}>
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" />
      <input className="input pl-9" type="search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={label} />
    </div>
  );
}
