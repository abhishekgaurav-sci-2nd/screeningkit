"""Where recordings and audio are kept. LocalMedia writes to a folder; S3Media keeps them in an AWS S3 bucket. Both have the
same small interface, so the rest of the app does not change when storage does (see build_media).
"""
from __future__ import annotations

import logging
import mimetypes
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

_KEY = re.compile(r"^[A-Za-z0-9_.-]+$")


class LocalMedia:
    def __init__(self, directory: str) -> None:
        self.directory = directory

    def _path(self, key: str) -> str:
        if not _KEY.match(key) or key.startswith("."):
            raise ValueError("bad media key")
        return os.path.join(self.directory, key)

    def put(self, key: str, data: bytes) -> None:
        os.makedirs(self.directory, exist_ok=True)
        with open(self._path(key), "wb") as fh:
            fh.write(data)

    def append(self, key: str, data: bytes) -> None:
        os.makedirs(self.directory, exist_ok=True)
        with open(self._path(key), "ab") as fh:
            fh.write(data)

    def exists(self, key: str) -> bool:
        return os.path.exists(self._path(key))

    def local_path(self, key: str) -> Optional[str]:
        """A file path for serving with range requests, or None when the store is not a local disk."""
        return self._path(key) if self.exists(key) else None

    def delete_session(self, session_id: str) -> int:
        """Remove everything stored for one session (retention and deletion requests). Returns files removed."""
        if not re.fullmatch(r"[0-9a-f]{32}", session_id) or not os.path.isdir(self.directory):
            return 0
        removed = 0
        for name in os.listdir(self.directory):
            if name.startswith(session_id + "_"):
                os.remove(os.path.join(self.directory, name))
                removed += 1
        return removed

    def count_session(self, session_id: str) -> int:
        if not re.fullmatch(r"[0-9a-f]{32}", session_id) or not os.path.isdir(self.directory):
            return 0
        return sum(1 for name in os.listdir(self.directory) if name.startswith(session_id + "_"))

    def clear(self) -> None:
        if os.path.isdir(self.directory):
            for name in os.listdir(self.directory):
                os.remove(os.path.join(self.directory, name))

    def delete(self, key: str) -> None:
        if self.exists(key):
            os.remove(self._path(key))

    def all_names(self) -> List[str]:
        return sorted(os.listdir(self.directory)) if os.path.isdir(self.directory) else []

    def names(self, session_id: str) -> List[str]:
        return [n for n in self.all_names() if n.startswith(session_id + "_")]


class S3Media:
    """Recordings in an S3 bucket. Credentials come from boto3's normal chain (AWS_PROFILE on a laptop, the instance role on EC2).

    Short clips (the answer audio) are uploaded straight away. The camera recording arrives in many small chunks, and S3 cannot
    append, so the chunks are collected in a staging folder and the finished file is uploaded once it has been quiet for a while
    (a background thread does this, or `sync_idle`). Until then the file plays from the staging folder. Everything is stored
    encrypted at rest (with the KMS key when one is set, else SSE-S3), and recruiters get a short-lived signed link, never a public one."""

    def __init__(self, bucket: str, prefix: str, staging_dir: str, client: Any = None, region: str = "",
                 link_seconds: int = 300, settle_seconds: int = 120, accelerate: bool = False, link_client: Any = None,
                 kms_key_id: str = "") -> None:
        self.bucket = bucket
        self.kms_key_id = kms_key_id
        self.accelerate = accelerate
        self._link_client = link_client
        self.prefix = prefix if not prefix or prefix.endswith("/") else prefix + "/"
        self.staging = LocalMedia(staging_dir)
        self._client = client
        self._region = region
        self.link_seconds = link_seconds
        self.settle_seconds = settle_seconds
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def _sse(self) -> Dict[str, str]:
        """How every upload is encrypted at rest: with the KMS key when one is set, else with S3-managed keys (AES-256)."""
        if self.kms_key_id:
            return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self.kms_key_id}
        return {"ServerSideEncryption": "AES256"}

    # -- plumbing ----------------------------------------------------------------------------------------------
    def _make_client(self, accelerate: bool = False) -> Any:
        import boto3  # imported late so the app runs without boto3 when S3 is not used
        from botocore.config import Config as BotoConfig

        session = boto3.Session(profile_name=os.environ.get("AWS_PROFILE") or None)
        region = self._region or session.region_name or None
        # Name the regional address explicitly. Without it boto3 signs links for the global address (bucket.s3.amazonaws.com), which
        # answers a new bucket outside us-east-1 with a 307 redirect for the first day, and browsers can fail to follow it.
        endpoint = None if accelerate or not region else "https://s3.%s.amazonaws.com" % region
        s3_options: Dict[str, Any] = {"use_accelerate_endpoint": True} if accelerate else {"addressing_style": "virtual"}
        return session.client("s3", region_name=region, endpoint_url=endpoint,
                              config=BotoConfig(retries={"max_attempts": 4, "mode": "standard"}, signature_version="s3v4",
                                                connect_timeout=10, read_timeout=60, s3=s3_options))

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = self._make_client()
        return self._client

    @property
    def link_client(self) -> Any:
        """Signs the playback links. With Transfer Acceleration on, the links point at the bucket's accelerated address, which routes
        the viewer to the nearest AWS edge location. Uploads keep the normal address: the server is already close to the bucket."""
        if not self.accelerate:
            return self.client
        if self._link_client is None:
            self._link_client = self._make_client(accelerate=True)
        return self._link_client

    def _okey(self, key: str) -> str:
        if not _KEY.match(key) or key.startswith("."):
            raise ValueError("bad media key")
        return self.prefix + key

    @staticmethod
    def _missing(exc: Exception) -> bool:
        code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
        return code in ("404", "NoSuchKey", "NotFound")

    def _in_bucket(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._okey(key))
            return True
        except Exception as exc:
            if self._missing(exc):
                return False
            raise

    # -- the interface the app uses ----------------------------------------------------------------------------
    def put(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=self._okey(key), Body=data, **self._sse(),
                               ContentType=mimetypes.guess_type(key)[0] or "application/octet-stream")

    def append(self, key: str, data: bytes) -> None:
        with self._lock:
            if not self.staging.exists(key) and self._in_bucket(key):  # recording resumes after it was uploaded: bring it back first
                os.makedirs(self.staging.directory, exist_ok=True)
                self.client.download_file(self.bucket, self._okey(key), self.staging._path(key))
            self.staging.append(key, data)

    def exists(self, key: str) -> bool:
        return self.staging.exists(key) or self._in_bucket(key)

    def local_path(self, key: str) -> Optional[str]:
        """Only a recording that is still in the staging folder has a local path."""
        return self.staging.local_path(key)

    def url(self, key: str, seconds: Optional[int] = None) -> Optional[str]:
        """A signed link that works for a few minutes, or None when the file is not in the bucket."""
        if not self._in_bucket(key):
            return None
        return self.link_client.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": self._okey(key)},
                                                  ExpiresIn=seconds or self.link_seconds)

    def delete(self, key: str) -> None:
        self.staging.delete(key)
        self.client.delete_object(Bucket=self.bucket, Key=self._okey(key))

    def _list(self, session_id: str) -> List[str]:
        keys: List[str] = []
        token = None
        while True:
            args: Dict[str, Any] = {"Bucket": self.bucket, "Prefix": self.prefix + session_id + "_"}
            if token:
                args["ContinuationToken"] = token
            page = self.client.list_objects_v2(**args)
            keys += [o["Key"] for o in page.get("Contents", [])]
            token = page.get("NextContinuationToken")
            if not page.get("IsTruncated"):
                return keys

    def count_session(self, session_id: str) -> int:
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            return 0
        names = {k[len(self.prefix):] for k in self._list(session_id)}
        return len(names | set(self.staging.names(session_id)))

    def delete_session(self, session_id: str) -> int:
        """Remove everything stored for one session (retention and deletion requests). Returns files removed."""
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            return 0
        staged = self.staging.delete_session(session_id)
        keys = self._list(session_id)
        for i in range(0, len(keys), 1000):
            self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]], "Quiet": True})
        return max(len(keys), staged)

    def clear(self) -> None:  # pragma: no cover - only the throwaway demo clears its media, and it never uses S3
        raise RuntimeError("clear() is not available for S3 storage")

    # -- uploading finished recordings -------------------------------------------------------------------------
    def sync_idle(self, min_idle_seconds: Optional[float] = None, now: Optional[float] = None) -> int:
        """Upload staged recordings nobody has written to for `min_idle_seconds`, then free the disk. Returns how many."""
        idle = self.settle_seconds if min_idle_seconds is None else min_idle_seconds
        now = now or time.time()
        done = 0
        for name in self.staging.all_names():
            path = self.staging.local_path(name)
            if path is None:
                continue
            stamp = os.path.getmtime(path)
            if now - stamp < idle:
                continue
            try:
                self.client.upload_file(path, self.bucket, self._okey(name), ExtraArgs={
                    **self._sse(), "ContentType": mimetypes.guess_type(name)[0] or "application/octet-stream"})
            except Exception:
                logging.getLogger("screenkit").exception("Could not upload %s to S3; it stays on disk and is retried", name)
                continue
            with self._lock:
                if os.path.exists(path) and os.path.getmtime(path) == stamp:  # nothing was added while it uploaded
                    os.remove(path)
                    done += 1
        return done

    def start_background_sync(self, every_seconds: int = 30) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while True:
                time.sleep(every_seconds)
                try:
                    self.sync_idle()
                except Exception:  # keep the thread alive whatever happens
                    logging.getLogger("screenkit").exception("S3 sync failed")

        self._thread = threading.Thread(target=loop, name="s3-sync", daemon=True)
        self._thread.start()

    def check(self) -> str:  # pragma: no cover - needs a real bucket
        """Write, read and delete a tiny file. Used by `python -m app.cli s3-check`."""
        key = "healthcheck_%d.txt" % int(time.time())
        try:
            self.put(key, b"ok")
            link = self.url(key)
            self.delete(key)
        except Exception as exc:
            return "S3 call failed (%s): %s" % (type(exc).__name__, str(exc)[:300])
        note = ""
        if self.accelerate:
            try:
                status = self.client.get_bucket_accelerate_configuration(Bucket=self.bucket).get("Status")
                if status != "Enabled":
                    return ("S3 works, but S3_ACCELERATE is on and Transfer Acceleration is not enabled on bucket %s, so playback links "
                            "would fail. Enable it in the bucket's Properties tab, or set S3_ACCELERATE=false." % self.bucket)
                note = " Transfer Acceleration is on."
            except Exception:
                note = " (Could not check whether Transfer Acceleration is enabled; that needs s3:GetAccelerateConfiguration.)"
        return "S3 works. Bucket %s accepted a test file and gave a signed link (%s...).%s" % (self.bucket, (link or "")[:40], note)


def build_media(cfg: Any, demo: bool = False) -> Any:
    """The recordings store for the live system (S3 when configured) or for the throwaway demo (always a folder)."""
    if demo or getattr(cfg, "media_backend", "local") != "s3":
        return LocalMedia(cfg.demo_media_dir if demo else cfg.media_dir)
    media = S3Media(cfg.s3_bucket, cfg.s3_prefix, os.path.join(cfg.data_dir, "media-staging"), region=cfg.s3_region,
                    accelerate=cfg.s3_accelerate, kms_key_id=cfg.s3_kms_key_id)
    media.start_background_sync()
    return media
