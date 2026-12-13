"use client";
import type { CodingTest } from "@/lib/api";

/** One example test: a call and its result for function tasks, or the input and the expected output for input and output tasks. */
export function ExampleTest({ test, functionName }: { test: CodingTest; functionName: string }) {
  const code = "rounded bg-ink-100 px-1.5 py-0.5 font-mono text-xs";
  if (test.input !== undefined) {
    return (
      <span className="min-w-0 break-words">
        <span className="block text-xs font-semibold uppercase tracking-wide text-ink-400">Input</span>
        <pre className={`${code} mt-0.5 whitespace-pre-wrap`}>{test.input.replace(/\n$/, "") || " "}</pre>
        <span className="mt-1.5 block text-xs font-semibold uppercase tracking-wide text-ink-400">Expected output</span>
        <pre className={`${code} mt-0.5 whitespace-pre-wrap`}>{String(test.expected) || " "}</pre>
      </span>
    );
  }
  return (
    <span className="min-w-0 break-words">
      <code className={code}>{functionName}({(test.args ?? []).map((a) => JSON.stringify(a)).join(", ")})</code>{" "}should return{" "}
      <code className={code}>{JSON.stringify(test.expected)}</code>
    </span>
  );
}
