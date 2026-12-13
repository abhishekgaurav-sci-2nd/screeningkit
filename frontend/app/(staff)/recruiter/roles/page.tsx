"use client";
import clsx from "clsx";
import { Briefcase, Pencil, PlusCircle, UserPlus } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { FilterBar, FilterSearch } from "@/components/FilterBar";
import { PrintHeader, SavePdfButton } from "@/components/PrintKit";
import { Badge, EmptyState, Reveal, Spinner, Toast } from "@/components/ui";
import { api } from "@/lib/api";
import { levelLabel } from "@/lib/levels";
import { pdfFileName } from "@/lib/pdfName";
import { useSavePdf } from "@/lib/print";
import { useScope } from "@/lib/scope";

type RoleRow = { id: string; title: string; skills: string[]; secondary_skills: string[]; client_id: string | null; client_name: string; client_req_number: string; level: number; invited: number; created_at: number | null; has_job_description: boolean };
const PAGE = 12;

export default function RolesPage() {
  return <Suspense fallback={<div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>}><Roles /></Suspense>;
}

function Roles() {
  const { href } = useScope();
  const [roles, setRoles] = useState<RoleRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const clientFilter = useSearchParams().get("client");  // from a client's name on the Clients page
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [focusId, setFocusId] = useState<string | null>(null);  // the role just created or saved, marked for a few seconds
  const [flash, setFlash] = useState<string | null>(null);  // "Role created" after the role form saves
  const { printing, save } = useSavePdf(() => pdfFileName(["Roles"]));

  useEffect(() => {
    try {
      const raw = sessionStorage.getItem("roles-flash");
      if (raw) { sessionStorage.removeItem("roles-flash"); const m = JSON.parse(raw) as { message: string; id: string }; setFlash(m.message); setFocusId(m.id); }
    } catch { /* optional */ }
  }, []);
  useEffect(() => {  // bring the role that was just saved into view and mark it for a few seconds
    if (!focusId || !roles) return;
    const index = roles.findIndex((r) => r.id === focusId);
    if (index >= limit) { setLimit(index + 1); return; }  // it is further down than the first page
    document.getElementById(`role-${focusId}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    const id = setTimeout(() => setFocusId(null), 4500);
    return () => clearTimeout(id);
  }, [focusId, roles, limit]);
  useEffect(() => { api<{ roles: RoleRow[] }>("/roles").then((r) => setRoles(r.roles)).catch(() => setFailed(true)); }, []);

  if (failed) return <div className="card"><EmptyState icon={<Briefcase className="h-7 w-7" />} title="Could not load the roles">Check that the backend is running, then reload the page.</EmptyState></div>;
  if (!roles) return <div className="flex min-h-[30vh] items-center justify-center"><Spinner className="h-8 w-8" /></div>;

  const q = query.trim().toLowerCase();
  const matching = roles.filter((r) => (!clientFilter || r.client_id === clientFilter)
    && (!q || r.title.toLowerCase().includes(q) || r.client_name.toLowerCase().includes(q) || r.client_req_number.toLowerCase().includes(q) || r.skills.some((s) => s.includes(q))));  // newest first from the server
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PrintHeader title="Roles" subtitle={`${matching.length} role${matching.length === 1 ? "" : "s"}${clientFilter && matching[0] ? `, client ${matching[0].client_name}` : ""}${q ? `, matching “${query.trim()}”` : ""}, newest first.`} />
      <Reveal className="print:hidden">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h1 className="text-3xl font-extrabold">Roles</h1>
            <p className="mt-1 text-ink-500">{roles.length} role{roles.length === 1 ? "" : "s"}. Edit a role, or invite a candidate to it.</p></div>
          <div className="flex gap-2"><SavePdfButton onClick={save} />
            <Link href={href("/recruiter/roles/new")} className="btn-primary"><PlusCircle className="h-4 w-4" /> New role</Link></div>
        </div>
      </Reveal>
      {roles.length > 5 && (
        <FilterBar shown={`${matching.length} of ${roles.length} shown`}>
          <FilterSearch value={query} onChange={(v) => { setQuery(v); setLimit(PAGE); }} placeholder={`Search ${roles.length} roles by title, client or skill`} label="Search roles" className="sm:w-96" />
        </FilterBar>
      )}
      <div className="card divide-y divide-ink-100">
        {matching.slice(0, printing ? matching.length : limit).map((r) => (  // the PDF lists every role
          <div key={r.id} id={`role-${r.id}`} className={clsx("flex flex-col gap-3 p-4 transition-colors duration-700 sm:flex-row sm:items-center sm:justify-between sm:gap-4 print:flex-row", r.id === focusId && "bg-brand-50 ring-2 ring-inset ring-brand-500")}>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2"><span className="truncate font-bold">{r.title}</span><Badge>{levelLabel(r.level)}</Badge>{r.client_name && <Badge tone="violet">{r.client_name}{r.client_req_number && ` · ${r.client_req_number}`}</Badge>}{!r.has_job_description && <Badge tone="amber">No job description</Badge>}</div>
              <div className="mt-1.5 flex flex-wrap gap-1.5">{r.skills.length ? r.skills.map((s) => <Badge key={s} tone="brand">{s}</Badge>) : <span className="text-xs text-ink-400">No skills</span>}{r.secondary_skills.map((s) => <Badge key={s}>{s}</Badge>)}</div>
              <div className="mt-1 text-xs text-ink-500">{r.invited} candidate{r.invited === 1 ? "" : "s"} invited</div>
            </div>
            <div className="flex shrink-0 gap-2 whitespace-nowrap print:hidden">
              <Link href={href(`/recruiter/roles/${r.id}`)} className="btn-secondary !py-1.5"><Pencil className="h-4 w-4" /> Edit</Link>
              <Link href={href(`/recruiter/invite?role=${r.id}`)} className="btn-primary !py-1.5"><UserPlus className="h-4 w-4" /> Invite a candidate</Link>
            </div>
          </div>
        ))}
        {matching.length === 0 && (roles.length === 0
          ? <EmptyState icon={<Briefcase className="h-7 w-7" />} title="No roles yet">Create the first role, then invite candidates to it.</EmptyState>
          : <p className="p-6 text-sm text-ink-500">No role matches &ldquo;{query}&rdquo;.</p>)}
      </div>
      <Toast message={flash} onDone={() => setFlash(null)} />
      {matching.length > limit && <button className="btn-secondary" onClick={() => setLimit(limit + PAGE)}>Show more ({matching.length - limit} more, newest first)</button>}
    </div>
  );
}
