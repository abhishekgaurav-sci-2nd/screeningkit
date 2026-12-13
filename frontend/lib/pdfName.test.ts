import assert from "node:assert/strict";
import { test } from "node:test";
import { pdfFileName } from "./pdfName.ts";

const DAY = new Date(2026, 11, 7);  // 7 December 2026, local time

test("the parts are joined, spaces become hyphens and the date comes last", () => {
  assert.equal(pdfFileName(["Candidate report", "Jane Doe", "Backend Engineer"], DAY), "Candidate-report_Jane-Doe_Backend-Engineer_2026-12-07");
});

test("characters that file systems refuse are removed", () => {
  assert.equal(pdfFileName(["Clients: A/B", 'Who "is" this?'], DAY), "Clients-AB_Who-is-this_2026-12-07");
});

test("empty and missing parts are skipped", () => {
  assert.equal(pdfFileName(["Audit log", "", null, undefined], DAY), "Audit-log_2026-12-07");
  assert.equal(pdfFileName([], DAY), "2026-12-07");
});

test("a very long name is cut but the date stays", () => {
  const name = pdfFileName(["x".repeat(300)], DAY);
  assert.ok(name.endsWith("_2026-12-07"));
  assert.ok(name.length <= 112);
});

test("extra spaces and tabs collapse to one hyphen", () => {
  assert.equal(pdfFileName(["  Jane \t  Doe  "], DAY), "Jane-Doe_2026-12-07");
});
