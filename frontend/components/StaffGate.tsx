"use client";
import { usePathname, useRouter } from "next/navigation";
import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, ApiError, Me } from "@/lib/api";
import { useScope } from "@/lib/scope";
import { Spinner } from "./ui";

type MeState = { me: Me; refresh: () => Promise<void> };
const MeContext = createContext<MeState | null>(null);

export function useMe(): MeState {
  const value = useContext(MeContext);
  if (!value) throw new Error("useMe must be used inside StaffGate");
  return value;
}

/**
 * Staff pages are for signed-in staff. This asks the server who is signed in, sends anyone else to the sign-in page,
 * and keeps people on the account page until they have changed a temporary password or set up two-step sign-in
 * when it is required. The demo sandbox has no sign-in: the server answers as a demo visitor.
 * The pages hold no data themselves: every request is checked again by the server.
 */
export function StaffGate({ children }: { children: ReactNode }) {
  const { demo } = useScope();
  const router = useRouter();
  const path = usePathname() ?? "";
  const [me, setMe] = useState<Me | null>(null);

  const toSignIn = useCallback(() => router.replace(`/login?next=${encodeURIComponent(path)}`), [router, path]);

  const refresh = useCallback(async () => {
    try {
      setMe(await api<Me>("/auth/me"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) toSignIn();
    }
  }, [toSignIn]);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    window.addEventListener("screenkit:unauthorized", toSignIn);
    return () => window.removeEventListener("screenkit:unauthorized", toSignIn);
  }, [toSignIn]);

  useEffect(() => {
    if (!me || demo || path.startsWith("/account")) return;
    if (me.user.must_change_password) router.replace("/account?reason=password");
    else if (me.mfa_setup_required) router.replace("/account?reason=mfa");
  }, [me, demo, path, router]);

  if (!me) return <div className="flex min-h-[60vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;
  return <MeContext.Provider value={{ me, refresh }}>{children}</MeContext.Provider>;
}
