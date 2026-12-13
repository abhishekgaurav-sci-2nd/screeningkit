"""Bad data must never crash the server: every route answers with a 4xx and a readable reason, never a 5xx.

The test calls every route in the app (except the live-audio sockets) with several kinds of bad input: nothing, an empty object, the
wrong types, a list instead of an object, text that is not JSON, and an id that does not exist. A 5xx here is a bug: either the route
does not check its input, or it lets an unexpected error through.
"""
import re
import unittest

from helpers import HAVE_API, cleanup, iter_routes, make_client

BODIES = [
    ("nothing", {}),
    ("empty object", {"json": {}}),
    ("wrong types", {"json": {"name": 5, "title": [], "email": {}, "skills": "python", "level": "high", "limit": None}}),
    ("a list", {"json": [1, 2, 3]}),
    ("not json", {"content": b"this is not json {", "headers": {"Content-Type": "application/json"}}),
    ("binary junk", {"content": b"\x00\xff\xfe junk", "headers": {"Content-Type": "application/octet-stream"}}),
    ("very long text", {"json": {"name": "x" * 50_000, "title": "y" * 50_000, "text": "z" * 50_000}}),
]


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class BadInputTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def routes(self):
        from fastapi.routing import APIRoute
        for path, r in iter_routes(self.c.app):
            if isinstance(r, APIRoute):
                for method in sorted((r.methods or set()) - {"HEAD", "OPTIONS"}):
                    yield method, path

    def test_no_route_answers_with_a_server_error_for_bad_input(self):
        crashes, tried = [], 0
        for method, template in self.routes():
            for ident in ("nope", "0"):
                path = re.sub(r"\{[^}]+\}", ident, template)
                for label, kwargs in BODIES:
                    if method == "GET" and label != "nothing":
                        continue
                    tried += 1
                    try:
                        r = self.c.request(method, path, **kwargs)
                    except Exception as exc:  # the test client re-raises an error the server did not catch
                        crashes.append("%s %s with %s: raised %s: %s" % (method, template, label, type(exc).__name__, str(exc)[:80]))
                        continue
                    if r.status_code >= 500:
                        crashes.append("%s %s with %s: %d %s" % (method, template, label, r.status_code, r.text[:90]))
        self.assertGreater(tried, 500, "too few routes found: the test is not looking at every route")
        self.assertEqual(crashes, [], "\n" + "\n".join(sorted(set(crashes))[:40]))

    def test_a_server_error_never_shows_internal_details(self):
        r = self.c.post("/roles", json={"title": "x" * 300, "job_description": "y" * 30, "skills": ["python"], "client_id": "abc"})
        self.assertEqual(r.status_code, 422)
        self.assertIsInstance(r.json()["detail"], list)  # field problems: the browser turns them into a sentence
        self.assertEqual(self.c.get("/roles/nope").json(), {"detail": "unknown role"})
        self.assertTrue(all("input" not in p for p in r.json()["detail"]))  # what the caller sent is not echoed back
        junk = self.c.post("/roles", content=b"\x00\xff\xfe junk", headers={"Content-Type": "application/json"})
        self.assertEqual(junk.status_code, 422)  # bytes that are not text used to crash the reply


if __name__ == "__main__":
    unittest.main()
