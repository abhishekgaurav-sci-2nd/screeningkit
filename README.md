# Candidate screening (POC)

60-minute AI technical screening: a spoken interview, a coding exercise, integrity monitoring and a human-reviewed scorecard. See [docs/candidate-screening-architecture.md](docs/candidate-screening-architecture.md) for the architecture, feature list mapping (Section 15.5), open questions (Sections 1.2 and 15.4) and effort plan (Section 13).

## What exists so far

| Area | Feature IDs | Status |
|---|---|---|
| Settings: central defaults with per-role overrides | F57, F58 | Core logic, tested |
| Single-use expiring candidate link, resend | F02, F05 | Core logic, tested |
| `.ics` calendar invite | F04 (meeting notes) | Core logic, tested |
| Timed answer window: warning at 15 s, no grace, pause up to a limit | F24, F25, F41 | Core logic, tested |
| Integrity policy: warn with count, end at limit, reinstate with note, clip range. **An ended session takes nothing more on the server:** answers, submissions, audio, video and code are refused with `409` and the reason `session_ended` until a reviewer reinstates it (integrity events are still logged) | F38, F40, F42, F43 | Core logic, tested |
| Evidence quote verification against the transcript | F46, F48 | Core logic, tested |
| 100-point scorecard over six dimensions with result band | F45, F47 | Core logic, tested |
| Question bank (12 placeholder questions), selection, coverage gaps (warning only) | F08, F09, F13 | Core logic, tested |
| Spoken question loop: ask, timed window, save once, no retakes. In adaptive mode the next question is written from the answer before it. | F11, F12, F22-F26 | Core logic, tested with a fake question writer. **The real AI writer needs Bedrock and has not been run against a real model yet.** |
| Coding step: task, editor with line numbers, visible tests on demand, hidden tests on submit (server-side only), 25-minute server timer, autosave, auto-grade on timeout | F29, F30 | Core logic tested. Run in the in-app browser end to end. |
| Paste and keystroke logging with flags (paste, large insert, superhuman typing speed). Only text copied from the test page can be pasted into the editor and the typed answer boxes; a paste from outside is refused, and every attempt is logged. | F33 | Core logic tested. The paste rule has unit tests; not tried with a real clipboard from another app. |
| Scorecard: ratings per question against the rubric, evidence quotes verified against the transcript and highlighted, dimension scores, 100-point total and band, adjustable ratings with notes, recruiter decision (advance, hold, decline) | F45 to F48, F50 | Core logic tested. Run in the browser. **Uses a labelled placeholder scorer, not an AI model.** |
| AI scorer: prompt, JSON parsing, retry, 0 to 10 rating clamp, untrusted-answer handling, Bedrock call | F46 | Tested with a fake model. **The real Bedrock call is ready but has not been run against a real model yet (`bedrock-check` tests it).** |
| Camera: setup check (camera, face in view, lighting, microphone, calibration), continuous recording uploaded in 10 second chunks, face and looking-away detection in the browser with MediaPipe, recruiter playback of the recording and of the 10 second clip around each event | F20, F35, F36, F37 | Gaze rules and backend tested. **Not yet run with a real camera.** See "Camera checks". |
| HTTP API over the core (in-memory, audio saved to `backend/data/audio`) | | Run and checked end to end |
| Next.js recruiter page, candidate interview panel: captions, speech synthesis, countdown, ring timer, mic state, browser recording and speech recognition, typed fallback | F06, F07, F08, F17, F18, F22-F26, F38 | Run in the in-app browser with the typed fallback (4 questions to done). **Real microphone, speech recognition and a real tab switch are not yet verified.** |

| Roles and invitations as separate pages: create and edit roles, invite a candidate to a role, choose the interview mode (question bank or adaptive) per invitation | | Tested, web build checked |
| Resume upload on the invite page: name, email and skills are read from a PDF, Word or text file and must be checked by a person before the invitation can be sent. The file is not stored. | | Tested. Pattern matching, not AI; scanned (image) resumes cannot be read. |
| Recordings in Amazon S3 with signed links (and optional Transfer Acceleration), camera recording with sound | | Tested with a fake S3. **Not yet tried against the real bucket end to end** (see "AWS services at a glance"). |
| Invitation and reminder email (Amazon SES), interviewer voice (Amazon Polly), transcript fallback (Amazon Transcribe) | | Tested with fakes. **Each needs its AWS access and a `*-check` run before use.** |
| Docker deployment on one EC2 server with HTTPS, backups, daily jobs and CloudWatch | | Files and runbook written ([docs/deploy-ec2.md](docs/deploy-ec2.md)). **Not run on a real server yet.** |

Still open: SME review queue, single sign-on, identity verification, resume-to-job-description scoring, the real adaptive-question solution, and Legal's consent and retention wording (placeholders). See [docs/delivery-plan.md](docs/delivery-plan.md).

## Setup

Pick one route. **Local** is for development and short demos on one computer. **Production** is a Docker deployment on a server. Everything the project needs is in this folder, so moving to another machine means copying the folder (see "Move the project to another machine") and then following the matching route below.

### What you need

| | Local | Production (Docker) |
|---|---|---|
| Operating system | macOS or Linux (Windows: use WSL2) | Any Linux server with Docker |
| Python | 3.9 or newer (3.10+ recommended) | Not needed on the server (in the image) |
| Node.js | 22 or newer (also runs candidates' code) | Not needed on the server (in the image) |
| Docker | Not needed | Docker Engine 24+ with the Compose plugin |
| Database | SQLite file, created automatically | PostgreSQL 16, started by Compose |
| Browser | Decided: desktop Chrome, Safari and Edge, and mobile. Tested on Chrome and Edge (speech recognition and recording); Safari and mobile are not tested yet | Same |
| HTTPS | Only for camera and microphone off `localhost` (ngrok gives it) | Required (sign-in cookie is secure-only; camera and microphone need it) |
| Network | Access to the package servers, or mirrors | Same for the first build |

Check what you have: `python3 --version`, `node --version`, `docker --version`, `docker compose version`.

### Move the project to another machine

1. On the old machine run `scripts/export.sh`. It writes `<folder-name>-YYYYMMDD.tar.gz` next to the project folder. It leaves out installed packages, builds, face-detection files and `.env` (secrets), because they are rebuilt or recreated on the new machine. Add `--with-data` to include the local SQLite data and recordings (not needed for production, which keeps data in PostgreSQL: use `scripts/backup.sh` for that).
2. Copy the archive to the new machine and unpack it: `tar -xzf <folder-name>-YYYYMMDD.tar.gz && cd <folder-name>`.
3. Follow the Local or Production route below. Secrets are never in the archive, so create `.env` again there.

### One-time setup: local

Run every command from the project folder.

1. **Only if your network blocks the public package servers, use your own mirrors.** Skip this step on a normal network. If your company hosts a mirror (for example Artifactory or Nexus), set these in the terminal first (repeat in each new terminal), using your own addresses:
   ```bash
   export PIP_INDEX_URL=https://<your-mirror>/api/pypi/<pypi-repo>/simple
   export NPM_REGISTRY=https://<your-mirror>/api/npm/<npm-repo>/
   ```
   `package-lock.json` points at the public npm registry. When `NPM_REGISTRY` is set, npm fetches the same packages through your mirror instead.
2. **Install everything.**
   ```bash
   scripts/setup.sh
   ```
   It creates the Python environment in `backend/.venv`, updates pip inside it, installs the backend packages from `backend/requirements.lock` (exact versions) and the AI features package (`pip install -e ./ai`), then runs `npm ci` in `frontend/`. Updating pip matters: the pip that comes with older Pythons (for example pip 21.2 with macOS's built-in Python 3.9) cannot install `./ai` in editable mode, which needs pip 21.3 or newer. That also downloads the face-detection model (about 4 MB) into `frontend/public/mediapipe`. If the model download is blocked, the script says which file to fetch by hand; without it the setup check reports face detection as unavailable.
3. **Create the first staff account.** Nobody can sign in to the production pages without one. The command asks for a password (12 or more characters, not a common one).
   ```bash
   cd backend && .venv/bin/python -m app.cli create-admin --email you@company.com --name "Your Name"
   ```
4. **Start the application.**
   ```bash
   scripts/run-local.sh
   ```
   This starts the backend on port 8000 and the web app on port 3000, both with live reload. Leave the terminal open. Press Ctrl-C to stop. If port 3000 or 8000 is busy, find the owner with `lsof -nP -iTCP:3000 -sTCP:LISTEN` and stop it.
5. **Open it.** http://localhost:3000 for staff sign in. http://localhost:3000/demo for the demo sandbox, which needs no account.
6. **Run the tests** (optional, to confirm the install):
   ```bash
   cd backend && .venv/bin/python -m unittest discover -s tests
   cd ../frontend && npx tsc --noEmit && npm test
   ```

Local data (SQLite, recordings) is in `backend/data`. Delete that folder to start clean.

### Local production-style build, shared over ngrok

> ngrok's free plan has a small monthly data allowance, and a few recorded tests can use it up (the tunnel then answers "Network bandwidth exceeded"). For a free tunnel with no cap, follow **docs/run-on-your-mac-with-cloudflare-tunnel.md** instead: it covers the whole setup, start, stop and fixes, step by step.

Use this to let other people try the app from outside your network. It runs the production build of the web app (not live reload) on ports 3010 and 8010, and does not need Docker. Use three terminals, all from the project folder, after the local setup above. Share only the demo address. Do not put real candidate data on a free ngrok address.

1. **One-time: connect ngrok.** Create a free account at https://dashboard.ngrok.com, copy the authtoken, then run `ngrok config add-authtoken <your-token>`.
2. **Terminal 1, backend.**
   ```bash
   cd backend && DATA_DIR=$PWD/data-ngrok .venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8010
   ```
   `DATA_DIR` keeps this run's database and recordings in `backend/data-ngrok`. To run candidates' code in the sandbox instead of the local runner, start Piston first (see "Code sandbox") and add `PISTON_URL=http://127.0.0.1:2000` in front of `.venv/bin/uvicorn`. `--factory` is needed because the app is built by a function. To sign in to staff pages on this run, create the admin with the same `DATA_DIR`: `cd backend && DATA_DIR=$PWD/data-ngrok .venv/bin/python -m app.cli create-admin --email you@company.com --name "Your Name"`.
3. **Terminal 2, build then start the web app.**
   ```bash
   cd frontend && BACKEND_URL=http://127.0.0.1:8010 NEXT_DIST_DIR=.next-ngrok npm run build
   NEXT_DIST_DIR=.next-ngrok BACKEND_URL=http://127.0.0.1:8010 npx next start -p 3010
   ```
   `BACKEND_URL` is fixed when the app is built, so rebuild if the backend port changes. After any code change stop the web app (Ctrl-C) and run both commands again.
4. **Terminal 3, tunnel.** `ngrok http 3010` prints an address like `https://name.ngrok-free.dev`.
5. **Check and share.** Open the address plus `/demo`. The first visit shows an ngrok notice page: click "Visit Site". Allow camera and microphone when asked. Send testers the address plus `/demo`. The address changes each time the tunnel restarts.
6. **Stop.** Ctrl-C in all three terminals.

### One-time setup: production (Docker)

Use a Linux server with Docker. The API and database are not published; only the web app (port 3000) is. **Run one backend process** (no `--workers`, one replica): the setup photos, live listening connections and request limits are kept in memory per process. Docker builds have not been run in the environment this project was built in (no permission to download the base images), so treat the first build on the server as the real test and read its output.

1. **Get the project on the server.** See "Move the project to another machine".
2. **Create the settings file.**
   ```bash
   cp .env.example .env
   ```
   Open `.env` and fill in the three required values:
   - `PUBLIC_URL`: the address people will open, for example `https://screen.example.com`. Used in invitation links.
   - `POSTGRES_PASSWORD`: a long random password for the bundled database.
   - `SECRET_KEY`: 32 or more random characters. Generate with `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. Keep it safe and keep a copy elsewhere: if it is lost, staff must set up their authenticator app again.

   Review the optional values: `MFA_POLICY`, `DEMO_ENABLED`, the retention days, `WEB_PORT`, and the Bedrock and mirror settings (see the configuration table below). Never commit `.env`.
3. **Build and start.**
   ```bash
   docker compose up -d --build
   ```
   It builds the images, starts PostgreSQL, applies the database migrations, then starts the backend and web app. If the build cannot reach the package servers, set `PIP_INDEX_URL` and `NPM_REGISTRY` in `.env`.

   The build needs **BuildKit**, the default builder since Docker Engine 23 and in Docker Desktop. The backend image is built from the project root (so it can include `ai/`), and only BuildKit reads `backend/Dockerfile.dockerignore`, which keeps `.env`, `.venv`, `node_modules` and local data out of the image. On an older Docker, run `DOCKER_BUILDKIT=1 docker compose up -d --build`. Check with `docker buildx version`. The backend refuses to start on an unsafe setting (for example a short `SECRET_KEY`) and says why in its log.
4. **Create the first admin.**
   ```bash
   docker compose run --rm backend python -m app.cli create-admin --email you@company.com --name "Your Name"
   ```
5. **Load the question bank.** Production starts with an empty bank (the placeholder questions are not loaded there). Sign in as admin, open Admin, then Question bank, then Import questions, or use the command line (see "Question bank" below). Without questions, a candidate link is refused with a clear message and is not used up.
6. **Put HTTPS in front.** On an EC2 server, use the ready-made proxy: `deploy/docker-compose.prod.yml` adds Caddy, which gets a free certificate and is the only thing open to the internet (see [docs/deploy-ec2.md](docs/deploy-ec2.md)). Otherwise point your own reverse proxy or load balancer at port 3000 of this machine and serve `PUBLIC_URL` over HTTPS. Without HTTPS sign-in cookies are not sent and the camera and microphone are blocked.
7. **Check it.** `docker compose ps` should show every service healthy (the `migrate` service exits after it finishes, which is normal). Open `PUBLIC_URL`, sign in, then open `/demo` to confirm the demo sandbox. `docker compose logs -f backend` shows the backend log.
8. **Schedule maintenance.**
   - Retention jobs (daily is typical): `docker compose run --rm backend python -m app.cli purge-media` and `... purge-records`. Add `--dry-run` first to see what would go.
   - Backups: `scripts/backup.sh` writes a database dump and a recordings archive into `backups/`. Restore commands are at the top of the script. Test a restore before relying on it.
9. **Update later.** Back up, `git pull`, then `docker compose up -d --build` (on an EC2 server `deploy/scripts/update.sh` does all of it). Migrations run automatically at start. Before updating a running deployment read "Upgrading a running deployment" below: some releases add settings, AWS permissions or packages.

### Day-to-day commands

| Task | Local | Production |
|---|---|---|
| Start | `scripts/run-local.sh` | `docker compose up -d` |
| Stop | Ctrl-C | `docker compose down` (keeps data) |
| See logs | The terminal | `docker compose logs -f backend` |
| Add or list users | `cd backend && .venv/bin/python -m app.cli list-users` | `docker compose run --rm backend python -m app.cli list-users` |
| Reset a password | `... app.cli reset-password --email you@company.com` | Same, via `docker compose run --rm backend` |
| Reset someone's authenticator | `... app.cli reset-mfa --email you@company.com` | Same |
| Delete one candidate's data | Admin screen, or `... app.cli delete-candidate --email them@example.com` | Same |
| Run tests | `cd backend && .venv/bin/python -m unittest discover -s tests` | Not run on the server |

`docker compose down -v` also deletes the database and recordings. Do not use `-v` unless you want to erase everything.

### Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `scripts/setup.sh` hangs or fails on install | The package servers are blocked. Set `PIP_INDEX_URL` and `NPM_REGISTRY` (local step 1, or `.env` for Docker). |
| `pip install -e ./ai` says "editable mode currently requires a setuptools-based build" | pip is too old (before 21.3). Run `backend/.venv/bin/python -m pip install --upgrade pip`, then install again. `scripts/setup.sh` does this for you. |
| `docker compose build` sends a huge build context, or the image contains `.venv`, `node_modules` or `.env` | BuildKit is off, so `backend/Dockerfile.dockerignore` is ignored. Use a current Docker (BuildKit is the default since Docker Engine 23), or run `DOCKER_BUILDKIT=1 docker compose build`. |
| Face detection says "unavailable" | The model file was not downloaded. Re-run `cd frontend && npm ci`, or fetch the file named in the script output into `frontend/public/mediapipe`. |
| Port 3000 or 8000 already in use | Another copy is running. `lsof -nP -iTCP:3000 -sTCP:LISTEN`, stop it, or change the port. |
| Pages show errors after a rebuild | Hard refresh the browser (Cmd+Shift+R). A page left open keeps running the old code. |
| Microphone shows off | Allow it from the lock icon in the address bar, then press "Turn on microphone". Camera and microphone need HTTPS or `localhost`. |
| Backend will not start in production | Read its log. Usual causes: `SECRET_KEY` shorter than 32 characters, `AUTH_DISABLED` set, or the database is not migrated (`docker compose run --rm migrate`). |
| Cannot sign in | Sessions end after 12 hours or 2 idle hours. After 5 wrong passwords the account is locked for 15 minutes. Reset with `app.cli reset-password`. |
| Everything is empty after restart (local demo) | The demo sandbox is wiped at every start by design. Use "Load demo data" on the demo dashboard. |
| Web app cannot reach the backend | `BACKEND_URL` is fixed at build time. Rebuild the web app with the correct address. |

## Development guide

### Project layout

| Path | What is there |
|---|---|
| `backend/app/core/` | Plain business logic with no web or database code: interview flow, answer windows, coding task, integrity rules, scorecard, session (de)serialisation. Easy to unit test. |
| `ai/` | All AI features in plain Python, one folder per feature, each runnable and testable on its own: answer scoring with Claude (`answer_scoring/`), AI question writer (`question_writer/`), face and gaze (`face_gaze/`), Polly voice (`voice/`), Transcribe (`speech_to_text/`). See `ai/FEATURES.md`. The backend imports from here. |
| `backend/app/api.py`, `auth_api.py` | HTTP endpoints (FastAPI). `api.py` serves candidates and recruiters, `auth_api.py` serves sign-in and admin. |
| `backend/app/db.py`, `context.py` | Database models and the per-request unit of work (transactions and session locks) |
| `backend/app/config.py`, `main.py` | Settings from environment variables, and the app factory (`create_app`) |
| `backend/app/cli.py` | Operator commands: create-admin, purge, delete-candidate, sandbox-install |
| `backend/migrations/` | Alembic database migrations |
| `backend/tests/` | Backend tests (unittest) |
| `frontend/app/` | Pages (Next.js app router). `demo/` re-exports the staff pages for the demo area. |
| `frontend/components/`, `lib/` | Shared screens and helpers (`api.ts` talks to the backend, `gaze.ts` is the looking-away logic) |

### Everyday workflow

1. Create a branch, make your change, and run the tests (below).
2. Open a pull request. CI runs the same checks (`.github/workflows/ci.yml`).
3. Never commit `.env`, local data (`backend/data*`) or build folders. They are in `.gitignore`.

### Run the checks

```bash
cd backend && .venv/bin/python -m unittest discover -s tests      # about 1 minute, 422 tests (24 are skipped without Node, PostgreSQL or the sandbox)
cd frontend && npx tsc --noEmit && npm test && npm run build     # types, 14 unit tests, production build
```

The backend tests use a throw-away SQLite file per test. To run them on PostgreSQL as production does, start a PostgreSQL 16 database and set `TEST_DATABASE_URL=postgresql://user:pass@host:5432/db`. Some tests are skipped unless a code sandbox is running: set `PISTON_URL` (see "Code sandbox") to include them.

### Change the database

1. Edit the models in `backend/app/db.py`.
2. Create a migration against a PostgreSQL database that is at the latest version: `cd backend && DATABASE_URL=postgresql://... .venv/bin/alembic revision --autogenerate -m "describe the change"`. Read the generated file in `backend/migrations/versions/` and fix anything odd.
3. Apply it with `alembic upgrade head`. CI checks that the migrations match the models (`alembic check`).
4. Session data is stored as versioned JSON documents. If you change the shape of a session, bump `STATE_VERSION` in `backend/app/core/serialize.py` and add a conversion step so old rows still load.

### Change dependencies

- **Backend:** edit `backend/requirements.txt` (loose versions), install, test, then refresh the exact versions with `backend/.venv/bin/pip freeze` into `backend/requirements.lock` (remove `pip`, `setuptools`, `wheel`). The Docker image installs from the lock file.
- **Frontend:** `cd frontend && npm install <package>`, which updates `package.json` and `package-lock.json`. Commit both. If you installed through a private mirror, check the lock file still points at `registry.npmjs.org` before committing.

### Settings and secrets for development

Defaults work with no settings: SQLite in `backend/data`, a development-only secret key, demo area on. Copy `.env.example` only for the Docker deployment. See the configuration table in "Operating the production deployment" for every variable.

### Common development tasks

- **Sample data:** open `/demo` and use "Load sample data" and "Clear the sandbox". The demo database is wiped at every backend start.
- **Try the candidate experience:** `/demo`, then "Try the candidate experience". Use Chrome or Edge (speech recognition and recording).
- **Camera tuning page:** `/camera-test` shows live head and eye readings (see "Camera checks").
- **Scoring on AWS Bedrock (Mistral Large 3 in Mumbai by default, Claude when available):** every answer is rated **0 to 10**. Set `BEDROCK_MODEL_ID` (the model or inference-profile id your AWS account has access to) and `AWS_REGION`, and give the backend AWS credentials the normal AWS way, never in this repository: on a laptop set `AWS_PROFILE=<profile name from ~/.aws>` (or export the standard `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN`); on EC2 attach an IAM role to the instance and set nothing. The role or profile needs `bedrock:InvokeModel` on that model. Test the connection with `cd backend && AWS_PROFILE=... AWS_REGION=... BEDROCK_MODEL_ID=... .venv/bin/python -m app.cli bedrock-check`; it prints one plain sentence saying what works or what failed. Without `BEDROCK_MODEL_ID` a labelled placeholder scorer is used, and the scorecard says so.
- **Recordings in AWS S3:** by default recordings are files in `DATA_DIR/media`. To keep them in an S3 bucket instead, set `MEDIA_BACKEND=s3`, `S3_BUCKET=<bucket name>`, and `AWS_REGION` (or `S3_REGION`), with AWS credentials the same way as for Bedrock (`AWS_PROFILE` on a laptop, an IAM role on EC2). Optional: `S3_PREFIX` (default `media/`). Answer audio is uploaded straight away; the camera recording arrives in small chunks and is collected in `DATA_DIR/media-staging`, then uploaded as one file about two minutes after it stops growing (a background thread does this; if the server stops first, the file stays on disk and is uploaded at the next start). Everything is stored encrypted (SSE-S3), the bucket must have **Block all public access** on, and recruiters watch through a signed link that expires after about 5 minutes. For viewers far from the bucket's region, turn on **S3 Transfer Acceleration** (bucket, Properties tab; extra cost per GB; the bucket name must have no dots) and set `S3_ACCELERATE=true`: playback links then use the accelerated address, while uploads keep the normal one. `s3-check` warns if the setting is on but the bucket has it off. Retention and candidate-deletion remove the objects in S3 as well. The throwaway `/demo` always uses a folder. Test the bucket with `cd backend && MEDIA_BACKEND=s3 S3_BUCKET=... AWS_PROFILE=... AWS_REGION=... .venv/bin/python -m app.cli s3-check`.
- **Recording parts after a page refresh:** if a candidate refreshes the page during the test, the browser starts a new camera recording. It is saved as its own file (`<session>_video_p1.webm`, `_p2`, ...; the first recording keeps its original name), because two recordings glued into one file may play only up to the refresh. The reviewer page shows "Part 1, Part 2" and plays them one after another; "Play clip" on an event opens the part that was recording at that moment. The session clock carries on across the refresh, so event times stay correct. All parts are deleted with the session.
- **Sound in the camera recording:** the camera recording now carries the microphone as well as the picture (the consent text says "video with sound"). If a candidate refuses the microphone for the camera, the picture alone is recorded. Each spoken answer is still saved as its own audio clip.
- **Invitation and reminder email (Amazon SES):** set `EMAIL_BACKEND=ses` and `EMAIL_FROM=<an address verified in SES>` (optional `EMAIL_REPLY_TO`, `SES_REGION`). The invite form then has an "Email the candidate" tick box; the email holds the personal link and the calendar file, and the link is still shown to the recruiter, so a failed email never blocks an invitation. A background thread sends one reminder an hour before the slot (at most once; it points back to the invitation email because only a hash of the link is stored; an invitation made less than an hour before the slot gets no reminder). While the SES account is in its sandbox it can email only verified addresses, so ask the AWS owner for production access. The demo sandbox never sends email. Test with `cd backend && EMAIL_BACKEND=ses EMAIL_FROM=... AWS_PROFILE=... AWS_REGION=... .venv/bin/python -m app.cli email-check`.
- **The interviewer's voice (Amazon Polly):** set `VOICE_BACKEND=polly` (optional `POLLY_VOICE`, default `Kajal`, an Indian English neural voice, and `POLLY_ENGINE`). The server makes one MP3 per question and keeps it in `DATA_DIR/voice-cache`; the browser plays it and falls back to its own voice if anything fails. Choose a voice by running `.venv/bin/python -m app.cli voice-samples` (it writes one sample MP3 per voice into a folder) and listening. Test with `polly-check`.
- **Transcribe fallback (Amazon Transcribe):** the browser writes the transcript while the candidate speaks, and some browsers hear nothing. With `TRANSCRIBE_ENABLED=true` (needs `MEDIA_BACKEND=s3`; optional `TRANSCRIBE_LANGUAGE`, default `en-IN`) an answer that arrives empty but has a recording is sent to Transcribe and the words are filled in when the job ends, marked "Transcribed from the recording". A real answer is never overwritten. Jobs waiting for a result live in memory, so a server restart forgets them (the recording stays). If the scorecard was already scored, score it again to use the new words. Test with `transcribe-check`.
  - **IAM permissions the app needs on that bucket:** `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject` on `arn:aws:s3:::BUCKET/media/*`, and `s3:ListBucket` on `arn:aws:s3:::BUCKET`.

## Production and demo

One application, two areas:

- **Production** (`/`): staff sign in with an account. Roles are **admin**, **recruiter** and **sme**. Data is in PostgreSQL. Recordings are in a folder on the server.
- **Demo** (`/demo`, the "Demo" tab in the staff menu): a separate sandbox with its own throw-away database that is wiped at every start. No sign-in, fake data only, and it can never see production records. Set `DEMO_ENABLED=false` to remove it.

Candidates always use their personal link (`/candidate/<token>`). Demo candidate links live under `/demo/candidate/<token>`.

## Run the tests

```bash
backend/.venv/bin/python -m pip install --upgrade pip                 # once: editable installs need pip 21.3 or newer
backend/.venv/bin/pip install -e ./ai                                 # once, from the project root: the AI features package
python -m unittest discover -s ai -t .                                # the AI features on their own, no packages needed
cd backend && .venv/bin/python -m unittest discover -s tests          # SQLite, no services needed
TEST_DATABASE_URL=postgresql://user:pass@host:5432/db .venv/bin/python -m unittest discover -s tests   # PostgreSQL
cd frontend && npx tsc --noEmit && npx next lint && npm test
scripts/test_on_python312.sh   # the whole suite on Python 3.12 (what the server runs), with fresh dependencies, against PostgreSQL (needs TEST_DATABASE_URL, see the script)
```

**Before a release, and after each deploy**, run the checks that behave like production (see `docs/deploy-ec2.md`, "Prove it with the scripts"):

- `scripts/smoke_test.py`: about 56 end-to-end checks over HTTP (server ready, sign-in and two-step, records, the candidate's path, access control). `--read-only` is safe on a live server.
- `scripts/load_test.py`: 50 or 100 simulated candidates at once with reviewers watching, with timings for every step. It does not cover the AI service.
- `pip-audit -r backend/requirements.lock` (on Python 3.12) and `cd frontend && npm audit --omit=dev`: known vulnerabilities in the dependencies (CI runs both). The backend lock file was resolved on Python 3.12, so development needs Python 3.10 or newer.

An existing backend environment made before the `ai/` package existed needs the first line once; without it the backend
stops with "The AI features package `ai` is not installed".

## Everything is in this one folder

To move the project to another system run `scripts/export.sh` (add `--with-data` to include local data). It writes one `.tar.gz` next to the folder and leaves out installed packages, builds and `.env`. On the new system unpack it and run `scripts/setup.sh`, or use Docker.

| Path | Contents |
|---|---|
| `backend/` | API, migrations (`migrations/`), tests, `Dockerfile`, `requirements.lock` |
| `frontend/` | Web app, `Dockerfile` |
| `docker-compose.yml`, `.env.example` | Production deployment |
| `scripts/` | `setup.sh`, `run-local.sh`, `export.sh`, `backup.sh` |
| `docs/` | Architecture document, document builder |
| `.github/workflows/ci.yml` | Tests on every push |

## Operating the production deployment

Setup steps are in the Setup section above. For a server on AWS EC2 follow [docs/deploy-ec2.md](docs/deploy-ec2.md): it lists what to ask the AWS owner for, the files in `deploy/` (Caddy HTTPS proxy, `env.production.example`, install, backup, restore, update and purge scripts, systemd timers, CloudWatch agent), health checks, alarms, rollback and a test checklist. Reference tables follow.

### AWS services at a glance

Everything below is off by default. Each one is switched on by environment variables, needs permissions on the EC2 instance role (or an `AWS_PROFILE` on a laptop), and has a command that tests it before you rely on it. Run the commands from `backend/` with the same environment as the server, or in Docker with `docker compose run --rm backend python -m app.cli <command>`.

| Service | Used for | Switch on with | Test with | IAM actions needed |
|---|---|---|---|---|
| Bedrock | AI scoring of answers (0 to 10), and the questions in adaptive interviews | `BEDROCK_MODEL_ID`, `AWS_REGION` | `bedrock-check` | `bedrock:InvokeModel` on the model or inference profile |
| S3 | Recordings (audio and video), signed playback links | `MEDIA_BACKEND=s3`, `S3_BUCKET`, optional `S3_PREFIX`, `S3_REGION` | `s3-check` | `s3:GetObject`, `PutObject`, `DeleteObject` on `BUCKET/media/*`; `s3:ListBucket` on the bucket |
| S3 Transfer Acceleration | Faster playback far from the bucket's region | Enable it on the bucket, then `S3_ACCELERATE=true` | `s3-check` | `s3:GetAccelerateConfiguration` on the bucket |
| SES | Invitation and reminder email | `EMAIL_BACKEND=ses`, `EMAIL_FROM` (verified in SES), optional `EMAIL_REPLY_TO`, `SES_REGION` | `email-check` | `ses:SendEmail`, `SendRawEmail`, `GetAccount`, `GetEmailIdentity` |
| Polly | The interviewer's voice | `VOICE_BACKEND=polly`, optional `POLLY_VOICE` (default Kajal), `POLLY_ENGINE` | `polly-check`, `voice-samples` | `polly:SynthesizeSpeech` |
| Transcribe | Words for answers the browser could not hear | `TRANSCRIBE_ENABLED=true` (needs S3), optional `TRANSCRIBE_LANGUAGE` | `transcribe-check` | `transcribe:StartTranscriptionJob`, `GetTranscriptionJob`, `ListTranscriptionJobs`; S3 access as above |

Notes that matter in operation:

- **SES starts in a sandbox:** it can email only verified addresses. Ask for production access before real candidates.
- **The S3 bucket** must keep **Block all public access** on and **versioning off** (versioning would keep deleted recordings). A lifecycle rule that aborts incomplete multipart uploads after 7 days is recommended. The exact JSON policy is in [docs/deploy-ec2.md](docs/deploy-ec2.md).
- **The reminder email** (one, an hour before the slot) is sent by a background thread in the backend, so the backend must run continuously. It is sent at most once, and it points back to the invitation email because only a hash of the link is stored.
- **Transcribe jobs that are waiting** live in memory. A backend restart forgets them (the recording stays).
- **No access keys on the server:** use the instance role. Never put keys in `.env`.

### The AI service

Scoring, the AI question writer, Polly and Transcribe can run in their own container, the `ai` service (`ai/service/`),
which the backend calls over HTTP. One setting picks the mode:

| `AI_SERVICE_URL` | Where AI runs | Used for |
|---|---|---|
| set, e.g. `http://ai:8100` (the Docker default) | the `ai` container | Docker, production |
| empty (`AI_SERVICE_URL=`) | inside the backend process, as before | local development without Docker, tests. Not for the Docker stack: the `ai` container is part of it. |

- **Token:** set `AI_SERVICE_TOKEN` in `.env` (32+ random characters: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`).
  The `ai` container refuses to start without it, and the backend refuses a short one in production. Other `docker compose`
  commands (backups, `exec db`) do not need it. `deploy/scripts/update.sh` checks it before it rebuilds.
- **Private:** the `ai` service has no published port. It sits on an internal network (`ai_private`) that only the backend
  joins, plus its own route out to AWS. It runs as a non-root user with a read-only filesystem and no Linux capabilities.
- **Safe fallbacks:** if the `ai` service is down, answers are marked for a person to rate, adaptive invitations ask the
  candidate to retry, the browser reads the questions, and Transcribe jobs are retried.
- **Check it:** `docker compose run --rm backend python -m app.cli bedrock-check` (in service mode it reports what the
  `ai` service has set up), or `docker compose exec ai python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8100/health').read())"`.
- **AWS permissions:** by default the `ai` and `backend` containers use the same EC2 instance role, so the split isolates
  prompts, limits and logs but not the AWS permissions. Do not lower the instance metadata hop limit to 1: containers
  need a hop limit of 2 to reach the instance role at all, and with 1 the backend would lose S3 and SES as well as the
  `ai` service losing Bedrock, Polly and Transcribe. To also separate the permissions, give the `ai` container its own
  credentials (for example a role it assumes, with the credentials mounted only into `ai`), then remove Bedrock, Polly and
  Transcribe from the instance role the backend keeps for S3 and SES.
- **Run it on a laptop:** `AI_SERVICE_TOKEN=<32+ random characters> ai/.venv/bin/python -m ai.service --port 8100` (the service refuses to start without a token; `--no-auth` with no token is for quick local tests only), then start the backend with
  `AI_SERVICE_URL=http://127.0.0.1:8100 AI_SERVICE_TOKEN=<same token>`.

### Open-source models

These run in the `ai` service (or in the backend when `AI_SERVICE_URL` is not set) with no per-call fees. Model weights
download once into the `aidata` volume. All run on CPU.

| Feature | Model (licence) | Switch | Notes |
|---|---|---|---|
| Interviewer voice | **Kokoro-82M** (Apache-2.0) | `VOICE_PIPELINE=open` | Voice `af_heart:0.6,af_nova:0.4`, British (`b`), speed 0.95 ±3% per sentence, humanising pauses; one sentence plays while the next is made; acknowledgements made in advance. About 0.15x real time on CPU. |
| Listening | **Silero VAD** (MIT) + **faster-whisper `small.en`** (MIT) | `VOICE_PIPELINE=open` | The browser streams the microphone over a WebSocket and the server shows live captions (a piece is sent to Whisper after every 300 ms pause, or 20 s of talking). **An answer ends only when the candidate presses Finish early or the answer window's time runs out; silence never ends it.** After 20 s of silence it plays "Take your time. I'm still listening." once. `LISTEN_AUTO_END=true` (AI service) brings back the old silence rules: 1.5 s after a complete-sounding answer of 10+ words, 2 s normally, 3.5 s after "and/because", 6 s after only "um". |
| Phone / book / second screen | **MediaPipe Object Detector** EfficientDet-Lite0 (Apache-2.0) | always on | Runs in the browser (video stays on the device); logged-only integrity events `phone_detected`, `book_detected`, `laptop_detected`, `second_screen_detected`. |
| Face match with ID | **SFace** with **YuNet** (OpenCV: MIT and Apache-2.0, free, commercial use allowed). Runs on our server: no account, no per-use fee. | `FACE_MATCH_ENABLED` (off) | Off by default: biometric data needs consent and Legal approval. When on (set it for both the backend and the ai service), the setup check asks the candidate to agree and takes a reference photo, which is **required**: the page does not continue without it and the server refuses to start the first round without it. The camera frame is compared every 30 s, and an optional ID photo once. A mismatch is a logged-only flag (`different_person`, `id_photo_mismatch`) for the reviewer, and the candidate sees a gentle reminder (never the score); it is not counted and never ends the screening. Pictures are compared in memory and never stored; the candidate page shows the scores. AWS Rekognition and InsightFace are deliberately not used (they cost money or need a paid licence). Code: `backend/app/face_check.py`, `/v1/face/match`. |
| Second voice in an answer | **pyannote.audio** (MIT code, gated weights) | `SECOND_SPEAKER_ENABLED=true` + `HF_TOKEN` | Off by default. Checks saved answers in the background; logged-only `second_voice`. |
| Scoring and question writing | **A Bedrock model in Mumbai: Mistral Large 3** (`mistral.mistral-large-3-675b-instruct`); Claude when its AWS payment issue is fixed | `BEDROCK_MODEL_ID` | Claude is blocked on our AWS account in `ap-south-1` by `INVALID_PAYMENT_INSTRUMENT`; Mistral Large 3 passed `bedrock-check` and scored 12 of 12 example answers within 1 point of the human rating (a small, example-rated set: have experts rate real answers before relying on it). An open-LLM switch (`LLM_PROVIDER=openai` for Ollama or vLLM, in `ai/shared/llm.py`) exists but is not used; its settings are commented out in the env examples and docker-compose. |

- **Fallback:** if the voice pipeline is off, not installed, or anything fails (no WebSocket, voice error), the interview
  uses the browser's voice and speech recognition as before.
- **Python 3.12** for the voice and listening packages (current Kokoro does not support 3.13). The Docker image uses 3.12.
  Locally: `~/miniconda3/bin/conda create -p ai/.venv312 python=3.12`, then
  `ai/.venv312/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu` and `ai/.venv312/bin/pip install -e "./ai[all]"`.
- **Try them on your own:** `python -m ai.tts.try_it`, `python -m ai.listen.try_it --mic`, `python -m ai.objects.try_it --image x.jpg`,
  `python -m ai.face_match.try_it --selfie a.jpg --id b.jpg`.
- **Hardware:** a 4-core CPU handles a few interviews at once. For many at once, run the `ai` service on a bigger instance
  or a GPU (`WHISPER_DEVICE=cuda`, `WHISPER_MODEL=large-v3-turbo`).

### Upgrading a running deployment

Database changes are Alembic migrations in `backend/migrations/versions/`. The `migrate` service applies them on every start, so an upgrade is: back up, pull, rebuild, start, check.

```bash
deploy/scripts/update.sh        # EC2: backs up, pulls, rebuilds, restarts, waits for /ready
docker compose run --rm migrate alembic current    # should print the newest revision (0009 at the time of writing)
```

If you do not use the deploy scripts: `scripts/backup.sh`, `git pull`, `docker compose up -d --build`, then the `alembic current` check.

| Migration | What it adds | Notes |
|---|---|---|
| 0001 to 0005 | Schema, staff accounts, question bank, candidate skills, coding questions | Earlier releases |
| 0006 | `invitations.reminders` (which reminder emails were sent) | Added with the SES email work |
| 0007 | `invitations.interview_mode` (question bank or adaptive, chosen per invitation) | Existing invitations count as question bank |
| 0008 | `roles.job_description` | Existing roles get an empty description and cannot use adaptive mode until someone edits the role and adds one |
| 0009 | `invitations.invite_sent_at` (when the invitation email was sent) | Existing invitations show as not emailed |

Release notes for the current version, for anyone upgrading from the commit before it:

- **New packages:** `boto3` (AWS) and `pypdf` (resume reader) are in `requirements.lock`. **The backend image must be rebuilt** (`--build`), or S3, email, voice and resume upload fail on the server.
- **New settings** (all optional, defaults keep today's behaviour): `S3_ACCELERATE`, `S3_REGION`, `EMAIL_BACKEND`, `EMAIL_FROM`, `EMAIL_REPLY_TO`, `SES_REGION`, `VOICE_BACKEND`, `POLLY_VOICE`, `POLLY_ENGINE`, `TRANSCRIBE_ENABLED`, `TRANSCRIBE_LANGUAGE`. They are already passed through `docker-compose.yml`; add the ones you want to `.env` (templates: `.env.example`, `deploy/env.production.example`).
- **New AWS permissions:** the instance role needs the actions in the table above for each service you switch on.
- **The classic (short) test plan is removed.** Every role uses the 60-minute plan. Saved roles and sessions from the old flow still load (the old settings are ignored; an old session's single coding step is dropped).
- **Roles are editable, and the interview mode moved** from the role form to the invite page. The old combined page `/recruiter/new` is gone: use `/recruiter/roles` and `/recruiter/invite`.
- **The test plan changed, in both modes:** 3 multiple choice and 5 theory questions in 15 minutes (was 5 and 3 in 16), and 3 scenario questions of 5 minutes (was 2 of 7). Roles saved under the old numbers get the new ones automatically when they are loaded. Sessions already started keep the numbers they started with.
- **Interview modes are redefined.** Question bank: random questions at the role's level, about the role's skills only (the candidate's own skills no longer change the questions; the invite form keeps them for reference). Adaptive: AI-written questions from the job description, no longer "bank plus a follow-up". The rule-based follow-up questions are removed. **A job description is now required for every role** (the role form and the API refuse a role without one).
- **Adaptive mode needs Amazon Bedrock** (`BEDROCK_MODEL_ID`, the same setting and permission as scoring). Without it the invite form offers question bank only. It costs well under 10 cents per adaptive candidate on top of scoring: one call for the knowledge round, one for the first scenario and one after each of the first two answers.
- **Invitations:** the link now works from 5 minutes before the start until **15** minutes after it (it was 10). The 24-hour reminder is gone: there is one reminder, an hour before. A new dashboard status **Did not appear** and a **Resend invite** action (a new date and time, a new link) cover candidates who never joined. Invitations created before this release keep the closing time they were created with (10 minutes after the start).
- **Camera recordings now carry sound** (the consent text says so; its wording is still a placeholder until Legal confirms it).
- **Rollback:** see the Rollback section of [docs/deploy-ec2.md](docs/deploy-ec2.md). Migrations 0006 to 0009 only add a column each, so older code keeps working against a migrated database; restore the backup only if something else went wrong.
- **Checked:** migrations 0001 to 0009 apply cleanly on PostgreSQL 16 from an empty database, and the whole backend test suite passes against PostgreSQL (422 tests, 24 skipped). **Not yet verified on a real server:** the deployment files as a whole, and an upgrade of a database that already holds data. Back up before the first upgrade and read the `migrate` logs (`docker compose logs migrate`).

### Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `development` | `production` turns on strict checks. Startup refuses an unsafe or unmigrated setup. |
| `DATABASE_URL` | local SQLite file | PostgreSQL address in production |
| `SECRET_KEY` | none | 32+ characters in production. Encrypts authenticator secrets. |
| `FRONTEND_URL` | none | Public address, used in invitation links |
| `PRIVACY_NOTICE_URL` | empty | Where the welcome page's "Read the privacy notice" link goes: the company's own page (`https://...`). Empty: the app's own **draft** notice at `/privacy` (`frontend/app/privacy/page.tsx`, with `[square bracket]` placeholders for Legal to fill in). |
| `MFA_POLICY` | `none` | `none`, `admins` or `all` (authenticator app required). Staff can always turn it on for themselves. |
| `DEMO_ENABLED` | `true` in development, `false` in production | Serve the demo sandbox. Production leaves it off unless you set it to `true` |
| `SESSION_HOURS`, `IDLE_MINUTES` | 12, 120 | Sign-in lifetime and idle timeout |
| `MEDIA_RETENTION_DAYS` | 60 | Recordings older than this are deleted by `purge-media`. 0 keeps them. |
| `RECORD_RETENTION_DAYS` | 365 | Candidate records older than this are deleted by `purge-records`. 0 keeps them. |
| `MEDIA_BACKEND` | local | `local` keeps recordings in `DATA_DIR/media`; `s3` keeps them in an S3 bucket (needs `S3_BUCKET`). |
| `EMAIL_BACKEND`, `EMAIL_FROM`, `EMAIL_REPLY_TO`, `SES_REGION` | `none`, empty, empty, `AWS_REGION` | Invitation and reminder email through Amazon SES (`ses` turns it on). |
| `VOICE_BACKEND`, `POLLY_VOICE`, `POLLY_ENGINE` | `browser`, `Kajal`, `neural` | Who reads the questions aloud (`polly` uses Amazon Polly). |
| `TRANSCRIBE_ENABLED`, `TRANSCRIBE_LANGUAGE` | `false`, `en-IN` | Fill in answers the browser could not hear, with Amazon Transcribe (needs S3 recordings). |
| `S3_ACCELERATE` | `false` | Sign playback links with S3 Transfer Acceleration (enable it on the bucket first). |
| `S3_KMS_KEY_ID` | empty | The KMS key that encrypts recordings (an alias such as `alias/screening-recordings`). Empty: S3-managed keys (AES-256). The role the app runs as needs `kms:GenerateDataKey` and `kms:Decrypt` on the key. |
| `S3_BUCKET`, `S3_PREFIX`, `S3_REGION` | empty, `media/`, `AWS_REGION` | The bucket, the folder inside it, and its region when `MEDIA_BACKEND=s3`. |
| `DATA_DIR` | `backend/data` | Recordings and the demo sandbox |
| `PISTON_URL` | none | Code sandbox address. Required in production. |
| `CODE_RUNNER` | auto | `piston` when `PISTON_URL` is set, else `node` (development only) |
| `ALLOW_UNSAFE_RUNNER` | `false` | Lets production use the `node` runner anyway. Not recommended. |
| `AUTH_DISABLED` | `false` | Development and tests only. Refused in production. |

### Accounts, sign-in and security

- **Who can see and do what.** Three roles; the server refuses what a role may not do, and each page shows a clear "no access" message to a role that opens it by typing the address (rules in `frontend/lib/access.ts`, tested route by route in `backend/tests/test_rbac.py`).

  | | Admin | Recruiter | SME (subject-matter expert) |
  |---|---|---|---|
  | Dashboard, clients, roles, candidates, invitations, candidate reports, scorecards, decisions, PDFs of those pages | yes | yes | no |
  | Delete a client, delete a candidate's data | yes | no | no |
  | Platform rules (Admin, Settings) | change | read only, shown as "Platform rules" | no |
  | Question bank: read every question | yes | no (the role form still shows the counts) | yes |
  | Question bank: approve a **draft** | yes | no | yes, drafts only |
  | Question bank: retire, restore, send to review, import, export, templates | yes | no | no |
  | Users, audit log | yes | no | no |
  | Camera test, voice test, demo sandbox | yes | yes | no |
  | Account and security (password, two-step sign-in) | yes | yes | yes |

  Everyone with a staff account sees all clients and candidates; nothing is limited to "my own". An SME lands on the question bank after signing in.
- Staff accounts are managed in the app (Admin, then Users). An admin creates a user and gets a one-time temporary password to pass on; the user must choose their own at first sign-in. Passwords: 12+ characters, checked against common passwords, stored with Argon2id. Five wrong attempts lock the account for 15 minutes.
- Optional authenticator-app (TOTP) second step under **Account**. Admins can reset it for someone who lost their phone.
- Every sensitive action (sign-in, user changes, decisions, deletions) is written to the **audit log** (Admin, then Audit). It records staff emails and session ids, not candidate details.
- If all admins are locked out: `docker compose run --rm backend python -m app.cli reset-password --email you@company.com` (also `reset-mfa`, `list-users`).
- Unsafe requests need the `X-Requested-With` header, which the app adds (CSRF protection). Pages are served with a strict content security policy, no framing and no sniffing.

### Retention and deleting data

Run these on a schedule (cron, or your platform's scheduler):

```bash
docker compose run --rm backend python -m app.cli purge-media      # recordings past MEDIA_RETENTION_DAYS
docker compose run --rm backend python -m app.cli purge-records    # records past RECORD_RETENTION_DAYS
docker compose run --rm backend python -m app.cli delete-candidate --session <id>   # on request
```

Admins can also use **Delete candidate data** on a candidate's page. Recordings are deleted after **60 days** (decided; the scores and decisions stay). The 365 day period for candidate records is not yet confirmed, and neither is the consent wording. The 60 days is counted from when the session was created, and it is run by the daily purge (03:00 server time, see the deploy guide), so a recording can stay up to a day longer.

**The candidate's agreement is saved on the server.** On the welcome page the candidate reads the consent text (it comes from the server, from `backend/app/core/consent.py`, so what is shown is exactly what is recorded) and ticks the box. Pressing **Start my screening** first saves, with the session, which text they agreed to (its version and the words themselves, plus a fingerprint of the words) and when; if it cannot be saved the candidate is told and stays on the page. The reviewer sees it on the candidate's Overview tab: when it was accepted (IST), the text version, the exact words, and how long it is kept. The record is part of the candidate's record, so it is kept for **RECORD_RETENTION_DAYS (365 days by default)** and is removed with it by `purge-records` and by a deletion request. Agreeing twice to the same text keeps the first time. **The server enforces it:** until the agreement for the current text is on file, the server refuses to start the knowledge or spoken round, to take any part of the camera recording, and to take the setup photo (the answer is `409` with the reason `consent_required`). A session whose first round had already begun before this rule existed is left alone so nobody is cut off in the middle. An audit-log entry (`consent.accepted`, with only the session id, the version and the fingerprint, no personal data) is also written. The wording is still a placeholder: when Legal supplies the final text, replace it in `consent.py`, change `CONSENT_VERSION` and set `CONSENT_FINAL = True`, so every record says which text it was. Sessions started before this was added show "No agreement was recorded" for the reviewer.

**Privacy notice link.** The welcome page links to the privacy notice (in a new tab). By default it goes to the app's own draft page at `/privacy`; set `PRIVACY_NOTICE_URL` to the company's real notice and the link goes there instead.

### Backups

`scripts/backup.sh` writes a database dump and a recordings archive into `backups/`. The restore commands are in the script header. Test a restore before relying on it.

### Question bank

Questions live in the database. Each has a **type** (`mcq` multiple choice or conceptual, `theory` short typed answer, `scenario` scenario-based, answered by voice). There are four categories in all, named the same on every screen: **MCQ**, **Written**, **Scenario-based(spoken)** and **Coding** (a separate bank with its own file). The old type `spoken` was merged into `scenario`: files that still say `spoken` are read as `scenario`, and saved questions are converted when the backend starts), a **skill**, an optional **cluster** (a group of related skills, such as `backend-java` for java, spring, hibernate and microservices), a **level** from 1 to 3 (Level 1 for freshers, Level 2 for mid experience of 3 to 5 years, Level 3 for experts with 6+ years), a suggested time in minutes, and a **status** (`draft`, `in_review`, `approved`, `retired`). Only approved questions reach candidates.

- **Roles** pick skills and a level (and can paste a job description to suggest skills). Questions closest to the role's level are asked first, then one step either side. The role form shows how many approved questions exist per skill and type.
- **Import** (admins): Admin, Question bank, Import questions, or `python -m app.cli import-questions FILE.csv|FILE.json [--dry-run]`. **Files have no status column.** Every new question arrives as a **draft**; a question with the same id that the file **changes** (text, level, options and so on) is **updated and goes back to draft**, so it is approved again after the edit; one the file leaves as it is stays untouched with its status, so importing again after adding more questions never undoes an approval, and never adds a duplicate. A `status` column in a file is ignored. Approve drafts on the same page: **Approve** on a row, or **Approve all shown** for the filtered list (admins). Rows with a problem are listed by row number and skipped; the rest are saved. "Check only" validates without saving. The CSV template is downloadable from the same dialog.
- **CSV columns:** `id, type, skill, cluster, level, minutes, text, options, answer, rubric`. Options and rubric anchors are separated by `|`. For `mcq`, `answer` is the text of the correct option (several separated by `|`). For `theory` and `scenario`, `rubric` needs exactly 4 anchors, weak to strong. The CSV template has one example row of each type. JSON uses the same field names (lists instead of `|`).
- **Export** the whole bank as CSV or JSON from the same screen or `python -m app.cli export-questions`, edit, and import again.
- **Placeholders:** the development and demo databases start with a small placeholder bank so the product runs end to end. In production it starts empty. `python -m app.cli seed-questions` loads the placeholders into an empty bank (for a staging check, not for real use).
- A candidate keeps the exact questions they were given. Later edits or retiring a question never change a stored session or score.
- Multiple-choice questions are used by the multiple-choice round of the 60-minute plan (see below).

### Invitations: the link, the reminder and candidates who do not appear

| Moment (a 5 pm IST slot) | What happens |
|---|---|
| When the recruiter invites | The invitation is emailed to the candidate (when email is set up) with the personal link and a calendar file. The dashboard records when it was sent. The link is also shown to the recruiter, so it can be shared by hand. |
| 4:00 pm | One reminder email ("starts in about an hour"), sent once. It points back to the invitation email, because only a hash of the link is stored. Nothing is sent if the invitation was made less than an hour before the slot, or if the candidate has already joined. |
| Before 4:55 pm | The link does not work yet. The candidate sees when it opens. |
| 4:55 pm to 5:15 pm | The link works, **once**. Joining is limited to this window (5 minutes before the start to 15 minutes after it). Someone who joined in time keeps going after 5:15 pm; only starting is limited. |
| After 5:15 pm | The link has expired. The candidate sees "This link has expired", the time of the interview and when the link stopped working, and is told to contact the recruiter. |

- **Did not appear:** an invitation nobody joined before its link expired gets the dashboard status **Did not appear**, with its own filter next to Ended. The row shows when the invitation email was sent (or "Link was not emailed" when the recruiter shared it by hand) and when the link expired. The pipeline chart counts these separately from **Invited**, which now means a link that has not expired yet.
- **Resend the invite:** the **Resend invite** button on a Did not appear row asks for a new date and time and sends a new link (and calendar file, and the reminder an hour before the new time). The old link stops working, the candidate returns to **Invited** until the new slot, and the change is recorded in the audit log (ids only). It works only for a candidate who has not joined.
- **Every time is in Indian Standard Time (IST).** Emails (the slot and the link window), the calendar entry's description, the page a candidate sees when a link is too early or expired, the dashboard (slot, invite sent, link expired), the audit log and the question upload times all say "IST", whatever time zone the browser or the server is set to. The date and time boxes on the invite and resend forms are read as IST too. India has no daylight saving, so a fixed offset of 5 hours 30 minutes is exact (`backend/app/mailer.py` and `frontend/lib/time.ts`). The calendar entry itself carries the exact moment, so a calendar app shows it in the candidate's own zone, and its description repeats the IST time.
- **Settings** (`backend/app/core/settings.py`): `join_early_seconds` (300) and `join_late_seconds` (900).

### The 60-minute test plan

Every role uses the **standard 60-minute plan**, in both interview modes. The candidate does three rounds in this order, and the server keeps every clock:

| Round | What | Time | How it works |
|---|---|---|---|
| 1. Knowledge questions | 8 questions: **3 multiple choice and 5 theory** (short typed answers) | 15 minutes in total | One shared timer. The candidate moves freely between questions and can change answers until they submit or time ends. Options and question order are shuffled per candidate. Multiple-choice answers are graded by the server and the correct answers are never sent to the browser. Theory answers are typed (a few sentences, saved as the candidate types) and are rated against the question's rubric when the scorecard is built; a person can override the rating. |
| 2. Scenario questions | 3 scenario-based questions, answered by voice | 5 minutes each (15 minutes) | The AI asks aloud. When it has finished, a 5-second countdown runs and the 5-minute answer window opens by itself (there is no button to press, so nobody can wait before starting). In adaptive mode each next question is written after the answer before it. |
| 3. Coding | 3 coding questions, candidate marks 2 as final | 30 minutes in total | One shared timer starts when the candidate first sees question 1. They move freely between all three, and their code is kept for each. They must mark exactly 2 as final, and only those 2 are graded and scored. If time ends with fewer than 2 marked, the most recently edited questions fill the gap. |

- **Interview mode** is chosen for each candidate on the invite page. The plan above is the same in both modes.
  - **Question bank:** all questions come from the bank, **at the role's level and about the role's skills** (the candidate's own skills do not change them). Within a level the choice is **random for each candidate**, so candidates for one role get different questions; a candidate keeps the questions they were given, so a refresh or a restart never changes them. If the bank has too few questions at the role's level, the nearest levels fill in; "general" questions only fill what is still missing. A role with no approved multiple-choice or theory questions skips round 1, and a role with no scenario or spoken questions cannot start (the link is not used up). Coding questions are chosen the same way.
  - **Adaptive:** the AI writes the questions from the role's title, level, skills, **job description** and the hiring manager's notes, not from the bank (this needs Amazon Bedrock; the invite form switches adaptive off when it is not set up, or when the role has no job description). The knowledge round (3 multiple choice and 5 written questions) is written when the candidate opens the link, so that takes a few seconds. The scenario questions are written one at a time: the first from the role, each next one from the answers so far. After a strong answer the next question is harder, and it does not have to stay on the same topic; after an adequate answer it keeps the level and may change topic; after a weak answer it stays at around the same level (never easier) and usually moves to a different skill; if the candidate gave no answer (skipped, or submitted empty), the next question is a fresh one on a different topic at the same level and does not build on the unanswered one. These rules are enforced in code, not only asked of the model. The recruiter sees, for each question, how the AI judged the answer before and why it chose this one (difficulty 1 to 5). If a next question cannot be written, the candidate sees "Preparing your next question" and the app retries; nothing they said is lost. **Coding questions still come from the coding bank in both modes** (an AI-written problem would need its tests checked first). The AI's questions are not reviewed by a person before the candidate sees them.
- **Scorecard:** multiple-choice results count per skill, each answered theory question and each scenario answer is rated against its rubric, and each of the two final coding questions is rated from its hidden tests. Scale and weights are still the earlier 0 to 4 placeholders (the 0 to 10 scale is a separate task).
- **Recruiter view:** a Knowledge questions tab (every question, the candidate's choice and the correct one, and the typed theory answers with their rubric), a Coding tab with all three questions (the two scored ones are labelled), and a status "Knowledge questions" on the dashboard. The invite page lists the skills the candidate was tested on.
- **Settings** (per role overrides, defaults in `backend/app/core/settings.py`): `mcq_count` (3), `theory_count` (5), `mcq_seconds` (900), `scenario_count` (3), `scenario_window_seconds` (300), `coding_task_count`, `coding_pick`, `coding_round_seconds`.
- **The classic plan is gone:** the earlier short flow (spoken questions with rule-based follow-ups, then one coding task) and its settings (`plan`, `question_count`, `coding_seconds`) were removed. Every role uses the 60-minute plan. A saved role or session from that flow still loads: the unknown settings are ignored, and a session's old single coding step is dropped.
- **Sample data:** the demo sandbox's sample candidates follow the standard plan, with multiple-choice results and a coding round.

### Code sandbox

Candidates' JavaScript runs inside Piston, not in the backend. Each submission gets its own isolated box with **no network**, its own process space, and hard limits: 10 seconds in total (1 second per test), 256 MB memory, a capped number of processes and capped output. Inside the box the code also runs in a script context with no `process`, `require` or `console`, and test answers are returned as text, so the code cannot print or forge results. Hidden test answers stay on the server side of the harness.

- **Docker Compose** starts `piston` and runs `sandbox-init` once to install the language runtimes (see Coding languages). The first run needs internet for that one step (the runtime is kept in the `pistondata` volume afterwards). Pin the Piston image to a tested version before going live.
- **Settings:** `PISTON_URL` (set automatically by Compose), `CODE_RUNNER` (`piston` or `node`; default is piston when `PISTON_URL` is set), `ALLOW_UNSAFE_RUNNER`. If Piston is down, interviews still work and the coding step shows a clear error; `/ready` reports `code_sandbox: unavailable`.
- **Try it without Compose:** `docker run -d --name piston --privileged -p 127.0.0.1:2000:2000 -v piston-data:/piston -e PISTON_RUN_TIMEOUT=10000 -e PISTON_OUTPUT_MAX_SIZE=65536 -e PISTON_RUN_MEMORY_LIMIT=268435456 -e PISTON_MAX_PROCESS_COUNT=512 ghcr.io/engineer-man/piston:latest`, then `PISTON_URL=http://127.0.0.1:2000 backend/.venv/bin/python -m app.cli sandbox-install`, then start the backend with `PISTON_URL=http://127.0.0.1:2000`.
- **Apple Silicon:** the Piston image is Intel-only, so it runs under emulation (add `--platform linux/amd64`). It worked in testing but is slower. Real servers are normally Intel.
- **Test it:** `PISTON_URL=http://127.0.0.1:2000 backend/.venv/bin/python -m unittest discover -s backend/tests -p test_sandbox.py` runs attack checks (endless loop, memory hog, process flood, network, escape attempts, forged results).
- **Not covered:** one candidate's code cannot affect another's (separate boxes), but the sandbox is only as strong as Piston and the host's kernel. Keep the host patched and do not run other sensitive services on it.

### Coding languages

Candidates can code in **JavaScript, TypeScript, Python, Java, C#, C++ and Go**. **The candidate chooses the language on each coding question** from a "Language" dropdown on the question page, and can use a different language for each question. Nothing is tied to their skills or the role.

- **What they see:** each question starts in JavaScript with that language's starter code. Switching language shows the starter for the new language, and the code already written in the other language is kept, so switching back and forth loses nothing. The example tests and the Run button use the language chosen at that moment, and the two questions marked final are graded in the languages they were written in. The recruiter's view shows each question's language and the right file name.
- **Which languages are offered:** the role's list of allowed languages, limited to those the code sandbox has installed. The new-role form's "Coding language" setting is "Candidate chooses on each question" by default. Choose one language there to fix it for a role (no dropdown then), or set `coding_languages` in the role's settings. A role whose languages the sandbox lacks is refused with a clear message when it is created. If only JavaScript is allowed, the original JavaScript function questions are used and there is no choice.
- **How the questions work.** JavaScript has the original function questions (the code defines a function and the tests call it). Every language, JavaScript included, also has **input and output questions**: the program reads the test input from standard input and prints the answer, and the output is compared with the expected text (trailing spaces and blank lines at the end are ignored). This works the same in every language and needs no test code per language. Only the input goes to the sandbox, never the expected output, so the code cannot see the hidden answers.
- **Coding questions are data, in the question bank.** Each is written once and works in every language. It has a title, a prompt (what the input looks like and what to print), a skill, a level, a few **example tests** the candidate sees and **hidden tests** that are graded (3 to 20). Tests are pairs of input text and expected output text.
- **Importing coding questions (admins):** Admin, Question bank, **Coding questions** tab, **Import coding questions**, or `python -m app.cli import-questions FILE.json --coding [--dry-run]`. The dialog downloads a **CSV template** (and a JSON one). **CSV has one row per test**: columns `id, title, skill, level, prompt, test_type, input, expected`; put the title, skill, level and prompt on the first row of a question, then one row for each test with `test_type` = `example` (shown to the candidate) or `hidden` (graded); rows with the same id are one question, and a cell can hold several lines (Alt+Enter in Excel). A missing final newline in an input is added for you. The older CSV with the tests as JSON text (`visible_tests`, `hidden_tests`) is still accepted. Same rules as questions: no status column, new ones arrive as drafts (approve them in the Coding questions tab), the same id is updated and goes back to draft only if the file changed it (an unchanged one keeps its status), rows with a problem are listed by row number and skipped, and "Check only" validates without saving. Export from the same tab or `python -m app.cli export-questions --coding`.
  - **JSON:** `{"coding_questions": [{"id", "title", "skill", "level", "prompt", "visible_tests": [{"input", "expected"}], "hidden_tests": [...]}]}`.
  - **CSV:** one row per test, with the columns `id, title, skill, level, prompt, test_type, input, expected` (see above). Export from the Coding questions tab writes the same format.
  - **Rules:** 1 to 5 example tests, 3 to 20 hidden tests, and the prompt must say what the input looks like and what to print. Only the input is ever sent to the code sandbox, never the expected output.
- **Which three coding questions a candidate gets:** the role's skills first, taken in turns, then `general` questions only to fill the rest, nearest to the role's level first and random inside a level. A candidate keeps a copy of the questions they were given, so retiring or editing a question later never changes a test in progress. If the bank has fewer than three approved coding questions for a role, the candidate link is refused with a clear message (and not used up), and the new-role screen warns the recruiter. The placeholder questions (two sum, balanced brackets, most frequent word, all `general`) load automatically in development and demo, and in production only with `python -m app.cli seed-questions`.
- The original JavaScript function questions (used when a role allows only JavaScript) are still in the code and not in the bank.
- **Install the runtimes in the sandbox once:** `python -m app.cli sandbox-install` installs every language, or `--languages java,python` (or the `SANDBOX_LANGUAGES` setting) installs only some. Docker Compose does this in the `sandbox-init` step. **All seven take about 6 GB of disk** in the sandbox's data volume, so install only the languages you need on a small host. Candidates can only choose a language the sandbox has.
- **Sandbox settings** (already in the Compose file and in the `docker run` command above): `PISTON_MAX_PROCESS_COUNT=512` is needed for Go, whose compiler starts many threads. Run time per test is 5 seconds. Java, C++ and C# also have to compile, which takes a second or two.
- **Checked in this project:** correct solutions pass every test, and the starter code fails, for Python, JavaScript, TypeScript, Java, C++ and Go (`PISTON_URL=... python -m unittest discover -s tests -p test_languages.py`). **C# could not be checked on a Mac with Apple Silicon**, because the C# compiler (mono) crashes under the Intel emulation. Test it on an Intel server before using it.
- **TypeScript** is compiled with a modern standard library, and a line is added at the top of the file for that, so compile error line numbers are one higher than the candidate's own. Java compile errors show the file as `Main.java.java`. That is cosmetic.

### Known limits

- **Run one backend instance.** Session locks are in process, and recordings are on a local folder. Moving to several instances needs shared storage (S3 is the planned interface, not built) and a shared lock.
- **Code sandbox.** In production candidates' code runs in a [Piston](https://github.com/engineer-man/piston) container (see "Code sandbox" below). The local `node` runner is for development and tests only, and production refuses to start with it unless `ALLOW_UNSAFE_RUNNER=true`. The sandbox container runs in privileged mode (that is how Piston builds its isolation boxes), so run it on a host you control, and keep it off the public network.
- Scoring uses the labelled placeholder scorer unless Bedrock is configured (see below). Not yet tested against Bedrock.

## Dashboards and pages

Production pages need sign-in. In the demo area the same pages sit under `/demo`.

| Address | Role | What it shows |
|---|---|---|
| `/` | Everyone | Landing page: staff sign in, demo |
| `/login` | Staff | Sign in (and authenticator code if set up) |
| `/recruiter` | Recruiter, admin | Pipeline, statistics, charts, candidate table, roles |
| `/recruiter/sessions/<id>` | Recruiter, admin | One candidate: scorecard, spoken answers, coding, integrity timeline, decision. Admins can delete the candidate's data. |
| `/recruiter/roles` | Recruiter, admin | Every role, newest first, with search. Edit a role or invite a candidate to it. |
| `/recruiter/roles/new`, `/recruiter/roles/<id>` | Recruiter, admin | Create a role, or edit one (changes apply to candidates who have not started; a started session keeps its settings) |
| `/recruiter/invite` | Recruiter, admin | Invite a candidate to a role. Choose the interview mode here (question bank, or adaptive: questions written by the AI from the job description and adapted to the answers). Step 1 finds the candidate or adds a new one. In the add form, choosing a resume (PDF, DOC or DOCX, up to 5 MB) fills in the name, email, number and technologies straight away, shown highlighted; the candidate can be saved only after the recruiter ticks that they checked them. The technologies are kept with the candidate and used for the invitation's reviewer notes unless the invitation gives its own. The resume is kept privately with the candidate. |
| `/account` | Staff | Change password, authenticator app |
| `/admin` | Admin | Platform defaults and open decisions |
| `/admin/users` | Admin | Create users, roles, temporary passwords, deactivate, reset authenticator |
| `/admin/audit` | Admin | Audit log |
| `/candidate/<token>` | Candidate | Consent, spoken questions, coding, done. Single-use link. |
| `/demo` | Anyone with the link | Demo hub: sample candidates, try the candidate experience, reset |

## Camera checks

- **Staff test page:** `/camera-test` runs the setup check and then shows live head and eye readings against the candidate limits, plus the events the screening would record. Nothing is sent. Use it to try your own camera and to tune thresholds.
- **How looking away works:** at setup the candidate looks at the screen for 3 seconds (calibration). During the screening the head turn, head tilt and iris position are compared with that baseline about 5 times a second. A look-away that lasts 3 seconds is sent to the server as one event, and again every 10 seconds while it continues. The server counts it, warns the candidate and ends the session at the limit (default 5). A person reviews and can reinstate. Thresholds are placeholders (`frontend/lib/gaze.ts`). Run the logic tests with `cd frontend && npm test`.
- **Not counted:** no face in view and a second face are logged only. Short glances and blinks are ignored.
- **Face detection files:** `npm install` copies the MediaPipe WebAssembly runtime and downloads the Face Landmarker model (about 4 MB, Apache 2.0) into `frontend/public/mediapipe` (see `scripts/setup-mediapipe.mjs`). The app serves them itself. If the model cannot be downloaded, download the file named in the script output by hand. Without it the setup check says face detection is unavailable and a person reviews the video.
- **Privacy:** the MediaPipe library contains a usage-statistics logger that posts to `odml.pa.googleapis.com`. The app sends a `Content-Security-Policy: connect-src 'self'` header so browsers block it (and any other third-party connection from the pages). Keep that header.
- **Recording:** video is `webm`, about 400 kbps (roughly 180 MB for an hour), saved as one file per session under the data folder (`media/`). Needs Chrome or Edge.

## POC shortcuts to replace

- Scoring: `PlaceholderScorer` rates answers from length and reasoning words. To use Claude on Amazon Bedrock instead, set `AWS_PROFILE` (or use an EC2 role), `AWS_REGION` and `BEDROCK_MODEL_ID` before starting the backend (`boto3` is already installed by setup). The scorecard labels which scorer produced it. The scoring prompt, parsing and safety checks are in `ai/answer_scoring/scorer.py`.
- Dimension names, the question-to-dimension mapping and the 0 to 10 rating scale are placeholders (`scorecard_service.py`).
- Code runner for development: Node permission mode in a subprocess (`backend/app/core/runner.py`), needs Node 22 or newer. Not a production sandbox. Production uses Piston (see Code sandbox).
- Editor: plain textarea with line numbers. Planned: Monaco.
- Voice: browser speech synthesis for the AI voice and browser speech recognition for transcripts. Planned: Amazon Polly and Amazon Transcribe streaming.
- Adaptive questions: `LLMQuestionWriter` in `ai/question_writer/writer.py` (Claude on Bedrock; `backend/app/core/adaptive.py` converts its questions) and `AdaptiveFlow` in `adaptive_flow.py`. The older rule-based follow-up turns were removed.
- Storage: PostgreSQL for records, local folder for recordings (S3 planned).

## Decided settings and the Admin screen

- **Decided:** the six scoring dimensions (Problem solving, Technical depth, Communication, Code quality, Debugging, System design), the result bands (**90 and above Strong, 70 to 89 Good, 50 to 69 Average, below 50 Weak**; Average cannot be shared with the client, Weak is rejected), the looking-away limit (5 warnings), a reviewer can reinstate, no pausing, leaving the test window for 10 seconds ends the test, and the consent text (confirmed by Legal, version `consent-v2`).
- **Still open:** the answer window length (120 seconds) and a few product questions listed on the Admin screen. Defaults live in `backend/app/core/settings.py`.
- **Editable on the Admin screen (admins only):** the looking-away limit, 1 to 20. A change is saved in the `app_settings` table (migration 0011), written to the audit log, kept across restarts, and used by every test that starts afterwards, whatever the role's saved copy says. A test already under way keeps its value. More settings will be added to `ADMIN_EDITABLE` in `settings.py` as they become editable.
- **Paste rule:** only text copied from the test page can be pasted into the coding editor and the typed answer boxes. A paste of anything else is refused, with a message, and logged for the reviewer. This is enforced in the browser, so it stops pasting from other apps and sites but cannot stop a person typing from a second device.

## Clients, requirements and skills

- **Clients** (Clients page, recruiters and admins): account name, email (optional) and status (Active or Inactive). Only active clients can receive new roles. A client that has roles cannot be deleted: set it to Inactive.
- **Every role has a client** (required, chosen from a searchable list) and an optional **client requirement number**. Roles that existed before clients were added are mapped to one client named "Existing roles" when the backend starts; rename it or move the roles to the right clients.
- **Primary skills** (at least one) and **secondary skills** (optional): about 70% of the questions in each group (knowledge, scenario, coding) come from the primary skills and about 30% from the secondary ones, rounded half up (3 questions: 2 and 1; 5: 3 and 2). If one side has too few questions, the other fills in. Adaptive interviews keep the same split: the AI writer is told exactly how many knowledge questions (and which scenario, the last one) must be about secondary skills, and a reply with the wrong mix is rejected and asked again.
- **Staying away from the test window:** after 10 seconds away (setting `tab_away_seconds`) the session ends and the time away is logged for the reviewer. The count of switches still applies too.
- Migration `0010_clients` adds the table and role columns (PostgreSQL; not yet run against a real PostgreSQL database).

## Client pages, the client's rounds and Candidates

- **Click a client** on the Clients page to open its page: its hiring process (rounds), the Open requirements, Test links sent, Finished the test (completed the whole test; those who opened it and did not finish are counted in a note) and Our selections numbers, the status tiles, every candidate we sent a test link to, and its requirements. The Role or requirement list narrows the numbers and tiles to one role.
- **Rounds** (default: Screening, R1, R2, R3, R4) can be renamed, reordered, added and removed with Edit rounds. A removed round only affects future candidates: the candidates who reached it stay counted, and it shows as deactivated (dashed) on the tiles and in the journey. No new result can be marked on a deactivated round.
- **Marking a candidate:** click a round in the Journey column and choose Scheduled (with an optional date and time), Cleared, Selected, Rejected, Withdrew, Backed out, Another selected, Skipped or Reset. Rounds before the last marked round that have no mark show as skipped.
- **The status is worked out from the marks, never typed:** it comes from the last marked round (skips ignored). Selected, Rejected, Withdrawn, Backed out and Another candidate selected (chosen from another vendor) follow the mark; Scheduled or Cleared means Other (still in progress). The tiles count each status per round, and the tile numbers and the table use the same data.
- **Requirements** have an Open or Closed status (set when editing a role) and a number like REQ-0001, given in the order roles were created.
- **Candidates page:** one entry per person (by email), made when the first invitation is sent. Its status follows their most recent invitation: Invited, Did not take the test, Test in progress, Opened, did not finish (not finished 90 minutes after starting), Test completed, Test ended, then (after marking on the client page) Interview scheduled, In process, Selected, Rejected, Withdrawn, Backed out or Another candidate selected. It refreshes every 15 seconds.
- Tables: `clients` (0010), `client_rounds` and `journey_marks`. Marking is recorded in the audit log.

## Scheduled invitations and 24-hour test links

When inviting a candidate the recruiter chooses: **Scheduled invitation** (a date and time; the link opens 5 minutes before and closes 15 minutes after the start) or **Test link, valid for 24 hours** (no date: the link works from the moment it is made and expires 24 hours later, `open_link_seconds`). A 24-hour link works once, has no calendar file and no one-hour reminder, and the email says "valid until ...". The dashboard shows "24-hour link". Moving an unused 24-hour invitation to a date makes it a scheduled invitation. Column `invitations.open_link` is added by migration 0010.

## Candidate records and resumes

- **One record per email** (not case sensitive). Adding an email that exists reuses the existing candidate; a second record is never made. First name, last name, email and contact number (7 to 15 digits, optional + and spaces) are required.
- **Candidates page:** Add candidate, Edit, and a resume link. Typing an email that exists shows who owns it and offers "Use this candidate". People who were added but not invited show "Not invited yet".
- **Inviting:** step 1 finds a candidate by first name, last name, email or number (spaces and case ignored), or adds a new one. People already on the requirement are not offered, and a second invitation to the same requirement is refused (use Resend invite).
- **Resume (optional):** PDF, DOC or DOCX, up to 5 MB, checked by its content and not only its name. It is kept in private storage (the recordings bucket, encrypted with the KMS key) and opened only through a signed-in recruiter or admin. A rejected file is never saved.
- **Editing a candidate** applies to every requirement they are on and is written to the audit log (which fields changed, not their values). When the **email** changes, invitation links nobody has used yet stop working at once, and the recruiter is told to send new ones.
- **Deleting a candidate** (the Delete candidate data button, or `delete-candidate`) also removes the candidate record and the resume, unless they are on another requirement. The yearly purge also removes candidates nobody has been invited since the record retention period.
- Invitations made before this existed get a candidate record when the backend starts (one per email). The privacy notice now says the contact number and resume are kept.
