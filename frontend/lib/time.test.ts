import assert from "node:assert/strict";
import { test } from "node:test";
import { formatIst, istInput, istToIso } from "./time.ts";

const FIVE_PM_IST = Date.UTC(2026, 11, 3, 11, 30);  // 11:30 UTC is 5:00 PM in India

test("times are shown in IST with the zone named, whatever the browser's time zone is", () => {
  assert.equal(formatIst(FIVE_PM_IST / 1000), "3 Dec 2026, 5:00 PM IST");
  assert.equal(formatIst(FIVE_PM_IST / 1000, { weekday: "short", day: "numeric", month: "short" }), "Thu, 3 Dec, 5:00 PM IST");
  assert.equal(formatIst(Date.UTC(2026, 11, 3, 18, 30) / 1000), "4 Dec 2026, 12:00 AM IST");  // the date moves with the zone
  assert.equal(formatIst(Date.UTC(2026, 11, 3, 6, 30) / 1000), "3 Dec 2026, 12:00 PM IST");
});

test("a date and time typed in the form is read as IST", () => {
  assert.equal(istToIso("2026-12-03T17:00"), "2026-12-03T11:30:00.000Z");
  assert.equal(istInput(FIVE_PM_IST), "2026-12-03T17:00");
  assert.equal(istInput(Date.UTC(2026, 11, 3, 18, 30)), "2026-12-04T00:00");
  assert.equal(istToIso(istInput(FIVE_PM_IST)), new Date(FIVE_PM_IST).toISOString());
});
