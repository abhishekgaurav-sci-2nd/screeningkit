"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { canOpen, homeFor } from "./access.ts";
import { api, Me } from "./api";
import { safeNext } from "./scope";

/** Where a signed-in person goes: the page they asked for if their role may open it, otherwise their own page. */
export function landing(me: Me, next: string | null): string {
  const home = homeFor(me.user.role);
  const target = safeNext(next, home);
  return canOpen(me.user.role, target) ? target : home;
}

/**
 * For the public pages staff can land on (the home page and the sign-in page). Asks the server whether someone is signed in and, if so,
 * sends them straight to their page. While it asks, `checking` is true: show a spinner, not the page, so a signed-in person never sees the
 * sign-in form or the home page flash by before the move.
 */
export function useSignedInRedirect(): boolean {
  const router = useRouter();
  const [checking, setChecking] = useState(true);
  useEffect(() => {
    let live = true;
    const next = new URLSearchParams(window.location.search).get("next");
    api<Me>("/auth/me")
      .then((me) => { if (live) router.replace(landing(me, next)); })  // stay on the spinner while the move happens
      .catch(() => { if (live) setChecking(false); });
    return () => { live = false; };
  }, [router]);
  return checking;
}
