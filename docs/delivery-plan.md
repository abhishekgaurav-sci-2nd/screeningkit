# Candidate screening: delivery plan to 10 December

Covers the action items from the 27 November demo huddle and everything on the earlier pending list. Each work item (WI) is self-contained: pick one, finish it, then move on. Estimates are engineering days for one person.

## How to read this

- **Today:** Friday 27 November 2026. **Deadline:** Thursday 10 December. That is **9 working days** (30 Nov, 1 to 4 Dec, 7 to 10 Dec).
- **Total effort:** about 42 days. One person cannot finish all of it by 10 December. The plan therefore runs **three lanes in parallel** and marks every item P1, P2 or P3. P1 and P2 fit the deadline with two builders. P3 items get a **minimal version** (listed per item) if there is no third builder.
- **Done when** is the test that closes an item. Every item also ends with: tests pass, README or docs updated, committed on a branch.

| Priority | Meaning |
|---|---|
| P1 | Needed for the demo requests and for real candidates. Do first. |
| P2 | Strongly wanted by 10 December |
| P3 | Valuable, but a minimal version is enough by 10 December |

## Inputs needed from other people (start these on day 1)

| Needed | From | Blocks |
|---|---|---|
| Final question mix, timings, scoring scale (0 to 10), voice choice | Bhabani, product | WI-02 to WI-08 |
| Real question bank: skills, clusters, levels, answers, rubrics | SMEs | WI-02, WI-19 |
| Adaptive question solution (due Monday 30 Nov per the notes) | Murtaza | WI-09 |
| AWS: S3 bucket, IAM role, Bedrock model access, Polly access, SES verified sender, EC2 host with Docker | AWS owner | WI-07, 12, 13, 14, 21 |
| Consent text, retention periods, signal-use policy, identity-check policy | Legal | WI-20, 23, 27 |
| Identity provider details (OIDC address, client id, group names) | IT or security | WI-22 |
| 5 to 8 volunteers with different laptops, lights, glasses | Team | WI-11 |
| Time slots for Java screening, question percentages message | Bhabani, recruiters | WI-28 |

## Schedule

| Day | Lane A: test content and scoring | Lane B: infrastructure and operations | Lane C: product features |
|---|---|---|---|
| Mon 30 Nov | WI-00 decisions, WI-02 question bank | WI-01 repo hygiene, start WI-13 S3 | WI-18 admin settings |
| Tue 1 Dec | WI-02, WI-03 rounds | WI-13 S3 | WI-18, WI-20 consent record |
| Wed 2 Dec | WI-03, WI-04 MCQ round | WI-14 Docker on EC2 | WI-19 SME queue |
| Thu 3 Dec | WI-04, WI-05 multiple coding | WI-14 | WI-19 |
| Fri 4 Dec | WI-05, WI-05b Java and other languages | WI-15 operations | WI-21 email |
| Mon 7 Dec | WI-05b, WI-06 scenario, WI-07 Bedrock scoring | WI-15, WI-12 voice | WI-21, WI-22 SSO |
| Tue 8 Dec | WI-07, WI-08 scorecard | WI-10 proctoring edge case | WI-22, WI-23 identity |
| Wed 9 Dec | WI-09 adaptive, WI-17 analytics | WI-11 camera test, WI-16 docs | WI-24 editor, WI-25 resume match |
| Thu 10 Dec | Integration test, fixes, final demo | Deployment check, final docs | Remaining P3 minimal versions |

If there is only one builder, do Lane A first, then Lane B P1 items (WI-13, 14), then the rest by priority, and agree upfront which P3 items slip.

---

## Lane A: test content and scoring

### WI-00 Decisions and kickoff (P1, DECIDED 27 November, updated)
- **Test length: 1 hour (60 minutes).** 8 MCQ or conceptual questions at 2 minutes each (16 minutes), 2 scenario-based questions at 7 minutes each (14 minutes), and **2 coding questions chosen by the candidate from 3 options, 15 minutes each (30 minutes)**.
- **Scoring scale: 0 to 10.**
- **Updated 30 November:** the first round is now **3 multiple choice and 5 theory questions in 15 minutes**, and the spoken round is **3 scenario questions of 5 minutes each**, in both interview modes (the coding round is unchanged, so the test is still 60 minutes). The interview mode is chosen per candidate when inviting. Question bank mode asks random questions at the role's level about the role's skills. Adaptive mode has the AI write the questions from the job description (now required on every role) and the hiring manager's notes, making each next question harder or deeper after a strong answer.
- **Coding round rules (decided):** the candidate sees all 3 coding questions and can move freely between them, back and forth. One shared 30-minute timer starts when they first see question 1. They can write code in all three, but must mark **exactly 2 as final**; only those 2 are scored. If time ends with fewer than 2 marked, the questions they edited most recently fill the gap. The unmarked question is never scored.
- **Other assumptions to confirm:** round order MCQ, scenario, coding; MCQ shown on screen, scenario answered by voice.
- **Still to confirm:** how Murtaza's adaptive work plugs in, the voice choice, the scope of the "invitation portal" item.

### WI-02 Question bank, skills, clusters and difficulty (P1, 2 days)
- **Goal:** questions carry skill, cluster, level (for example Level 2 or 3), type (MCQ, concept, scenario, coding), expected time and rubric.
- **Tasks:** database table and migration; import from CSV or JSON (and later from S3); admin screen to browse and import; role setup picks skills plus level; selection rule fills each round by skill, level and count with no repeats; simple JD-to-skills suggestion from keywords; seed with the real bank.
- **Done when:** a Level 2 and a Level 3 role in the same cluster get different, correct question sets; import rejects bad rows with a clear message; tests cover selection.
- **Needs:** question content from SMEs.

### WI-03 Test plan with rounds (P1, 1.5 days)
- **Goal:** the test is a list of rounds (MCQ, scenario, coding), each with its own count and time, inside a total cap.
- **Tasks:** round configuration per role with defaults; server keeps the clock for each round; session state version bump with a migration step for old rows; candidate screen shows progress across rounds; integrity monitoring runs across all rounds.
- **Done when:** a 60-minute plan runs start to finish; the server ends a round at its time; old stored sessions still load.

### WI-04 MCQ and concept round (P1, 1.5 days)
- **Goal:** timed multiple-choice questions graded on the server.
- **Tasks:** question type with options and correct answers kept server-side; shuffled order and options; per-question or per-round timer; autosave and submit; score per skill; screen for the candidate.
- **Done when:** correct answers never appear in any browser response; a refresh keeps progress; scores reach the scorecard.

### WI-05 Coding round: 3 questions, mark 2 as final (P1, 2 days)
- **Goal:** one 30-minute coding round with 3 tasks the candidate can switch between freely; 2 are marked final and scored.
- **Tasks:** one shared 30-minute server clock that starts when question 1 is first shown; tab-style navigation between the 3 tasks with the code of each kept (autosave per task, nothing lost when switching); run example tests per task; a "mark as final" control limited to exactly 2 with a clear count ("2 of 2 final"); on time-up the server grades the final tasks (or fills from the most recently edited ones if fewer than 2 are marked); hidden tests per task; typing and paste analysis kept per task; 3 seed tasks per role at the same level.
- **Done when:** a candidate switches between all 3 tasks and back without losing code, marks 2 final, and the scorecard shows only those 2; time-up with 0 or 1 marked still scores 2; the unmarked task is never scored.

### WI-05b Java and other coding languages (P1, 2.5 days)
- **Why:** the Java candidate screening next week needs Java. Today only JavaScript runs.
- **Tasks:** install Java (and Python) runtimes in the sandbox; a test harness per language with the same no-forged-results rules; language choice per task; editor language mode; attack tests per language (loops, memory, network, process flood).
- **Done when:** a Java task runs, passes and fails correctly in the sandbox and the attack tests pass for each language.

### WI-06 Scenario-based questions (P2, 0.5 day)
- **Goal:** two scenario questions (7 minutes each) in the spoken flow.
- **Tasks:** question type and rubric; longer answer window; shown in the scorecard as its own group.
- **Done when:** a test plan with two scenario questions runs with the right timers.

### WI-07 AI scoring live on Bedrock (P1, 2 days)
- **Goal:** Claude rates each answer from 0 to 10 per skill with an explanation.
- **Tasks:** connect and test with real credentials; prompt and parsing for score, strengths, weaknesses, communication and clarity feedback; keep the check that evidence quotes appear in the transcript; cost and time limits with a fallback to the placeholder scorer; compare 20 sample answers with a human rater.
- **Done when:** scoring runs on real answers, a failed model call never loses the session, and the comparison is written up.
- **Needs:** Bedrock access. The concern raised in the huddle (an hour cannot cover 30 or more skills) should be noted in the scorecard: show how many skills were actually assessed.

### WI-08 Scorecard with skill ratings (P1, 1.5 days)
- **Goal:** per-skill ratings out of 10 with strengths and weaknesses, and a place for recruiter feedback.
- **Tasks:** move the scale from 0 to 4 to 0 to 10 everywhere (data, screens, tests); per-skill table with explanation; include MCQ and coding contributions; recruiter feedback and decision fields stored for analytics.
- **Done when:** a finished session shows, for example, "Hibernate 7.5/10" with an explanation, and old scorecards still display.

### WI-09 Adaptive questioning (P2, 2 days, partly external)
- **Goal:** the next question depends on the previous answer.
- **Tasks:** a clear interface (previous answer and rubric in, next question out); phase 1: predictive sets by role and level (no waiting on answers); phase 2: plug in Murtaza's solution once delivered; rules to step the level up or down; tests.
- **Done when:** a strong answer leads to a harder question, a weak one to a question at the same level, no answer to a fresh question on a different topic, and the choice is logged for the reviewer.
- **Needs:** Murtaza's deliverable.

### WI-17 Analytics dashboard (P2, 2 days)
- **Goal:** scores, recruiter feedback and the link between questions and feedback.
- **Tasks:** score distribution by role and skill; recruiter feedback summary; per-question average score against the final outcome; CSV export; staff only.
- **Done when:** the dashboard works on sample data and on real sessions, and numbers match the scorecards.
- **Depends on:** WI-08.

---

## Lane B: infrastructure and operations

### WI-01 Repository hygiene (P1, 0.5 day)
- **Tasks:** push the working branch; check the first CI run on GitHub passes (fix if not); branch protection on `main` (pull request and passing checks required); add teammates; rebuild and restart the ngrok demo with the new name and sandbox; stop the Piston test container; delete the old-history backup file.
- **Done when:** CI is green, access is set, the demo link shows the current build.

### WI-13 S3 storage (P1, 2 days)
- **Goal:** recordings and question banks in S3.
- **Tasks:** an S3 storage class behind the existing storage interface; presigned upload and playback URLs; S3 transfer acceleration for video; KMS encryption; lifecycle expiry after the retention period; IAM role limited to the bucket; migration of local files; tests with a local S3 stand-in.
- **Done when:** a recorded answer is stored in the bucket, plays back through a short-lived link, and is removed by the lifecycle rule and by candidate deletion.
- **Needs:** bucket and IAM from the AWS owner.

### WI-14 Docker on EC2 (P1, 2 days)
- **Goal:** the team's chosen deployment: Docker on an EC2 host (not ECS).
- **Tasks:** build the backend and web images for the first time and fix issues; production compose file with HTTPS (a reverse proxy with automatic certificates); the sandbox on the same host or a separate one; environment file and secrets; restart on reboot; a short runbook.
- **Done when:** a fresh EC2 host runs the full stack from the README, sign-in works over HTTPS, a candidate session completes with recording in S3.
- **Needs:** EC2 host and a domain name.

### WI-15 Operations and sandbox hardening (P2, 1.5 days)
- **Tasks:** scheduled purge of recordings and records and scheduled backups (timers on the host); logs shipped to CloudWatch; basic alarms (errors, disk, sandbox down); pin the sandbox image to a tested version; security review of the privileged sandbox and host patching.
- **Done when:** jobs run on schedule and are visible in logs, an alarm fires in a test, the review notes are filed.

### WI-12 AI voice (P2, 1.5 days)
- **Goal:** better voice quality with several voices (flagged in the demo).
- **Tasks:** Amazon Polly neural voices served by the backend with caching per question; voice setting per role or platform; fallback to browser speech; a sample page so the team can choose.
- **Done when:** questions play in the chosen voice with captions and the fallback works when Polly is unavailable.
- **Needs:** Polly access. Live transcripts via Amazon Transcribe stay on the browser for now (see out of scope).

### WI-10 Proctoring edge case (P2, 2 days)
- **Goal:** reduce the "phone or second screen at the edge" gap.
- **Tasks:** calibration step that records the candidate looking at the screen corners; a stricter off-screen zone based on those corners; separate warning for sustained off-screen gaze at the edges; tune with real recordings; document what cannot be detected.
- **Done when:** looking at points just outside the screen edge is flagged in test recordings, and normal reading is not.
- **Note:** this reduces but never removes the gap. A person keeps reviewing.

### WI-11 Camera test with real people (P2, 1 day)
- **Tasks:** a short test script; run with 5 to 8 people on different laptops, lighting and glasses; record false alarms and misses; tune thresholds; store tuned values as settings.
- **Done when:** a results table is written and thresholds changed on evidence.
- **Needs:** volunteers.

### WI-16 Documentation (P1, 1 day, last)
- **Tasks:** update the architecture PDF and document (EC2 not ECS, S3 details, final decisions); write the technical stack and scaling document the huddle asked for; refresh the README setup and operations sections.
- **Done when:** documents match what is deployed and are rebuilt.

---

## Lane C: product features

### WI-18 Admin settings screen (P2, 1.5 days)
- **Tasks:** editable platform defaults (answer window, looking-away rules, test plan defaults, voice, thresholds) stored in the database and used at session start; audit entry on each change; validation of ranges.
- **Done when:** an admin changes a setting and a new session uses it; old sessions keep theirs.

### WI-19 Question review queue for subject experts (P2, 2 days)
- **Tasks:** question status (draft, in review, approved, retired); an SME screen to review, comment, approve or reject; only approved questions are selectable; audit log.
- **Done when:** an unapproved question never reaches a candidate.
- **Depends on:** WI-02.

### WI-20 Consent record (P2, 0.5 day)
- **Tasks:** store the consent text version, time and session with each acceptance; show it on the scorecard and keep it through retention rules.
- **Done when:** every session shows when and what was accepted.
- **Needs:** final wording from Legal (placeholder until then).

### WI-21 Email and scheduling (P3, 2 days)
- **Tasks:** send invitations with the link and calendar file through Amazon SES; reminders (24 hours and 1 hour before); password reset email; a simple slot picker for candidates.
- **Minimal version:** invitation and reminder emails only.
- **Done when:** a test candidate receives an invitation and a reminder.
- **Needs:** verified SES sender.

### WI-22 Single sign-on (P3, 2 days)
- **Tasks:** OIDC sign-in with role mapping from groups; keep password sign-in as a switchable fallback; audit entries.
- **Minimal version:** SSO for admins only.
- **Done when:** a test user signs in through the identity provider with the right role.
- **Needs:** identity provider details.

### WI-23 Identity verification (P3, 1.5 days)
- **Tasks:** optional step at setup capturing an ID photo and a selfie, stored privately; reviewer compares them on the scorecard page; no automatic face matching.
- **Minimal version:** photo capture and storage only.
- **Done when:** a reviewer sees both images for a session when the role enables it.
- **Needs:** Legal policy.

### WI-24 Code editor (P3, 1 day)
- **Tasks:** replace the plain text box with a code editor (Monaco) with language modes; keep paste and typing analysis.
- **Done when:** editing works with highlighting and the paste flags still fire.

### WI-25 Resume and job-description fit score (P3, 2 days)
- **Tasks:** recruiter uploads a resume and job description; Claude returns a fit score with evidence; recruiter-only, never shown in the candidate scorecard.
- **Minimal version:** paste text, get a score and short evidence.
- **Done when:** the score appears for recruiters only.

### WI-26 Shared session lock (P3, 0.25 day)
- **Decision:** not needed on a single EC2 host (one backend). Document that more than one backend instance needs a database-level lock first, and add a startup warning if a second instance is detected in configuration.
- **Done when:** the limit is written in the runbook.

### WI-27 Legal pack (P1, 0.5 day of engineering)
- **Tasks:** prepare for Legal: current consent text, retention table (60 days for recordings is decided; 365 days for records is not yet confirmed), what camera signals are collected and how they are used, who sees what.
- **Done when:** the pack is sent and answers are tracked in WI-20 and WI-23.

### WI-28 Non-engineering actions (P1)
- Send the question distribution percentages (Bhabani). Provide Java screening time slots for next week (recruiters). Request the S3 bucket and presigned URL setup (AWS owner). Share the voice samples with the team.

---

## Risks

| Risk | Effect | Mitigation |
|---|---|---|
| 42 days of work in 9 days | Items slip | Three lanes, P3 minimal versions, drop order: WI-25, 24, 23, 22, 21 |
| Java not supported in the sandbox | Java screening next week fails | Do WI-05b before WI-05 finishes, or run Java candidates with MCQ and spoken rounds first |
| AWS access arrives late | S3, Bedrock, Polly, SES, EC2 blocked | Ask on day 1, build against local stand-ins, switch on when access lands |
| Adaptive solution late | WI-09 phase 2 | Phase 1 (predictive sets) ships without it |
| LLM scoring quality | Wrong scores | Human comparison in WI-07, human reviewer always decides |
| Proctoring gap cannot be fully closed | Cheating by phone at the edge | Say so to stakeholders, keep human review |
| Legal wording late | Consent and retention stay placeholders | Placeholders are marked in the screens and docs |

## Out of scope for 10 December

Amazon Transcribe live transcripts (browser recognition stays), multi-instance scaling, automatic face matching, and an applicant tracking system link.
