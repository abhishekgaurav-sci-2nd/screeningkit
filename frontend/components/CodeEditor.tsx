"use client";
import { ChangeEvent, ClipboardEvent, KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { InputEventOut } from "@/lib/api";
import { usePasteGuard } from "@/lib/pasteGuard";

type Props = {
  value: string;
  onChange: (code: string) => void;
  /** Receives batches of input events. Paste and typing are logged (F33). A paste of text from outside the page is refused (see lib/pasteGuard.ts). */
  onInputEvents: (events: InputEventOut[]) => void;
  startedAt: number; // Date.now() when the coding step started, for event timestamps
  disabled?: boolean;
};

const MIN_HEIGHT = 260;  // px: never smaller than this when fitting to the window
const RESERVE_BELOW = 110;  // px kept free under the editor for the Run and Submit buttons

/**
 * Dark editor with a line-number gutter. It fills the window from where it starts down to the buttons, follows the window when it is
 * resized, and the candidate can drag its bottom corner to make it taller or shorter (after that it stays as they set it). POC choice: a textarea works offline and behind the corporate
 * network. The plan is Monaco in the MVP. Events are buffered and flushed every 10 seconds.
 */
export function CodeEditor({ value, onChange, onInputEvents, startedAt, disabled }: Props) {
  const gutter = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(340);
  const userSized = useRef(false);  // the candidate dragged the corner: stop fitting to the window
  const lastFit = useRef(0);
  const buffer = useRef<InputEventOut[]>([]);
  const previous = useRef(value);
  const guard = usePasteGuard();  // only text copied from this page can be pasted

  const seconds = () => (Date.now() - startedAt) / 1000;

  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const fit = () => {
      if (userSized.current) return;
      const top = el.getBoundingClientRect().top + window.scrollY;  // where the editor starts on the page
      const next = Math.max(MIN_HEIGHT, Math.round(window.innerHeight - top - RESERVE_BELOW));
      lastFit.current = next;
      setHeight(next);
    };
    fit();
    window.addEventListener("resize", fit);
    const watch = new ResizeObserver(() => {  // a size we did not set is the candidate dragging the corner
      if (Math.abs(el.getBoundingClientRect().height - lastFit.current) > 3) userSized.current = true;
    });
    watch.observe(el);
    return () => { window.removeEventListener("resize", fit); watch.disconnect(); };
  }, []);

  useEffect(() => {
    const pending = buffer.current; // the array is never replaced, only emptied
    const id = setInterval(() => {
      if (pending.length === 0) return;
      onInputEvents(pending.splice(0));
    }, 10_000);
    return () => {
      clearInterval(id);
      if (pending.length) onInputEvents(pending.splice(0));
    };
  }, [onInputEvents]);

  function change(e: ChangeEvent<HTMLTextAreaElement>) {
    const next = e.target.value;
    const delta = next.length - previous.current.length;
    const inputType = (e.nativeEvent as InputEvent).inputType ?? "";
    previous.current = next;
    onChange(next);
    if (inputType === "insertFromPaste" || inputType === "insertFromDrop") return; // logged by onPaste
    if (delta > 0) buffer.current.push({ t: seconds(), kind: delta <= 3 ? "type" : "other", chars: delta });
    else if (delta < 0) buffer.current.push({ t: seconds(), kind: "delete", chars: 0 });
  }

  function paste(e: ClipboardEvent<HTMLTextAreaElement>) {
    guard.onPaste(e);  // refuses text from outside this page; the attempt is still logged below
    buffer.current.push({ t: seconds(), kind: "paste", chars: e.clipboardData.getData("text").length });
  }

  function keyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key !== "Tab") return; // keep Tab inside the editor as two spaces
    e.preventDefault();
    const el = e.currentTarget;
    const { selectionStart: a, selectionEnd: b } = el;
    const next = el.value.slice(0, a) + "  " + el.value.slice(b);
    previous.current = next;
    onChange(next);
    buffer.current.push({ t: seconds(), kind: "type", chars: 2 });
    requestAnimationFrame(() => el.setSelectionRange(a + 2, a + 2));
  }

  const lines = value.split("\n").length;
  return (
    <div className="overflow-hidden rounded-2xl border border-ink-800 bg-ink-900 shadow-card">
      <div className="flex items-center justify-between border-b border-ink-700 px-4 py-2 text-xs text-ink-300">
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-red-400" /><span className="h-2.5 w-2.5 rounded-full bg-amber-400" /><span className="h-2.5 w-2.5 rounded-full bg-emerald-400" /><span className="ml-3">solution.js</span></span>
        <span>{lines} lines · Tab inserts two spaces</span>
      </div>
      {guard.notice && <div role="alert" className="border-b border-amber-300 bg-amber-100 px-4 py-2 text-xs font-semibold text-amber-900">{guard.notice}</div>}
      <div ref={body} className="flex overflow-hidden font-mono text-sm" style={{ height, minHeight: MIN_HEIGHT, resize: "vertical" }}>
        <div ref={gutter} aria-hidden="true" className="select-none overflow-hidden bg-ink-800/60 px-3 py-3 text-right leading-6 text-ink-500">
          {Array.from({ length: lines }, (_, i) => <div key={i}>{i + 1}</div>)}
        </div>
        <textarea
          aria-label="Code editor" value={value} disabled={disabled} spellCheck={false}
          onChange={change} onPaste={paste} onDrop={guard.onDrop} onKeyDown={keyDown}
          onScroll={(e) => gutter.current && (gutter.current.scrollTop = e.currentTarget.scrollTop)}
          className="min-h-0 flex-1 resize-none whitespace-pre bg-transparent p-3 leading-6 text-ink-100 caret-brand-300 outline-none"
          style={{ tabSize: 2 }}
        />
      </div>
    </div>
  );
}
