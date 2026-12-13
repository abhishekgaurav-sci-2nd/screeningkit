"""Check a photo for a phone, book, laptop or second screen (MediaPipe Object Detector).
Needs: pip install -e "./ai[objects]"   From the project root:  python -m ai.objects.try_it --image desk.jpg
"""
import argparse
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.objects.detector import ObjectDetector  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Spot a phone, book, laptop or second screen in a photo.")
    p.add_argument("--image", required=True)
    args = p.parse_args()
    import mediapipe as mp
    image = mp.Image.create_from_file(args.image)
    flags = ObjectDetector().detect(image.numpy_view()[:, :, :3])
    print("\n".join("%s (%.0f%%) at %s" % (f.label, f.score * 100, f.box) for f in flags) or "Nothing to flag.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
