/**
 * MediaPipe's WebAssembly code reports a harmless start-up note ("INFO: Created TensorFlow Lite XNNPACK delegate for CPU.") through
 * console.error. In development, Next.js turns every console.error into a red error pop-up, so the face and object detectors looked broken
 * when they were fine. This drops that one note and passes every other message through untouched.
 */
const NOTE = "INFO: Created TensorFlow Lite XNNPACK delegate";
let installed = false;

export function silenceMediapipeInfo() {
  if (installed || typeof console === "undefined") return;
  installed = true;
  const original = console.error.bind(console);
  console.error = (...args: unknown[]) => {
    if (typeof args[0] === "string" && args[0].startsWith(NOTE)) return;
    original(...args);
  };
}
