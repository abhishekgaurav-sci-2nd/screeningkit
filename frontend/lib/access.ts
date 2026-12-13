/**
 * Which staff role may open which page. The server refuses every action a role may not do; this decides what a person sees, so someone who
 * types an address by hand gets a clear message instead of a half-working page. Keep it in step with backend/tests/test_rbac.py.
 *
 * Paths here have no "/demo" in front (the sandbox follows the same rules).
 *   admin      everything
 *   recruiter  hiring work (dashboard, clients, roles, candidates, invitations, reports) and the platform rules, read-only
 *   sme        subject-matter expert: the question bank only (reads every question, approves drafts), plus their own account
 */
export type Role = "admin" | "recruiter" | "sme";
const ALL: Role[] = ["admin", "recruiter", "sme"];
const HIRING: Role[] = ["admin", "recruiter"];

// The first matching entry wins, so the more specific paths come first.
const RULES: [string, Role[]][] = [
  ["/admin/questions", ["admin", "sme"]],
  ["/admin/users", ["admin"]],
  ["/admin/audit", ["admin"]],
  ["/admin", HIRING],  // the platform rules: an admin changes them, a recruiter reads them
  ["/account", ALL],
  ["/recruiter", HIRING],
  ["/camera-test", HIRING],
  ["/voice-test", HIRING],
];

/** Who may open this page. A page nobody listed is for admins and recruiters. */
export function rolesFor(path: string): Role[] {
  const clean = path.split("?")[0].replace(/\/+$/, "") || "/";
  for (const [prefix, roles] of RULES) if (clean === prefix || clean.startsWith(prefix + "/")) return roles;
  return HIRING;
}

export const canOpen = (role: Role, path: string) => rolesFor(path).includes(role);

/** The page a person lands on after signing in, and where "back to my page" goes. */
export const homeFor = (role: Role) => (role === "sme" ? "/admin/questions" : "/recruiter");

export const ROLE_NAME: Record<Role, string> = { admin: "Admin", recruiter: "Recruiter", sme: "Subject-matter expert" };
