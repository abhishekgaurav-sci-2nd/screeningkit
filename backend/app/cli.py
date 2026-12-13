"""Command line tools for operators.

  python -m app.cli create-admin --email you@company.com --name "Your Name"   first account (asks for a password)
  python -m app.cli list-users
  python -m app.cli reset-password --email you@company.com                     prints a new temporary password
  python -m app.cli reset-mfa --email you@company.com                          for a lost authenticator device
  python -m app.cli purge-sessions                                             remove expired sign-ins
  python -m app.cli purge-media [--days N] [--dry-run]                         remove old recordings (keeps scores)
  python -m app.cli purge-records [--days N] [--dry-run]                       remove old candidate records
  python -m app.cli import-questions FILE.csv|FILE.json [--dry-run] [--coding] add or update questions (or coding questions) in the bank
  python -m app.cli export-questions [--format csv|json] [--output FILE]       write the whole bank (to edit and import again)
  python -m app.cli seed-questions                                             load the PLACEHOLDER questions (not for real use)
  python -m app.cli s3-check                                                   test the S3 bucket (needs MEDIA_BACKEND=s3, S3_BUCKET and AWS credentials)
  python -m app.cli email-check                                                test Amazon SES (needs EMAIL_BACKEND=ses and EMAIL_FROM)
  python -m app.cli polly-check | voice-samples [--voices A,B] [--folder DIR]  test Amazon Polly, or write one sample MP3 per voice to choose from
  python -m app.cli transcribe-check                                           test Amazon Transcribe (needs S3_BUCKET)
  python -m app.cli bedrock-check                                              test the AWS Bedrock connection (needs BEDROCK_MODEL_ID and AWS credentials; with AI_SERVICE_URL, asks the AI service)
  python -m app.cli sandbox-install [--languages java,python]                  add language runtimes to the code sandbox (default: all)
  python -m app.cli delete-candidate --email x@y.com | --session ID            erase one candidate on request

Needs the same environment variables as the server (DATABASE_URL, SECRET_KEY, ...). The database must be migrated.
"""
import argparse
import getpass
import os
import sys

from .config import Config
from .db import Store
from .users import AuthError, AuthService


def _service() -> AuthService:
    cfg = Config.from_env()
    store = Store(cfg.database_url, create_schema=not cfg.production)
    if not store.schema_ready():
        sys.exit("The database has no tables. Run `alembic upgrade head` first.")
    return AuthService(store, cfg)


def _context(svc: AuthService):
    """The pieces retention needs, without starting the web server."""
    from .context import AppContext
    from .core.invites import InviteService
    from .core.runner import NodeRunner, PistonRunner
    from ai.answer_scoring.scorer import PlaceholderScorer
    from .core.settings import Settings
    from .db import SqlInviteRepo
    from .media import build_media
    cfg = svc.config
    return AppContext(name="prod", store=svc.store, invites=InviteService(Settings(), repo=SqlInviteRepo(svc.store)),
                      media=build_media(cfg), runner=PistonRunner(cfg.piston_url) if cfg.code_runner == "piston" else NodeRunner(), scorer=PlaceholderScorer(), defaults=Settings(),
                      config=cfg)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create-admin")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--password-env", help="read the password from this environment variable instead of asking")
    sub.add_parser("list-users")
    for name in ("reset-password", "reset-mfa"):
        sub.add_parser(name).add_argument("--email", required=True)
    sub.add_parser("purge-sessions")
    for name in ("purge-media", "purge-records"):
        q = sub.add_parser(name)
        q.add_argument("--days", type=int, help="override the configured number of days")
        q.add_argument("--dry-run", action="store_true", help="count what would be removed, remove nothing")
    d = sub.add_parser("delete-candidate")
    d.add_argument("--email")
    d.add_argument("--session")
    d.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    si = sub.add_parser("sandbox-install")
    si.add_argument("--languages", help="comma separated, default: SANDBOX_LANGUAGES or every supported language")
    iq = sub.add_parser("import-questions")
    iq.add_argument("file")
    iq.add_argument("--dry-run", action="store_true", help="check the file and report, save nothing")
    iq.add_argument("--coding", action="store_true", help="the file holds coding questions (input and output tests) instead of questions")
    eq = sub.add_parser("export-questions")
    eq.add_argument("--format", choices=("csv", "json"), default="json")
    eq.add_argument("--output")
    eq.add_argument("--coding", action="store_true", help="write the coding questions instead of the questions")
    sub.add_parser("seed-questions")
    sub.add_parser("bedrock-check")
    sub.add_parser("s3-check")
    sub.add_parser("email-check")
    sub.add_parser("polly-check")
    sub.add_parser("transcribe-check")
    vs = sub.add_parser("voice-samples")
    vs.add_argument("--voices", default="Kajal,Aditi,Joanna,Matthew,Ruth,Stephen", help="comma separated Polly voice names")
    vs.add_argument("--folder", default="voice-samples")
    args = p.parse_args(argv)
    if args.command == "s3-check":
        from .config import Config
        from .media import S3Media
        cfg = Config.from_env(dict(os.environ))
        if not cfg.s3_bucket:
            print("S3_BUCKET is not set. Set it to the bucket name the AWS owner gave you.")
            return 1
        message = S3Media(cfg.s3_bucket, cfg.s3_prefix, os.path.join(cfg.data_dir, "media-staging"), region=cfg.s3_region,
                          accelerate=cfg.s3_accelerate, kms_key_id=cfg.s3_kms_key_id).check()
        print(message)
        return 0 if message.startswith("S3 works") else 1
    if args.command in ("polly-check", "voice-samples"):
        from .config import Config
        from ai.voice.polly import PollyVoice, write_samples
        cfg = Config.from_env(dict(os.environ))
        voice = PollyVoice(cfg.polly_voice, cfg.polly_engine, cfg.aws_region, os.path.join(cfg.data_dir, "voice-cache"))
        if args.command == "polly-check":
            message = voice.check()
            print(message)
            return 0 if message.startswith("Polly works") else 1
        try:
            for path in write_samples(voice, [v.strip() for v in args.voices.split(",") if v.strip()], args.folder):
                print("wrote", path)
        except Exception as exc:
            print("Polly call failed (%s): %s" % (type(exc).__name__, str(exc)[:300]))
            return 1
        print("Listen to each file and pick one. Set POLLY_VOICE to its name (a name that is not available in your region or engine fails above).")
        return 0
    if args.command == "transcribe-check":
        from .config import Config
        from ai.speech_to_text.transcribe import Transcriber
        cfg = Config.from_env(dict(os.environ))
        if not cfg.s3_bucket:
            print("S3_BUCKET is not set. Transcribe reads and writes in the recordings bucket.")
            return 1
        message = Transcriber(cfg.s3_bucket, cfg.s3_prefix, cfg.transcribe_language, cfg.aws_region).check()
        print(message)
        return 0 if message.startswith("Transcribe works") else 1
    if args.command == "email-check":
        from .config import Config
        from .mailer import SesMailer
        cfg = Config.from_env(dict(os.environ))
        if cfg.email_backend != "ses":
            print("EMAIL_BACKEND is not ses. Set EMAIL_BACKEND=ses and EMAIL_FROM=<the sender address verified in SES>.")
            return 1
        message = SesMailer(cfg.email_from, cfg.email_reply_to, cfg.ses_region).check()
        print(message)
        return 0 if message.startswith("SES works") else 1
    if args.command == "bedrock-check":
        url = os.environ.get("AI_SERVICE_URL", "").strip()
        if url:  # AI runs in the AI service: report what it has set up (Bedrock is checked from there)
            from .ai_client import AIServiceClient
            try:
                ready = AIServiceClient(url, os.environ.get("AI_SERVICE_TOKEN", "").strip()).ready()
            except Exception as exc:
                print("The AI service at %s did not answer (%s). Check that the ai container is running and the token matches." % (url, exc))
                return 1
            sc = ready["scorer"]
            print("AI service at %s: scorer %s%s, question writer %s, voice %s, transcribe %s." % (
                url, sc["name"], " (placeholder)" if sc["is_placeholder"] else "", "on" if ready["question_writer"] else "off",
                "on" if ready["voice"] else "off", "on" if ready["transcribe"] else "off"))
            return 0 if not sc["is_placeholder"] else 1
        from ai.answer_scoring.scorer import check_bedrock
        message = check_bedrock()
        print(message)
        return 0 if message.startswith("Bedrock works") else 1
    if args.command == "sandbox-install":
        from .core.languages import LANGUAGE_IDS
        from .core.runner import RunnerUnavailable, install_runtime
        url = os.environ.get("PISTON_URL", "")
        if not url:
            sys.exit("PISTON_URL is not set.")
        try:
            wanted = args.languages or os.environ.get("SANDBOX_LANGUAGES") or ",".join(LANGUAGE_IDS)
            print(install_runtime(url, [x.strip() for x in wanted.split(",") if x.strip()]))
        except RunnerUnavailable as exc:
            sys.exit(str(exc))
        return 0
    svc = _service()
    try:
        if args.command == "create-admin":
            password = os.environ.get(args.password_env, "") if args.password_env else getpass.getpass("Password (12+ characters): ")
            if not args.password_env and password != getpass.getpass("Repeat password: "):
                sys.exit("The passwords do not match.")
            user, _ = svc.create_user(args.email, args.name, "admin", password)
            print("Created admin %s" % user.email)
        elif args.command == "list-users":
            for u in svc.list_users():
                print("%-40s %-10s %s%s" % (u.email, u.role, "active" if u.active else "disabled", "  2-step" if u.totp_enabled else ""))
        elif args.command in ("reset-password", "reset-mfa"):
            match = next((u for u in svc.list_users() if u.email == args.email.strip().lower()), None)
            if match is None:
                sys.exit("No such user.")
            if args.command == "reset-password":
                _, temporary = svc.reset_password(match.id)
                print("Temporary password for %s: %s\nThey must choose a new one at first sign-in." % (match.email, temporary))
            else:
                svc.reset_mfa(match.id)
                print("Two-step sign-in reset for %s." % match.email)
        elif args.command in ("import-questions", "export-questions", "seed-questions"):
            from . import bank
            if args.command == "import-questions":
                fmt = "json" if args.file.lower().endswith(".json") else "csv"
                with open(args.file, encoding="utf-8") as fh:
                    importer = bank.import_coding if args.coding else bank.import_questions
                    result = importer(svc.store, fmt, fh.read(), args.dry_run)
                for e in result["errors"]:
                    print("row %d (%s): %s" % (e["row"], e["id"] or "no id", e["message"]))
                print("%s%d valid, %d rejected%s." % ("Dry run: " if args.dry_run else "", result["valid"], len(result["errors"]),
                      "" if args.dry_run else "; %d created, %d updated (back to draft), %d unchanged" % (result["created"], result["updated"], result.get("unchanged", 0))))
                return 1 if result["errors"] else 0
            if args.command == "export-questions":
                text = (bank.export_coding if args.coding else bank.export_questions)(svc.store, args.format)
                if args.output:
                    with open(args.output, "w", encoding="utf-8") as fh:
                        fh.write(text)
                    print("Wrote %s" % args.output)
                else:
                    print(text)
            else:
                print("Loaded %d placeholder questions and %d placeholder coding questions." % (
                    bank.seed_placeholder_bank(svc.store), bank.seed_placeholder_coding(svc.store)))
        elif args.command == "purge-sessions":
            print("Removed %d expired sign-ins." % svc.purge_expired())
        elif args.command in ("purge-media", "purge-records", "delete-candidate"):
            from . import retention
            from .context import AppContext
            ctx = _context(svc)
            if args.command == "purge-media":
                print(retention.purge_media(ctx, args.days, args.dry_run))
            elif args.command == "purge-records":
                print(retention.purge_records(ctx, args.days, args.dry_run))
            else:
                ids = [args.session] if args.session else retention.sessions_for_email(ctx, args.email or "")
                if not ids:
                    erased = ctx.store.delete_candidate_by_email(args.email) if args.email else None  # on the list, never took a test
                    if erased is None:
                        sys.exit("No matching candidate.")
                    if erased["resume_key"] and erased["removed"]:
                        ctx.media.delete(erased["resume_key"])
                    sys.exit("Deleted the candidate record%s." % (" and %d invitation(s)" % erased["invitations"] if erased["invitations"] else ""))
                if not args.yes and input("Permanently delete %d candidate record(s) and their recordings? Type yes: " % len(ids)) != "yes":
                    sys.exit("Cancelled.")
                print("Deleted %d record(s)." % sum(retention.delete_candidate(ctx, i, "cli") for i in ids))
    except AuthError as exc:
        sys.exit(exc.message or exc.code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
