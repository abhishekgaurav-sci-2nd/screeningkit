import { computeMetrics, type Sample } from "./gaze";
import { silenceMediapipeInfo } from "./quietMediapipe.ts";

export type FaceDetector = {
  detect: (video: HTMLVideoElement) => Sample;
  close: () => void;
};

/**
 * Loads MediaPipe Face Landmarker. The WebAssembly files and the model are served from this app
 * (/mediapipe), so candidates' browsers never contact a third party. Runs on the GPU when it can and falls back to the CPU.
 */
export async function createFaceDetector(): Promise<FaceDetector> {
  silenceMediapipeInfo();
  const { FaceLandmarker, FilesetResolver } = await import("@mediapipe/tasks-vision");
  const fileset = await FilesetResolver.forVisionTasks("/mediapipe/wasm");
  const make = (delegate: "GPU" | "CPU") =>
    FaceLandmarker.createFromOptions(fileset, {
      baseOptions: { modelAssetPath: "/mediapipe/face_landmarker.task", delegate },
      runningMode: "VIDEO",
      numFaces: 2,
    });
  let landmarker;
  try {
    landmarker = await make("GPU");
  } catch {
    landmarker = await make("CPU");
  }
  let lastTimestamp = 0;
  return {
    detect(video) {
      if (video.readyState < 2 || !video.videoWidth) return null;
      const ts = Math.max(performance.now(), lastTimestamp + 1); // timestamps must increase
      lastTimestamp = ts;
      const result = landmarker.detectForVideo(video, ts);
      const faces = result.faceLandmarks.length;
      return { faces, metrics: faces > 0 ? computeMetrics(result.faceLandmarks[0]) : null };
    },
    close() {
      landmarker.close();
    },
  };
}
