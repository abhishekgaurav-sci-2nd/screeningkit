"""Application entry point. Run with:  uvicorn app.main:create_app --factory

Two separate worlds share the same code:
  /       the production application, using DATABASE_URL (PostgreSQL)
  /demo   a sandbox with its own throwaway database and recordings, rebuilt at every start.
          Nothing created there can reach production data. DEMO_ENABLED=false removes it entirely.
"""
import asyncio
import contextvars
import logging
import os
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
import anyio.to_thread
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import demo_router, router
from .auth_api import admin_router, auth_router
from .config import Config
from .context import AppContext, begin_request, finish, reset
from .core.adaptive import build_writer
from .core.invites import InviteService
from .core.runner import NodeRunner, PistonRunner
from ai.answer_scoring.scorer import get_scorer
from .core.settings import ADMIN_KEYS, Settings, resolve
from . import bank
from .db import SqlInviteRepo, Store
from .mailer import ReminderWorker, build_mailer
from .transcribe import TranscribeWorker, build_transcriber
from ai.voice.polly import build_voice
from .media import LocalMedia, build_media
from .throttle import Throttle
from .users import AuthService

log = logging.getLogger("screenkit")
MAX_BODY_BYTES = 30 * 1024 * 1024
# Saving a request's changes has its own threads. It used to share the web server's thread pool, and under a burst every thread could be
# waiting for a database connection that is only released by a save that is waiting for a thread: everything stalled until the timeout.
SAVE_THREADS = int(os.environ.get("SAVE_THREADS", "32"))
WORKER_THREADS = int(os.environ.get("WORKER_THREADS", "80"))  # requests being worked on at once (the web server's default is 40)


def _ai_client(cfg: Config):
    """The AI service client when AI_SERVICE_URL is set, else None (AI runs in this process)."""
    if not cfg.ai_service_url:
        return None
    from .ai_client import AIServiceClient
    return AIServiceClient(cfg.ai_service_url, cfg.ai_service_token)


def _build_ai(cfg: Config, demo: bool):
    """Question writer, voice and transcriber: from the AI service when AI_SERVICE_URL is set, else in this process.
    The demo sandbox never calls AI; voice and Transcribe keep their own switches (VOICE_BACKEND, TRANSCRIBE_ENABLED)."""
    client = _ai_client(cfg)
    if client is None:
        return (None if demo else build_writer()), build_voice(cfg, demo=demo), build_transcriber(cfg, demo=demo)
    from .ai_client import RemoteQuestionWriter, RemoteTranscriber, RemoteVoice
    if demo:
        return None, None, None
    return (RemoteQuestionWriter(client), RemoteVoice(client) if cfg.voice_backend == "polly" else None,
            RemoteTranscriber(client) if cfg.transcribe_enabled else None)


def _build_context(name: str, store: Store, media_dir: str, cfg: Config, runner, scorer) -> AppContext:
    defaults = Settings()
    if not cfg.production or name == "demo":
        bank.seed_placeholder_bank(store)  # production starts with an empty bank until the real questions are imported
        bank.seed_placeholder_coding(store)
    store.merge_spoken_into_scenario()  # the old question type "spoken" is now "scenario"
    bank.link_invitations_to_candidates(store)  # invitations made before candidates had records get one (one per email)
    bank.map_existing_roles_to_a_client(store)  # roles made before clients existed all belong to one client until it is renamed
    demo = name == "demo"
    if not demo:  # platform settings changed on the Admin screen
        saved = {k: v for k, v in store.app_settings().items() if k in ADMIN_KEYS}
        if saved:
            defaults = resolve(defaults, saved)
    writer, voice, transcriber = _build_ai(cfg, demo)
    ctx = AppContext(name=name, store=store, invites=InviteService(defaults, repo=SqlInviteRepo(store)),
                      media=build_media(cfg, demo=demo), runner=runner, scorer=scorer, defaults=defaults,
                      config=cfg, auth=AuthService(store, cfg), writer=writer,
                      login_throttle=Throttle(), heavy_throttle=Throttle(limit=6, window=600),
                      mailer=build_mailer(cfg, demo=demo), voice=voice)
    from .voice_pipeline import build_voice_pipeline
    ctx.speech, ctx.listen = build_voice_pipeline(cfg, demo, _ai_client(cfg))
    from .voice_pipeline import build_speakers
    ctx.speakers = build_speakers(cfg, demo, _ai_client(cfg))
    from .face_check import ReferencePhotos, build_face_match
    ctx.face_match = build_face_match(cfg, demo, _ai_client(cfg))
    ctx.face_refs = ReferencePhotos()
    if ctx.face_match is not None:
        log.warning("Face match is ON (%s): only with candidate consent and Legal approval", ctx.face_match.name)
    try:
        configured = int(os.environ.get("WEB_CONCURRENCY") or os.environ.get("UVICORN_WORKERS") or 1)
    except ValueError:
        configured = 1
    if configured > 1:  # the setup photos, listening connections and throttles are kept in this process: see AppContext
        log.warning("%d backend processes are configured. Run ONE: the setup photo, live listening and request limits are kept in memory per "
                    "process, so a candidate whose requests reach different processes would be refused ('photo required') or lose their words.", configured)
    if transcriber is not None:
        ctx.transcriber = TranscribeWorker(ctx, transcriber)
        ctx.transcriber.start()
    return ctx


def _fresh_demo_dir(cfg: Config) -> None:
    """The sandbox starts empty every time. Only ever deletes the folder named demo inside the data folder."""
    folder = os.path.join(cfg.data_dir, "demo")
    if os.path.basename(folder) == "demo" and os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(folder, exist_ok=True)


def create_app(config: Optional[Config] = None, runner=None, scorer=None) -> FastAPI:
    cfg = config or Config.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if runner is None:
        runner = PistonRunner(cfg.piston_url) if cfg.code_runner == "piston" else NodeRunner()
        if cfg.code_runner == "node" and cfg.production:
            logging.getLogger("screenkit").warning("Using the local node runner in production: it is not a hardened sandbox")
    if scorer is None:
        client = _ai_client(cfg)
        if client is not None:
            from .ai_client import RemoteScorer
            scorer = RemoteScorer(client)
            log.info("AI runs in the AI service at %s", cfg.ai_service_url)
        else:
            scorer = get_scorer()

    prod_store = Store(cfg.database_url, create_schema=not cfg.production)
    if cfg.production and not prod_store.schema_ready():
        raise RuntimeError("The database has no tables. Run `alembic upgrade head` before starting (see README).")
    contexts = {"prod": _build_context("prod", prod_store, cfg.media_dir, cfg, runner, scorer)}
    if cfg.demo_enabled:
        _fresh_demo_dir(cfg)
        demo_store = Store(cfg.demo_database_url, create_schema=True)
        contexts["demo"] = _build_context("demo", demo_store, cfg.demo_media_dir, cfg, runner, scorer)

    for context in contexts.values():
        context.auth.purge_expired()  # forget sign-ins that ended while the server was off
        if context.mailer.enabled:  # the 24-hour and 1-hour reminder emails
            def role_title(role_id: str, store=context.store) -> str:
                role = store.get_role(role_id)
                return role["title"] if role else "the role"
            ReminderWorker(context.invites, context.mailer, role_title).start()
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        anyio.to_thread.current_default_thread_limiter().total_tokens = WORKER_THREADS  # requests worked on at once (the default is 40)
        log.info("Worker threads %d, save threads %d, database connections up to %s", WORKER_THREADS, SAVE_THREADS,
                 int(os.environ.get("DB_POOL_SIZE", "30")) + int(os.environ.get("DB_MAX_OVERFLOW", "30")))
        yield
        app.state.save_pool.shutdown(wait=True)

    app = FastAPI(title="Candidate screening", docs_url=None if cfg.production else "/docs",
                  redoc_url=None, openapi_url=None if cfg.production else "/openapi.json", lifespan=lifespan)
    app.state.contexts = contexts
    app.state.save_pool = ThreadPoolExecutor(max_workers=SAVE_THREADS, thread_name_prefix="save")
    if cfg.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(cfg.cors_origins), allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def scope_and_save(request: Request, call_next):
        started = time.time()
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        path = request.url.path
        if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:  # video chunks are 8 MB, audio 25 MB
            return JSONResponse({"detail": "That request is too large."}, status_code=413)
        if path in ("/health", "/ready"):
            return await call_next(request)
        ctx = contexts["demo"] if "demo" in contexts and (path == "/demo" or path.startswith("/demo/")) else contexts["prod"]
        unit, tokens = begin_request(ctx)
        ok, status = False, 500
        try:
            response = await call_next(request)
            status = response.status_code
            ok = status < 500
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            try:
                await asyncio.get_running_loop().run_in_executor(app.state.save_pool, contextvars.copy_context().run, finish, unit, ok)  # save the session changes before the answer goes out
            finally:
                reset(tokens)
            log.info("%s %s %s %d %.0fms", request_id, request.method, path.split("?")[0], status, (time.time() - started) * 1000)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        """Field problems as a short list: what is wrong with which field. The value the caller sent is not sent back (it can be large, personal,
        or not even text), and an error value that cannot be turned into JSON no longer crashes the reply."""
        problems = []
        for e in exc.errors()[:20]:
            ctx = {k: v for k, v in (e.get("ctx") or {}).items() if isinstance(v, (int, float, str, bool))}
            problems.append({"type": str(e.get("type", "")), "loc": [x if isinstance(x, (int, str)) else str(x) for x in e.get("loc", ())],
                             "msg": str(e.get("msg", "")), **({"ctx": ctx} if ctx else {})})
        return JSONResponse({"detail": problems}, status_code=422)

    @app.exception_handler(TimeoutError)
    async def busy(_: Request, __: TimeoutError):
        return JSONResponse({"detail": "This session is busy. Try again in a moment."}, status_code=503)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        log.exception("unhandled error on %s %s", request.method, request.url.path)  # details stay in the log
        return JSONResponse({"detail": "Something went wrong on the server."}, status_code=500)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        problems = [name for name, c in contexts.items() if not c.store.ping()]
        if problems:
            return JSONResponse({"status": "unavailable", "problems": problems}, status_code=503)
        # The sandbox being down does not stop the app (interviews still work), but the coding step would fail, so say so.
        probe = getattr(runner, "available", None)
        return {"status": "ready", "scopes": sorted(contexts), "code_sandbox": ("ok" if probe is None or probe() else "unavailable")}

    app.include_router(router)
    app.include_router(auth_router)  # staff accounts exist in production only, never in the sandbox
    app.include_router(admin_router)
    if "demo" in contexts:
        app.include_router(router, prefix="/demo")
        app.include_router(demo_router, prefix="/demo")
    return app
