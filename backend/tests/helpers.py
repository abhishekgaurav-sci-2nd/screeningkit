"""Shared helpers for API tests: a fresh, isolated application (own folder, own databases) for every test."""
import os
from dataclasses import replace
import shutil
import tempfile

try:
    from fastapi.testclient import TestClient
    from app.config import Config
    from app.main import create_app
    HAVE_API = True
except Exception:  # pragma: no cover
    HAVE_API = False


JD = "We are hiring for this role. The person designs, builds and runs backend services, reviews code and works with the team."  # every role needs a job description


def make_client(data_dir=None, **env):
    """A fresh application. By default it uses a SQLite file. Set TEST_DATABASE_URL to run the same tests on PostgreSQL."""
    fresh = data_dir is None  # a restart reuses the folder and must keep the database
    data_dir = data_dir or tempfile.mkdtemp(prefix="screenkit-test-")
    shared = os.environ.get("TEST_DATABASE_URL")
    if shared and "DATABASE_URL" not in env:
        env["DATABASE_URL"] = shared
    if os.environ.get("PISTON_URL"):  # run the whole suite through the sandbox container
        env.setdefault("PISTON_URL", os.environ["PISTON_URL"])
    env.setdefault("ALLOW_PAST_SLOTS", "true")  # many tests make "missed" invitations in the past; the tests of the rule itself pass "false"
    env.setdefault("AUTH_DISABLED", "true")  # tests of sign-in itself pass AUTH_DISABLED="false"
    config = Config.from_env({"DATA_DIR": data_dir, "APP_ENV": "test", **env})
    if shared and fresh:
        from app.db import Store
        wipe = Store(config.database_url)
        wipe.drop_all()  # a clean database for every test
        wipe.dispose()
    app = create_app(config)
    for ctx in app.state.contexts.values():  # most tests use the JavaScript function questions; tests of language choice ask for their own coding_languages
        ctx.defaults = replace(ctx.defaults, coding_languages=("javascript",))
    client = TestClient(app)
    client.data_dir = data_dir
    _give_roles_a_client(client)
    return client


def _give_roles_a_client(client):
    """Every role needs a client. Most tests are not about clients, so a role posted without one gets a test client
    (made on first use). Tests about clients pass client_id themselves."""
    real = client.request
    made = {}

    def request(method, url, **kw):
        body = kw.get("json")
        if method.upper() in ("POST", "PUT") and isinstance(body, dict) and "job_description" in body and "client_id" not in body \
                and str(url).split("?")[0].rstrip("/").endswith(("/roles", "/demo/roles")) or (
                method.upper() == "PUT" and isinstance(body, dict) and "job_description" in body and "client_id" not in body and "/roles/" in str(url)):
            prefix = "/demo" if str(url).startswith("/demo") else ""
            if prefix not in made:
                headers = kw.get("headers")
                existing = real("GET", prefix + "/clients", headers=headers).json().get("clients") if prefix == "" else None
                if existing:
                    made[prefix] = existing[0]["id"]
                else:  # without sign-in or the request header this fails, and the role request then fails the way the test expects
                    made_client = real("POST", prefix + "/clients", json={"name": "Test client", "email": "hiring@test-client.example.com"}, headers=headers)
                    if made_client.status_code == 200:
                        made[prefix] = made_client.json()["id"]
            if prefix in made:
                kw["json"] = {**body, "client_id": made[prefix]}
        return real(method, url, **kw)

    client.request = request


def cleanup(client):
    for ctx in client.app.state.contexts.values():
        ctx.store.dispose()
    shutil.rmtree(client.data_dir, ignore_errors=True)


def iter_routes(app):
    """Every route the app serves, with its full path: (path, route). Older FastAPI lists each route of an included router on the app. Newer
    FastAPI (0.16x) lists an included router as one object holding the router and its prefix, so the routes are found inside it."""
    def walk(routes, prefix=""):
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is not None:  # an included router
                yield from walk(inner.routes, prefix + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
            elif hasattr(r, "path"):
                yield prefix + r.path, r
    yield from walk(app.routes)


def agree(c, session_id, prefix=""):
    """What the welcome page does when the candidate ticks the box and presses Start: save the agreement on the server. The server refuses
    to start a round or take a recording until this has been done."""
    version = c.get("%s/sessions/%s/consent" % (prefix, session_id)).json()["version"]
    r = c.post("%s/sessions/%s/consent" % (prefix, session_id), json={"version": version})
    assert r.status_code == 200, r.text
