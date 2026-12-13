/**
 * Turns what the server (or the network) sent back into one plain sentence a person can read. The server sends three kinds of
 * error detail: a short sentence, an object with a reason (kept as it is, the screens read it), and a list of field problems
 * when the data failed its checks. The list is what used to show up as "[object Object]".
 */
export const NETWORK_ERROR = "Could not reach the server. Check your connection and try again.";
export const SERVER_ERROR = "Something went wrong on the server. Try again in a moment.";

type FieldProblem = { type?: string; loc?: (string | number)[]; msg?: string; ctx?: Record<string, unknown> };

const sentenceCase = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** "first_name" becomes "First name"; a field inside a list, such as skills.2, becomes "Skills". */
export function fieldName(loc: (string | number)[] | undefined): string {
  const parts = (loc ?? []).filter((p) => p !== "body" && p !== "query" && p !== "path" && typeof p === "string") as string[];
  return sentenceCase((parts[0] ?? "").replace(/_/g, " ").replace(/ id$/i, ""));
}

function problemText(p: FieldProblem): string {
  const ctx = p.ctx ?? {};
  switch (p.type) {
    case "missing": return "is required";
    case "string_too_short": return Number(ctx.min_length) <= 1 ? "is required" : `needs at least ${ctx.min_length} characters`;
    case "string_too_long": return `can be at most ${ctx.max_length} characters`;
    case "too_short": return Number(ctx.min_length) <= 1 ? "needs at least one item" : `needs at least ${ctx.min_length} items`;
    case "too_long": return `can have at most ${ctx.max_length} items`;
    case "greater_than_equal": return `must be ${ctx.ge} or more`;
    case "less_than_equal": return `must be ${ctx.le} or less`;
    case "greater_than": return `must be more than ${ctx.gt}`;
    case "less_than": return `must be less than ${ctx.lt}`;
    case "int_parsing": case "int_type": case "float_parsing": case "float_type": return "must be a number";
    case "bool_parsing": case "bool_type": return "must be yes or no";
    case "string_type": return "must be text";
    case "string_pattern_mismatch": return "is not in the expected format";
    case "json_invalid": return "could not be read";
    default: return (p.msg ?? "is not valid").replace(/^value error, /i, "").replace(/^./, (c) => c.toLowerCase());
  }
}

/** "Title can be at most 200 characters. Client is required." Several problems are joined; more than three are summarised. */
export function describeProblems(list: FieldProblem[]): string {
  const lines = list.map((p) => { const name = fieldName(p.loc); return name ? `${name} ${problemText(p)}` : sentenceCase(problemText(p)); });
  const unique = Array.from(new Set(lines));
  const shown = unique.slice(0, 3).map((l) => `${l}.`).join(" ");
  return unique.length > 3 ? `${shown} And ${unique.length - 3} more.` : shown;
}

/** What the screens should keep as an error's detail: text stays text, a list of field problems becomes a sentence, a reason object stays as it is. */
export function friendlyDetail(status: number, detail: unknown): unknown {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) return describeProblems(detail as FieldProblem[]);
  if (detail && typeof detail === "object" && Object.keys(detail).length > 0) return detail;
  if (status === 413) return "That is too large to send.";
  if (status === 429) return "Too many tries. Wait a moment and try again.";
  if (status >= 500) return SERVER_ERROR;
  if (status === 404) return "That could not be found.";
  if (status === 403) return "You do not have access to that.";
  return "That did not work. Try again.";
}
