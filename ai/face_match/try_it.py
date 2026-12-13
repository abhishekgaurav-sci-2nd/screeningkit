"""Evaluate face match on two photos (selfie and ID photo). SWITCHED OFF in the app: needs consent and Legal approval.
Needs: pip install -e "./ai[facematch]"   From the project root:  python -m ai.face_match.try_it --selfie a.jpg --id b.jpg
"""
import argparse
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.face_match import MODELS, get_face_matcher  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Compare a selfie with an ID photo (evaluation only).")
    p.add_argument("--selfie", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--model", choices=MODELS, help="sface (the only model)")
    args = p.parse_args()
    import cv2
    print("Face match is OFF in the app (FACE_MATCH_ENABLED=false): biometric data needs consent and Legal approval.")
    a, b = cv2.imread(args.selfie), cv2.imread(args.id)
    if a is None or b is None:
        print("Could not read one of the images.")
        return 1
    try:
        matcher = get_face_matcher(model=args.model)
    except Exception as exc:  # unknown model
        print("Cannot use this model:", exc)
        return 1
    r = matcher.match(a, b)
    if r.same_person is None:
        print("[%s] No decision: %s" % (matcher.name, r.reason))
    else:
        print("[%s] Score %.3f: %s. A person must always review this." % (
            matcher.name, r.score, "looks like the same person" if r.same_person else "does not look like the same person"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
