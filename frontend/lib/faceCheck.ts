// Same-person check (only when the server has FACE_MATCH_ENABLED): a reference photo at the setup check, then a camera
// frame now and then. Pictures go to our own server, are compared there in memory and are never stored.
import { apiBase } from "./api";

const HEADERS = { "X-Requested-With": "screenkit" };
export const CHECK_EVERY_MS = 30_000; // used when the server does not say (FACE_CHECK_SECONDS)

/** The check interval in ms from the server's face_check_seconds, kept between 5 s and 10 min. */
export function checkEveryMs(seconds?: number): number {
  if (!seconds || !Number.isFinite(seconds)) return CHECK_EVERY_MS;
  return Math.min(600, Math.max(5, seconds)) * 1000;
}

/** A JPEG of the current camera picture (not mirrored), at most 640 px wide. */
export function captureFrame(video: HTMLVideoElement): Promise<Blob | null> {
  const w = video.videoWidth, h = video.videoHeight;
  if (!w || !h) return Promise.resolve(null);
  const scale = Math.min(1, 640 / w);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.resolve(null);
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob((b) => resolve(b), "image/jpeg", 0.85));
}

/** Sends the reference photo. Resolves to null when accepted, or the message to show when it was not. */
export async function sendReference(sessionId: string, photo: Blob): Promise<string | null> {
  try {
    const res = await fetch(`${apiBase()}/sessions/${sessionId}/identity/reference?consent=true`, { method: "PUT", body: photo, headers: HEADERS });
    if (res.ok) return null;
    const body = await res.json().catch(() => ({}));
    return body?.detail?.detail ?? "We could not take the photo. Try again.";
  } catch {
    return "We could not reach the server. Try again.";
  }
}

/** The candidate takes back their consent: the server drops the reference photo. True when it did. */
export async function withdrawReference(sessionId: string): Promise<boolean> {
  try {
    const res = await fetch(`${apiBase()}/sessions/${sessionId}/identity/reference`, { method: "DELETE", headers: HEADERS });
    return res.ok;
  } catch {
    return false;
  }
}

/** Sends an optional ID photo; true when the server received it. */
export async function sendIdPhoto(sessionId: string, file: Blob): Promise<boolean> {
  try {
    const res = await fetch(`${apiBase()}/sessions/${sessionId}/identity/id-photo`, { method: "PUT", body: file, headers: HEADERS });
    return res.ok;
  } catch {
    return false;
  }
}

/** One check during the screening. Resolves to a reminder to show the candidate when the picture did not match, else null.
 *  Failures are ignored: the check never interrupts the candidate. */
export async function checkFrame(sessionId: string, video: HTMLVideoElement): Promise<string | null> {
  const frame = await captureFrame(video);
  if (!frame) return null;
  try {
    const res = await fetch(`${apiBase()}/sessions/${sessionId}/identity/check`, { method: "POST", body: frame, headers: HEADERS });
    if (!res.ok) return null;
    return ((await res.json()) as { warning?: string | null }).warning ?? null;
  } catch {
    return null;
  }
}

function toBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] ?? "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
}

export type TryResult = { same_person: boolean | null; score: number | null; reason: string; model?: string };

/** Camera test page (staff): compare two pictures. "off" when face match is not switched on. Nothing is stored. */
export async function tryMatch(image: Blob, reference: Blob): Promise<TryResult | "off" | "error"> {
  try {
    const res = await fetch(`${apiBase()}/face-match/try`, {
      method: "POST", headers: { ...HEADERS, "Content-Type": "application/json" }, credentials: "include",
      body: JSON.stringify({ image_b64: await toBase64(image), reference_b64: await toBase64(reference) }),
    });
    if (res.status === 404) return "off";
    return res.ok ? ((await res.json()) as TryResult) : "error";
  } catch {
    return "error";
  }
}
