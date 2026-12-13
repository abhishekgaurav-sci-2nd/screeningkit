"use client";
import clsx from "clsx";
import { Check, ChevronDown, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

export type SearchOption = { value: string; label: string; hint?: string };

/** A dropdown with a search box, used in place of a plain select when the list can grow long. The first option, with value "", is the "all" choice. */
export function SearchSelect({ id, options, value, onChange, label, searchLabel, className }: {
  id?: string; options: SearchOption[]; value: string; onChange: (value: string) => void;
  label: string; searchLabel: string; className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return options.filter((o) => !q || o.label.toLowerCase().includes(q) || (o.hint ?? "").toLowerCase().includes(q));
  }, [options, query]);
  const chosen = options.find((o) => o.value === value);

  useEffect(() => {
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);

  const pick = (o: SearchOption) => { onChange(o.value); setOpen(false); setQuery(""); };
  return (
    <div ref={box} className={clsx("relative", className)}>
      <button type="button" id={id} aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        className="input flex items-center justify-between gap-3 text-left" onClick={() => { setOpen(!open); setCursor(0); }}>
        <span className="truncate">{chosen ? chosen.label : options[0]?.label}</span>
        <ChevronDown className={clsx("h-4 w-4 shrink-0 text-ink-400 transition", open && "rotate-180")} />
      </button>
      {open && (
        <div className="absolute z-30 mt-1 w-full min-w-[18rem] rounded-xl border border-ink-200 bg-white p-2 shadow-lift">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" />
            <input autoFocus className="input pl-9" type="search" placeholder={searchLabel} aria-label={searchLabel} value={query}
              onChange={(e) => { setQuery(e.target.value); setCursor(0); }}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") { e.preventDefault(); setCursor(Math.min(cursor + 1, shown.length - 1)); }
                else if (e.key === "ArrowUp") { e.preventDefault(); setCursor(Math.max(cursor - 1, 0)); }
                else if (e.key === "Enter") { e.preventDefault(); if (shown[cursor]) pick(shown[cursor]); }
                else if (e.key === "Escape") setOpen(false);
              }} />
          </div>
          <ul role="listbox" aria-label={label} className="mt-2 max-h-60 overflow-y-auto">
            {shown.map((o, i) => (
              <li key={o.value || "all"} role="option" aria-selected={o.value === value}>
                <button type="button" onClick={() => pick(o)}
                  className={clsx("flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-sm hover:bg-brand-50", i === cursor && "bg-brand-50", o.value === value && "font-semibold")}>
                  <span className="min-w-0"><span className="block truncate">{o.label}</span>
                    {o.hint && <span className="block truncate text-xs font-normal text-ink-500">{o.hint}</span>}</span>
                  {o.value === value && <Check className="h-4 w-4 shrink-0 text-brand-600" />}
                </button>
              </li>
            ))}
            {shown.length === 0 && <li className="px-3 py-2 text-sm text-ink-500">Nothing matches your search.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
