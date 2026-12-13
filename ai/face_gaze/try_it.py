"""Try face detection and the looking-away logic on a photo or your webcam, without the web app.

Needs: pip install -e "./ai[face]"   (mediapipe, opencv-python). The model downloads on first use.

From the project root:
  python -m ai.face_gaze.try_it --image photo.jpg     faces found and head/eye measurements for one photo
  python -m ai.face_gaze.try_it --webcam              live: 3 s calibration, then readings and events (press q to quit)
  python -m ai.face_gaze.try_it --webcam --camera 1   another camera
"""
import argparse
import os
import sys
import time

if __package__ in (None, ""):  # also runnable as: python ai/face_gaze/try_it.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.face_gaze.gaze import DEFAULT_GAZE, GazeTracker, calibrate, is_looking_away  # noqa: E402

CALIBRATION_SECONDS = 3.5


def _cv2():
    try:
        import cv2
        return cv2
    except ImportError:
        sys.exit("OpenCV is not installed. Run: pip install -e \"./ai[face]\"")


def describe(sample) -> str:
    if sample.faces == 0:
        return "No face"
    if sample.faces > 1:
        return "More than one face (%d)" % sample.faces
    m = sample.metrics
    if m is None:
        return "One face, measurements not available"
    iris = "n/a (blink?)" if m.iris_x is None else "%.3f" % m.iris_x
    return "One face  head turn %.3f  head tilt %.3f  eyes %s" % (m.yaw, m.pitch, iris)


def try_image(path: str) -> int:
    from ai.face_gaze.face_detector import FaceDetector

    cv2 = _cv2()
    bgr = cv2.imread(path)
    if bgr is None:
        print("Could not read the image:", path)
        return 1
    with FaceDetector() as detector:
        sample = detector.detect(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    print(describe(sample))
    return 0


def try_webcam(camera: int) -> int:
    from ai.face_gaze.face_detector import FaceDetector

    cv2 = _cv2()
    cap = cv2.VideoCapture(camera)
    if not cap.isOpened():
        print("Could not open camera %d. Allow camera access for your terminal, or try --camera 1." % camera)
        return 1
    print("Look at the screen for %.1f seconds to calibrate..." % CALIBRATION_SECONDS)
    detector = FaceDetector(video=True)
    samples, baseline, tracker = [], None, None
    t0 = time.monotonic()
    try:
        while True:
            ok, bgr = cap.read()
            if not ok:
                print("The camera stopped sending pictures.")
                return 1
            now = time.monotonic() - t0
            sample = detector.detect_frame(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), int(now * 1000))
            if baseline is None:
                samples.append(sample)
                status = "Calibrating... keep looking at the screen"
                if now >= CALIBRATION_SECONDS:
                    baseline = calibrate(samples)
                    if baseline is None:
                        print("Calibration failed: not enough frames with exactly one face. Trying again.")
                        samples, t0 = [], time.monotonic()
                    else:
                        print("Calibrated: head turn %.3f, head tilt %.3f, eyes %s"
                              % (baseline.yaw, baseline.pitch, baseline.iris_x))
                        tracker = GazeTracker(DEFAULT_GAZE, baseline)
            else:
                for event in tracker.update(now, sample):
                    print("%6.1f s  EVENT %s (%.0f s)" % (now, event.type, event.duration))
                away = sample.metrics is not None and is_looking_away(sample.metrics, baseline)
                status = describe(sample) + ("  -> LOOKING AWAY" if away else "")
            cv2.putText(bgr, status[:70], (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            cv2.imshow("face_gaze try_it (q to quit)", bgr)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                return 0
    finally:
        detector.close()
        cap.release()
        cv2.destroyAllWindows()


def main() -> int:
    p = argparse.ArgumentParser(description="Face detection and looking-away logic on a photo or a webcam.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--image", help="path to a photo")
    g.add_argument("--webcam", action="store_true", help="use the webcam")
    p.add_argument("--camera", type=int, default=0, help="camera number for --webcam (default 0)")
    args = p.parse_args()
    return try_image(args.image) if args.image else try_webcam(args.camera)


if __name__ == "__main__":
    sys.exit(main())
