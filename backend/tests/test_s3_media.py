"""S3 storage for recordings, tested against a small fake S3 (no network, no AWS account)."""
import os
import shutil
import tempfile
import unittest

from app.media import LocalMedia, S3Media, build_media

SID = "a" * 32


class FakeError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.puts = []

    def put_object(self, Bucket, Key, Body, **kw):
        self.objects[(Bucket, Key)] = bytes(Body)
        self.puts.append(kw)

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise FakeError("404")
        return {}

    def upload_file(self, path, Bucket, Key, ExtraArgs=None):
        with open(path, "rb") as fh:
            self.objects[(Bucket, Key)] = fh.read()
        self.puts.append(ExtraArgs or {})

    def download_file(self, Bucket, Key, path):
        with open(path, "wb") as fh:
            fh.write(self.objects[(Bucket, Key)])

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)

    def delete_objects(self, Bucket, Delete):
        for o in Delete["Objects"]:
            self.objects.pop((Bucket, o["Key"]), None)

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        keys = sorted(k for (b, k) in self.objects if b == Bucket and k.startswith(Prefix))
        return {"Contents": [{"Key": k} for k in keys], "IsTruncated": False}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return "https://signed.example/%s/%s?expires=%d" % (Params["Bucket"], Params["Key"], ExpiresIn)


class S3MediaTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="s3stage-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.s3 = FakeS3()
        self.m = S3Media("bkt", "media", self.dir, client=self.s3)

    def test_short_clips_go_straight_to_the_bucket_encrypted(self):
        self.m.put(SID + "_0.webm", b"audio")
        self.assertEqual(self.s3.objects[("bkt", "media/" + SID + "_0.webm")], b"audio")
        self.assertEqual(self.s3.puts[0]["ServerSideEncryption"], "AES256")
        self.assertTrue(self.m.exists(SID + "_0.webm"))
        self.assertIsNone(self.m.local_path(SID + "_0.webm"))  # served through a signed link instead
        self.assertIn("expires=300", self.m.url(SID + "_0.webm"))
        self.assertIsNone(self.m.url(SID + "_9.webm"))

    def test_video_chunks_wait_in_staging_until_the_recording_goes_quiet(self):
        key = SID + "_video.webm"
        self.m.append(key, b"one")
        self.m.append(key, b"two")
        self.assertTrue(self.m.exists(key))
        self.assertIsNotNone(self.m.local_path(key))  # plays from disk while it is still being recorded
        self.assertEqual(self.m.sync_idle(), 0)  # just written: not uploaded yet
        self.assertEqual(self.m.sync_idle(min_idle_seconds=0), 1)
        self.assertEqual(self.s3.objects[("bkt", "media/" + key)], b"onetwo")
        self.assertIsNone(self.m.local_path(key))  # the disk copy is gone
        self.assertTrue(self.m.exists(key))

    def test_a_recording_that_resumes_after_upload_keeps_the_earlier_part(self):
        key = SID + "_video.webm"
        self.m.append(key, b"first-")
        self.m.sync_idle(min_idle_seconds=0)
        self.m.append(key, b"second")
        self.m.sync_idle(min_idle_seconds=0)
        self.assertEqual(self.s3.objects[("bkt", "media/" + key)], b"first-second")

    def test_a_failed_upload_keeps_the_file_for_a_retry(self):
        key = SID + "_video.webm"
        self.m.append(key, b"data")
        self.s3.upload_file = lambda *a, **k: (_ for _ in ()).throw(FakeError("500"))
        self.assertEqual(self.m.sync_idle(min_idle_seconds=0), 0)
        self.assertIsNotNone(self.m.local_path(key))

    def test_deleting_a_session_removes_bucket_and_staged_files_and_only_that_session(self):
        other = "b" * 32
        self.m.put(SID + "_0.webm", b"x")
        self.m.put(SID + "_1.webm", b"y")
        self.m.put(other + "_0.webm", b"z")
        self.m.append(SID + "_video.webm", b"v")
        self.assertEqual(self.m.count_session(SID), 3)
        self.assertEqual(self.m.delete_session(SID), 2)
        self.assertEqual(self.m.count_session(SID), 0)
        self.assertEqual(self.m.count_session(other), 1)
        self.assertEqual(self.m.delete_session("not-a-session"), 0)

    def test_keys_cannot_escape_the_prefix(self):
        for bad in ("../x", "a/b", ".hidden", ""):
            with self.assertRaises(ValueError):
                self.m.put(bad, b"x")

    def test_build_media_uses_a_folder_unless_s3_is_chosen_and_never_for_the_demo(self):
        from app.config import Config
        d = tempfile.mkdtemp(prefix="s3cfg-")
        self.addCleanup(shutil.rmtree, d, True)
        local = Config.from_env({"DATA_DIR": d, "APP_ENV": "test"})
        self.assertIsInstance(build_media(local), LocalMedia)
        s3cfg = Config.from_env({"DATA_DIR": d, "APP_ENV": "test", "MEDIA_BACKEND": "s3", "S3_BUCKET": "bkt", "AWS_REGION": "ap-south-1"})
        self.assertEqual((s3cfg.s3_bucket, s3cfg.s3_region), ("bkt", "ap-south-1"))
        self.assertIsInstance(build_media(s3cfg, demo=True), LocalMedia)
        with self.assertRaises(ValueError):
            Config.from_env({"DATA_DIR": d, "APP_ENV": "test", "MEDIA_BACKEND": "s3"})
        with self.assertRaises(ValueError):
            Config.from_env({"DATA_DIR": d, "APP_ENV": "test", "MEDIA_BACKEND": "disk"})
        fast = Config.from_env({"DATA_DIR": d, "APP_ENV": "test", "MEDIA_BACKEND": "s3", "S3_BUCKET": "bkt", "S3_ACCELERATE": "true"})
        self.assertTrue(fast.s3_accelerate)
        self.assertFalse(s3cfg.s3_accelerate)  # off unless asked for
        with self.assertRaises(ValueError):  # dotted bucket names do not work with the accelerated address
            Config.from_env({"DATA_DIR": d, "APP_ENV": "test", "MEDIA_BACKEND": "s3", "S3_BUCKET": "a.b", "S3_ACCELERATE": "true"})

    def test_acceleration_signs_playback_links_with_a_separate_client_and_uploads_with_the_normal_one(self):
        fast_links = FakeS3()
        fast_links.generate_presigned_url = lambda op, Params, ExpiresIn: "https://bkt.s3-accelerate.amazonaws.com/" + Params["Key"]
        m = S3Media("bkt", "media", self.dir, client=self.s3, accelerate=True, link_client=fast_links)
        m.put(SID + "_0.webm", b"audio")
        self.assertIn(("bkt", "media/" + SID + "_0.webm"), self.s3.objects)  # upload went through the normal client
        self.assertIn("s3-accelerate", m.url(SID + "_0.webm"))
        self.m.put(SID + "_1.webm", b"x")
        self.assertIn("signed.example", self.m.url(SID + "_1.webm"))  # acceleration off: the normal client signs

    def test_the_real_client_signs_an_accelerated_address_only_when_asked(self):
        try:
            import boto3  # noqa: F401
        except ImportError:
            self.skipTest("boto3 is not installed")
        os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
        os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
        for fast, expected in ((True, "bkt.s3-accelerate.amazonaws.com"), (False, "https://bkt.s3.ap-south-1.amazonaws.com/")):
            m = S3Media("bkt", "media", self.dir, region="ap-south-1", accelerate=fast)
            link = m.link_client.generate_presigned_url("get_object", Params={"Bucket": "bkt", "Key": "k"}, ExpiresIn=60)
            self.assertIn(expected, link)


from datetime import datetime, timezone

from helpers import HAVE_API, cleanup, make_client, JD, agree


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class S3EncryptionTests(unittest.TestCase):
    def test_uploads_use_the_kms_key_when_one_is_set_and_s3_keys_otherwise(self):
        import os, tempfile
        for key, expect in (("alias/screening-recordings", {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": "alias/screening-recordings"}),
                            ("", {"ServerSideEncryption": "AES256"})):
            s3 = FakeS3()
            m = S3Media("bkt", "media", tempfile.mkdtemp(), client=s3, kms_key_id=key)
            m.put("a.webm", b"x")
            self.assertEqual({k: v for k, v in s3.puts[0].items() if k.startswith(("ServerSide", "SSE"))}, expect)


class S3ServingTests(unittest.TestCase):
    def test_a_recording_in_the_bucket_is_served_by_a_signed_redirect_and_a_staged_one_from_disk(self):
        c = make_client()
        self.addCleanup(cleanup, c)
        stage = tempfile.mkdtemp(prefix="s3serve-")
        self.addCleanup(shutil.rmtree, stage, True)
        ctx = c.app.state.contexts["prod"]
        ctx.media = S3Media("bkt", "media/", stage, client=FakeS3())
        role = c.post("/roles", json={"job_description": JD, "title": "S3 test", "skills": ["python"]}).json()
        inv = c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Rahul", "candidate_email": "r@example.com",
                                                                  "slot_start": datetime.now(timezone.utc).isoformat()}).json()
        sid = c.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]
        agree(c, sid)
        self.assertEqual(c.put("/sessions/%s/video/0" % sid, content=b"CHUNK").status_code, 200)
        self.assertEqual(c.get("/sessions/%s/video" % sid).content, b"CHUNK")  # still staged: plays from disk
        self.assertEqual(ctx.media.sync_idle(min_idle_seconds=0), 1)
        r = c.get("/sessions/%s/video" % sid, follow_redirects=False)  # now in the bucket: a signed link
        self.assertEqual(r.status_code, 307)
        self.assertTrue(r.headers["location"].startswith("https://signed.example/bkt/media/%s_video.webm" % sid))
        self.assertEqual(c.get("/sessions/%s/interview/audio/0" % sid, follow_redirects=False).status_code, 404)  # nothing stored
