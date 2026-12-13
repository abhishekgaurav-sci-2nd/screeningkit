import os
import unittest
from datetime import datetime, timezone

from helpers import HAVE_API, JD, agree, cleanup, make_client


def new_session(c, overrides=None, headers=None, agreed=True):
    role = c.post("/roles", json={"job_description": JD, "title": "Camera test", "skills": ["python"], "overrides": overrides or {}}, headers=headers).json()
    now = datetime.now(timezone.utc).isoformat()
    inv = c.post("/roles/%s/invitations" % role["id"],
                 json={"candidate_name": "Rahul", "candidate_email": "r@example.com", "slot_start": now}, headers=headers).json()
    session = c.post("/candidate/redeem", json={"token": inv["token"]}).json()
    if agreed:
        agree(c, session["session_id"])
    return session


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class CameraTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def tearDown(self):
        cleanup(self.c)

    def test_camera_is_required_by_default_and_a_role_can_switch_it_off(self):
        self.assertTrue(new_session(self.c)["camera_required"])
        self.assertFalse(new_session(self.c, {"camera_required": False})["camera_required"])

    def test_setup_result_is_stored_and_shown_to_the_recruiter(self):
        sid = new_session(self.c)["session_id"]
        body = {"camera": True, "face_detected": True, "mic": False, "lighting": "dim", "calibrated": True}
        self.assertEqual(self.c.post("/sessions/%s/setup" % sid, json=body).status_code, 200)
        setup = self.c.get("/sessions/%s/detail" % sid).json()["setup"]
        self.assertEqual((setup["camera"], setup["mic"], setup["lighting"], setup["calibrated"]), (True, False, "dim", True))
        self.assertEqual(self.c.post("/sessions/%s/setup" % sid, json={"face_detected": True}).status_code, 422)  # camera is required

    def test_video_chunks_are_stored_in_order(self):
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        self.assertEqual(self.c.put(url + "0?start=2.5", content=b"AAAA").json(), {"next": 1, "duplicate": False, "part": 0})
        self.assertEqual(self.c.put(url + "1?start=2.5", content=b"BBBB").json()["next"], 2)
        self.assertTrue(self.c.put(url + "1?start=2.5", content=b"BBBB").json()["duplicate"])  # a retry is harmless
        gap = self.c.put(url + "5?start=2.5", content=b"XXXX")
        self.assertEqual(gap.status_code, 409)
        self.assertEqual(gap.json()["detail"], {"expected": 2})
        self.assertEqual(self.c.put(url + "2?start=2.5", content=b"").status_code, 400)
        info = self.c.get("/sessions/%s/detail" % sid).json()["video"]
        self.assertEqual((info["available"], info["chunks"], info["bytes"], info["start_offset"]), (True, 2, 8, 2.5))
        self.assertEqual(self.c.get("/sessions/%s/video" % sid).content, b"AAAABBBB")  # the file is the chunks joined

    def test_an_oversize_chunk_is_refused_as_it_arrives_and_nothing_is_stored(self):
        sid = new_session(self.c)["session_id"]

        def pieces():
            for _ in range(9):
                yield b"x" * (1024 * 1024)  # 9 MB in pieces: over the 8 MB limit, with no declared size
        r = self.c.put("/sessions/%s/video/0?part=0" % sid, content=pieces())
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.c.get("/sessions/%s/detail" % sid).json()["video"]["bytes"], 0)
        self.assertEqual(self.c.put("/sessions/%s/video/0?part=0" % sid, content=b"AAAA").status_code, 200)  # a normal chunk still works

    def test_a_page_refresh_starts_a_new_recording_part_that_is_its_own_file(self):
        """After a refresh the camera starts a new recording. It is kept as its own part, so every part plays in any player."""
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        self.assertEqual(self.c.put(url + "0?start=2.0&part=0", content=b"AAAA").json()["part"], 0)
        self.assertEqual(self.c.put(url + "1?start=2.0&part=0", content=b"BBBB").json()["next"], 2)
        again = self.c.put(url + "0?start=140.5&part=1", content=b"CCCC")  # the refreshed page: chunk numbers start again, in part 1
        self.assertEqual((again.status_code, again.json()), (200, {"next": 1, "duplicate": False, "part": 1}))
        self.c.put(url + "1?start=140.5&part=1", content=b"DDDD")
        info = self.c.get("/sessions/%s/detail" % sid).json()["video"]
        self.assertEqual((info["available"], info["chunks"], info["bytes"], info["start_offset"]), (True, 4, 16, 2.0))
        self.assertEqual([(p["n"], p["start"], p["bytes"], p["available"]) for p in info["parts"]], [(0, 2.0, 8, True), (1, 140.5, 8, True)])
        self.assertEqual(self.c.get("/sessions/%s/video" % sid).content, b"AAAABBBB")  # the default is part 0, as before
        self.assertEqual(self.c.get("/sessions/%s/video?part=0" % sid).content, b"AAAABBBB")
        self.assertEqual(self.c.get("/sessions/%s/video?part=1" % sid).content, b"CCCCDDDD")  # a separate file, with its own start
        self.assertEqual(self.c.get("/sessions/%s/video?part=2" % sid).status_code, 404)
        self.assertEqual(self.c.get("/sessions/%s/video?part=-1" % sid).status_code, 404)

    def test_parts_are_made_in_order_and_a_finished_part_cannot_be_added_to(self):
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        self.c.put(url + "0?part=0", content=b"AAAA")
        skip = self.c.put(url + "0?part=2", content=b"XXXX")  # part 1 does not exist yet
        self.assertEqual((skip.status_code, skip.json()["detail"]["reason"]), (409, "part_gap"))
        self.c.put(url + "0?part=1&start=60", content=b"BBBB")
        old = self.c.put(url + "1?part=0", content=b"ZZZZ")  # an old page, still open, sending into the finished part
        self.assertEqual((old.status_code, old.json()["detail"]["reason"]), (409, "part_closed"))
        self.assertEqual(self.c.get("/sessions/%s/video?part=0" % sid).content, b"AAAA")  # the finished part is untouched

    def test_a_chunk_sent_without_a_part_number_is_part_zero_and_a_new_part_can_follow(self):
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        self.c.put(url + "0?start=3", content=b"AAAA")
        info = self.c.get("/sessions/%s/detail" % sid).json()["video"]
        self.assertEqual([p["n"] for p in info["parts"]], [0])
        self.assertEqual(self.c.put(url + "0?part=1&start=50", content=b"BBBB").json()["part"], 1)

    def test_progress_tells_a_refreshed_page_which_part_to_start_and_where_the_clock_is(self):
        sid = new_session(self.c)["session_id"]
        first = self.c.get("/sessions/%s/progress" % sid).json()
        self.assertEqual((first["video_parts"], first["consented"]), (0, True))  # nothing recorded yet; the agreement is on file
        self.assertLess(first["elapsed_seconds"], 60)  # the page clock counts from the agreement
        self.c.put("/sessions/%s/video/0?part=0" % sid, content=b"AAAA")
        self.assertEqual(self.c.get("/sessions/%s/progress" % sid).json()["video_parts"], 1)  # the refreshed page starts part 1

    def test_the_recording_parts_are_deleted_with_the_session(self):
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        self.c.put(url + "0?part=0", content=b"AAAA")
        self.c.put(url + "0?part=1&start=9", content=b"BBBB")
        self.assertTrue(self.ctx_media_exists("%s_video.webm" % sid) and self.ctx_media_exists("%s_video_p1.webm" % sid))
        self.c.app.state.contexts["prod"].media.delete_session(sid)
        self.assertFalse(self.ctx_media_exists("%s_video.webm" % sid) or self.ctx_media_exists("%s_video_p1.webm" % sid))

    def test_a_safari_recording_is_kept_as_mp4_and_played_as_mp4(self):
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        mp4 = {"Content-Type": "video/mp4"}
        self.assertEqual(self.c.put(url + "0", content=b"AAAA", headers=mp4).json()["next"], 1)
        self.assertEqual(self.c.put(url + "1", content=b"BBBB", headers={"Content-Type": "application/octet-stream"}).json()["next"], 2)  # the first chunk decides
        r = self.c.get("/sessions/%s/video" % sid)
        self.assertEqual((r.content, r.headers["content-type"]), (b"AAAABBBB", "video/mp4"))
        self.assertTrue(self.c.get("/sessions/%s/detail" % sid).json()["video"]["available"])
        self.assertTrue(self.ctx_media_exists("%s_video.mp4" % sid))
        self.assertFalse(self.ctx_media_exists("%s_video.webm" % sid))

    def test_a_chrome_recording_stays_webm_and_an_unknown_type_counts_as_webm(self):
        sid = new_session(self.c)["session_id"]
        url = "/sessions/%s/video/" % sid
        self.c.put(url + "0", content=b"AAAA", headers={"Content-Type": "video/webm;codecs=vp8,opus"})
        self.assertEqual(self.c.get("/sessions/%s/video" % sid).headers["content-type"], "video/webm")
        other = new_session(self.c)["session_id"]
        self.c.put("/sessions/%s/video/0" % other, content=b"AAAA", headers={"Content-Type": "text/html"})  # nothing but webm or mp4 is believed
        self.assertEqual(self.c.get("/sessions/%s/video" % other).headers["content-type"], "video/webm")
        self.assertTrue(self.ctx_media_exists("%s_video.webm" % other))

    def ctx_media_exists(self, key):
        return self.c.app.state.contexts["prod"].media.exists(key)

    def test_no_recording_means_no_video(self):
        sid = new_session(self.c)["session_id"]
        self.assertFalse(self.c.get("/sessions/%s/detail" % sid).json()["video"]["available"])
        self.assertEqual(self.c.get("/sessions/%s/video" % sid).status_code, 404)

    def test_oversized_chunk_is_refused(self):
        sid = new_session(self.c)["session_id"]
        r = self.c.put("/sessions/%s/video/0" % sid, content=b"x" * (8 * 1024 * 1024 + 1))
        self.assertEqual(r.status_code, 413)

    def test_playback_needs_a_signed_in_member_of_staff_but_upload_does_not(self):
        locked = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, locked)
        ctx = locked.app.state.contexts["prod"]
        ctx.auth.create_user("meera@example.com", "Meera Nair", "recruiter", "a long and unusual passphrase")
        staff = {"X-Requested-With": "screenkit"}
        self.assertEqual(locked.post("/auth/login", json={"email": "meera@example.com", "password": "a long and unusual passphrase"}).status_code, 200)
        sid = new_session(locked, headers=staff)["session_id"]
        self.assertEqual(locked.put("/sessions/%s/video/0" % sid, content=b"AAAA").status_code, 200)  # the candidate's device
        self.assertEqual(locked.get("/sessions/%s/video" % sid).content, b"AAAA")  # signed in
        locked.cookies.clear()
        self.assertEqual(locked.get("/sessions/%s/video" % sid).status_code, 401)  # not signed in

    def test_camera_events_are_logged_and_looking_away_is_counted(self):
        sid = new_session(self.c, {"looking_away_limit": 2})["session_id"]
        post = lambda t, d: self.c.post("/sessions/%s/events" % sid, json={"type": t, "t": 10, "duration": d}).json()
        self.assertFalse(post("no_face", 4)["counted"])
        self.assertFalse(post("multi_face", 4)["counted"])
        self.assertFalse(post("camera_lost", 0)["counted"])
        self.assertTrue(post("looking_away", 3)["counted"])
        self.assertTrue(post("looking_away", 10)["ended"])  # the limit of 2 ends the session


if __name__ == "__main__":
    unittest.main()
