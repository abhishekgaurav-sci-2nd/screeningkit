import assert from "node:assert/strict";
import { test } from "node:test";
import { canOpen, homeFor, rolesFor } from "./access.ts";

test("an admin can open every page", () => {
  for (const p of ["/recruiter", "/recruiter/clients/abc", "/admin", "/admin/questions", "/admin/users", "/admin/audit", "/account", "/camera-test", "/voice-test"]) {
    assert.ok(canOpen("admin", p), p);
  }
});

test("a recruiter does the hiring work and reads the platform rules, but cannot open users, audit log or question bank", () => {
  for (const p of ["/recruiter", "/recruiter/candidates", "/recruiter/sessions/x", "/recruiter/roles/new", "/admin", "/account", "/camera-test", "/voice-test"]) {
    assert.ok(canOpen("recruiter", p), p);
  }
  for (const p of ["/admin/users", "/admin/audit", "/admin/questions", "/admin/questions/x"]) assert.ok(!canOpen("recruiter", p), p);
});

test("an SME can open only the question bank and their own account", () => {
  assert.ok(canOpen("sme", "/admin/questions"));
  assert.ok(canOpen("sme", "/account"));
  for (const p of ["/recruiter", "/recruiter/candidates", "/recruiter/sessions/x", "/admin", "/admin/users", "/admin/audit", "/camera-test", "/voice-test"]) {
    assert.ok(!canOpen("sme", p), p);
  }
});

test("a longer path wins over a shorter one, and look-alike names do not match", () => {
  assert.deepEqual(rolesFor("/admin/questions"), ["admin", "sme"]);
  assert.deepEqual(rolesFor("/admin/usersX"), ["admin", "recruiter"]);  // not /admin/users: falls back to the /admin rule
  assert.ok(!canOpen("sme", "/administrator"));
  assert.ok(canOpen("admin", "/admin/audit/"));
  assert.ok(!canOpen("recruiter", "/admin/audit/?x=1"));
});

test("a page nobody listed is for admins and recruiters only", () => {
  assert.deepEqual(rolesFor("/something-new"), ["admin", "recruiter"]);
  assert.ok(!canOpen("sme", "/something-new"));
});

test("each role lands on a page it can open", () => {
  for (const r of ["admin", "recruiter", "sme"] as const) assert.ok(canOpen(r, homeFor(r)), r);
  assert.equal(homeFor("sme"), "/admin/questions");
});
