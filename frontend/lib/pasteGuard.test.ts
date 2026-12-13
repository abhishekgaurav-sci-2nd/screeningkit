import assert from "node:assert/strict";
import { test } from "node:test";
import { mayPaste, noteCopied } from "./pasteGuard.ts";

test("nothing can be pasted until something was copied on the page", () => {
  noteCopied("");
  assert.equal(mayPaste("hello from another app"), false);
});

test("text copied on the page can be pasted, ignoring spacing and line breaks", () => {
  noteCopied("Write a function that\nreturns the sum  of two numbers.");
  assert.equal(mayPaste("Write a function that returns the sum of two numbers."), true);
  assert.equal(mayPaste("  Write a function that returns the sum of two numbers.\n"), true);
});

test("text from anywhere else is refused, even if it was copied before", () => {
  noteCopied("something from the question");
  assert.equal(mayPaste("a solution copied from a website"), false);
  assert.equal(mayPaste("something from the question and more"), false);
});

test("a paste with no text (an image or a file) is not blocked, because there is nothing to insert", () => {
  noteCopied("anything");
  assert.equal(mayPaste(""), true);
  assert.equal(mayPaste("   "), true);
});

test("only the most recent copy counts", () => {
  noteCopied("first");
  noteCopied("second");
  assert.equal(mayPaste("first"), false);
  assert.equal(mayPaste("second"), true);
});
