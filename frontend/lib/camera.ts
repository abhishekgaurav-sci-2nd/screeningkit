// Camera helpers. Chrome and Edge on desktop are supported.

/** The camera and, so the saved recording has sound, the microphone. If the microphone is refused or missing, the picture alone is used. */
export async function openCamera(): Promise<MediaStream> {
  const video = { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15 } };
  try {
    return await navigator.mediaDevices.getUserMedia({ video, audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    return navigator.mediaDevices.getUserMedia({ video, audio: false });
  }
}

/** Average brightness of the picture, 0 (black) to 255 (white), or null when no frame is ready yet. */
export function brightness(video: HTMLVideoElement): number | null {
  if (video.readyState < 2 || !video.videoWidth) return null;
  const canvas = document.createElement("canvas");
  canvas.width = 32;
  canvas.height = 24;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(video, 0, 0, 32, 24);
  const px = ctx.getImageData(0, 0, 32, 24).data;
  let sum = 0;
  for (let i = 0; i < px.length; i += 4) sum += 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2];
  return sum / (px.length / 4);
}

export type Lighting = "good" | "dim" | "unknown";
export const lightingLabel = (b: number | null): Lighting => (b === null ? "unknown" : b >= 70 ? "good" : "dim");

/**
 * The best video format this browser can record, or null when recording is not possible. Chrome and Edge record webm. Safari records mp4,
 * and the server keeps the file under the type it is sent. Webm comes first, so the browsers that already worked are not changed.
 */
export function recorderMimeType(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  return ["video/webm;codecs=vp8,opus", "video/webm;codecs=vp8", "video/webm", "video/mp4;codecs=avc1.42E01E,mp4a.40.2", "video/mp4"]
    .find((t) => MediaRecorder.isTypeSupported(t)) ?? null;
}
