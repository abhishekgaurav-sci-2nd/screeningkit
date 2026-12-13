"use client";
import clsx from "clsx";
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Client } from "@/lib/api";

/** A dropdown of clients with a search box. Inactive clients are left out, except the one already chosen. */
export function ClientPicker({ id, clients, value, onChange }: { id: string; clients: Client[]; value: string; onChange: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const choices = useMemo(() => clients.filter((c) => c.status === "active" || c.id === value), [clients, value]);
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return choices.filter((c) => !q || c.name.toLowerCase().includes(q) || c.email.toLowerCase().includes(q));
  }, [choices, query]);
  const chosen = clients.find((c) => c.id === value);

  useEffect(() => {
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);

  const pick = (c: Client) => { onChange(c.id); setOpen(false); setQuery(""); };
  return (
    <div ref={box} className="relative">
      <button type="button" id={id} className="input flex items-center justify-between text-left" aria-haspopup="listbox" aria-expanded={open}
        onClick={() => { setOpen(!open); setCursor(0); }}>
        <span className={clsx(!chosen && "text-ink-400")}>{chosen ? chosen.name : "Select a client"}</span>
        <ChevronDown className="h-4 w-4 text-ink-400" />
      </button>
      {open && (
        <div className="absolute z-20 mt-1 w-full rounded-lg border border-ink-200 bg-white p-2 shadow-lift">
          <input autoFocus className="input" type="search" placeholder="Search clients" aria-label="Search clients" value={query}
            onChange={(e) => { setQuery(e.target.value); setCursor(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setCursor(Math.min(cursor + 1, shown.length - 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setCursor(Math.max(cursor - 1, 0)); }
              else if (e.key === "Enter") { e.preventDefault(); if (shown[cursor]) pick(shown[cursor]); }
              else if (e.key === "Escape") setOpen(false);
            }} />
          <ul role="listbox" aria-label="Clients" className="mt-2 max-h-56 overflow-y-auto">
            {shown.map((c, i) => (
              <li key={c.id} role="option" aria-selected={c.id === value}>
                <button type="button" className={clsx("flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-sm hover:bg-brand-50", i === cursor && "bg-brand-50")} onClick={() => pick(c)}>
                  <span><span className="font-semibold">{c.name}</span>{c.status !== "active" && <span className="ml-2 text-xs text-ink-400">Inactive</span>}
                    {c.email && <span className="block text-xs text-ink-500">{c.email}</span>}</span>
                  {c.id === value && <Check className="h-4 w-4 text-brand-600" />}
                </button>
              </li>
            ))}
            {shown.length === 0 && <li className="px-3 py-2 text-sm text-ink-500">{choices.length === 0 ? "No active clients. Add one on the Clients page." : "No client matches your search."}</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
