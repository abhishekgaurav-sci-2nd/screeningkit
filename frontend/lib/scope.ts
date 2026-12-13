"use client";
import { usePathname } from "next/navigation";
import { isDemoPath } from "./api";

/** Whether the page is in the demo sandbox (under /demo), and a helper that keeps links inside the right world. */
export function useScope() {
  const path = usePathname() ?? "";
  const demo = isDemoPath(path);
  const base = demo ? "/demo" : "";
  return { demo, base, href: (p: string) => base + p, path };
}

/** Only follow a "next" address that stays on this site, so a sign-in link cannot send someone elsewhere. */
export function safeNext(next: string | null | undefined, fallback: string): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\\\") || next.startsWith("/login")) return fallback;
  return next;
}
