"""Run the AI service:  python -m ai.service --port 8100

Binds to 127.0.0.1 by default. In Docker it listens on 0.0.0.0 inside a private network that only the backend can reach.
AI_SERVICE_TOKEN (32 or more characters) is required: every caller must send "Authorization: Bearer <token>". The service
refuses to start without it, so it can never run open by mistake. For local testing only, --no-auth turns the check off.
"""
import argparse
import os
import sys

MIN_TOKEN_CHARS = 32


def main() -> None:
    p = argparse.ArgumentParser(description="Run the candidate screening AI service.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8100)
    p.add_argument("--no-auth", action="store_true", help="local testing only: do not require AI_SERVICE_TOKEN")
    args = p.parse_args()
    token = os.environ.get("AI_SERVICE_TOKEN", "").strip()
    if len(token) < MIN_TOKEN_CHARS and not (args.no_auth and not token):  # --no-auth only allows starting with no token at all
        sys.exit("AI_SERVICE_TOKEN must be set to at least %d random characters (python3 -c \"import secrets; print(secrets.token_urlsafe(48))\"). "
                 "For local testing only, run with --no-auth and no token." % MIN_TOKEN_CHARS)
    import uvicorn

    uvicorn.run("ai.service.app:create_app", factory=True, host=args.host, port=args.port, server_header=False)


if __name__ == "__main__":
    main()
