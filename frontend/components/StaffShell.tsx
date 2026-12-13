"use client";
import clsx from "clsx";
import { AudioLines, Beaker, Briefcase, Camera, ChevronDown, Building2, LayoutDashboard, ListChecks, LogOut, ShieldAlert, Users, Wrench, Settings2, UserCircle2, UserPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useRef, useState } from "react";
import { canOpen, homeFor, ROLE_NAME } from "@/lib/access";
import { api, StaffRole } from "@/lib/api";
import { useScope } from "@/lib/scope";
import { useMe } from "./StaffGate";
import { Avatar, EmptyState, Logo } from "./ui";

type NavItem = { path: string; label: string; labels?: Partial<Record<StaffRole, string>>; icon: typeof Camera; roles: StaffRole[]; exact?: boolean; demoOnly?: boolean; liveOnly?: boolean; tool?: boolean };

const NAV: NavItem[] = [
  { path: "/recruiter", label: "Dashboard", icon: LayoutDashboard, roles: ["admin", "recruiter"], exact: true },
  { path: "/recruiter/clients", label: "Clients", icon: Building2, roles: ["admin", "recruiter"] },
  { path: "/recruiter/roles", label: "Roles", icon: Briefcase, roles: ["admin", "recruiter"] },
  { path: "/recruiter/candidates", label: "Candidates", icon: Users, roles: ["admin", "recruiter"] },
  { path: "/recruiter/invite", label: "Invite candidate", icon: UserPlus, roles: ["admin", "recruiter"] },
  { path: "/admin", label: "Admin", labels: { recruiter: "Rules" }, icon: Settings2, roles: ["admin", "recruiter"] },  // a recruiter reads the rules, an admin changes them
  { path: "/admin/questions", label: "Question bank", icon: ListChecks, roles: ["sme"] },  // an SME's whole workspace; admins reach it from the Admin tabs
  { path: "/camera-test", label: "Camera test", icon: Camera, roles: ["admin", "recruiter"], tool: true },
  { path: "/voice-test", label: "Voice test", icon: AudioLines, roles: ["admin", "recruiter"], liveOnly: true, tool: true },
];

const ROLE_LABEL: Record<StaffRole, string> = { admin: "Admin", recruiter: "Recruiter", sme: "SME" };

/** Header, navigation and the demo banner shared by every staff page, in the real app and in the demo. */
export function StaffShell({ children }: { children: ReactNode }) {
  const { demo, base, path, href } = useScope();
  const { me } = useMe();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const toolsMenu = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (menu.current && !menu.current.contains(e.target as Node)) setOpen(false);
      if (toolsMenu.current && !toolsMenu.current.contains(e.target as Node)) setToolsOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const role = me.user.role;
  const visible = NAV.filter((n) => n.roles.includes(role) && !(n.liveOnly && demo) && !(n.demoOnly && !demo));
  const local = base && path.startsWith(base) ? path.slice(base.length) || "/" : path;  // the page without "/demo" in front
  const allowed = canOpen(role, local);
  const items = visible.filter((n) => !n.tool);  // the everyday pages sit in the bar
  const tools = visible.filter((n) => n.tool);  // checks and the demo sandbox sit under "Tools", so nothing is cut off
  const active = (n: NavItem) => {
    const full = base + n.path;
    return n.exact ? path === full || path.startsWith(base + "/recruiter/sessions") : path === full || path.startsWith(full + "/");
  };

  async function signOut() {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/login");
  }

  return (
    <>
      {demo && (
        <div role="note" className="bg-amber-400 px-4 py-2 text-center text-sm font-semibold text-amber-950 print:hidden">
          Demo sandbox. Everything here is fake and separate from the real application. It is cleared whenever the server restarts.
        </div>
      )}
      <header className="sticky top-0 z-40 bg-gradient-to-r from-brand-900 via-brand-800 to-brand-600 text-white shadow-md print:hidden">
        <div className="mx-auto flex max-w-[90rem] items-center gap-4 px-4 py-3 sm:px-6">
          <Link href={demo ? "/demo" : homeFor(role)} className="flex items-center gap-3" aria-label="Go to my dashboard">
            <Logo size={38} />
            <span className="hidden whitespace-nowrap text-lg font-bold tracking-tight text-white 2xl:inline">Candidate screening</span>
            {demo && <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-800">DEMO</span>}
          </Link>
          <nav className="flex flex-1 items-center gap-1" aria-label="Main">
            {items.map((n) => (
              <Link key={n.path} href={base + n.path}
                className={clsx("flex items-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold transition",
                  active(n) ? "bg-white/20 text-white" : "text-white/80 hover:bg-white/10 hover:text-white")}>
                <n.icon className="h-4 w-4" /><span className="hidden md:inline">{n.labels?.[role] ?? n.label}</span>
              </Link>
            ))}
          </nav>
          {(tools.length > 0 || !demo) && role !== "sme" && (
            <div className="relative" ref={toolsMenu}>
              <button onClick={() => setToolsOpen(!toolsOpen)} aria-haspopup="menu" aria-expanded={toolsOpen}
                className={clsx("flex items-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold transition",
                  tools.some(active) ? "bg-white/20 text-white" : "text-white/80 hover:bg-white/10 hover:text-white")}>
                <Wrench className="h-4 w-4" /><span className="hidden md:inline">Tools</span><ChevronDown className="h-3.5 w-3.5" />
              </button>
              {toolsOpen && (
                <div role="menu" className="card absolute right-0 mt-2 w-60 p-1.5 text-ink-900">
                  {tools.map((n) => (
                    <Link key={n.path} role="menuitem" href={base + n.path} onClick={() => setToolsOpen(false)}
                      className={clsx("flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium hover:bg-ink-100", active(n) && "bg-brand-50 text-brand-700")}>
                      <n.icon className="h-4 w-4" />{n.label}
                    </Link>
                  ))}
                  {!demo && (
                    <>
                      {tools.length > 0 && <div className="my-1 border-t border-ink-100" />}
                      <Link role="menuitem" href="/demo" onClick={() => setToolsOpen(false)}
                        className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-amber-800 hover:bg-amber-50">
                        <Beaker className="h-4 w-4" />Demo sandbox
                      </Link>
                    </>
                  )}
                </div>
              )}
            </div>
          )}
          {demo ? (
            <Link href="/login" className="btn-secondary !py-2 text-sm">Staff sign in</Link>
          ) : (
            <div className="relative" ref={menu}>
              <button className="flex items-center gap-2 rounded-lg p-1.5 hover:bg-white/10" onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open}>
                <Avatar name={me.user.name} size={32} />
                <span className="hidden text-left sm:block"><span className="block text-sm font-semibold leading-tight">{me.user.name}</span>
                  <span className="block text-xs leading-tight text-white/70">{ROLE_LABEL[role]}</span></span>
                <ChevronDown className="h-4 w-4 text-white/70" />
              </button>
              {open && (
                <div role="menu" className="card absolute right-0 mt-2 w-56 p-1.5 text-ink-900">
                  <div className="px-3 py-2 text-xs text-ink-500">{me.user.email}</div>
                  <Link role="menuitem" href="/account" onClick={() => setOpen(false)} className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium hover:bg-ink-100"><UserCircle2 className="h-4 w-4" />Account and security</Link>
                  <button role="menuitem" onClick={signOut} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium hover:bg-ink-100"><LogOut className="h-4 w-4" />Sign out</button>
                </div>
              )}
            </div>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-[90rem] px-4 py-8 sm:px-6">
        {allowed ? children : (
          <div className="card mx-auto max-w-xl">
            <EmptyState icon={<ShieldAlert className="h-7 w-7" />} title="You don't have access to this page">
              Your account is a {ROLE_NAME[role]} account, and this page is for other roles. Ask an admin if you need it.
              <div className="mt-4"><Link href={href(homeFor(role))} className="btn-primary">Go to my page</Link></div>
            </EmptyState>
          </div>
        )}
      </main>
      <footer className="mx-auto max-w-[90rem] px-6 pb-8 text-xs text-ink-400 print:hidden">
        {demo ? "Candidate screening demo sandbox." : "Candidate screening. Candidate data is confidential."}
      </footer>
    </>
  );
}
