import assert from "node:assert/strict";
import { test } from "node:test";
import { silenceMediapipeInfo } from "./quietMediapipe.ts";

test("only the harmless MediaPipe start-up note is dropped from console.error", () => {
  const seen: unknown[][] = [];
  const real = console.error;
  console.error = (...args: unknown[]) => { seen.push(args); };
  try {
    silenceMediapipeInfo();
    silenceMediapipeInfo();  // a second call must not wrap it again
    console.error("INFO: Created TensorFlow Lite XNNPACK delegate for CPU.");
    console.error("A real problem", 42);
    console.error(new Error("not a string"));
  } finally {
    console.error = real;
  }
  assert.equal(seen.length, 2);
  assert.deepEqual(seen[0], ["A real problem", 42]);
  assert.ok(seen[1][0] instanceof Error);
});
