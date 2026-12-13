import assert from "node:assert/strict";
import { test } from "node:test";
import { describeProblems, fieldName, friendlyDetail, NETWORK_ERROR, SERVER_ERROR } from "./errors.ts";

test("a too long title becomes a sentence naming the field and the limit", () => {
  const text = friendlyDetail(422, [{ type: "string_too_long", loc: ["body", "title"], msg: "String should have at most 200 characters", ctx: { max_length: 200 } }]);
  assert.equal(text, "Title can be at most 200 characters.");
});

test("an empty required field says it is required, using the field's plain name", () => {
  assert.equal(friendlyDetail(422, [{ type: "string_too_short", loc: ["body", "first_name"], ctx: { min_length: 1 } }]), "First name is required.");
  assert.equal(friendlyDetail(422, [{ type: "missing", loc: ["body", "client_id"] }]), "Client is required.");
});

test("several problems are listed, repeats are dropped and more than three are summarised", () => {
  const one = (name: string) => ({ type: "missing", loc: ["body", name] });
  assert.equal(describeProblems([one("a"), one("a"), one("b")]), "A is required. B is required.");
  assert.equal(describeProblems([one("a"), one("b"), one("c"), one("d"), one("e")]), "A is required. B is required. C is required. And 2 more.");
});

test("numbers and limits are explained in plain words", () => {
  assert.equal(describeProblems([{ type: "greater_than_equal", loc: ["body", "level"], ctx: { ge: 1 } }]), "Level must be 1 or more.");
  assert.equal(describeProblems([{ type: "int_parsing", loc: ["body", "looking_away_limit"] }]), "Looking away limit must be a number.");
  assert.equal(describeProblems([{ type: "too_short", loc: ["body", "skills"], ctx: { min_length: 1 } }]), "Skills needs at least one item.");
});

test("a field inside a list is named by the list", () => {
  assert.equal(fieldName(["body", "skills", 2]), "Skills");
  assert.equal(fieldName(undefined), "");
});

test("a sentence from the server is kept, and a reason object is left for the screens that read it", () => {
  assert.equal(friendlyDetail(409, "This email already belongs to Asha Rao."), "This email already belongs to Asha Rao.");
  const reason = { reason: "email_exists", message: "x" };
  assert.equal(friendlyDetail(409, reason), reason);
});

test("a reply with nothing useful in it still gives a sentence", () => {
  assert.equal(friendlyDetail(500, undefined), SERVER_ERROR);
  assert.equal(friendlyDetail(502, {}), SERVER_ERROR);
  assert.equal(friendlyDetail(404, ""), "That could not be found.");
  assert.equal(friendlyDetail(429, undefined), "Too many tries. Wait a moment and try again.");
  assert.match(NETWORK_ERROR, /Could not reach the server/);
});
