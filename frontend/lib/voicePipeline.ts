// The open-source voice pipeline in the browser (VOICE_PIPELINE=open on the server).
// Speaking: the server's Kokoro voice, one sentence at a time. Sentence 1 plays while sentence 2 is being fetched. The
// humanising pauses are already inside each sentence's audio.
// Listening: the microphone is streamed as 16 kHz mono 16-bit audio over a WebSocket. The server (Silero VAD +
// faster-whisper) sends back live captions and decides when the answer is over.
// Every function reports failure instead of throwing, so the interview can fall back to the browser's own voice and
// speech recognition (lib/speech.ts).

const HEADERS = { "X-Requested-With": "screenkit" };
const ACK_NAMES = ["okay", "got_it", "thanks", "alright", "okay_thank_you"];
export const MIC_DELAY_MS = 300; // after speaking, wait for the room echo to die down before listening
export const GAP_AFTER_ACK_MS = 700; // a breath between "Okay." / "Thanks." and the next thing that is spoken

let playing: HTMLAudioElement | null = null;
let speakToken = 0;
const clipUrls = new Map<string, string>();

async function fetchAudio(url: string): Promise<string | null> {
  try {
    const res = await fetch(url, { headers: HEADERS });
    if (!res.ok) return null;
    return URL.createObjectURL(await res.blob());
  } catch {
    return null;
  }
}

function play(url: string, token?: number): Promise<boolean> {
  return new Promise((resolve) => {
    if (token !== undefined && token !== speakToken) return resolve(false);
    const audio = new Audio(url);
    playing = audio;
    let done = false;
    const end = (ok: boolean) => { if (!done) { done = true; if (playing === audio) playing = null; resolve(ok); } };
    audio.onended = () => end(true);
    audio.onerror = () => end(false);
    audio.onpause = () => end(audio.ended);
    audio.play().catch(() => end(false));
  });
}

/** Read a question with the server's voice. Returns false (nothing or only part played) so the caller can fall back. */
export async function speakSentences(base: string, turnIndex: number): Promise<boolean> {
  const token = ++speakToken;
  let sentences: { text: string }[];
  try {
    const res = await fetch(`${base}/speech/${turnIndex}`, { headers: HEADERS });
    if (!res.ok) return false;
    sentences = (await res.json()).sentences;
  } catch {
    return false;
  }
  if (!sentences.length) return false;
  let next: Promise<string | null> = fetchAudio(`${base}/speech/${turnIndex}/0`);
  for (let i = 0; i < sentences.length; i++) {
    const url = await next;
    if (!url || token !== speakToken) return false;
    if (i === 0) {  // the previous answer's "Okay." or "Thanks." finishes first, then a short pause: the two never overlap
      await afterAck();
      if (token !== speakToken) return false;
    }
    // Start making the next sentence while this one plays.
    next = i + 1 < sentences.length ? fetchAudio(`${base}/speech/${turnIndex}/${i + 1}`) : Promise.resolve(null);
    const ok = await play(url, token);
    URL.revokeObjectURL(url);
    if (!ok) return false;
  }
  return true;
}

export function stopPipelineSpeech() {
  speakToken++;
  playing?.pause();
  playing = null;
}

/** Fetch the short clips in advance, so an acknowledgement plays the instant an answer ends. */
export async function preloadClips(base: string): Promise<void> {
  await Promise.all([...ACK_NAMES, "still_listening"].map(async (name) => {
    if (clipUrls.has(name)) return;
    const url = await fetchAudio(`${base}/clip/${name}`);
    if (url) clipUrls.set(name, url);
  }));
}

export function playClip(name: string): Promise<boolean> {
  const url = clipUrls.get(name);
  return url ? play(url) : Promise.resolve(false);
}

let ackPlaying: Promise<boolean> = Promise.resolve(false);
let ackEndedAt = 0;

/** Play a short acknowledgement ("Okay.", "Thanks."). The promise is kept, so whatever is spoken next can wait for it (see afterAck). */
export function playAck(): Promise<boolean> {
  const ready = ACK_NAMES.filter((n) => clipUrls.has(n));
  ackPlaying = (ready.length ? playClip(ready[Math.floor(Math.random() * ready.length)]) : Promise.resolve(false))
    .then((ok) => { ackEndedAt = Date.now(); return ok; });
  return ackPlaying;
}

/**
 * Resolves once an acknowledgement that is playing has finished and `gapMs` has passed since it ended: the next question is read, or the screen
 * changes, only after "Thanks." has been heard in full, with a breath after it. Returns at once when no acknowledgement was played, and waits only
 * for what is left of the pause when the clip ended a while ago (for example while the answer was being saved).
 */
export async function afterAck(gapMs: number = GAP_AFTER_ACK_MS): Promise<void> {
  const played = await ackPlaying;
  ackPlaying = Promise.resolve(false);  // waited for: the next caller does not wait again
  if (!played) return;
  const left = gapMs - (Date.now() - ackEndedAt);
  if (left > 0) await new Promise((r) => setTimeout(r, left));
}

export type ListenEvents = {
  onPartial?: (text: string) => void;
  onStillListening?: () => void;
  onEnded?: (reason: string, transcript: string) => void;
  /** The connection dropped without the server saying the answer was over (network, restart, error). Switch to the browser's own recognition. */
  onLost?: (transcript: string) => void;
};

// Runs on the audio thread: forwards raw microphone samples to the main thread in small blocks.
const WORKLET = `class Tap extends AudioWorkletProcessor {
  process(inputs) { const ch = inputs[0] && inputs[0][0]; if (ch) this.port.postMessage(ch.slice(0)); return true; }
}
registerProcessor("screenkit-tap", Tap);`;

/**
 * Downsample to 16 kHz by averaging each block of input samples (a plain "take every third sample" folds everything above 8 kHz back
 * into the speech band and hurts recognition). `carry` is the fractional position left over from the previous call.
 */
export function decimate(samples: Float32Array, ratio: number, carry: number): { out: number[]; carry: number } {
  const out: number[] = [];
  let pos = carry;
  while (pos < samples.length) {
    const from = Math.floor(pos);
    const to = Math.max(from + 1, Math.min(samples.length, Math.floor(pos + ratio)));
    let sum = 0;
    for (let i = from; i < to; i++) sum += samples[i];
    out.push(sum / (to - from));
    pos += ratio;
  }
  return { out, carry: pos - samples.length };
}

/** Streams the microphone to the server's listener for one answer. */
export class LiveListener {
  private ws: WebSocket | null = null;
  private ctx: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;
  private pending: number[] = [];
  private ratio = 3;
  private carry = 0;
  private ended = false;
  private ready = false;  // true once the microphone is streaming; before that a close means the start failed
  private endWaiters: ((t: string) => void)[] = [];
  transcript = "";

  /** Connects and starts streaming. Resolves false when the server or the browser cannot do it (fall back). */
  async start(stream: MediaStream, url: string, events: ListenEvents): Promise<boolean> {
    try {
      const ws = new WebSocket(url);
      ws.binaryType = "arraybuffer";
      const opened = await new Promise<boolean>((resolve) => {
        const timer = setTimeout(() => resolve(false), 5000);
        ws.onopen = () => { clearTimeout(timer); resolve(true); };
        ws.onclose = () => { clearTimeout(timer); resolve(false); };
        ws.onerror = () => { clearTimeout(timer); resolve(false); };
      });
      if (!opened) { ws.close(); return false; }
      this.ws = ws;
      ws.onmessage = (m) => {
        let e: { type: string; text?: string; reason?: string; transcript?: string };
        try { e = JSON.parse(String(m.data)); } catch { return; }
        if (e.type === "partial") { this.transcript = e.text ?? this.transcript; events.onPartial?.(this.transcript); }
        else if (e.type === "still_listening") events.onStillListening?.();
        else if (e.type === "ended") this.finishWith(e.reason ?? "ended", e.transcript ?? this.transcript, events);
      };
      ws.onclose = () => this.lost(events);  // a close with no "ended" event is a failure, not the end of the answer

      const ctx = new AudioContext();
      this.ctx = ctx;
      this.ratio = ctx.sampleRate / 16000;
      const moduleUrl = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
      await ctx.audioWorklet.addModule(moduleUrl);
      URL.revokeObjectURL(moduleUrl);
      const source = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, "screenkit-tap");
      this.node = node;
      node.port.onmessage = (m) => this.push(m.data as Float32Array);
      source.connect(node);
      if (ws.readyState !== WebSocket.OPEN) { this.stop(); return false; }  // it closed while the microphone was being set up
      this.ready = true;
      return true;
    } catch {
      this.stop();  // detaches the socket handlers, so closing it here does not look like an answer
      return false;
    }
  }

  /** Downsample to 16 kHz, convert to 16-bit and send about every 100 ms. */
  private push(samples: Float32Array) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN || this.ended) return;
    const d = decimate(samples, this.ratio, this.carry);
    for (const x of d.out) this.pending.push(x);
    this.carry = d.carry;
    if (this.pending.length >= 1600) {
      const out = new Int16Array(this.pending.length);
      for (let i = 0; i < this.pending.length; i++) out[i] = Math.max(-1, Math.min(1, this.pending[i])) * 0x7fff;
      this.pending = [];
      this.ws.send(out.buffer);
    }
  }

  private finishWith(reason: string, transcript: string, events: ListenEvents) {
    if (this.ended) return;
    this.ended = true;
    this.transcript = transcript;
    this.endWaiters.splice(0).forEach((w) => w(transcript));
    this.stop();
    events.onEnded?.(reason, transcript);
  }

  /** The socket closed without an "ended" event. Stop streaming and let the panel carry on with the browser's recognition. */
  private lost(events: ListenEvents) {
    if (this.ended || !this.ready) return;
    this.ended = true;
    this.stop();
    if (events.onLost) events.onLost(this.transcript);
    else events.onEnded?.("closed", this.transcript);
  }

  get isEnded() { return this.ended; }

  /** The candidate pressed Finish, or the answer window closed: ask the server for the final words (at most 5 s). */
  finish(): Promise<string> {
    if (this.ended || !this.ws) return Promise.resolve(this.transcript);
    return new Promise((resolve) => {
      this.endWaiters.push(resolve);
      try { this.ws?.send(JSON.stringify({ type: "finish" })); } catch { /* the close handler resolves */ }
      setTimeout(() => {
        // The server did not answer in time: take what we have, and stop for good so a late "ended" cannot submit a second time.
        this.ended = true;
        this.stop();
        resolve(this.transcript);
      }, 5000);
    });
  }

  stop() {
    if (this.ws) { this.ws.onclose = null; this.ws.onmessage = null; }  // closing on purpose is not an event
    try { this.node?.disconnect(); } catch { /* already gone */ }
    this.node = null;
    void this.ctx?.close().catch(() => undefined);
    this.ctx = null;
    if (this.ws && this.ws.readyState <= WebSocket.OPEN) {
      try { this.ws.close(); } catch { /* already closed */ }
    }
  }
}

export function listenUrl(base: string, turnIndex: number): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}${base}/listen/${turnIndex}`;
}
