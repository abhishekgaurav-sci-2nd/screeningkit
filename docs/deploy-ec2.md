# Deploy on AWS EC2 (Docker)

This guide puts the Candidate screening app on one Amazon EC2 server in Mumbai (ap-south-1), using Docker Compose. It is written for someone new to AWS. It covers delivery plan items WI-14 and the host parts of WI-15.

What you end up with: one Linux server running the app, the database and the code sandbox in containers. A proxy called Caddy gets a free HTTPS certificate and is the only thing open to the internet. Recordings go to S3. AI scoring and question writing use Bedrock, email uses SES, voice uses Polly. Scoring, the question writer, Polly and Transcribe run in their own private container, `ai`, which the backend calls over the internal network.

All deployment files are in the `deploy` folder:

| File | What it is |
|---|---|
| `deploy/docker-compose.prod.yml` | Production settings added on top of `docker-compose.yml` |
| `deploy/Caddyfile` | HTTPS proxy settings |
| `deploy/env.production.example` | Template for the server settings file |
| `deploy/scripts/` | Install, backup, restore, update and purge scripts |
| `deploy/systemd/` | Timers that run backup (02:00) and purge (03:00) daily |

**Run one backend process.** The setup photos, the live listening connections and the request limits are kept in the backend's memory, one process each. The server (one host, one `uvicorn` without `--workers`) is set up this way. With two processes or replicas, a candidate whose requests reach different ones can be refused with "photo required" or lose spoken words. Session data itself is safe either way (a database row lock). The backend logs a warning at start if `WEB_CONCURRENCY` or `UVICORN_WORKERS` is above 1.
| `deploy/cloudwatch-agent.json` | Sends container logs and disk and memory numbers to CloudWatch |

## What to ask the AWS owner for

Send them this list. You cannot create most of it yourself.

1. **A server (EC2 instance).** Amazon Linux 2023, region Mumbai (ap-south-1), size **t3.large (2 vCPU, 8 GB) is the least that starts**, but for **50 candidates at once** plan for **16 GB or more and 4 or more vCPUs** (for example m6i.xlarge, or c6i.2xlarge for more headroom), and confirm it with the load test below. The AI service alone holds about 1.3 GB of speech and face models before the first candidate, and live captions run on the server's processors. The code sandbox (Piston) needs memory for compiling candidates' code, and it runs as a privileged container, so do not go smaller. Disk: 60 GB or more (the seven coding languages take about 6 GB, plus images and backups). Choose a gp3 disk and turn on encryption.
2. **A security group (the server's firewall).**
   - Port 80 (HTTP) open to the world. Caddy needs it to get the certificate.
   - Port 443 (HTTPS) open to the world, TCP, and UDP if you keep HTTP/3.
   - Port 22 (SSH) open only to your office or VPN address, never to the world.
   - Nothing else. The database, the API and the sandbox are not reachable from outside.
3. **An Elastic IP.** A fixed public address, attached to the server. Without it the address changes when the server restarts and the domain stops working.
4. **A domain name and a DNS A record.** For example `screen.yourcompany.com`, pointing to the Elastic IP. The owner of your DNS creates the record. Check it with `nslookup screen.yourcompany.com`.
5. **An S3 bucket** in ap-south-1 with **Block all public access** on. Optional but planned: turn on Transfer Acceleration (bucket, Properties tab). If you use it, the bucket name must have no dots. If the bucket is encrypted with a KMS key (ask the owner; for example `alias/screening-recordings`), the key must also allow the server's role to use it (see the `RecordingsKey` part of the policy below: add it only when a KMS key is used, and write the key's ARN, not its alias), and `S3_KMS_KEY_ID` must be set in the server's env file.
6. **An IAM instance role** attached to the server. This is how the server gets permission to use S3, Bedrock, SES, Polly and Transcribe without any access keys. Replace `BUCKET` with the bucket name, `ACCOUNT` with the AWS account number, and check the Bedrock model ARN with the owner.

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "RecordingsObjects",
         "Effect": "Allow",
         "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
         "Resource": "arn:aws:s3:::BUCKET/media/*"
       },
       {
         "Sid": "RecordingsBucket",
         "Effect": "Allow",
         "Action": ["s3:ListBucket", "s3:GetAccelerateConfiguration"],
         "Resource": "arn:aws:s3:::BUCKET"
       },
       {
         "Sid": "RecordingsKey",
         "Effect": "Allow",
         "Action": ["kms:GenerateDataKey", "kms:Decrypt"],
         "Resource": "arn:aws:kms:ap-south-1:ACCOUNT:key/KEY-ID"
       },
       {
         "Sid": "Scoring",
         "Effect": "Allow",
         "Action": "bedrock:InvokeModel",
         "Resource": [
           "arn:aws:bedrock:ap-south-1::foundation-model/mistral.mistral-large-3-675b-instruct"
         ]
       },
       {
         "Sid": "Email",
         "Effect": "Allow",
         "Action": ["ses:SendEmail", "ses:SendRawEmail", "ses:GetAccount", "ses:GetEmailIdentity"],
         "Resource": "*"
       },
       {
         "Sid": "Voice",
         "Effect": "Allow",
         "Action": "polly:SynthesizeSpeech",
         "Resource": "*"
       },
       {
         "Sid": "Transcripts",
         "Effect": "Allow",
         "Action": ["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob", "transcribe:ListTranscriptionJobs"],
         "Resource": "*"
       }
     ]
   }
   ```

   Also attach the AWS managed policy **CloudWatchAgentServerPolicy** to the same role, so the server can send logs and metrics (see "Logs and alarms"). If the Bedrock call is refused, ask the owner to check the model ARN and that the model is enabled for the account.
7. **SES sender verification and production access.** In Amazon SES (use the region you put in `SES_REGION`), verify the sender address or the whole domain (`EMAIL_FROM`). A new SES account is in the **sandbox**: it can only send to verified addresses. Ask the owner to request **production access** ("leave the SES sandbox"). It can take a day or more, so ask early.
8. **CloudWatch alarms** (see "Logs and alarms") and, if your company wants it, a snapshot or backup plan for the server disk.

## First-time setup

You need SSH access to the server (the owner gives you the key file and the user name, usually `ec2-user`).

1. **Connect.** `ssh -i your-key.pem ec2-user@YOUR_ELASTIC_IP`
2. **Get the project** onto the server. Install git and clone it (ask for the repository address). The folder must be `/opt/candidate-screening/app`:

   ```
   sudo dnf install -y git
   sudo mkdir -p /opt/candidate-screening && sudo chown ec2-user:ec2-user /opt/candidate-screening
   git clone REPOSITORY_ADDRESS /opt/candidate-screening/app
   ```
3. **Install Docker.** `sudo bash /opt/candidate-screening/app/deploy/scripts/install-host.sh`, then log out and in again so `docker` works without sudo. Check: `docker compose version`. It must be 2.24 or newer.
4. **Fill in the settings file.**

   ```
   cd /opt/candidate-screening/app
   cp deploy/env.production.example .env
   chmod 600 .env
   nano .env
   ```

   Set at least: `DOMAIN`, `PUBLIC_URL`, `POSTGRES_PASSWORD`, `SECRET_KEY`, `AI_SERVICE_TOKEN` (32 or more random characters: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`), `S3_BUCKET`, `S3_KMS_KEY_ID` (if the recordings key exists), and the email settings. The file explains each value. Do not add AWS access keys. Never commit `.env`.
5. **Pin the sandbox image.** In `docker-compose.yml` the sandbox uses `ghcr.io/engineer-man/piston:latest`. Before going live, ask the developers for the tested version (a digest) and use that instead.
6. **Check the DNS record** points to the Elastic IP before the first start. Caddy cannot get a certificate otherwise.

## First start

```
cd /opt/candidate-screening/app
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
```

The first build downloads base images and installs the sandbox languages. It takes 15 to 30 minutes. If it fails, read the last lines of the output and see the README table "If something goes wrong".

Shortcut for the rest of this guide (run once per login): `alias dc='docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml'`

Check the services: `dc ps`. Every service should be running or healthy, including `ai` (the AI service; it has no published port). `migrate` and `sandbox-init` finish and show as exited with code 0. That is normal.

### Create the first admin

```
dc run --rm backend python -m app.cli create-admin --email you@company.com --name "Your Name"
```

It asks for a password (12 or more characters). Then open `PUBLIC_URL` in a browser and sign in. Load the question bank next: Admin, Question bank, Import questions. A candidate link is refused until the bank has approved questions.

Test the AWS connections from the server:

```
dc exec backend python -m app.cli s3-check
dc exec backend python -m app.cli bedrock-check   # asks the ai service, and says what it has set up
```

### Turn on the daily jobs

```
sudo cp deploy/systemd/candidate-screening-* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now candidate-screening-backup.timer candidate-screening-purge.timer
systemctl list-timers 'candidate-screening-*'
```

Backup runs at 02:00 and purge at 03:00, server time (UTC on Amazon Linux unless changed). Run each once by hand to confirm: `sudo systemctl start candidate-screening-backup.service`, then `journalctl -u candidate-screening-backup.service -n 20`. Try the purge safely first: `deploy/scripts/purge.sh --dry-run`.

The purge runs three real commands from the app: `purge-sessions`, `purge-media` and `purge-records`. Recordings are deleted after 60 days (`MEDIA_RETENTION_DAYS`, decided). The 365 days for candidate records (`RECORD_RETENTION_DAYS`) is not yet confirmed. Ask the AWS owner to add a safety net on the bucket: an S3 lifecycle rule that expires objects under `media/` after 61 days, and, if bucket versioning is on, also expires old versions. Then recordings still go if the daily purge ever stops running.

## How to check health

- **From the server:** `dc exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/ready').read().decode())"`. You want `"status":"ready"` and `"code_sandbox":"ok"`.
- **From a browser:** open `PUBLIC_URL`. The padlock must show a valid certificate.
- **Containers:** `dc ps`.
- The backend is not published, so `/ready` is not reachable from outside by design.

## How to update

```
/opt/candidate-screening/app/deploy/scripts/update.sh
```

It takes a backup, pulls the code, rebuilds, restarts, and waits for `/ready`. Database migrations run on their own at start. It prints the result and exits with an error if the backend does not come up.

### Updates that change the database or add packages

Read the "Upgrading a running deployment" section of the README before you update. In short:

- **Migrations** run at start through the `migrate` service. After the update, confirm the newest revision: `docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml run --rm migrate alembic current` (0009 at the time of writing). If the backend does not start, read `docker compose logs migrate` first.
- **Images must be rebuilt.** `update.sh` does that. If you update by hand, use `up -d --build`. A release that adds a package (`pypdf` for the resume reader, `boto3` for AWS) fails in odd ways on an old image.
- **`AI_SERVICE_TOKEN`:** a release that adds the `ai` service needs this in `.env` before the update. `update.sh` stops before the rebuild if it is missing or shorter than 32 characters; add it and run the script again.
- **New settings and permissions:** compare `deploy/env.production.example` with your server's env file, and compare the instance role with the policy in this guide. A missing permission shows up as a one-line error from the matching `*-check` command (`s3-check`, `email-check`, `polly-check`, `transcribe-check`, `bedrock-check`).
- **First upgrade of a database that holds data:** migrations 0001 to 0009 were checked on an empty PostgreSQL 16 database and the backend tests pass against PostgreSQL, but nobody has upgraded a database with real data yet. Migrations 0006 to 0009 each add one column with a default. The backup `update.sh` takes is your safety net; keep it until the app has run normally for a day.

## Backups and restore

- The daily timer writes `/opt/candidate-screening/backups/screenkit-DATE-TIME.sql.gz` and keeps the last 14. Run one by hand any time: `deploy/scripts/backup.sh` (it prints the file).
- Backups cover the database only. Recordings live in S3. Copy the backup folder off the server too (for example to a second S3 bucket with a lifecycle rule), because a server disk failure also takes the backups.
- **Restore** replaces all current data, so it needs `--yes`:

  ```
  deploy/scripts/restore.sh /opt/candidate-screening/backups/screenkit-YYYYMMDD-HHMMSS.sql.gz --yes
  ```

  It stops the web app, restores, and starts everything again. Then check health. Practice a restore on a test server once before you need it.
- Keep the `.env` file safe (in a password manager). Without `SECRET_KEY`, staff set up their authenticator app again, and **changing it later does the same**: it encrypts the saved authenticator secrets. Never rotate it casually.

## Logs

- Live backend log: `dc logs -f --tail 100 backend`. Other services: `web`, `caddy`, `db`, `piston`.
- Docker keeps at most 5 files of 10 MB per container, so logs cannot fill the disk.
- Certificate problems show in `dc logs caddy`.

## Logs and alarms

Install the CloudWatch agent and load the config:

```
sudo dnf install -y amazon-cloudwatch-agent
sudo cp /opt/candidate-screening/app/deploy/cloudwatch-agent.json /opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -c file:/opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json -s
```

This sends Docker container logs to the log group `/candidate-screening/docker` (kept 90 days) and disk and memory numbers to the metrics namespace `CandidateScreening`.

Ask the AWS owner to create three alarms (all notify an email or chat topic your team reads):

1. **Disk above 80 percent.** Metric `disk_used_percent` in `CandidateScreening` for path `/`. Alarm when it is above 80 for 5 minutes. (In the console, pick the metric with the dimensions it shows, which include the instance, device and file system type.)
2. **Backend /ready failing.** The backend is private, so `/ready` cannot be called from outside. Create a small check on the server: a cron job every minute runs the health command from "How to check health" and publishes a custom metric (1 for ready, 0 for failing) with `aws cloudwatch put-metric-data`. Alarm when the metric is 0 for 2 checks in a row, and when it is missing. As a simpler start, also create a Route 53 health check on `https://DOMAIN/`, which tells you the proxy and web app are up.
3. **Status check failed.** The built-in EC2 metric `StatusCheckFailed` above 0 for 2 minutes. Add the recover action if the owner allows it.

To prove an alarm works, test it once (for example stop the web container for 5 minutes on a quiet day, or set the alarm to a lower threshold for a moment).

## Security notes for the sandbox

The code sandbox runs as a privileged container. It has no network for candidates' code, it is not published, and it has no AWS access except through the host. Even so, a privileged container is a stronger risk than a normal one. Keep the server dedicated to this app, keep it patched (`sudo dnf update -y` monthly, then reboot in a quiet hour), and keep SSH closed to the world. Review notes belong in WI-15.

## Rollback

If an update breaks the app:

1. Find the previous version: `git log --oneline -5` (update.sh printed the old version when it started).
2. Go back: `git checkout PREVIOUS_COMMIT` then `dc up -d --build`.
3. If the database changed in a way the old code cannot read, restore the backup update.sh took just before (the newest file in `/opt/candidate-screening/backups`) with `restore.sh ... --yes`. Restoring loses anything saved after that backup.
4. Check health. Tell the developers, then return to the branch with `git checkout main` only when a fixed version exists.

## Test checklist

Do these on the real address after the first start:

- [ ] Open `PUBLIC_URL` over HTTPS with a valid certificate. HTTP redirects to HTTPS.
- [ ] Sign in as the admin (and set up the authenticator app if `MFA_POLICY` needs it).
- [ ] Create a role.
- [ ] Invite a candidate. The email arrives (if the SES sandbox is still on, use a verified address) and the link opens.
- [ ] Complete a whole session as the candidate, including a coding question, with camera and microphone allowed.
- [ ] The recording appears in the S3 bucket under `media/`.
- [ ] Playback works for the recruiter from the scorecard.
- [ ] The score appears (Bedrock), and the question voice plays (Polly) if turned on. `dc ps` shows `ai` healthy; if scores say a person must rate them, read `dc logs ai`.
- [ ] `/demo` is off: opening `PUBLIC_URL/demo` does not show the demo sandbox (`DEMO_ENABLED=false`).
- [ ] Only ports 80 and 443 answer from outside. The database and the sandbox do not.
- [ ] A backup file exists after the 02:00 run, and a test purge with `--dry-run` runs without errors.

### Prove it with the scripts (run these against staging first)

Both need only Python 3.9 or newer and the `httpx` package (it is in `backend/requirements.lock`). Use an admin account that has already finished its first-time setup (new password, authenticator app).

```bash
# 56 checks of the main paths: server ready, sign-in and two-step, records, the candidate's path, access control for a recruiter.
SMOKE_PASSWORD='...' SMOKE_TOTP_SECRET='BASE32SECRET' python scripts/smoke_test.py --base-url https://screen.example.com --email admin@example.com
# Same, but only the checks that write nothing (safe on the live server):
SMOKE_PASSWORD='...' SMOKE_TOTP_SECRET='...' python scripts/smoke_test.py --base-url https://screen.example.com --email admin@example.com --read-only

# 50 candidates starting at once, 5 reviewers watching, with per-step timings. Try --candidates 100 for double the headroom.
SMOKE_PASSWORD='...' SMOKE_TOTP_SECRET='...' python scripts/load_test.py --base-url https://screen.example.com --email admin@example.com --candidates 50
```

Notes:
- The smoke test and the load test write records named SMOKE or LOAD and remove them afterwards (the questions they add are set to Retired). Run them on staging, not on the live server, except with `--read-only`.
- The load test does not cover the AI service (voice, live captions, photo and voice checks, scoring). Measure that separately on the real server with a few real browsers speaking at once.
- Dependencies: `scripts/test_on_python312.sh` runs the whole test suite on Python 3.12 (what the server image uses) against PostgreSQL. Run it before each release.
