import assert from "node:assert/strict";
import test from "node:test";

import { afterAck, decimate, GAP_AFTER_ACK_MS, LiveListener, playAck, preloadClips, speakSentences } from "./voicePipeline.ts";

// Small fakes for the browser pieces the listener uses, so its close handling can be tested without a browser.
class FakeSocket {
  static OPEN = 1;
  static last: FakeSocket;
  readyState = 0;
  binaryType = "";
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  sent: unknown[] = [];
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeSocket.last = this;
    queueMicrotask(() => { this.readyState = 1; this.onopen?.(); });
  }
  send(x: unknown) { this.sent.push(x); }
  close() { this.readyState = 3; this.onclose?.(); }
  serverSays(e: object) { this.onmessage?.({ data: JSON.stringify(e) }); }
}
let failWorklet = false;
class FakeAudioContext {
  sampleRate = 48000;
  audioWorklet = { addModule: async (): Promise<void> => { if (failWorklet) throw new Error("no worklet"); } };
  createMediaStreamSource() { return { connect() { /* tap */ } }; }
  async close() { /* nothing to free */ }
}
class FakeNode { port = { onmessage: null }; disconnect() { /* nothing */ } }

function install(opts: { failWorklet?: boolean } = {}) {
  const g = globalThis as Record<string, unknown>;
  g.WebSocket = FakeSocket;
  failWorklet = Boolean(opts.failWorklet);
  g.AudioContext = FakeAudioContext;
  g.AudioWorkletNode = FakeNode;
  g.URL = Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined });
}

test("a connection that drops mid-answer is reported as lost, not as a finished answer", async () => {
  install();
  const seen: string[] = [];
  const l = new LiveListener();
  const ok = await l.start({} as MediaStream, "ws://x/listen/0", {
    onEnded: () => seen.push("ended"),
    onLost: () => seen.push("lost"),
  });
  assert.equal(ok, true);
  FakeSocket.last.readyState = 3;
  FakeSocket.last.onclose?.();  // Wi-Fi drops, the backend restarts, ...
  assert.deepEqual(seen, ["lost"]);
});

test("when the server says the answer is over, that is the end, and the close that follows is ignored", async () => {
  install();
  const seen: string[] = [];
  const l = new LiveListener();
  await l.start({} as MediaStream, "ws://x/listen/0", { onEnded: (r) => seen.push("ended:" + r), onLost: () => seen.push("lost") });
  FakeSocket.last.serverSays({ type: "ended", reason: "silence", transcript: "I would profile first." });
  FakeSocket.last.onclose?.();
  assert.deepEqual(seen, ["ended:silence"]);
});

test("a failed microphone setup falls back without ever submitting an answer", async () => {
  install({ failWorklet: true });
  const seen: string[] = [];
  const l = new LiveListener();
  const ok = await l.start({} as MediaStream, "ws://x/listen/0", { onEnded: () => seen.push("ended"), onLost: () => seen.push("lost") });
  assert.equal(ok, false);   // the panel then starts the browser's recognition
  assert.deepEqual(seen, []); // and nothing was submitted
});

test("downsampling averages the samples instead of dropping them, so a tone above the new Nyquist does not alias into the speech band", () => {
  const n = 4800;
  const tone = new Float32Array(n);
  for (let i = 0; i < n; i++) tone[i] = Math.sin((2 * Math.PI * 20000 * i) / 48000);  // 20 kHz: inaudible, and above 8 kHz
  const naive: number[] = [];
  for (let i = 0; i < n; i += 3) naive.push(tone[i]);  // the old way
  const averaged = decimate(tone, 3, 0).out;
  const energy = (a: number[]) => a.reduce((s, x) => s + x * x, 0) / a.length;
  assert.ok(energy(naive) > 0.3, "the old method keeps the tone (it aliases to 4 kHz)");
  assert.ok(energy(averaged) < 0.1, "averaging removes most of it");
  assert.equal(averaged.length, 1600);
});

test("downsampling keeps its place between blocks", () => {
  const a = new Float32Array(1000).fill(0.5);
  const first = decimate(a, 3, 0);
  const second = decimate(a, 3, first.carry);
  assert.ok(Math.abs(first.out.length + second.out.length - 667) <= 1);
  assert.ok(first.out.every((x) => Math.abs(x - 0.5) < 1e-6));
});

// ---- The spoken acknowledgement ("Okay.", "Thanks.") and the next question must never play over each other.
class FakeAudio {
  static all: FakeAudio[] = [];
  static startedAt: number[] = [];
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onpause: (() => void) | null = null;
  ended = false;
  src: string;
  constructor(src: string) { this.src = src; FakeAudio.all.push(this); }
  play() { FakeAudio.startedAt.push(Date.now()); return Promise.resolve(); }
  pause() { this.onpause?.(); }
  finish() { this.ended = true; this.onended?.(); }
}
function installAudio() {
  FakeAudio.all = []; FakeAudio.startedAt = [];
  const g = globalThis as Record<string, unknown>;
  g.Audio = FakeAudio;
  g.URL = Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined });
  g.fetch = async (url: string) => {
    if (url.endsWith("/speech/0")) return { ok: true, json: async () => ({ sentences: [{ text: "First sentence." }] }) };
    return { ok: true, blob: async () => new Blob(["x"]) };
  };
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("the next question is not read until the acknowledgement has finished, and then a short pause has passed", async () => {
  installAudio();
  await preloadClips("/b");
  const ack = playAck();                              // "Thanks." starts (audio 0)
  assert.equal(FakeAudio.all.length, 1);
  const reading = speakSentences("/b", 0);            // the next question is ready straight away
  await sleep(150);
  assert.equal(FakeAudio.all.length, 1, "the question must not start while the acknowledgement is still playing");
  const endedAt = Date.now();
  FakeAudio.all[0].finish();                          // the acknowledgement ends
  assert.equal(await ack, true);
  await sleep(150);
  assert.equal(FakeAudio.all.length, 1, "and not straight after it either: there is a pause first");
  await sleep(GAP_AFTER_ACK_MS);
  assert.equal(FakeAudio.all.length, 2, "then the question is read");
  assert.ok(FakeAudio.startedAt[1] - endedAt >= GAP_AFTER_ACK_MS - 30, "at least the gap after the acknowledgement ended");
  FakeAudio.all[1].finish();
  assert.equal(await reading, true);
});

test("with no acknowledgement the question starts at once", async () => {
  installAudio();
  await afterAck();  // clear any state left by the previous test
  const t = Date.now();
  const reading = speakSentences("/b", 0);
  await sleep(60);
  assert.equal(FakeAudio.all.length, 1);
  assert.ok(Date.now() - t < 400);
  FakeAudio.all[0].finish();
  await reading;
});

test("afterAck waits for an acknowledgement to be heard in full before the screen changes", async () => {
  installAudio();
  await preloadClips("/b");
  playAck();
  let moved = false;
  const wait = afterAck(100).then(() => { moved = true; });
  await sleep(200);
  assert.equal(moved, false, "the screen must not change while the last 'Thanks.' is still playing");
  FakeAudio.all[0].finish();
  await sleep(50);
  assert.equal(moved, false, "nor until the short pause after it");
  await wait;
  assert.equal(moved, true);
});

test("an acknowledgement that ended long ago adds no extra pause", async () => {
  installAudio();
  await preloadClips("/b");
  playAck();
  FakeAudio.all[0].finish();
  await sleep(GAP_AFTER_ACK_MS + 100);                // the answer took a while to save
  const t = Date.now();
  await afterAck();
  assert.ok(Date.now() - t < 100, "no further wait");
});
