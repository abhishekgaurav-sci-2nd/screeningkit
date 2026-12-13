# Candidate screening: architecture and technology proposal

| | |
|---|---|
| **Status** | Draft v0.2 for stakeholder review. Aligned to the kickoff meeting notes and the "ScreenKit Screen: Personas, Journeys and Feature List" document. |
| **Date** | 2026-11-26 |
| **Audience** | Business sponsors, delivery leads, security and privacy reviewers, engineering |
| **Scope** | 60-minute AI technical screening (AI voice interviewer plus in-browser coding), integrity monitoring, scoring and scorecard, SME question review, admin controls |
| **Product name** | Candidate screening (renamed from ScreenKit Screen; the feature document and meeting notes used the working titles ScreenKit Screen, ScreenKit Assess and ScreenKit Gauge). |

> **Important:** All prices in this document are planning estimates based on typical public list prices and stated assumptions. They must be validated with vendor quotes and our own cloud account before budget approval. Sections on privacy and compliance identify topics for Legal review. They are not legal conclusions.

---

## 1. Executive summary

We supply candidates to our client in a competitive vendor market. We want to stand out by sending the client's hiring teams something most vendors do not: a **standard, evidence-based scorecard** for every candidate, produced from a controlled, monitored technical screening.

Candidate screening is a ScreenKit-branded product that runs a **60-minute AI technical screening**. An AI interviewer asks spoken questions, the candidate answers aloud within timed windows and then writes code in a built-in editor, and the recruiter receives a scorecard (100 points over six dimensions) with a transcript-based evidence trail and an integrity review. It supports the recruiter's judgment and does not replace it. Four people use it: **Recruiter, ScreenKit SME, Candidate and Admin**.

### Session structure

| Segment | Time | Notes |
|---|---|---|
| Setup check and practice | About 5 min (untimed) | Camera, mic, speakers, connection, screen; practice answer not recorded |
| Spoken questions | About 30 min | AI voice only, 4, 6 or 8 questions per role, each with its own timed answer window and no grace period |
| Coding | About 25 min | Typed (not spoken) in a browser editor, visible and hidden tests |
| Wrap-up | About 5 min | Submit, next steps, feedback form, appeal route |

### Key design decisions

| # | Decision | Why |
|---|---|---|
| 1 | The interview is a **structured turn-taking pipeline**: text to speech, a timed answer window, speech to text, then the next question. It is not an open-ended voice conversation. | Matches the product rules (fixed windows, mic open only in the window, no grace period). Simpler, cheaper and easier to audit than speech-to-speech models. |
| 2 | **Two interview modes per role**: Adaptive (default) and Question bank, both scored with a fixed rubric and anchored ratings | Adaptive questions differentiate the product, and fixed rubrics keep scores comparable between candidates. |
| 3 | **Evidence is the candidate's own words.** Every rating links to highlighted transcript text, and evidence quotes are verified against the transcript by code before they are shown. | Recruiters do not trust a bare number. Prevents invented evidence. |
| 4 | Face, looking-away and tab monitoring run **in the candidate's browser** | Near-zero server cost, low latency, and raw video is not needed for analysis |
| 5 | **Looking away repeatedly ends the session, and a human reviews it and can reinstate** (proposed, awaiting confirmation). Warnings with a visible count come first. | Balances security with fairness. Section 8.7 explains the risk and the safeguards. |
| 6 | **Approvals only where required, and no approval ever blocks an invite** (SME review is non-blocking with a time limit) | Keeps recruiters fast. Unreviewed questions are marked "not reviewed". |
| 7 | **POC, MVP, Later** delivery as in the feature list (62 features in 11 modules, Section 13) | Lets us demonstrate the core quickly and add controls in order of value. |
| 8 | Chrome and Edge on desktop for the POC | Screen and display checks depend on browser APIs. Mobile is out of scope for the candidate session. |

### Headline cost (planning estimate)

| Item | Estimate |
|---|---|
| POC (30 features, about 113 person-days, about 5 person-months) | **$60k–$90k** (illustrative blended rate of $12k–$18k per person-month) |
| Full product through MVP and Later (about 32 person-months including design, QA, DevOps, security and content) | **$0.4M–$0.6M** |
| Cloud and AI services at 600 screenings per month | **$1.5k–$2.7k per month** (about $2.50–$4.50 per screening) |
| Cloud and AI services at 5× volume (3,000 screenings per month) | **$4k–$8.5k per month** (about $1.40–$2.80 per screening) |
| Annual maintenance and question-bank refresh | About 20–25% of build cost |

> **Important:** All prices in this document are planning estimates based on typical public list prices and stated assumptions. They must be validated with vendor quotes and our own cloud account before budget approval. Sections on privacy and compliance identify topics for Legal review. They are not legal conclusions.

### 1.1 Sources and how conflicts were resolved

| Source | Used for |
|---|---|
| Kickoff meeting notes (earlier) | Product intent, three-layer decision process, question-bank-first sourcing, scoring audiences, recruiter workflow, AWS and Jira logistics |
| Feature list document (later, 62 features) | Treated as **the latest source of truth** for session design, features and priorities |
| Architecture v0.1 | Technology choices, proctoring detail, security, cost model (updated here) |

Where the sources disagree, this version follows the feature document and flags the difference:

| Topic | Meeting notes | Feature document (followed) | Action |
|---|---|---|---|
| Session length | 30 minutes | **60 minutes** | Followed feature doc. Confirm. |
| Interviewer | Typed, coded and recorded video responses | **AI voice interviewer**, coding typed | Followed feature doc. |
| Product name | ScreenKit Assess or Gauge | ScreenKit Screen | Decided: Candidate screening |
| Resume–JD fit score | Internal only, not shared | Not mentioned | Kept as an optional internal module (Section 6). Never in the scorecard sent to the client. |
| Evidence | Reasoning-based notes, not video clips | Transcript with highlighted evidence, plus short clips for integrity flags | Both: transcript evidence in the scorecard, clips only in the integrity review. What the client receives is an open question. |
| Anti-cheating in Phase 1 | Camera, tab and window, screen capture; full suite out | Face and looking-away, tab logging, camera recording in POC; second display, extra-face and pause/resume in MVP | Followed feature doc. |
| Session start | Calendar invite with a scheduled slot | Single-use expiring link, recruiter selects time slot, reminders | Compatible. Both included. |
| Mobile (PWA) | PWA for mobile compatibility | Chrome and Edge only for the POC | Flagged. Screen and display checks are not possible on mobile browsers. |
| Friday 20 Nov POC and implementation plan | Working model in 2 weeks | POC plus implementation plan on 20 Nov | That date has passed. Confirm status. Section 13 gives an effort-based plan. |
| Feature count | | The document states 62 features, but the exported text lists 60 numbered items (F03 and F19 are missing) | Confirm the two missing features. |

### 1.2 Open questions

The full list is in Section 15.4 (16 open items; the 60-minute session length is now settled). Development starts with the POC while these are answered. The table shows how each blocker is handled in the meantime.

| Open question | Development assumption until answered |
|---|---|
| Looking-away limit, reinstatement, automatic session end | Configurable setting, default 5 warnings, reviewer can reinstate |
| Pause length on camera or connection loss | Configurable, default 2 minutes |
| Consent text and retention owner | Admin-editable text and retention settings, placeholder defaults |
| Report contents (transcript, clips, both) | Transcript with evidence plus integrity clips, internal to recruiters only |
| Interview mode applies to coding | No: coding uses curated tasks |
| "AI assisted feature" in coding | Not built until clarified |
| Six dimension names and band thresholds | Placeholder dimensions, thresholds in Admin settings |
| Target concurrency | Design for 50 concurrent sessions (decided) |
| Mobile versus desktop | Decided: desktop Chrome, Safari and Edge, and mobile. Tested so far on Chrome and Edge only; Safari and mobile still need testing (video recording format, speech recognition, camera and display checks) |
| Product name | Neutral code name `candidate-screening`, name kept in one config value |

---

## 2. Goals, scope and assumptions

### 2.1 Goals

- Screen more candidates per week with consistent, defensible scores that a recruiter can read in two minutes.
- Give each candidate a fair, accessible, time-boxed 60-minute screening in one sitting, with a human to appeal to.
- Detect and document suspicious behavior with reviewable evidence, and give a human the final say.
- Give the hiring team a trustworthy, easy-to-read scorecard and decision record.
- Be secure, auditable, and defensible under privacy and employment-selection regulations.

### 2.2 Out of scope for v1

- Automatic hire/reject decisions.
- Emotion, personality or "honesty" inference from face or voice (see Section 11, this is a regulatory red line in some regions).
- Mobile-phone screening sessions.
- Voice-based integrity checks (second voice, reading aloud). These carry higher false-positive risk and are marked Later.
- Live human proctoring. The meeting notes mention an optional ScreenKit observer for a live session. That is not in the feature list and is treated as a later option.
- Deep ATS integrations (an API and webhook are provided).

### 2.3 Assumptions used for sizing and cost

| Assumption | Value |
|---|---|
| Resumes ranked per month (optional module) | 1,000 |
| Screenings per month | 600 |
| Session length | 60 minutes (about 30 spoken, 25 coding, 5 setup and 5 wrap-up) |
| Peak concurrency | 40 simultaneous sessions (the real target is an open question and drives infrastructure cost) |
| Recording retention | 60 days default, configurable |
| Cloud | AWS (replaceable; no design element is AWS-only) |
| Candidate geography | Multi-region, including EU and US (affects privacy design) |

### 2.4 Success criteria for the pilot

| Metric | Target |
|---|---|
| AI scoring agreement with SME ratings on a calibration set (weighted kappa) | ≥ 0.70 |
| Speech-to-text word error rate on an accented-English test set | ≤ 10% |
| Delay from answer window closing to the AI speaking the next question | ≤ 4 seconds (p95) |
| Share of sessions that complete without technical failure | ≥ 97% |
| Proctoring false-positive rate on honest-candidate test group (flagged "Review" and cleared by reviewer) | ≤ 10% |
| Detection rate on scripted cheating scenarios (tab switch, phone, second person, paste) | ≥ 90% |
| Scorecard available to recruiter after the session ends | ≤ 10 minutes |

---

## 3. Users and roles

Personas from the feature document (representative, not real people).

| Persona | Role | Goals and pain points | What the product must do |
|---|---|---|---|
| **Meera** | Recruiter (ScreenKit). Handles 15–25 open requisitions for the client. | Screen more candidates per week. Cannot tell if a strong answer was the candidate's own. Results are hard to compare. | Quick role setup, one-click invites, a scorecard readable in two minutes, evidence behind every score, fast review of flags |
| **Karthik** | ScreenKit SME. Senior engineer, spends under an hour a week. | Keep the question bank accurate and fair. Does not want to be a bottleneck. | Short review queue, question shown in context, one-step approve or edit, performance feedback |
| **Rahul** | Candidate. Engineer with 5 years of experience, applying from home. | Show real ability in one sitting. Fears a machine judging him, a camera or mic failing, being flagged unfairly. | Clear expectations, setup check and practice, visible timers, captions, calm screens, a human to appeal to |
| **Anita** | Admin (ScreenKit operations). Owns settings, compliance, reporting. | Consistent rules, legal and privacy compliance, audit trail. | Central defaults with per-role overrides, tunable thresholds, retention and consent controls, audit log, usage reporting |

| Role | Key permissions |
|---|---|
| Recruiter | Create roles, choose interview mode, invite candidates, view scorecards and evidence, review integrity flags, reinstate sessions, record decisions |
| SME | Review queue for new and AI-drafted questions, approve, edit, reject, add to the bank |
| Candidate | Single-use link, no account |
| Admin | Defaults, integrity thresholds, accommodations, retention and consent text, users and roles, audit and reports. Can also set interview mode. |

---

## 4. End-to-end flow

```
 Recruiter                                  Candidate                                    Review
 ───────────────────────────────────────    ─────────────────────────────────────────    ──────────────────────────────
 1. Create role (title, skills, notes,      4. Opens single-use link, no account
    mode: Adaptive or Question bank)        5. Privacy summary and consent
 2. Bank coverage check, gaps flagged,      6. Setup check, untimed practice answer
    AI drafts missing questions to SME      7. Spoken questions (about 30 min)
    (never blocks the invite)                  AI asks, timed window, follow-up (Adaptive)
 3. Invite candidates, time slot,           8. Coding (about 25 min), tests, timer
    reminders and expiry                    9. Wrap-up, feedback, next steps
                                            Throughout: camera on, warnings, pause on drop

 10. Scoring: transcript, rubric ratings with evidence quotes, 100-point scorecard, result band
 11. Recruiter opens scorecard, checks evidence, reviews integrity flags (clips, reinstate with note)
 12. Decision: advance, hold or decline, saved with a note and shared with the hiring team
```

---

## 5. High-level architecture

### 5.1 System view

```
┌────────────────────────┐   ┌────────────────────────┐   ┌────────────────────────┐
│    Our recruiters      │   │       Candidates       │   │   Client hiring team   │
│  (SSO, internal app)   │   │  (Chrome/Edge browser) │   │   (via recruiter)      │
└───────────┬────────────┘   └───────────┬────────────┘   └───────────┬────────────┘
            │                            │                            │
            ▼                            ▼                            ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  Web front end (Next.js, React, TypeScript)  ·  CDN + WAF                        │
│  Recruiter console · Candidate interview app · Admin console      · Review UI    │
│  Candidate app embeds the proctoring SDK (runs ML in the browser)                │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │ HTTPS / WebSocket
                                         ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│  API gateway + application services (Python, FastAPI, containers on ECS/EKS)     │
│                                                                                  │
│  ┌───────────┐ ┌───────────┐ ┌────────────┐ ┌────────────┐ ┌──────────────────┐  │
│  │ Identity  │ │ Roles and │ │ Interview  │ │ Integrity  │ │ Scoring and      │  │
│  │ and access│ │ invites   │ │ voice+code │ │ monitoring │ │ scorecards       │  │
│  │           │ │           │ │            │ │ and review │ │                  │  │
│  └───────────┘ └───────────┘ └────────────┘ └────────────┘ └──────────────────┘  │
└──────────┬─────────────────────────┬────────────────────────┬────────────────────┘
           │                         │                        │
           ▼                         ▼                        ▼
┌─────────────────────┐   ┌─────────────────────┐   ┌──────────────────────────────┐
│ Async workers       │   │ Data stores         │   │ External services            │
│ (SQS + ECS tasks)   │   │ PostgreSQL+pgvector │   │ LLM (Claude via Bedrock)     │
│ · Transcription     │   │ Redis (sessions)    │   │ Speech: STT and TTS          │
│ · AI scoring        │   │ S3 (resumes, video, │   │ Face compare (Rekognition)   │
│ · Test grading      │   │     snapshots)      │   │ Code runner (Judge0)         │
│ · Clip processing   │   │ KMS (encryption)    │   │ Email (SES)                  │
│ · Report generation │   │                     │   │ Client ATS/API (optional)    │
└─────────────────────┘   └─────────────────────┘   └──────────────────────────────┘
```

### 5.2 Component responsibilities

| Component | Responsibility | Technology |
|---|---|---|
| Recruiter console | Job profiles, resume upload, invitations, status | Next.js, React, TypeScript, Tailwind |
| Candidate interview app | Consent, setup check, voice interview, answer windows, coding editor, integrity SDK | React, TypeScript, MediaPipe, Web Audio, MediaRecorder |
| Admin console | Defaults with per-role overrides, integrity thresholds, retention, users, audit log, reports | Next.js, role-based access |
| Review UI | Timeline of events with synchronized video and snapshots | React, video.js, custom timeline |
| Identity and access | SSO for staff and managers, one-time links for candidates | Amazon Cognito or Entra ID (OIDC/SAML), signed JWT links |
| Roles and invites service | Role setup, bank coverage check, invite links, reminders, expiry | FastAPI, SQLAlchemy |
| Interview engine | Question selection or generation, follow-ups, answer windows and timers, coding tasks, speech pipeline | FastAPI, WebSocket, Claude, STT and TTS services, Judge0 |
| Proctoring ingest | Receives events and media chunks, stores evidence | FastAPI + WebSocket, S3 multipart upload |
| Integrity engine | Weighted risk scoring, rule evaluation, reviewer queue | Python, rules + statistics |
| Scoring and reporting | Rubric scoring with evidence, scorecard, comparison, decisions, PDF later | Python, Claude, WeasyPrint |
| Workers | Parsing, LLM scoring, clip processing | SQS, ECS Fargate tasks |

---

## 6. Module 1 (optional): resume–JD fit score

> **Status:** This module is **not in the feature list**. The meeting notes say resume ranking with Claude is already in use and that the fit score is internal only and not shared with the client. It is kept here as an optional upgrade for recruiters, and it stays separate from the screening scorecard.

### 6.1 Approach

A single LLM prompt that "scores a resume" is quick to build but inconsistent and hard to defend. We use a **four-stage hybrid pipeline** so each part of the score can be explained.

```
Resume file ─► 1. Parse ─► 2. Redact PII ─► 3. Extract structure ─┐
                                                                   ├─► 5. Score ─► 6. Explain
JD text     ─► 1. Parse ─────────────────────► 3. Extract reqs ───┘
```

| Stage | What happens | Tools |
|---|---|---|
| 1. Parse | Convert PDF/DOCX to clean text. Use OCR for scanned resumes. | `pdfplumber`, `python-docx`, Apache Tika; AWS Textract for scans |
| 2. Redact | Remove name, photo, email, phone, address, date of birth, gender and nationality indicators before scoring | Microsoft Presidio + custom rules |
| 3. Extract | LLM converts resume and JD into a fixed JSON schema: skills (with years and recency), titles, seniority, domains, certifications, education, must-have vs nice-to-have requirements | Claude Sonnet via structured output (JSON schema) |
| 4. Normalize | Map skills to a taxonomy so "K8s" equals "Kubernetes" | ESCO or O*NET taxonomies plus in-house synonym table |
| 5. Score | Weighted formula (below) | Python, `numpy` |
| 6. Explain | LLM writes a short evidence-based rationale using only extracted facts, citing resume lines | Claude Sonnet (lower-cost Haiku for drafts) |

### 6.2 Scoring formula (configurable per role)

| Component | Default weight | How it is computed |
|---|---|---|
| Must-have skill coverage | 40% | Share of must-have skills present, weighted by years and recency |
| Nice-to-have skill coverage | 15% | Same method, lower weight |
| Experience and seniority fit | 20% | Years in relevant role/domain vs JD range, with penalty above and below the range |
| Semantic similarity | 20% | Cosine similarity between embeddings of resume responsibilities and JD responsibilities (`pgvector`) |
| Education and certifications | 5% | Matches if the JD requires them, otherwise neutral |

**Knockouts** (work authorization, location, mandatory certification) are shown as flags to the recruiter. They do not zero the score automatically.

**Two scores, kept separate:** the resume–JD fit score (0–100) is for the recruiter's internal use only. The screening scorecard (100 points over six dimensions) is the evidence shared with the hiring team. The tool never merges them into one number, and the recruiter combines them with their own conversation with the candidate.

### 6.3 Fairness and quality controls

- Scoring runs on the **redacted** resume. Recruiters can see the original.
- Every score stores its inputs, prompt version, model version and per-component breakdown for audit.
- A **golden set** of 200 resumes with human rankings is used in CI to detect regressions when prompts or models change.
- **Adverse-impact monitoring:** the pipeline reports score distributions by self-identified demographic group (collected voluntarily, stored separately, used only for audits).
- Candidates can request a human re-review.

### 6.4 Libraries and services

| Need | Choice | License / model | Alternative |
|---|---|---|---|
| Parsing | pdfplumber, python-docx, Apache Tika | MIT / Apache 2.0 | Affinda or Sovren (commercial resume parsers) |
| OCR | AWS Textract | Pay per page | Tesseract (Apache 2.0) |
| PII redaction | Microsoft Presidio | MIT | AWS Comprehend PII |
| LLM | Claude Sonnet and Haiku through Amazon Bedrock (or Anthropic API) | Commercial, no training on our data under enterprise terms | Other approved enterprise LLM |
| Embeddings | Amazon Titan Text Embeddings, Cohere Embed or Voyage AI via Bedrock/API; or open-source `bge-large` self-hosted | Commercial / MIT | — |
| Vector search | PostgreSQL with `pgvector` | PostgreSQL license | OpenSearch |

---

## 7. Module 2: AI interview engine (voice and coding)

### 7.1 Interview modes (feature F07, F11–F15)

| | **Adaptive** (default) | **Question bank** |
|---|---|---|
| Question source | Generated from the role's skills, rubric, recruiter notes and hiring-manager notes | Selected from the tagged bank (skill, level, type) |
| Follow-ups | Yes: deeper or clarifying, based on what the candidate said (labelled as follow-ups, same time rules, no retakes) | No |
| Scoring | Fixed rubric with anchored ratings | Fixed rubric with anchored ratings |
| Set by | Recruiter or Admin per role (default from Admin) | Same |

- The **bank coverage check** shows which skills the bank covers. Gaps trigger an **AI draft** that goes to the SME review queue. It never blocks the invite.
- The meeting notes preferred the question bank as the primary source (about 70%) with AI adding about 30% of current items. This can be expressed as a role-level setting. It is an open decision whether this ratio applies in Adaptive mode.
- Interview mode applies to spoken questions only. Coding uses curated tasks (assumed, to confirm).
- The setting name ("Adaptive / Question bank") is still to be decided.
- **Rotation and exposure limits** (Later) reduce question leakage.

### 7.2 The spoken question loop (F22–F28)

```
 Engine picks or generates question ──► TTS audio + live captions ──► ready countdown
        ▲                                                                   │
        │                                                                   ▼
 Follow-up generated (Adaptive)  ◄── transcript ◄── STT ◄── mic opens only inside the answer window
   target under 4 s                                         ring timer, warning at 15 s, hard stop, no grace
```

| Requirement | Design |
|---|---|
| AI speaks each question | Text to speech with pre-generated and cached audio for bank questions. Live synthesis for generated questions and follow-ups. |
| Live captions | Always on, driven by the question text |
| Timed answer window | Server decides when the window closes. Client shows a ring timer and a warning at 15 seconds. No grace period. |
| Mic open only inside the window | The browser opens the capture stream and the app records only while the window is open. Mic state is always visible. |
| Transcript of each answer | Streaming speech-to-text during the window, final transcript within seconds of closing |
| Replay once, finish early, answer saved (MVP) | Replay allowed once. Answers are final once saved. |
| Accent handling (MVP) | Choose and test the STT engine on accented English. Scoring prompts grade content, not fluency. Low-confidence words are flagged to reviewers. The recruiter can play the audio. |

**Latency budget (answer window closes to next question starts speaking):** final transcript 1–2 s, follow-up generation 1–2 s (a fast model such as Claude Haiku), TTS first audio under 1 s. Follow-up quality depends on a real-time transcript (feature note on F12).

**Why not a speech-to-speech model:** the product uses fixed windows and fixed rules, so a structured loop is cheaper, easier to audit and gives us a transcript as the system of record.

### 7.3 Coding module (F29–F34)

| Item | POC | MVP | Later |
|---|---|---|---|
| Languages | JavaScript | Java and Python added | More |
| Execution | **Server-side** Node runner using Node's permission mode (no file, process or network access, per-test timeout, heap cap). Chosen over in-browser execution so hidden tests never reach the candidate. Not a production sandbox. | **Server-side sandbox** with resource limits (Judge0 CE or Piston, no network) | |
| Tests | Visible tests during the session, **hidden tests on submit** | Same | |
| Editor | Plain editor with line numbers and Run (works offline on the corporate network) | Monaco | |
| Integrity | Paste and keystroke logging (logged, not blocked) | Same | Scenario-based written question type |
| Timer | About 25 minutes, visible | Same | |

Open item: the candidate journey mentions "both environment and AI assisted feature" for coding. It is unclear whether an AI assistant inside the editor is intended. This must be clarified because it changes the integrity rules for coding.

### 7.4 Scoring and scorecard (F45–F51)

| Capability | Design |
|---|---|
| Rubric and anchored ratings per question (F15) | Each question has a rubric with behavior anchors per rating level, stored with the question |
| AI scoring with evidence (F46) | An LLM scores each answer against its rubric and returns the rating, a short rationale and **verbatim evidence quotes**. Code checks that each quote exists in the transcript. Unverifiable quotes are dropped and the rating is flagged for review. |
| Scorecard (F45) | 100 points over **six dimensions** (dimension names to be defined with SMEs). Skill breakdown. |
| Result bands and recommendation (F47) | Thresholds set by Admin |
| Transcript with highlighted evidence (F48) | Question-by-question view, evidence highlighted |
| Comparison and ranking per role (F49) | Candidate list with sortable scores |
| Decision capture (F50) | Advance, hold or decline with a note, saved and shared with the hiring team |
| PDF export and share link (F51, Later) | Generated from the same data |

**Quality controls:** temperature 0, prompt and model versions stored with every score, a second scoring pass on borderline results, a calibration set rated by SMEs, a sample review of results by SMEs (F56), and an adverse-impact check by self-identified group (voluntary, stored separately). Recruiters and SMEs can override marks, and overrides are audit-logged.

### 7.5 SME question review (F52–F56)

A review queue of new and AI-drafted questions, shown with role, skill, source and how many candidates have seen it. One-click approve, inline edit, or reject with a reason, plus adding to the bank. A daily digest, never more than the day's batch. **Non-blocking:** after an Admin-set time limit, an unreviewed question is used and labelled "not reviewed". Performance and score distribution per question come later.

### 7.6 Invitations, reminders and scheduling (F02–F05)

Single-use, expiring candidate link with no account. The recruiter pastes emails (bulk), selects a time slot, and can add per-candidate extra time. Templates for invite and reminder emails are editable by Admin. Status board (invited, started, finished, dropped off, expired), automatic reminders and re-send. The meeting notes asked for a calendar invite: send an `.ics` attachment with the join link. This is cheap to build and improves show rate versus an open link.

### 7.7 Technology

| Need | Choice | Alternatives |
|---|---|---|
| Question generation, follow-ups, scoring | Claude via Amazon Bedrock. A fast model for follow-ups and a stronger model for scoring and drafting. | Other approved enterprise LLM |
| Text to speech | Amazon Polly (neural or generative voices) | ElevenLabs, Azure Speech |
| Speech to text | Amazon Transcribe streaming | Deepgram, self-hosted Whisper (faster-whisper, MIT) |
| Voice activity detection | Silero VAD in the browser (`@ricky0123/vad-web`, MIT) | |
| Code editor | Monaco (MIT) | |
| Code sandbox | Judge0 CE (GPL-3.0, separate service) or Piston (MIT) | |
| Question bank and retrieval | PostgreSQL with `pgvector` | |
| Calendar invites | ICS via Amazon SES | Microsoft 365 or Google Calendar APIs |

---

## 8. Module 3: proctoring and integrity monitoring

This is the highest-risk and most technical part of the system, so it is described in detail.

**Mapping to the feature list**

| Phase | Features | Signals (catalog numbers in 8.3) |
|---|---|---|
| **POC** | F35 mandatory camera recording, F36 face detection and looking-away, F38 tab and window switch logging, F40 warn with count then end session at limit, F33 paste and keystroke logging | 1, 5, 6, 7, 9, 12 |
| **MVP** | F37 extra-face and out-of-frame, F39 second-display check at start (Chrome and Edge only), F41 pause and resume on camera or connection loss (up to 2 minutes), F42 timestamp to find the flag (10 seconds either side), F43 reviewer reinstate with note and resume link | 4, 8 and the review workflow |
| **Later** | F44 voice-based checks (second voice, reading aloud, higher false-positive risk) | 14 |

The catalog in 8.3 lists further signals (object detection, identity match, liveness, virtual camera) that are **not in the feature list**. They are retained as options and are not part of the POC or MVP unless added.

### 8.1 Principles

1. **Layered defense.** No single signal proves cheating. We combine browser signals, webcam analysis, audio, behavior analytics and question design.
2. **Evidence, not verdicts.** Every flag links to a timestamped snapshot or clip a human can review.
3. **On-device first.** Analysis runs in the browser. Only events, snapshots and short clips leave the device by default.
4. **Transparency.** Candidates are told exactly what is monitored, why, and how long data is kept, before they consent.
5. **Proportionality.** For a 60-minute screening we collect only what we need.
6. **Honest limits.** Some cheating (a second device out of camera view, a helper whispering) cannot be fully prevented in a browser. Section 8.9 lists these.

### 8.2 Proctoring architecture

```
┌───────────────────────── Candidate browser (Chrome/Edge) ─────────────────────────┐
│                                                                                   │
│  Camera ──► MediaPipe Face Landmarker ──┐                                         │
│             MediaPipe Object Detector ──┤                                         │
│  Mic    ──► Web Audio + Silero VAD ─────┼──► Signal aggregator ──► Event queue    │
│  Screen ──► getDisplayMedia checks ─────┤    (debounce, thresholds,   (IndexedDB, │
│  DOM    ──► focus, visibility, paste ───┤     local ring buffer)      retry)      │
│  Input  ──► keystroke timing ───────────┘                                         │
│                                                                                   │
│  MediaRecorder: low-bitrate webcam + screen, chunked, kept in a 30-second ring    │
└─────────────────────────────────────────────┬─────────────────────────────────────┘
                                              │ WebSocket (events)  +  S3 presigned upload (media)
                                              ▼
┌───────────────────────────────── Backend ─────────────────────────────────────────┐
│  Ingest service ──► Event store (PostgreSQL) ──► Integrity engine ──► Risk level  │
│                 └─► S3 (snapshots, clips) ──────────────────────────► Review UI   │
│  Optional server-side checks on flagged sessions: face compare, multi-speaker     │
│  detection, clip re-analysis                                                      │
└───────────────────────────────────────────────────────────────────────────────────┘
```

### 8.3 Signal catalog

Reliability: **High** = deterministic browser fact. **Medium** = ML-based, tunable. **Low** = heuristic, use as supporting evidence only.

| # | Malpractice | Detection method | Technology / API | Reliability | Default weight |
|---|---|---|---|---|---|
| 1 | Switching tab or window | `visibilitychange`, `window.blur`/`focus` events, timestamped and counted | Page Visibility API, Focus events | High | High |
| 2 | Leaving full-screen | `fullscreenchange` event; test requires full-screen mode | Fullscreen API | High | High |
| 3 | Not sharing the whole screen | Check `track.getSettings().displaySurface === "monitor"`; end session if sharing stops | `getDisplayMedia` (Chrome/Edge) | High | High |
| 4 | Second monitor | `screen.isExtended` and `getScreenDetails()` count displays | Window Management API (needs permission) | High (Chrome/Edge) | High |
| 5 | Copy, cut, paste, drag-drop, right-click | Event listeners on the test area; log content length, not content | DOM events | High | Medium |
| 6 | Large text appearing at once (pasted or typed by a tool) | Detect `insertFromPaste` and single input events adding many characters; compare with typing rhythm | `beforeinput`/`input` events | High–Medium | Medium |
| 7 | Candidate not present | No face detected for N seconds | MediaPipe Face Detector | Medium | High |
| 8 | Another person in frame | More than one face detected | MediaPipe Face Detector | Medium | High |
| 9 | Looking away from screen repeatedly (eye movement) | Iris and eye-blendshape direction (`eyeLookOut/In/Up/Down`) plus head pose; flag when off-screen gaze exceeds a threshold for duration or frequency | MediaPipe Face Landmarker (478 landmarks including irises, blendshapes, transformation matrix) | Medium | Medium |
| 10 | Head turned away | Yaw and pitch from the facial transformation matrix | MediaPipe Face Landmarker | Medium | Medium |
| 11 | Phone, book or other object | Object detection for "cell phone", "book", "laptop" on webcam frames | MediaPipe Object Detector (EfficientDet-Lite) or a YOLOX/RT-DETR model via ONNX Runtime Web | Medium–Low | Medium |
| 12 | Face covered or camera blocked | Brightness and face-visibility checks | Canvas pixel analysis + face detector | Medium | High |
| 13 | Different person from verified candidate | Compare start-of-test selfie with ID photo and periodic snapshots | AWS Rekognition CompareFaces and Face Liveness (server side) | Medium | High |
| 14 | Talking or a second voice | Voice activity detection in the browser; on flagged sessions, speaker diarization server side | Web Audio API, Silero VAD (`@ricky0123/vad-web`, MIT); pyannote on server | Medium–Low | Low–Medium |
| 15 | Developer tools open | Window-size delta and timing heuristics | Custom heuristic | Low | Low |
| 16 | Virtual camera or VM | Device labels and enumeration (known virtual camera names) | `enumerateDevices` | Low | Low |
| 17 | Video replay or deepfake in front of camera | Liveness challenge (turn head, blink) at start and at random times | Rekognition Face Liveness or MediaPipe blendshape challenge | Medium | High |
| 18 | Sudden answer-time anomalies | Answer latency too uniform or too fast compared with item difficulty | Statistics on timing data | Low | Low |
| 19 | Copying from AI by reading from another window or device | Combination of 1–4, 9–11, 18, plus question design (Section 8.5) | Combined | Medium | — |

### 8.4 Eye and gaze monitoring in detail

**What is realistic.** Webcam gaze estimation is good at telling "looking at the screen" from "looking well away from the screen". It is **not** precise enough to say which word the candidate is reading. We design for the first, not the second.

**How it works**

1. **Face Landmarker** returns 478 3D landmarks per frame, including both irises, at 15–30 FPS on a typical laptop (WebAssembly with GPU delegate).
2. **Blendshape scores** (`eyeLookInLeft`, `eyeLookOutRight`, `eyeLookUpLeft`, and so on) give a normalized gaze direction without a separate gaze model.
3. **Head pose** (yaw, pitch, roll) comes from the facial transformation matrix. Gaze is combined with head pose, because a person can turn the head rather than the eyes.
4. **Calibration (about 10 seconds):** the candidate looks at four corners and the center of the test. We store personal thresholds so glasses, camera position and face shape are handled fairly.
5. **Event logic:** an event fires only when off-screen gaze lasts longer than a threshold (default 2.5 seconds) or recurs often (default 6 times in 2 minutes). Short glances and thinking are ignored. Looking down at the keyboard is configurable.
6. **Outputs:** gaze events with a heatmap summary and snapshots for reviewers. **No emotion or attention-level inference** is produced.

**POC implementation (v0.2 build).** Calibration is 3 seconds at setup. Each frame, three measurements are compared with the candidate's own baseline: head turn, head up or down, and iris position within the eye. A look-away counts after 3 seconds, is sent as one event, and is repeated every 10 seconds while it continues. No face or a second face for 3 seconds is logged but not counted. Thresholds are placeholders to tune on pilot data. A staff page (`/camera-test`) shows the live readings.

**Privacy finding.** The MediaPipe browser library contains a usage-statistics logger that posts to a Google address from the candidate's browser. It reports usage counters, not video. The app blocks it with a `connect-src 'self'` content security policy. Legal and Security should confirm this is acceptable, and the library should be re-checked on every upgrade.

**Known limitations**

- Low light, strong backlight, thick glasses glare, very low-resolution cameras and certain eye conditions reduce accuracy.
- Neurodivergent candidates and candidates who look away to think can generate more events. The reviewer guide and weights account for this, and accessible mode is available.
- Camera must be roughly at screen level.

### 8.5 Detecting AI-assisted cheating

**Candidate screening context.** The spoken questions are answered aloud inside short fixed windows, which makes live reading from an AI assistant harder: candidates must listen, then speak within seconds. Reading from a second screen shows up as looking-away patterns. Replies that sound written, not spoken, are visible in the transcript for reviewers. In coding, paste and keystroke logging (logged, not blocked) gives reviewers evidence. Speech-pattern checks (second voice, reading aloud) are Later because of false-positive risk.

AI assistance is the hardest case because the candidate can use another device or tools that avoid screen-share capture. No browser can see everything, so we combine **prevention through test design** with **detection through behavior**.

| Layer | Technique |
|---|---|
| **Test design (prevention)** | Resume-linked probes the AI has no context for; parameterized variants so pasted answers do not fit; scenario questions needing multi-step reasoning on the candidate's own data; short time limits per question; mixed formats |
| **Screen controls** | Mandatory whole-screen share verified by `displaySurface`; full-screen enforcement; single monitor check; any app focus change is logged |
| **Input analytics** | Paste events, sudden large insertions, typing cadence that is inconsistent with the candidate's own earlier typing, text appearing without keystrokes |
| **Gaze and posture** | Repeated reading from an off-screen spot (second device) shows as periodic gaze/head patterns. Phone detection on camera. |
| **Timing** | Answer-time patterns that match "read, wait, type a long perfect answer" |
| **Second camera (Phase 2)** | Candidate scans a QR code to join with a phone as a side-view camera showing desk, hands and screen. Strongest browser-only control against second devices. |
| **Secure desktop app (Phase 3, optional)** | Electron-based lockdown app with native modules: list running processes against a denylist, detect screen-capture-excluded or overlay windows (some AI assistants hide from screen share), detect remote-desktop and virtual machines, block clipboard globally. Requires install, signing and per-OS support. |
| **Follow-up oral probe (optional)** | Short recorded video answer to a random question about the candidate's own answer. Hard to fake in real time with an assistant. |
| **AI-text detectors** | **Not used as evidence.** Published detectors have high false-positive rates, especially for non-native English writers. If used at all, they are shown to reviewers as a low-weight hint. |

> **Arms-race note:** tools built to evade screen share and proctoring exist and change frequently. The design assumes some evasion will succeed and relies on layered signals, human review and content design rather than a promise of perfect detection.

### 8.6 Identity verification (optional, recommended)

| Step | Method |
|---|---|
| Candidate takes selfie and photo of government ID | Browser capture |
| Compare selfie with ID photo, run liveness | AWS Rekognition CompareFaces and Face Liveness, or a vendor such as Persona, Veriff or Onfido |
| Periodic snapshots matched to the verified selfie | Server-side compare on flagged or sampled frames |
| ID images deleted after verification (default 7 days) | Lifecycle policy |

Identity checks involve biometric data and need explicit consent and Legal approval per region (Section 11).

### 8.7 Integrity policy and review workflow (F36, F38–F43, F58)

**Policy (configurable by Admin, each measure can be turned off, effect shown in plain words)**

| Measure | Default proposal | Notes |
|---|---|---|
| Looking away | Each sustained look-away (about 3 seconds or more) produces a warning with a visible count. **At the limit (proposed 5), the session ends.** | Limit and whether a recruiter can reinstate are open questions (F40, F43) |
| Tab or window switch | Logged, warning with count, counts toward a limit | |
| Second display (MVP) | Check at start. Blocking is configurable. | Chrome and Edge only. A second device cannot be detected. |
| Extra face or out of frame (MVP) | Warning and logged | |
| Camera or connection loss (MVP) | **Pause the timer for up to 2 minutes**, resume at the same point, log it | Pause length is an open question |
| Paste and keystrokes in coding | Logged, not blocked | |

**Review**

- Every flag is timestamped with a clip **10 seconds either side**.
- The recruiter sees a timeline of signals and short clips, and can **Reinstate with a note**, which gives the candidate a resume link. Every reinstatement is audit-logged.
- Sessions ended by the limit are always reviewed by a human before any adverse decision. The Candidate sees a clear message and an appeal route.

**Risk and safeguards.** Ending a session automatically because of gaze is a high-stakes action, and webcam gaze detection has false positives (glasses glare, low light, camera angle, candidates who look away to think, neurodivergent candidates). To keep it fair: a short calibration at setup, warnings that explain what happened, conservative defaults, accessibility exemptions through accommodations, a mandatory human review and a candidate appeal route. We recommend starting with a higher limit during the POC and tuning on pilot data. Legal should confirm that an automated session-ending rule is acceptable in each region.

**Live observer (optional, from the meeting notes).** A ScreenKit team member watching a session live needs a WebRTC path (for example LiveKit, Apache 2.0, or Amazon Chime SDK). It is not in the feature list and is not costed in the base scenario.

**What the report shows.** Whether the report contains full transcripts, video clips or both is an open question (F42, F48). Recordings stay internal unless that decision says otherwise.

### 8.8 Libraries and cost summary for proctoring

| Capability | Library / service | License | Cost |
|---|---|---|---|
| Face detection, landmarks, iris, blendshapes, head pose | `@mediapipe/tasks-vision` (Face Landmarker, Face Detector) | Apache 2.0 | Free |
| Object detection (phone, book) | MediaPipe Object Detector, or YOLOX / RT-DETR on ONNX Runtime Web | Apache 2.0 | Free |
| In-browser ML runtime | ONNX Runtime Web, TensorFlow.js | MIT / Apache 2.0 | Free |
| Voice activity detection | Silero VAD via `@ricky0123/vad-web` | MIT | Free |
| Screen and camera capture | `getDisplayMedia`, `getUserMedia`, `MediaRecorder` | Web standards | Free |
| Multi-monitor detection | Window Management API | Web standard | Free |
| Face compare and liveness | AWS Rekognition | Pay per use | About $1 per 1,000 comparisons, Face Liveness about $0.015 per check (verify) |
| Speaker diarization (flagged only) | pyannote.audio | MIT code, gated models (check terms) | Compute only |
| Storage | S3 with lifecycle rules, KMS encryption | Pay per use | About $0.023 per GB-month |

**Licensing cautions found during research (Legal and engineering to confirm):**

- **Ultralytics YOLO** (v5/v8/v11) is AGPL-3.0 and would require an enterprise license for closed-source use. We choose Apache-licensed alternatives.
- **WebGazer.js** is GPL-3.0 and is avoided in favor of MediaPipe.
- **InsightFace** pretrained models are restricted to non-commercial use. We use Rekognition or a commercial vendor for face matching.
- **face-api.js** is no longer maintained and is avoided.

### 8.9 Limitations (to be shared with stakeholders)

| Limitation | Impact | Mitigation |
|---|---|---|
| Second device outside camera view | Cannot be seen | Second-camera mode, test design, gaze pattern analysis |
| Overlay tools hidden from screen share | Not visible to browser | Secure desktop app (Phase 3), behavior analytics, test design |
| Helper in the room speaking quietly | Weak audio signal | Gaze/head patterns, second camera, oral probe |
| Browser support | Safari and Firefox lack some APIs | Require Chrome/Edge in v1 |
| Low-end laptops | ML at lower frame rate | Adaptive FPS, lite models, system check gate |
| False positives | Candidate harm | Human review, no auto-reject, appeals, accessibility mode |
| Candidate camera or network failure | Lost evidence | Local buffering, pre-test system check, retake policy |

---

## 9. Scorecard, decision and sharing

| Item | Who sees it |
|---|---|
| Scorecard: result band first, six dimension scores, skill breakdown | Recruiter, and the hiring team after the recruiter's decision |
| Question-by-question transcript with highlighted evidence | Recruiter. Whether it is shared is an open question. |
| Integrity timeline and clips | Recruiter and reviewers |
| Decision (advance, hold, decline) with a note | Recruiter, shared with the hiring team |
| Resume–JD fit score (optional module) | Recruiter only. Never shared with the client. |

Channels: recruiter console (POC), decision capture and comparison (MVP), PDF export and share link (Later), dashboards (completion, drop-off, score spread; Later), then ATS and Jira integration after the dashboards. Reports can be attached to the candidate's evaluation profile in the client's system once the PDF export exists. Access is role-based and requisition-scoped, and the audit log records who viewed or changed what.

---

## 10. Data, security and operations

### 10.1 Data model (core entities)

`Organization` · `User` · `Role` (title, skills, notes, interview mode, question count, overrides) · `Question` (tags, rubric, status: approved / not reviewed) · `Invitation` (single-use link, slot, extra time, expiry) · `Candidate` · `Session` (segments, pauses, status) · `AnswerWindow` (audio, transcript, follow-up flag) · `CodeSubmission` · `Score` (dimension, rating, evidence quotes, model version) · `IntegrityEvent` (type, time, clip) · `Reinstatement` · `Decision` · `ConsentRecord` · `Setting` (default or override) · `AuditLog`

### 10.2 Security controls

| Area | Control |
|---|---|
| Authentication | SSO (OIDC/SAML) with MFA for staff and managers. Candidates use single-use, expiring, signed links bound to one session. |
| Authorization | Role-based and requisition-scoped access, enforced in the API and in database row-level security. |
| Encryption | TLS 1.2+ in transit. AES-256 at rest with customer-managed KMS keys. Separate keys for media. |
| Media access | Private S3 buckets, short-lived presigned URLs, every view audit-logged. |
| Network | WAF, rate limiting, private subnets, VPC endpoints, no public database. |
| Secrets | AWS Secrets Manager. |
| Code sandbox | Isolated containers (gVisor or Firecracker), no network, resource limits. |
| LLM data handling | Redacted inputs, enterprise agreement with no-training and no-retention terms, regional endpoints. |
| Software supply chain | Dependency scanning (Dependabot, Trivy), SBOM, signed images. |
| Testing | SAST/DAST in CI. Third-party penetration test before launch. |
| Audit | Immutable audit log of access, score changes, reviewer decisions. |
| Client requirements | Vendor security assessment and any client-specific contractual controls to be completed before go-live. |

### 10.3 Non-functional targets

| Attribute | Target |
|---|---|
| Availability | 99.9% during business hours across time zones, 99.5% overall |
| Session start to first spoken question | < 5 seconds after setup completes |
| Proctoring overhead on candidate device | < 30% of one CPU core on a 2020-era laptop (adaptive) |
| Follow-up question latency (window closes to AI speaking) | < 4 seconds p95 |
| Transcript available after a window closes | < 10 seconds |
| Recovery | RPO 15 minutes, RTO 4 hours, multi-AZ database, cross-region backup for S3 |
| Scalability | 200 concurrent sessions by horizontal scaling |

### 10.4 Deployment and tooling

Infrastructure as code with Terraform. Containers on AWS ECS Fargate (Kubernetes is an option if the organization standardizes on it). CI/CD with GitHub Actions. Observability with OpenTelemetry, CloudWatch or Grafana, and Sentry for front-end errors. Separate dev, staging and production accounts. Staging mirrors production for load tests with simulated candidates.

---

### 10.x Current implementation status (production-ready POC)

What is built and tested today, as opposed to the target design above:

- **Two areas, one codebase.** Production at `/` (staff accounts, PostgreSQL) and a separate demo sandbox at `/demo` (its own throw-away database, no sign-in, fake data, can be switched off with `DEMO_ENABLED=false`).
- **Storage.** Sessions are stored as versioned JSON documents in PostgreSQL (SQLite for tests and local work), changed under a per-session lock inside one transaction per request. Schema changes go through Alembic migrations; production refuses to start on an unmigrated database. Recordings are files in a folder on the server behind a storage interface (S3 is the planned replacement, not built).
- **Staff sign-in.** Email and password (Argon2id, 12+ characters, common-password check, lockout after 5 failures), server-side sessions in an HttpOnly cookie (12 hours, 2 hours idle), roles admin, recruiter and sme, temporary passwords that must be changed, optional authenticator-app second step (policy `none`, `admins` or `all`), CSRF header on all unsafe requests, login throttling.
- **Audit log.** Sign-ins, user changes, decisions, overrides and deletions are recorded by staff email and session id, without candidate details.
- **Retention and deletion.** Command-line jobs remove recordings after `MEDIA_RETENTION_DAYS` (default 60) and records after `RECORD_RETENTION_DAYS` (default 365), and delete one candidate on request (also in the admin screen). The defaults are placeholders pending Legal.
- **Code sandbox.** Candidates' code runs in a Piston container behind the `CodeRunner` interface: no network, separate process space, limits on time, memory, processes and output, and a script context with no `process` or `require`. Production refuses to start without it. Attack checks (endless loop, memory hog, process flood, network, escape attempts, forged results) are in `backend/tests/test_sandbox.py`. The local Node runner remains for development only.
- **Coding languages.** JavaScript, TypeScript, Python, Java, C#, C++ and Go. The candidate chooses the language on each coding question (from the languages the sandbox has installed), and the code is kept per language. Questions read standard input and print the answer, so one question works in every language and the sandbox never receives the expected output. Coding questions are stored in the question bank (imported by admins) and each candidate keeps a snapshot of the ones they received. Verified in the sandbox for all except C# (the compiler crashes under Apple Silicon emulation; to be checked on an Intel server).
- **Test plan.** The standard 60-minute plan: 8 knowledge questions in 15 minutes (3 multiple choice graded on the server with answers never sent to the browser, and 5 short typed theory answers rated against a rubric), 3 scenario questions answered by voice at 5 minutes each, and a coding round of 3 questions sharing 30 minutes, where the candidate marks 2 as final and only those are scored. The same plan runs in both interview modes, which are chosen for each candidate when inviting: **question bank** (random questions at the role's level, about the role's skills) or **adaptive** (the AI writes the questions from the role, its job description and the hiring manager's notes, and each next scenario question is harder, deeper or easier depending on the last answer). The earlier short `classic` plan and the rule-based follow-up turns were removed (30 November).
- **Hardening.** Strict security headers and a content security policy that blocks third-party connections (including the face-detection library's telemetry), 30 MB request limit, demo rate limit, resource limits on the code runner, API documentation hidden in production.
- **Deployment.** One folder with Docker Compose (db, migrate, backend, web), `.env.example`, backup and export scripts, and a CI workflow. Docker image builds are not yet run.
- **Known limits.** Run a single backend instance; the code sandbox (Piston) runs privileged on the host and is only as strong as the host kernel; the AI scorer on Bedrock is untested; the SME review queue and editable admin settings are not built.

## 11. Privacy, ethics and compliance (for Legal review)

Webcam monitoring, eye tracking and face matching involve **biometric and sensitive personal data**, and automated tools used in hiring are regulated in many places. These are the areas we expect Legal and Privacy to review. **Items below are topics to confirm, not conclusions.**

| Topic | Why it matters | Design response |
|---|---|---|
| **GDPR / UK GDPR** | Lawful basis, data minimization, automated decision rules, data subject rights, cross-border transfer | Consent and notice, human review of any adverse outcome, retention limits, regional storage, DPIA before launch |
| **EU AI Act** | Recruitment and candidate evaluation systems are categorized as high-risk. Inferring emotions in the workplace is prohibited. | No emotion inference, documented risk management, logging, human oversight, transparency |
| **US state biometric laws** (for example Illinois BIPA, Texas, Washington) | Face geometry and similar identifiers can require written consent and a published retention policy | Explicit biometric consent step, retention schedule, deletion on request |
| **Automated employment decision tool rules** (for example NYC Local Law 144) | May require independent bias audits and candidate notices | Adverse-impact monitoring (Section 6.3), notices, audit readiness |
| **Disability and accessibility** | Equal opportunity, accommodation | Accessible mode, extra time, alternative proctoring |
| **AI interviewer and voice data** | Candidates must know they are interacting with an AI. Voice recordings and transcripts are personal data. Voiceprints are not used. | Clear AI disclosure in the welcome screen and consent, no speaker identification, retention limits, deletion on request |
| **Ownership of consent text and retention** | The feature list asks whether ScreenKit or the client owns them (F18, F59) | Decision needed. The Admin console supports editable text with a preview and a deletion log. |
| **Candidate and customer contracts** | Client and vendor agreements may restrict what data can be shared | Data processing agreement, minimal data shared with the client |

**Ethical commitments built in**

- Plain-language notice and opt-in consent before system check.
- Candidate can see what will be monitored and can request an alternative arrangement.
- No automatic rejection. Human review of every adverse integrity outcome.
- Appeal path.
- Default retention: media 60 days, event logs and scores 12 months, ID images 7 days, all configurable per region.
- Right-to-delete workflow.

---

## 12. Technology stack summary

| Layer | Choice | Reason |
|---|---|---|
| Front end | Next.js, React, TypeScript, Tailwind CSS | Mature, fast to build, strong typing |
| In-browser ML | MediaPipe Tasks Vision, ONNX Runtime Web, TensorFlow.js | Free, on-device, GPU accelerated |
| Real-time transport | WebSocket for interview control, events and audio chunks. S3 multipart for media. WebRTC only if a live observer is added. | Simple and cheap |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy | One language for APIs, ML and LLM pipelines |
| Async | Amazon SQS, ECS Fargate workers (Celery optional) | Elastic and cost-efficient |
| Database | PostgreSQL 16 on RDS with `pgvector` | Relational plus vector search in one store |
| Cache and sessions | Redis (ElastiCache) | Timers, rate limits |
| Object storage | S3 with KMS and lifecycle rules | Resumes, snapshots, clips |
| AI | Claude Sonnet and Haiku through Amazon Bedrock; embeddings model | Quality, structured output, enterprise data terms |
| Identity | Amazon Cognito or Entra ID | SSO, MFA |
| Code execution | Judge0 CE or Piston | Open-source sandboxed runner |
| Email | Amazon SES | Low cost |
| Text to speech | Amazon Polly (neural or generative) | Natural voices at low cost, caching for bank questions |
| Speech to text | Amazon Transcribe streaming (alternatives: Deepgram, faster-whisper) | Real-time transcripts for follow-ups and scoring |
| In-browser VAD and audio | Silero VAD, Web Audio API | Detect when the candidate is speaking inside the window |
| IaC and CI/CD | Terraform, GitHub Actions | Standard |
| Monitoring | OpenTelemetry, CloudWatch/Grafana, Sentry | Visibility |
| Testing | pytest, Playwright, k6, synthetic-candidate harness with pre-recorded video through Chrome fake-media flags | Includes proctoring regression testing |

---

## 13. Delivery roadmap

The feature list defines **POC** (what the proof of concept shows), **MVP** (first release) and **Later** (after launch). The feature list targeted a POC plus an implementation plan on Friday 20 November. That date has passed, so please confirm the current status. The plan below is effort-based.

### 13.1 Scope by phase

| Phase | Features | Count |
|---|---|---|
| **POC** | F02, F06, F07, F08, F11, F12, F17, F18, F20, F22–F26, F29, F30, F33, F35, F36, F38, F40, F45–F48, F52, F53, F57, F58, F61 | 30 |
| **MVP** | F01, F04, F05, F09, F13–F15, F21, F27, F28, F31, F32, F37, F39, F41–F43, F49, F50, F54, F56, F59, F60 | 23 |
| **Later** | F10, F16, F34, F44, F51, F55, F62 | 7 |

The list states 62 features, but only 60 numbered items appear in the exported document (F03 and F19 are missing).

### 13.2 POC effort estimate

| Work item | Features | Person-days |
|---|---|---|
| Foundations: repo, CI/CD, AWS environment, authentication, ScreenKit-branded shell | | 6 |
| Role setup and single-use candidate link | F02, F06–F08 | 8 |
| Question engine: adaptive generation and follow-ups, small seed bank | F11, F12 | 14 |
| Candidate onboarding: welcome, consent, setup check | F17, F18, F20 | 9 |
| Voice interview: TTS, captions, answer windows, mic gating, STT | F22–F26 | 16 |
| Coding: editor, visible and hidden tests (JavaScript), paste log | F29, F30, F33 | 9 |
| Integrity: camera recording, face and looking-away, tab logging, warn and end | F35, F36, F38, F40 | 14 |
| Scoring: rubric scoring with evidence, scorecard, bands, transcript view | F45–F48 | 14 |
| SME review queue | F52, F53 | 5 |
| Admin defaults, thresholds, audit log | F57, F58, F61 | 8 |
| Integration, QA, demo | | 10 |
| **Total** | | **113 (about 5 person-months)** |

Roughly four weeks with six engineers. A POC is a demonstration. It is not production-ready.

### 13.3 After the POC

| Phase | Effort | Highlights |
|---|---|---|
| **MVP** | About 140–180 person-days (about 7–8 person-months) | Sign-in for all roles, reminders and expiry, server-side code sandbox with Java and Python, extra-face and second-display checks, pause and resume, review clips and reinstatement, comparison and decisions, bank and coverage check, consent and retention controls, user management |
| **Later** | About 60–80 person-days | Role cloning, question rotation, written scenarios, voice-based checks, PDF and share link, question performance, dashboards, ATS and Jira integration |

Add design, QA, DevOps, security review, content and project management. This gives about 32 person-months in total for POC, MVP and Later.

### 13.4 Dependencies

| Dependency | Owner | Needed by |
|---|---|---|
| AWS account access (the existing account is managed by Bhabani). A separate account for the product is recommended. | Bhabani | Start of build |
| Approval to send candidate audio, transcripts and code to the LLM and speech services | Security, Legal | Start of build |
| Question-bank documents (MERN, full stack, DevOps, QA) and sample JDs and hiring-manager notes | Recruiting, SMEs | POC week 1 |
| Rubric, six dimension names and result-band thresholds | SMEs, Prerna | POC week 2 |
| Target concurrent sessions | Sponsor | Decided: 50 at once |
| Jira project (free tier) and syncs twice weekly, weekly once modules are demoable | Varsha | Now |

---

## 14. Cost estimate

### 14.1 One-time build (illustrative)

| Phase | Person-months |
|---|---|
| POC (113 person-days) | About 5 |
| MVP (about 160 person-days) | About 7.5 |
| Later (about 70 person-days) | About 3 |
| Design, QA, DevOps, security and privacy review, SME content, project management | About 16.5 |
| **Total** | **About 32** |

At a blended **$12k–$18k per person-month** (replace with actual rates): about **$0.4M–$0.6M**. The POC alone is about **$60k–$90k**. A third-party penetration test and accessibility audit add **$25k–$60k**.

### 14.2 Monthly run cost: base scenario (600 screenings per month)

| Item | Monthly estimate | Notes |
|---|---|---|
| Containers (API, interview engine, workers) | $350–$500 | Real-time voice pipeline and concurrency |
| PostgreSQL (RDS Multi-AZ) | $300–$400 | |
| Redis | $50–$70 | Timers, rate limits |
| S3 and CDN (recordings, clips, audio) | $40–$80 | About 135 GB of new media per month (60-minute sessions at about 500 kbps), 60-day retention |
| Networking, WAF, load balancer, NAT | $150–$250 | |
| Code sandbox (Judge0, from MVP) | $150–$250 | Every session includes coding |
| LLM (follow-ups, scoring, SME drafts) | $120–$280 | About $0.20–$0.45 per session, assuming roughly $3 per million input tokens and $15 per million output tokens (verify) |
| Speech to text | $100–$300 | About 20 minutes of candidate speech per session at about $0.005–$0.024 per minute depending on provider (verify) |
| Text to speech | $35–$150 | About 3,500 characters per session. Polly neural about $16 per million characters (verify). Premium voices cost more. |
| Document parsing and embeddings | $10–$25 | |
| Face services (optional) | $5–$20 | |
| Email and reminders | $5–$15 | |
| Monitoring and logging | $120–$200 | |
| Secrets, KMS, backups | $40–$70 | |
| Identity | $0–$50 | |
| **Total** | **about $1,475–$2,660** | **About $2.50–$4.50 per screening** |

### 14.3 Monthly run cost: growth scenario (3,000 screenings per month)

| Item | Monthly estimate |
|---|---|
| Compute and containers | $900–$1,400 |
| Database | $600–$900 |
| Storage and CDN | $200–$400 |
| Networking and security | $300–$500 |
| Code sandbox | $400–$800 |
| LLM | $600–$1,400 |
| Speech to text and text to speech | $675–$2,250 |
| Monitoring, email, other | $500–$700 |
| **Total** | **about $4,200–$8,350** (about $1.40–$2.80 per screening) |

The target is 50 concurrent sessions (decided). It drives compute, sandbox and speech-streaming capacity.

### 14.4 Ongoing people cost

| Item | Annual estimate |
|---|---|
| Maintenance, bug fixes, model and prompt updates (about 3 engineers part time) | 20–25% of build cost, about $110k–$200k |
| Question bank refresh and calibration | $30k–$60k |
| Integrity reviewers | Depends on flagged volume. At 600 screenings per month, with about 15–20% reviewed at about 10 minutes each, about 15–20 reviewer-hours per month |
| Annual penetration test and bias audit | $30k–$70k |

### 14.5 Build versus buy

Commercial assessment and proctoring products exist (for example HackerRank, Codility, Mettl, Talview, Honorlock, Proctorio, Sherlock, and ID-verification vendors). Pricing varies and is usually quote-based. As a **planning range only**, proctored assessments commonly cost **$5–$30 per candidate session**, which at 600 sessions per month is roughly **$3k–$18k per month ($36k–$216k per year)**.

| Factor | Build in-house | Buy a vendor |
|---|---|---|
| Time to first use | POC in about 4 weeks, MVP about 3–4 months after | Weeks |
| Upfront cost | $0.4M–$0.6M | Low |
| Yearly cost at 600 sessions per month | About $18k–$32k cloud and AI services, plus $90k–$150k maintenance and content | About $36k–$216k |
| Control over scoring, JD-based content, branding and data | High | Limited |
| AI voice interviewer, rubric scoring and recruiter reporting tailored to the client's roles | Native | Usually limited, must integrate |
| Proctoring accuracy risk | We own tuning and risk | Vendor has tuned models, but opaque |
| Differentiation versus competitors | High | Low (competitors can buy the same tool) |

**Recommendation:** Build the AI interview engine, rubric-based scoring and scorecard in-house (this is the differentiator). Build proctoring on the open-source stack above, **and** in Phase 0 request quotes from two proctoring vendors as a fallback or interim option. Use the pilot accuracy metrics (Section 2.4) to make the final call. Because the proctoring module sits behind a clean event interface (Section 15), a vendor SDK can replace it without changing the rest of the system.

---

## 15. Appendix

### 15.1 Proctoring event schema

```json
{
  "session_id": "uuid",
  "event_id": "uuid",
  "type": "TAB_SWITCH | LOOKING_AWAY | MULTI_FACE | NO_FACE | SECOND_DISPLAY | CAMERA_LOST | CONNECTION_LOST | PASTE | KEYSTROKE_ANOMALY | SESSION_ENDED_AT_LIMIT",
  "t_start_ms": 183420,
  "duration_ms": 3100,
  "confidence": 0.87,
  "evidence": { "snapshot_key": "s3://...", "clip_key": "s3://...", "clip_range_ms": [178000, 190000] },
  "client": { "browser": "Chrome 131", "fps": 24, "model_version": "fl-2025-10" }
}
```

### 15.2 Key APIs (sketch)

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/requisitions` | Create job profile from JD |
| POST | `/v1/requisitions/{id}/resumes` | Upload resume, start scoring |
| GET | `/v1/candidates/{id}/match` | Match score with breakdown |
| POST | `/v1/invitations` | Create single-use link and slot, send invite and `.ics` |
| POST | `/v1/sessions/{id}/consent` | Store consent record |
| WS | `/v1/sessions/{id}/events` | Proctoring event stream |
| WS | `/v1/sessions/{id}/interview` | Question delivery, answer window control, audio chunks, transcripts |
| POST | `/v1/sessions/{id}/code` | Submit code, run tests |
| GET | `/v1/scorecards/{id}` | Scorecard with evidence (recruiter) |
| POST | `/v1/reviews/{session_id}` | Reviewer decision |

### 15.3 Candidate system check

Browser and version, camera and microphone permission, resolution and frame rate, lighting and face visibility, bandwidth test, whole-screen share confirmation, single-monitor check, calibration for gaze, optional ID and liveness, and a short practice question. Candidates who fail a check get guidance and can retry.

### 15.4 Open decisions for stakeholders

| # | Decision | Source | Owner |
|---|---|---|---|
| 1 | Session length: 60 minutes (feature document) or 30 minutes (meeting notes) | Conflict | Sponsor |
| 2 | Looking-away limit, and whether a recruiter can reinstate (F40, F43). Is automatic session end acceptable in all regions? | Feature list | Business, Legal |
| 3 | Block second displays at start, and Chrome and Edge only for the POC (F39) | Feature list | Business |
| 4 | How long a camera or connection pause may last (F41) | Feature list | Business |
| 5 | Who owns consent text and recording retention: ScreenKit or the client (F18, F59) | Feature list | Legal |
| 6 | What the report contains: full transcripts, video clips, or both (F42, F48), and what the client receives | Feature list, meeting | Business, client |
| 7 | Does interview mode also apply to coding questions (assumed no)? | Feature list | Product |
| 8 | Final name for the Adaptive or Question bank setting, and for the product | Both | Business |
| 9 | Target number of concurrent sessions (sets infrastructure cost) | Feature list | Sponsor |
| 10 | Meaning of "AI assisted feature" in the coding step | Candidate journey | Product |
| 11 | Mobile and PWA versus Chrome and Edge desktop only | Conflict | Business |
| 12 | Question mix (about 70% bank and 30% AI) in Adaptive mode, and who is SME for emerging roles | Meeting | Prerna, Recruiting |
| 13 | Names of the six scoring dimensions and result-band thresholds | Feature list | SMEs |
| 14 | The two missing features (F03 and F19) | Feature list | Product |
| 15 | Live observer option and optional resume–JD fit module: in scope or not | Meeting | Business |
| 16 | Data residency and approval to send candidate data to the LLM and speech services | Both | Legal, Security |
| 17 | Build, buy or hybrid for proctoring and voice (decide after the POC) | Architecture | Sponsors |

### 15.5 Feature traceability

| Module (feature list) | Features | Main components | Key technology |
|---|---|---|---|
| Access and invites | F01–F05 | Identity, roles and invites service | Cognito or Entra ID, signed single-use links, SES |
| Role setup | F06–F10 | Roles and invites service, admin console | FastAPI, PostgreSQL |
| Question engine | F11–F16 | Interview engine, question bank | Claude, `pgvector` |
| Candidate onboarding | F17–F21 | Candidate interview app | React, Web APIs |
| Voice interview | F22–F28 | Interview engine, speech services | Polly, Transcribe, Silero VAD |
| Coding | F29–F34 | Interview engine, sandbox | Monaco, Judge0 |
| Monitoring and integrity | F35–F44 | Integrity SDK, ingest, review UI | MediaPipe, MediaRecorder, S3 |
| Scoring and scorecard | F45–F51 | Scoring service, recruiter console | Claude, WeasyPrint |
| SME review | F52–F56 | Admin and SME console | Next.js |
| Admin and settings | F57–F61 | Admin console, audit log | PostgreSQL, row-level security |
| Reporting and integration | F62 | Reporting | Later |

Cross-cutting needs from the feature list: WCAG 2.2 AA accessibility, data protection (consent, retention, access control), recording storage and reliability at the target concurrency (to be set).
