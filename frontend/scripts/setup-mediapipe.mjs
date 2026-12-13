// Puts the face detection files where the app serves them from (public/mediapipe), so candidates' browsers never
// contact a third party:
//   - the WebAssembly runtime, copied from the @mediapipe/tasks-vision package
//   - the Face Landmarker model (about 4 MB, Apache 2.0 licence), downloaded once from Google's model storage
//   - the Object Detector model (EfficientDet-Lite0, about 4.6 MB, Apache 2.0) for spotting a phone, book or second screen
// Runs after `npm install` and before `dev` and `build`. If the model cannot be downloaded the app still works:
// the setup check says face detection is unavailable and a person reviews the video.
//
// Every model file is checked against a SHA-256 written in this file, so a changed or corrupted download is rejected and never served to
// candidates. (The hashes were taken from the official files the first time they were fetched. If Google publishes a new version, update
// the address and the hash together.) A different address is only used when you also give its hash. With MEDIAPIPE_STRICT=true (the
// Docker build sets it) a model that cannot be fetched or verified fails the build instead of shipping an image without it.
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "public", "mediapipe");
const source = join(root, "node_modules", "@mediapipe", "tasks-vision", "wasm");
const STRICT = process.env.MEDIAPIPE_STRICT === "true";
let failed = false;

const sha256 = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");

/** Download `url` to `path` unless a file with the expected hash is already there. Returns true when a verified file is in place. */
async function ensureModel(label, url, path, expected, minBytes) {
  if (existsSync(path)) {
    if (sha256(path) === expected) { console.log(`${label}: model already present (verified)`); return true; }
    console.warn(`${label}: the file on disk does not match the expected hash, fetching it again`);
    rmSync(path, { force: true });
  }
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(60_000) });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const bytes = Buffer.from(await res.arrayBuffer());
    if (bytes.length < minBytes) throw new Error(`unexpectedly small download (${bytes.length} bytes)`);
    const got = createHash("sha256").update(bytes).digest("hex");
    if (got !== expected) throw new Error(`the download does not match the expected SHA-256 (got ${got.slice(0, 16)}...)`);
    const tmp = path + ".part";
    writeFileSync(tmp, bytes);
    renameSync(tmp, path);
    console.log(`${label}: downloaded and verified the model (${(bytes.length / 1e6).toFixed(1)} MB)`);
    return true;
  } catch (e) {
    rmSync(path + ".part", { force: true });
    console.warn(`${label}: could not get a verified model (${e.message}). Download ${url} and save it as ${path} (SHA-256 ${expected}).`);
    return false;
  }
}

/** The address, and the hash that goes with it: an override of the address needs its own hash. */
function pinned(urlEnv, hashEnv, defaultUrl, defaultHash) {
  const url = process.env[urlEnv];
  if (!url) return { url: defaultUrl, hash: defaultHash };
  const hash = process.env[hashEnv];
  if (!hash) { console.warn(`${urlEnv} is ignored: set ${hashEnv} too, so the file can be verified`); return { url: defaultUrl, hash: defaultHash }; }
  return { url, hash };
}

const face = pinned("MEDIAPIPE_MODEL_URL", "MEDIAPIPE_MODEL_SHA256",
  "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
  "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff");
const objects = pinned("MEDIAPIPE_OBJECT_MODEL_URL", "MEDIAPIPE_OBJECT_MODEL_SHA256",
  "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite",
  "0720bf247bd76e6594ea28fa9c6f7c5242be774818997dbbeffc4da460c723bb");

mkdirSync(join(out, "wasm"), { recursive: true });

const bundle = join(root, "node_modules", "@mediapipe", "tasks-vision", "vision_bundle.mjs");
if (existsSync(bundle)) copyFileSync(bundle, join(out, "vision_bundle.mjs")); // used by /camera-selftest.html

if (existsSync(source)) {
  for (const file of readdirSync(source)) copyFileSync(join(source, file), join(out, "wasm", file));
  console.log(`face detection: copied the WebAssembly runtime (${readdirSync(source).length} files)`);
} else {
  console.warn("face detection: @mediapipe/tasks-vision is not installed, skipping the runtime files");
  failed = true;
}

if (!(await ensureModel("face detection", face.url, join(out, "face_landmarker.task"), face.hash, 1_000_000))) failed = true;
// Phone, book and second-screen detection (logged for a reviewer, never a warning on its own).
if (!(await ensureModel("object detection", objects.url, join(out, "efficientdet_lite0.tflite"), objects.hash, 1_000_000))) failed = true;

if (failed && STRICT) {
  console.error("MEDIAPIPE_STRICT=true: a detection file is missing or could not be verified, so this build is stopped.");
  process.exit(1);
}
