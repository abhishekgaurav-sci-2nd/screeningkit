import assert from "node:assert/strict";
import { test } from "node:test";
import { ABSENT_CHECKS, MAX_PER_KIND, ObjectSightings, type ObjectFlag } from "./objectDetector.ts";

test("an object seen once is ignored; seen twice in a row it is reported", () => {
  const s = new ObjectSightings();
  assert.deepEqual(s.update(0, ["phone"]), []);
  assert.deepEqual(s.update(2, ["phone"]), ["phone"]);
});

test("an object that stays in view is reported once, not every 30 seconds", () => {
  const s = new ObjectSightings();
  let events = 0;
  for (let t = 0; t < 30 * 60; t += 2) events += s.update(t, ["book"]).length;  // a book on the desk for a 30-minute screening
  assert.equal(events, 1);
});

test("it is reported again only after it has really left the view", () => {
  const s = new ObjectSightings();
  s.update(0, ["laptop"]); assert.deepEqual(s.update(2, ["laptop"]), ["laptop"]);
  s.update(4, []);                                       // out for one check: a flicker, not a new sighting
  assert.deepEqual(s.update(6, ["laptop"]), []);
  for (let i = 0; i < ABSENT_CHECKS; i++) s.update(8 + i * 2, []);   // really gone
  s.update(20, ["laptop"]);
  assert.deepEqual(s.update(22, ["laptop"]), ["laptop"]);  // back: a second sighting
});

test("a gap resets the two-in-a-row rule", () => {
  const s = new ObjectSightings();
  s.update(0, ["laptop"]); s.update(2, []);
  assert.deepEqual(s.update(4, ["laptop"]), []);
});

test("one kind cannot flood the list however often it comes and goes", () => {
  const s = new ObjectSightings();
  let events = 0;
  const flag: ObjectFlag = "phone";
  for (let round = 0; round < 40; round++) {
    s.update(round * 100, [flag]); events += s.update(round * 100 + 2, [flag]).length;
    for (let i = 0; i < ABSENT_CHECKS; i++) s.update(round * 100 + 4 + i * 2, []);
  }
  assert.equal(events, MAX_PER_KIND);
});
