import type { ClipboardEvent, DragEvent } from "react";
import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Pasting during a screening: only text that was copied from this page (the question, an earlier answer, the editor) can be pasted.
 * Text copied from anywhere else is not pasted. A page cannot see where the clipboard came from, so it remembers the last text copied
 * or cut on this page and lets a paste through only when it matches that text.
 */
export const PASTE_REFUSED = "Pasting from outside this page is not allowed. You can paste text copied from the question or from your own answer.";

const clean = (text: string) => text.replace(/\s+/g, " ").trim();
let lastCopied = "";

export function noteCopied(text: string): void {
  lastCopied = clean(text);
}

/** True when pasting this text is allowed: nothing to paste, or the same text that was last copied on this page. */
export function mayPaste(text: string): boolean {
  const t = clean(text);
  return t === "" || (lastCopied !== "" && t === lastCopied);
}

function selectedText(target: EventTarget | null): string {
  if (target && typeof (target as HTMLTextAreaElement).selectionStart === "number" && "value" in (target as object)) {
    const el = target as HTMLTextAreaElement;
    return el.value.slice(el.selectionStart ?? 0, el.selectionEnd ?? 0);
  }
  return typeof window !== "undefined" ? window.getSelection()?.toString() ?? "" : "";
}

let installed = 0;
function track(e: Event) {
  const text = selectedText(e.target);
  if (text) noteCopied(text);
}

/**
 * Handlers for a text box that may only take text copied from this page. `notice` is the message to show after a paste or drop
 * was refused. The refused attempt is still reported to the server by the integrity monitor, so a reviewer sees it.
 */
export function usePasteGuard() {
  const [notice, setNotice] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {  // remember what is copied or cut on this page (one pair of listeners, however many boxes use the guard)
    if (installed++ === 0) {
      document.addEventListener("copy", track, true);
      document.addEventListener("cut", track, true);
    }
    return () => {
      if (--installed === 0) {
        document.removeEventListener("copy", track, true);
        document.removeEventListener("cut", track, true);
      }
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const refuse = useCallback(() => {
    setNotice(PASTE_REFUSED);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setNotice(null), 7000);
  }, []);

  const onPaste = useCallback((e: ClipboardEvent<HTMLElement>) => {
    if (!mayPaste(e.clipboardData.getData("text"))) { e.preventDefault(); refuse(); }
  }, [refuse]);

  const onDrop = useCallback((e: DragEvent<HTMLElement>) => {  // text dragged in from another window is a paste too
    const text = e.dataTransfer.getData("text");
    if (text && !mayPaste(text)) { e.preventDefault(); refuse(); }
  }, [refuse]);

  return { onPaste, onDrop, notice };
}
