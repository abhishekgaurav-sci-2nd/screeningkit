"use client";
import clsx from "clsx";
import Link from "next/link";
import { ReactNode } from "react";
import { useMe } from "@/components/StaffGate";
import { useScope } from "@/lib/scope";

export default function AdminLayout({ children }: { children: ReactNode }) {
  const { demo, base, path } = useScope();
  const { me } = useMe();
  const tabs = [
    { path: "/admin", label: "Settings", show: me.user.role !== "sme" },  // a recruiter reads the rules
    { path: "/admin/questions", label: "Question bank", show: me.user.role === "admin" || me.user.role === "sme" },
    { path: "/admin/users", label: "Users", show: !demo && me.user.role === "admin" },
    { path: "/admin/audit", label: "Audit log", show: !demo && me.user.role === "admin" },
  ].filter((t) => t.show);
  return (
    <div className="space-y-6">
      {tabs.length > 1 && (
        <nav className="flex gap-1 border-b border-ink-200 print:hidden" aria-label="Admin sections">
          {tabs.map((t) => (
            <Link key={t.path} href={base + t.path} className={clsx("-mb-px border-b-2 px-4 py-2.5 text-sm font-semibold transition",
              path === base + t.path ? "border-brand-600 text-brand-700" : "border-transparent text-ink-500 hover:text-ink-800")}>{t.label}</Link>
          ))}
        </nav>
      )}
      {children}
    </div>
  );
}
