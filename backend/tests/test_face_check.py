"""Same-person check through the backend, with a fake matcher (no model): off by default, consent required, reference
photo kept in memory only, a different person logged (never ending the screening), the ID photo compared once."""
import unittest

from helpers import HAVE_API, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session

H = {"X-Requested-With": "screenkit"}


class FakeMatch:
    """Pictures are bytes like b"face:alice"; b"blank" has no face."""
    name = "fake"

    def match(self, image, reference):
        if image == b"blank" or reference == b"blank":
            return {"same_person": None, "score": None, "reason": "no face found", "model": self.name}
        same = image == reference
        return {"same_person": same, "score": 0.9 if same else 0.1, "reason": "compared", "model": self.name}


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class FaceCheckTests(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        for name in ("MIN_SECONDS_BETWEEN_CHECKS", "REFERENCE_RETRY_SECONDS", "ID_PHOTO_SECONDS"):  # these tests send pictures back to back
            patcher = mock.patch("app.api." + name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        self.session = session
        self.sid = session["session_id"]
        self.base = "/sessions/%s/identity" % self.sid

    def on(self):
        self.ctx.face_match = FakeMatch()

    def put(self, path, data, **params):
        return self.c.put(self.base + path, content=data, headers=H, params=params)

    def detail(self):
        return self.c.get("/sessions/%s/detail" % self.sid).json()

    def test_off_by_default(self):
        self.assertIsNone(self.ctx.face_match)
        self.assertFalse(self.session["face_match"])
        self.assertEqual(self.session["face_check_seconds"], 30)
        self.assertEqual(self.put("/reference", b"face:alice", consent="true").status_code, 404)
        self.assertEqual(self.c.post(self.base + "/check", content=b"face:alice", headers=H).status_code, 404)

    def test_the_photo_is_required_before_the_first_round_starts(self):
        """With the same-person check on, a candidate cannot start without the setup photo, even by calling the server directly."""
        self.on()
        blocked = self.c.post("/sessions/%s/interview/start" % self.sid)
        self.assertEqual((blocked.status_code, blocked.json()["detail"]["reason"]), (409, "photo_required"))
        self.assertEqual(self.put("/reference", b"face:alice", consent="true").status_code, 200)
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % self.sid).status_code, 200)

    def test_removing_the_photo_blocks_the_start_again(self):
        self.on()
        self.assertEqual(self.put("/reference", b"face:alice", consent="true").status_code, 200)
        self.assertEqual(self.c.delete(self.base + "/reference", headers=H).status_code, 200)  # taken back: the candidate retakes it
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % self.sid).status_code, 409)

    def test_the_start_needs_no_photo_when_the_check_is_off(self):
        self.assertIsNone(self.ctx.face_match)
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % self.sid).status_code, 200)

    def test_the_photo_is_refused_before_the_candidate_has_agreed_to_the_test(self):
        """The photo is personal data. Besides the tick for the photo, the server wants the main agreement on file."""
        self.on()
        from test_api import new_session
        _, _, _, other = new_session(self.c, NO_KNOWLEDGE_ROUND, agreed=False)
        r = self.c.put("/sessions/%s/identity/reference" % other["session_id"], content=b"face:alice", headers=H, params={"consent": "true"})
        self.assertEqual((r.status_code, r.json()["detail"]["reason"]), (409, "consent_required"))
        self.assertIsNone(self.ctx.face_refs.get(other["session_id"]))

    def test_needs_consent_and_a_face(self):
        self.on()
        self.assertEqual(self.put("/reference", b"face:alice").status_code, 422)  # no consent
        r = self.put("/reference", b"blank", consent="true")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"]["reason"], "no_face")
        self.assertIsNone(self.ctx.face_refs.get(self.sid))
        self.assertEqual(self.put("/reference", b"face:alice", consent="true").status_code, 200)
        self.assertEqual(self.ctx.face_refs.get(self.sid), b"face:alice")

    def test_check_before_reference_is_refused(self):
        self.on()
        self.assertEqual(self.c.post(self.base + "/check", content=b"face:alice", headers=H).status_code, 409)

    def test_different_person_is_logged_not_counted(self):
        self.on()
        self.put("/reference", b"face:alice", consent="true")
        replies = {}
        for frame in (b"face:alice", b"face:bob", b"blank"):
            r = self.c.post(self.base + "/check", content=frame, headers=H)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("score", r.json())  # never a score for the candidate
            replies[frame] = r.json()["warning"]
        self.assertIsNone(replies[b"face:alice"])
        self.assertIn("only you are in front of the camera", replies[b"face:bob"])  # a gentle reminder, not counted
        self.assertIsNone(replies[b"blank"])  # no face is a separate event, not a mismatch
        d = self.detail()
        ident = d["identity"]
        self.assertEqual((ident["checks"], ident["mismatches"], ident["no_face"]), (3, 1, 1))
        self.assertEqual(ident["lowest_score"], 0.1)
        self.assertTrue(ident["consent"])
        events = [e for e in d["integrity"]["events"] if e["type"] == "different_person"]
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0]["counted"])
        self.assertFalse(d["integrity"]["ended"])
        self.assertNotIn("face:alice", str(d))  # no picture in what is kept

    def test_id_photo_compared_once(self):
        self.on()
        self.assertEqual(self.put("/id-photo", b"face:alice").status_code, 409)  # reference first
        self.put("/reference", b"face:alice", consent="true")
        r = self.put("/id-photo", b"face:carol")
        self.assertEqual(r.json(), {"received": True, "face_found": True})
        d = self.detail()
        self.assertFalse(d["identity"]["id_photo"]["same_person"])
        self.assertIn("id_photo_mismatch", [e["type"] for e in d["integrity"]["events"]])

    def test_camera_test_page_try(self):
        import base64
        b64 = lambda b: base64.b64encode(b).decode()
        body = {"image_b64": b64(b"face:alice"), "reference_b64": b64(b"face:alice")}
        self.assertEqual(self.c.post("/face-match/try", json=body, headers=H).status_code, 404)  # off
        self.on()
        self.assertTrue(self.c.post("/face-match/try", json=body, headers=H).json()["same_person"])
        body["image_b64"] = b64(b"face:bob")
        out = self.c.post("/face-match/try", json=body, headers=H).json()
        self.assertEqual((out["same_person"], out["score"]), (False, 0.1))
        self.assertEqual(self.c.post("/face-match/try", json={"image_b64": "!!", "reference_b64": "eA=="}, headers=H).status_code, 422)

    def test_too_large_picture_is_refused(self):
        self.on()
        self.assertEqual(self.put("/reference", b"x" * (5 * 1024 * 1024 + 1), consent="true").status_code, 413)


class RemoteFaceMatchTests(unittest.TestCase):
    def test_sends_both_pictures_base64(self):
        from app.face_check import RemoteFaceMatch

        class Client:
            def request(self, method, path, json=None, timeout=0, attempts=None):
                self.call = (method, path, json)
                self.limits = (timeout, attempts)
                return type("R", (), {"json": lambda s: {"same_person": True, "score": 0.8, "reason": "compared", "model": "sface"}})()
        c = Client()
        out = RemoteFaceMatch(c, "sface").match(b"a", b"b")
        self.assertEqual(c.call[1], "/v1/face/match")
        self.assertEqual(c.limits, (15.0, 1))  # a short wait and no retries
        self.assertEqual(c.call[2], {"image_b64": "YQ==", "reference_b64": "Yg=="})
        self.assertTrue(out["same_person"])

    def test_check_interval_setting(self):
        import os
        from unittest import mock
        from app.face_check import check_seconds
        for value, expected in (("10", 10), ("1", 5), ("9999", 600), ("abc", 30)):
            with mock.patch.dict(os.environ, {"FACE_CHECK_SECONDS": value}):
                self.assertEqual(check_seconds(), expected, value)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FACE_CHECK_SECONDS", None)
            self.assertEqual(check_seconds(), 30)

    def test_build_is_off_without_the_switch_and_in_the_demo(self):
        import os
        from unittest import mock
        from app.face_check import build_face_match
        with mock.patch.dict(os.environ, {"FACE_MATCH_ENABLED": "false"}):
            self.assertIsNone(build_face_match(None, False, object()))
        with mock.patch.dict(os.environ, {"FACE_MATCH_ENABLED": "true"}):
            self.assertIsNone(build_face_match(None, True, object()))
            self.assertIsNotNone(build_face_match(None, False, object()))


if __name__ == "__main__":
    unittest.main()
