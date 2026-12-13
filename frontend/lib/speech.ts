// Browser speech helpers for the POC.
// POC only: question audio uses the browser's speech synthesis and the transcript uses the browser's
// speech recognition (Chrome and Edge send audio to the browser vendor). The planned production path is
// Amazon Polly for the AI voice and Amazon Transcribe streaming for transcripts, behind the same shape.

type RecognitionLike = {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  start(): void;
  stop(): void;
};

function recognitionCtor(): (new () => RecognitionLike) | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: new () => RecognitionLike; webkitSpeechRecognition?: new () => RecognitionLike };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export const speechRecognitionSupported = () => recognitionCtor() !== null;

/**
 * Speak a question. Resolves when finished, or immediately if speech synthesis is unavailable.
 * Browsers sometimes never report the end of an utterance (no voices loaded, long text, a tab in the background),
 * so a safety timer based on the length of the text also resolves it. Without that, the candidate would wait forever.
 */
export function speak(text: string): Promise<void> {
  return new Promise((resolve) => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return resolve();
    let finished = false;
    const done = () => { if (!finished) { finished = true; clearTimeout(safety); resolve(); } };
    const words = text.trim().split(/\s+/).length;
    const safety = setTimeout(done, Math.min(60_000, 4_000 + words * 650));
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 0.95;
    u.onend = done;
    u.onerror = done;
    window.speechSynthesis.speak(u);
  });
}

let playing: HTMLAudioElement | null = null;

/**
 * Read a question with the server's Amazon Polly voice when it has one, and with the browser's voice when it does not or when
 * anything goes wrong (the audio cannot load, the browser blocks playback). Either way the candidate hears the question.
 */
export async function speakQuestion(text: string, voiceUrl: string | null): Promise<void> {
  if (!voiceUrl || typeof window === "undefined") return speak(text);
  try {
    const res = await fetch(voiceUrl, { headers: { "X-Requested-With": "screenkit" } });
    if (!res.ok) return speak(text);
    const url = URL.createObjectURL(await res.blob());
    const audio = new Audio(url);
    playing = audio;
    await new Promise<void>((resolve, reject) => {
      audio.onended = () => resolve();
      audio.onpause = () => resolve();  // stopSpeaking() pauses it: finish quietly
      audio.onerror = () => reject(new Error("audio failed"));
      audio.play().catch(reject);
    }).finally(() => { URL.revokeObjectURL(url); if (playing === audio) playing = null; });
  } catch {
    return speak(text);  // the audio could not load or play: the browser voice reads it instead
  }
}

export function stopSpeaking() {
  if (playing) { playing.pause(); playing = null; }
  if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
}

export type Recognizer = { stop: () => string };

/** Start live recognition. stop() ends it immediately and returns the text heard so far. */
export function startRecognition(): Recognizer | null {
  const Ctor = recognitionCtor();
  if (!Ctor) return null;
  const rec = new Ctor();
  rec.continuous = true;
  rec.interimResults = false;
  rec.lang = "en-US";
  let finalText = "";
  let active = true;
  rec.onresult = (e) => {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (e.results[i].isFinal) finalText += e.results[i][0].transcript + " ";
    }
  };
  // Chrome ends recognition after a pause in speech. Restart while the answer window is open.
  rec.onend = () => {
    if (!active) return;
    try { rec.start(); } catch { /* already started */ }
  };
  rec.onerror = () => undefined;
  try { rec.start(); } catch { return null; }
  return {
    stop: () => {
      active = false;
      try { rec.stop(); } catch { /* already stopped */ }
      return finalText.trim();
    },
  };
}
