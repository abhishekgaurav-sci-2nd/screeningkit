"""The same-person check's guard rails: a stored reference cannot be swapped mid-interview, nothing runs after the screening
ends, checks cannot be fired faster than a browser sends them, bodies are capped even without Content-Length, a failing model is a
503, and pictures held in memory expire and go when a candidate is deleted."""
import unittest
from unittest import mock

from helpers import HAVE_API, cleanup, make_client
from test_api import NO_KNOWLEDGE_ROUND, new_session
from test_face_check import FakeMatch, H


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class IdentityGuardTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.ctx.face_match = FakeMatch()
        _, _, _, session = new_session(self.c, dict(NO_KNOWLEDGE_ROUND, tab_switch_limit=2))
        self.sid = session["session_id"]
        self.base = "/sessions/%s/identity" % self.sid

    def put(self, path, data, **params):
        return self.c.put(self.base + path, content=data, headers=H, params=params)

    def post(self, path, data):
        return self.c.post(self.base + path, content=data, headers=H)

    def no_waiting(self):
        for name in ("MIN_SECONDS_BETWEEN_CHECKS", "REFERENCE_RETRY_SECONDS", "ID_PHOTO_SECONDS"):
            patcher = mock.patch("app.api." + name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)

    def detail(self):
        return self.c.get("/sessions/%s/detail" % self.sid).json()

    def test_a_mismatch_is_recorded_and_survives_a_save(self):
        self.no_waiting()
        self.put("/reference", b"face:alice", consent="true")
        self.assertEqual(self.post("/check", b"face:bob").status_code, 200)
        d = self.detail()  # read back from the store, not from memory
        self.assertEqual(d["identity"]["mismatches"], 1)
        self.assertTrue(d["identity"]["consent"])
        self.assertIn("different_person", [e["type"] for e in d["integrity"]["events"]])

    def test_the_reference_can_be_retaken_before_the_start_and_is_recorded(self):
        self.no_waiting()
        self.assertEqual(self.put("/reference", b"face:alice", consent="true").status_code, 200)
        self.assertEqual(self.put("/reference", b"face:alice2", consent="true").status_code, 200)
        self.assertEqual(self.detail()["identity"]["reference_replaced"], 1)

    def test_the_reference_is_locked_once_setup_is_submitted_or_the_knowledge_round_started(self):
        self.no_waiting()
        self.assertEqual(self.put("/reference", b"face:alice", consent="true").status_code, 200)
        self.assertEqual(self.put("/reference", b"face:alice2", consent="true").status_code, 200)  # a retake during setup is fine
        self.c.post("/sessions/%s/setup" % self.sid, json={"camera": True, "face_detected": True, "mic": True})
        self.assertEqual(self.put("/reference", b"face:mallory", consent="true").status_code, 409)
        self.assertEqual(self.ctx.face_refs.get(self.sid), b"face:alice2")

    def test_the_reference_cannot_be_swapped_once_the_interview_started(self):
        self.no_waiting()
        self.put("/reference", b"face:alice", consent="true")
        self.c.post("/sessions/%s/interview/start" % self.sid)
        self.assertEqual(self.put("/reference", b"face:mallory", consent="true").status_code, 409)
        self.assertEqual(self.ctx.face_refs.get(self.sid), b"face:alice")

    def test_too_many_reference_attempts(self):
        self.no_waiting()
        codes = [self.put("/reference", b"face:alice", consent="true").status_code for _ in range(12)]
        self.assertEqual(codes[:10], [200] * 10)
        self.assertEqual(set(codes[10:]), {429})

    def test_nothing_runs_after_the_screening_ended(self):
        self.no_waiting()
        self.put("/reference", b"face:alice", consent="true")
        for at in (5, 9, 14, 20, 30):  # tab switches until the integrity limit ends the session
            if self.c.post("/sessions/%s/events" % self.sid, json={"type": "tab_switch", "t": at}).json()["ended"]:
                break
        calls = []
        real = self.ctx.face_match.match
        self.ctx.face_match.match = lambda a, b: calls.append(1) or real(a, b)
        self.assertEqual(self.post("/check", b"face:alice").status_code, 409)
        self.assertEqual(self.put("/id-photo", b"face:alice").status_code, 409)
        self.assertEqual(calls, [])  # no model call
        self.assertIsNone(self.ctx.face_refs.get(self.sid))  # and the photo is gone

    def test_checks_cannot_be_fired_faster_than_a_browser_sends_them(self):
        self.put("/reference", b"face:alice", consent="true")
        first = self.post("/check", b"face:alice")
        second = self.post("/check", b"face:alice")
        self.assertEqual((first.status_code, second.status_code), (200, 429))

    def test_a_body_without_content_length_is_capped_while_it_is_read(self):
        def pieces():
            for _ in range(7):
                yield b"x" * (1024 * 1024)  # 7 MB in pieces, over the 5 MB limit
        r = self.c.put(self.base + "/reference", content=pieces(), headers=H, params={"consent": "true"})
        self.assertEqual(r.status_code, 413)

    def test_a_failing_model_is_a_503_not_a_500(self):
        self.no_waiting()
        self.put("/reference", b"face:alice", consent="true")
        self.ctx.face_match.match = mock.Mock(side_effect=RuntimeError("secret internal detail"))
        r = self.post("/check", b"face:alice")
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("secret", r.text)

    def test_deleting_a_candidate_drops_the_picture(self):
        self.no_waiting()
        self.put("/reference", b"face:alice", consent="true")
        from app import retention
        retention.delete_candidate(self.ctx, self.sid, "test")
        self.assertIsNone(self.ctx.face_refs.get(self.sid))


class ReferencePhotosTests(unittest.TestCase):
    def test_entries_expire_and_the_map_is_bounded(self):
        from app.face_check import ReferencePhotos
        now = [1000.0]
        refs = ReferencePhotos(clock=lambda: now[0])
        refs.set("a", b"1")
        self.assertEqual(refs.get("a"), b"1")
        now[0] += ReferencePhotos.TTL_SECONDS + 1
        self.assertIsNone(refs.get("a"))
        with mock.patch.object(ReferencePhotos, "MAX_ENTRIES", 3):
            for i in range(10):
                refs.set("s%d" % i, b"x")
            self.assertEqual(len(refs), 3)
            self.assertIsNone(refs.get("s0"))  # the oldest went first
            self.assertEqual(refs.get("s9"), b"x")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class CodingRoundTests(unittest.TestCase):
    """The camera keeps sending pictures through the coding round, which comes AFTER the spoken questions. Those checks must still run
    (a stand-in taking over the coding round is the case that matters most) and stop only when the whole screening is over."""

    def test_checks_still_run_while_the_coding_round_is_running(self):
        from app import api
        from app.context import SESSIONS  # noqa: F401  (the app owns the session store)
        c = make_client()
        self.addCleanup(cleanup, c)
        ctx = c.app.state.contexts["prod"]
        ctx.face_match = FakeMatch()
        for name in ("MIN_SECONDS_BETWEEN_CHECKS", "REFERENCE_RETRY_SECONDS", "ID_PHOTO_SECONDS"):
            patcher = mock.patch("app.api." + name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)
        _, _, _, session = new_session(c, NO_KNOWLEDGE_ROUND)
        sid = session["session_id"]
        base = "/sessions/%s/identity" % sid
        self.assertEqual(c.put(base + "/reference", content=b"face:alice", headers=H, params={"consent": "true"}).status_code, 200)
        from app.core.interview import Phase
        real_peek = api._peek

        def in_coding_round(session_id):  # the spoken part is done, the coding round is under way
            s = real_peek(session_id)
            s["interview"].phase = Phase.DONE
            s["coding"] = SimpleCoding(done=False)
            return s
        with mock.patch.object(api, "_peek", in_coding_round):
            r = c.post(base + "/check", content=b"face:bob", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertIn("only you", r.json()["warning"])  # the stand-in is noticed
        self.assertEqual(ctx.face_refs.get(sid), b"face:alice")  # and the reference is still there

        def completed(session_id):
            s = real_peek(session_id)
            s["interview"].phase = Phase.DONE
            s["coding"] = SimpleCoding(done=True)
            return s
        with mock.patch.object(api, "_peek", completed):
            self.assertEqual(c.post(base + "/check", content=b"face:bob", headers=H).status_code, 409)  # now it really is over
        self.assertIsNone(ctx.face_refs.get(sid))


class SimpleCoding:
    def __init__(self, done):
        self.done = done


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class SlowServiceTests(unittest.TestCase):
    def test_when_all_slots_are_taken_a_check_gets_503_at_once_instead_of_waiting(self):
        import threading
        import time
        from app import api
        c = make_client()
        self.addCleanup(cleanup, c)
        ctx = c.app.state.contexts["prod"]
        release = threading.Event()

        class Slow(FakeMatch):
            def match(self, image, reference):
                release.wait(5)
                return super().match(image, reference)
        ctx.face_match = Slow()
        for name in ("MIN_SECONDS_BETWEEN_CHECKS", "REFERENCE_RETRY_SECONDS", "ID_PHOTO_SECONDS"):
            patcher = mock.patch("app.api." + name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)
        with mock.patch.object(api, "_COMPARE_SLOTS", threading.BoundedSemaphore(2)):
            sids = []
            for _ in range(3):
                _, _, _, session = new_session(c, NO_KNOWLEDGE_ROUND)
                sids.append(session["session_id"])
            results, threads = [], []

            def reference(sid):
                results.append(c.put("/sessions/%s/identity/reference" % sid, content=b"face:a", headers=H, params={"consent": "true"}).status_code)
            for sid in sids[:2]:  # two slow checks take both slots
                t = threading.Thread(target=reference, args=(sid,))
                t.start()
                threads.append(t)
            time.sleep(0.5)
            started = time.monotonic()
            r = c.put("/sessions/%s/identity/reference" % sids[2], content=b"face:a", headers=H, params={"consent": "true"})
            self.assertEqual(r.status_code, 503)
            self.assertLess(time.monotonic() - started, 2.0)  # answered at once
            release.set()
            [t.join() for t in threads]
        self.assertEqual(sorted(results), [200, 200])


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ConsentTests(unittest.TestCase):
    def setUp(self):
        for name in ("MIN_SECONDS_BETWEEN_CHECKS", "REFERENCE_RETRY_SECONDS", "ID_PHOTO_SECONDS"):
            patcher = mock.patch("app.api." + name, 0.0)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.ctx.face_match = FakeMatch()
        _, _, _, session = new_session(self.c, NO_KNOWLEDGE_ROUND)
        self.sid = session["session_id"]
        self.base = "/sessions/%s/identity" % self.sid

    def test_the_consent_text_version_is_stored_with_the_consent(self):
        self.c.put(self.base + "/reference", content=b"face:alice", headers=H, params={"consent": "true"})
        ident = self.c.get("/sessions/%s/detail" % self.sid).json()["identity"]
        self.assertEqual((ident["consent"], ident["consent_version"]), (True, "face-v2"))

    def test_withdrawing_drops_the_photo_and_is_recorded_at_any_time(self):
        self.c.put(self.base + "/reference", content=b"face:alice", headers=H, params={"consent": "true"})
        self.c.post("/sessions/%s/setup" % self.sid, json={"camera": True})  # setup submitted: the photo can no longer be swapped
        self.assertEqual(self.c.delete(self.base + "/reference", headers=H).status_code, 200)
        self.assertIsNone(self.ctx.face_refs.get(self.sid))
        ident = self.c.get("/sessions/%s/detail" % self.sid).json()["identity"]
        self.assertEqual(ident["consent"], False)
        self.assertIsNotNone(ident["withdrawn_at"])
        self.assertEqual(self.c.post(self.base + "/check", content=b"face:bob", headers=H).status_code, 409)  # nothing to compare with

    def test_withdrawing_an_unknown_session_is_a_404(self):
        self.assertEqual(self.c.delete("/sessions/%s/identity/reference" % ("0" * 32), headers=H).status_code, 404)
