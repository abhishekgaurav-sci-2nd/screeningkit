# Go-live checklist

Where the application stands before real candidates use it. "Tested" says how it was checked, so nothing here is only a claim. The date of this review is 4 December 2026. The AI scoring through Amazon Bedrock is **not** part of it: that payment problem is open and will be handled later.

## 1. Done and tested

| Area | What was checked | Result |
|---|---|---|
| Production mode | The production backend image itself (built from `backend/requirements.lock`, Python 3.12) run with `APP_ENV=production`, PostgreSQL 16, the code sandbox and real sign-in with two-step codes. `scripts/smoke_test.py` | 56 of 56 checks passed |
| Access control | Anonymous visitors, a recruiter and an admin tried against the protected routes (smoke test and the route-by-route access test) | Refused where they should be |
| Database upgrade | A database at the previous version, filled with real earlier data (6 roles, 20 invitations, 12 sessions, 832 questions), upgraded to the newest version | Everything opened; the 6 roles went to one client, the 20 invitations to 6 candidate records |
| Migrations | Upgrade, downgrade, upgrade again, `alembic check` on PostgreSQL | Clean |
| Backup and restore | The same dump and restore commands the scripts use, on the upgraded database | Every table matched, version intact |
| Load | `scripts/load_test.py` against that production container: 50 and 100 simulated candidates starting at once, with 5 reviewers | 50: no failures, whole path in about 6 seconds, every step within its limit. 100: no failed calls, whole path in 12 seconds, and the candidates page reached its 2-second limit |
| Bad input | About 3,000 bad requests to every route | No server errors |
| Security review | The whole branch read for injection, authorization, file handling, data exposure | No high or medium findings |
| Container images | The backend and web images build | Built |
| Dependencies | The backend lock file was resolved again on Python 3.12 (FastAPI 0.165, Starlette 1.10, anyio 4.16, urllib3 2.8). The whole suite was run on those versions, on PostgreSQL. The web app moved from Next.js 14 to 15.5.29 | `pip-audit` and `npm audit` find nothing. 545 backend and 175 AI tests pass on Python 3.12 |
| Tests | Backend, AI, frontend, type-check, lint, production build | 545 backend (24 skipped: they need the code sandbox), 175 AI, 42 frontend, all passing. CI now has three jobs: tests on PostgreSQL, the smoke test against a production-mode backend, and the web checks with both dependency audits |

### Problems this pass found and fixed

- **A stall under bursts.** When many candidates arrived together, the database connections and worker threads could block each other for minutes (calls of 95 and 270 seconds, then errors). Saving a request's changes now has its own threads, and the connection and thread pools are larger and adjustable.
- **A dashboard that slowed down as history grew.** It re-read every session ever stored on each refresh (1.3 seconds at 1,200 sessions, about 5 seconds at 5,000). It now re-reads only what changed (0.05 seconds).
- **A crash in the error reply.** Binary junk sent to a JSON route returned a 500, and error replies echoed back what the caller had sent. Fixed.
- **The public demo.** It was on unless switched off. It is now off by default in production.
- **Browsers that cannot record.** The test would start with no video and say nothing. The setup check now blocks them with a clear message, and Safari's mp4 recording is accepted (see section 5).
- **Known vulnerabilities.** The web framework (Next.js 14, no longer supported, with several serious flaws) is now on 15.5.29, the image optimiser is switched off, and the backend's outdated libraries were updated. Both audits are clean and CI repeats them.
- **The test suite itself.** A route-listing test would have checked almost nothing on the newest FastAPI (it lists included routers differently); it now finds every route on old and new versions. Some tests did not close their database connections, which showed up on the newer libraries as "too many clients"; fixed.

## 2. Needs the AWS owner

- [ ] The server, firewall, fixed address, domain and S3 bucket (see `docs/deploy-ec2.md`, "What to ask the AWS owner for"). Plan for **16 GB or more and 4 or more vCPUs** for 50 at once, then confirm with the load test.
- [ ] Bedrock: fix the "invalid payment instrument" error (later), and use the regional model profile so the privacy notice is true.
- [ ] CloudWatch alarms for disk space and "app is ready", and confirm every alarm notifies the alert email.
- [ ] The S3 lifecycle rule (60 days for recordings) and the KMS key permissions.
- [ ] SES: the sending domain verified (SPF and DKIM) so invitations do not land in spam.

## 3. Needs Legal

- [ ] The privacy notice: resume storage, the same-person face and voice checks, blocked pasting, the 10-second rule, the 365-day period.
- [ ] Approval for the face and voice checks before they are switched on.
- [ ] The vendor security assessment some clients ask for.
- [ ] If the "time away from the window" setting is ever changed from 10 seconds, the consent text candidates see changes with it. Ask Legal to look at the new wording.

## 4. Needs the subject-matter experts

- [ ] Approve the question bank. At the time of review there were 650 theory questions and many others still in draft, and only about 3 approved coding questions (all general). Candidates cannot start a role that has no approved questions.
- [ ] Add real coding questions for each skill.

## 5. Needs the team

- [ ] Build a **staging** server and run both scripts on it (`docs/deploy-ec2.md`, "Prove it with the scripts"). Then build production from what staging teaches.
- [ ] **Capacity of the AI service.** The load test does not include live captions, the voice, or the photo and voice checks, which run on the server's processors. Test them with several real browsers speaking at once.
- [ ] **Safari and mobile.** You decided to support them. Only Chrome and Edge have been seen working. Test recording (Safari makes mp4), speech and captions, the camera and face checks, and the coding editor on real devices. Phones are the likeliest to need changes.
- [ ] Create one account per person, switch two-step sign-in on for admins, and retire the shared login.
- [ ] Keep `SECRET_KEY` fixed for the life of the system. Changing it makes every saved authenticator secret unreadable.
- [ ] Name who watches the alarms and who restores a backup, and rehearse a restore once on staging.
- [ ] Add the smoke test to CI as a job that starts the backend in production mode.

## 6. Decided

- Desktop Chrome, Safari and Edge, and mobile.
- Target of 50 candidates at once.
- Report contents: the transcript plus the integrity data, internal to recruiters.
- Retention owner: the admin. Recordings are kept 60 days and other records 365 days.
- Result bands: 90 and above Strong, 70 to 89 Good, 50 to 69 Average (not shared with the client), below 50 Weak (reject).
- Leaving the test window for 10 seconds ends the test. Pasting from outside the page is blocked.

## 7. Not built yet (decide whether the first release needs them)

- Mapping a candidate to a requirement without inviting them, removing a mapping, and a per-candidate detail view with the next test (CA-04, CA-05, CA-07).
- Time zone and duration on invitations, a new invitation replacing the old one, and bulk apply and bulk generate (SC-01 to SC-05).

## 8. Limits to know about

- **One backend process, on purpose.** Some state lives in memory (reference photos, live transcripts, the sign-in throttle), so the backend is not run as several copies. Scale by giving the server more CPU and memory.
- **Python 3.10 or newer for development.** The backend lock was resolved on Python 3.12, so a machine on Python 3.9 cannot install it again (`scripts/setup.sh` now checks). An existing 3.9 environment keeps working. Use `scripts/test_on_python312.sh` to test the way the server runs.
- **After a restart, the first dashboard load reads every session once.** About one second per 1,000 stored sessions. Later loads are instant.
- **The load test covers the application, not the browser.** Real browsers add camera, microphone and video upload on top.
- **Without Bedrock there is no AI scoring.** Scorecards need a person to rate the answers until it is fixed.
