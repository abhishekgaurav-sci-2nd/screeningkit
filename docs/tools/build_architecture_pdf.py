"""Builds docs/candidate-screening-production-architecture.pdf (python3 docs/tools/build_architecture_pdf.py)."""
import os
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "candidate-screening-production-architecture.pdf")
BLUE, DARK, GREY, LIGHT = colors.HexColor("#00A7CE"), colors.HexColor("#14333f"), colors.HexColor("#5b7380"), colors.HexColor("#eef7fa")
GREEN, AMBER, RED = colors.HexColor("#1e8e5a"), colors.HexColor("#c77a00"), colors.HexColor("#b3392f")

ss = getSampleStyleSheet()
body = ParagraphStyle("body", parent=ss["Normal"], fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=DARK, spaceAfter=5)
small = ParagraphStyle("small", parent=body, fontSize=8.3, leading=11, spaceAfter=0)
cell = ParagraphStyle("cell", parent=body, fontSize=8.4, leading=11, spaceAfter=0)
cellb = ParagraphStyle("cellb", parent=cell, fontName="Helvetica-Bold")
head = ParagraphStyle("head", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)
h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=DARK, spaceBefore=12, spaceAfter=6)
h2 = ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=BLUE, spaceBefore=8, spaceAfter=3)
title = ParagraphStyle("title", parent=body, fontName="Helvetica-Bold", fontSize=26, leading=31, textColor=DARK, spaceAfter=4)
sub = ParagraphStyle("sub", parent=body, fontSize=12, leading=16, textColor=GREY)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=2, spaceAfter=2.5)


def P(t, st=body): return Paragraph(t, st)
def B(items): return [Paragraph(i, bullet, bulletText="•") for i in items]
def status(s):
    c = {"Built": GREEN, "Partly built": AMBER, "Planned": RED}.get(s.split(" (")[0], GREY)
    return Paragraph('<font color="%s"><b>%s</b></font>' % (c.hexval().replace("0x", "#"), s), cell)


def table(rows, widths, header=True, status_col=None):
    data = []
    for r, row in enumerate(rows):
        out = []
        for c, v in enumerate(row):
            if r == 0 and header: out.append(Paragraph(v, head))
            elif status_col is not None and c == status_col: out.append(status(v))
            else: out.append(Paragraph(v, cellb if c == 0 else cell))
        data.append(out)
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d8de")),
             ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
             ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), DARK)] + [("BACKGROUND", (0, i), (-1, i), LIGHT) for i in range(2, len(rows), 2)]
    t.setStyle(TableStyle(style))
    return t


def box(d, x, y, w, h, label, fill, lines=(), txt=colors.white, size=8.6):
    d.add(Rect(x, y, w, h, rx=4, ry=4, fillColor=fill, strokeColor=colors.white, strokeWidth=0.8))
    d.add(String(x + w / 2, y + h - 11, label, textAnchor="middle", fontName="Helvetica-Bold", fontSize=size, fillColor=txt))
    for i, l in enumerate(lines):
        d.add(String(x + w / 2, y + h - 22 - i * 9.5, l, textAnchor="middle", fontName="Helvetica", fontSize=7.2, fillColor=txt))


def arrow(d, x1, y1, x2, y2, col=GREY):
    d.add(Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=1.2))
    import math
    a = math.atan2(y2 - y1, x2 - x1)
    d.add(Polygon([x2, y2, x2 - 6 * math.cos(a - 0.4), y2 - 6 * math.sin(a - 0.4), x2 - 6 * math.cos(a + 0.4), y2 - 6 * math.sin(a + 0.4)], fillColor=col, strokeColor=col))


def diagram():
    W, H = 490, 318
    d = Drawing(W, H)
    d.add(Rect(0, 0, W, H, fillColor=colors.HexColor("#f7fbfc"), strokeColor=colors.HexColor("#c9d8de"), rx=6, ry=6))
    # entry path
    box(d, 12, 276, 290, 30, "Candidate and staff browsers", GREY, ["Chrome or Edge, HTTPS only"])
    box(d, 12, 226, 290, 30, "CloudFront + WAF, then load balancer", colors.HexColor("#3a7d92"), ["TLS ends here; the only public entry point"])
    arrow(d, 157, 276, 157, 256)
    # private compute zone
    d.add(Rect(12, 74, 290, 130, fillColor=colors.HexColor("#e3f2f6"), strokeColor=BLUE, strokeDashArray=[3, 2], rx=5, ry=5))
    d.add(String(20, 192, "Private subnets (ECS Fargate)", fontName="Helvetica-Bold", fontSize=7.6, fillColor=BLUE))
    box(d, 22, 86, 128, 90, "Web app", BLUE, ["Next.js 14", "staff and candidate", "screens; forwards", "/api to the API"])
    box(d, 164, 86, 128, 90, "API", DARK, ["FastAPI (Python)", "stateless, scales out", "auth, interview, coding,", "integrity, scoring"])
    arrow(d, 150, 131, 164, 131)
    arrow(d, 157, 226, 157, 204)
    # data and sandbox column
    box(d, 332, 226, 146, 80, "PostgreSQL 16", GREEN, ["Aurora or RDS, Multi-AZ", "records, audit log", "point-in-time recovery"])
    box(d, 332, 146, 146, 70, "Amazon S3", colors.HexColor("#c0712f"), ["recordings (audio, video)", "private, KMS encrypted", "60-day lifecycle rule"])
    box(d, 332, 74, 146, 62, "Code sandbox", RED, ["Piston, isolated host", "no network, hard limits"])
    arrow(d, 292, 150, 332, 262, GREEN)
    arrow(d, 292, 135, 332, 181, colors.HexColor("#c0712f"))
    arrow(d, 292, 118, 332, 105, RED)
    # AWS service band
    d.add(String(12, 58, "AWS services called by the API", fontName="Helvetica-Bold", fontSize=7.6, fillColor=GREY))
    labels = [("Bedrock", "Claude: scoring,", "follow-ups"), ("Polly, Transcribe", "AI voice,", "transcripts"), ("SES", "invitations,", "reminders"),
              ("Secrets Manager, KMS", "keys, passwords", ""), ("CloudWatch", "logs, metrics,", "alarms")]
    for i, (t, l1, l2) in enumerate(labels):
        box(d, 12 + i * 93, 6, 88, 44, t, colors.HexColor("#4a6572"), [l1, l2], size=7.4)
    arrow(d, 157, 74, 157, 52)
    return d


def on_page(c, doc):
    c.saveState()
    c.setFillColor(BLUE); c.rect(0, A4[1] - 8 * mm, A4[0], 8 * mm, stroke=0, fill=1)
    c.setFont("Helvetica", 7.5); c.setFillColor(GREY)
    c.drawString(18 * mm, 10 * mm, "Candidate screening: production architecture")
    c.drawRightString(A4[0] - 18 * mm, 10 * mm, "Page %d" % doc.page)
    c.restoreState()


def build():
    doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
                          title="Candidate screening: production architecture", author="Candidate screening team")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=on_page)])
    s = []
    s += [Spacer(1, 30 * mm), P("Candidate screening", title), P("Production architecture", ParagraphStyle("t2", parent=title, fontSize=20, leading=24, textColor=BLUE)),
          Spacer(1, 4 * mm), P("An AI-led candidate screening platform: a spoken interview, a coding exercise, integrity monitoring and a human-reviewed scorecard.", sub),
          Spacer(1, 10 * mm)]
    s.append(table([["Item", "Detail"],
                    ["Purpose", "Target architecture for a production deployment, with PostgreSQL for records and Amazon S3 for recordings"],
                    ["Audience", "Engineering, security and product leadership"],
                    ["Basis", "The working proof of concept, hardened for production (accounts, PostgreSQL, audit log, retention, sandbox). Items not yet built are marked."],
                    ["Status key", '<font color="#1e8e5a"><b>Built</b></font> tested in the repository  |  <font color="#c77a00"><b>Partly built</b></font> interface or code exists, not proven  |  <font color="#b3392f"><b>Planned</b></font> design only']],
                   [32, 138]))
    s += [Spacer(1, 8 * mm), P("Contents", h2)]
    s += B(["1. Summary and design principles", "2. Architecture at a glance", "3. Components and status", "4. Data architecture: PostgreSQL and S3",
            "5. Key flows", "6. Security and privacy", "7. Code sandbox and integrity monitoring", "8. AI services",
            "9. Deployment, environments and scaling", "10. Resilience, backup and monitoring", "11. Readiness gaps and decisions needed"])
    s.append(PageBreak())

    s += [P("1. Summary and design principles", h1),
          P("Candidate screening runs a 60-minute screening with no live interviewer. An AI asks spoken questions, the candidate answers in timed windows, writes code in a built-in editor, and is monitored for integrity signals. The system produces a scorecard with evidence. <b>A person always reviews and decides; the AI never makes the decision.</b>")]
    s.append(table([["Principle", "What it means in the design"],
                    ["Human decides", "Scores and integrity flags are evidence for a reviewer. Looking away and similar signals never reject anyone automatically."],
                    ["Server owns the clock and the truth", "Timers, question order, test answers and results live on the server. The browser only presents and records."],
                    ["One database of record", "PostgreSQL holds all records. Recordings are objects in S3, referenced from the database."],
                    ["Isolate untrusted code", "Candidates' code runs only in a separate sandbox with no network, never inside the API."],
                    ["Least data, shortest time", "Recordings and records have retention limits and per-candidate deletion. The audit log holds staff identities, not candidate details."],
                    ["Same code everywhere", "Behaviour changes through environment settings only. Production refuses unsafe settings at startup."]], [48, 122]))

    s += [P("2. Architecture at a glance", h1), diagram(), Spacer(1, 3 * mm),
          P("Only the load balancer is public. The web app, API, database and sandbox sit in private subnets. The API reaches S3 and the AWS services through VPC endpoints. The sandbox accepts requests only from the API and cannot reach the internet or the database.")]
    s.append(PageBreak())

    s += [P("3. Components and status", h1)]
    s.append(table([["Layer", "Technology", "Role", "Status"],
                    ["Web app", "Next.js 14, React, Tailwind", "Staff dashboards, scorecard, admin, candidate experience. Security headers and a strict content policy.", "Built"],
                    ["API", "FastAPI (Python 3.12), Pydantic", "Stateless service: auth, invitations, interview, coding, integrity, scoring, retention, audit.", "Built"],
                    ["Database", "PostgreSQL 16 (Aurora or RDS, Multi-AZ), SQLAlchemy, Alembic", "All records. Versioned migrations; the app refuses to start on an unmigrated database.", "Built (tested on PostgreSQL 16)"],
                    ["Recordings", "Amazon S3, KMS", "Audio answers and session video. Signed URLs for playback; lifecycle expiry.", "Partly built (storage interface exists; local folder only)"],
                    ["Code sandbox", "Piston container", "Runs candidates' code with no network and hard limits.", "Built (attack-tested)"],
                    ["AI scoring and follow-ups", "Claude on Amazon Bedrock", "Rates answers against a rubric with cited evidence; asks follow-ups.", "Partly built (scorer written, untested)"],
                    ["Voice", "Amazon Polly, Transcribe streaming", "AI voice and live transcripts, replacing browser speech.", "Planned (browser speech today)"],
                    ["Face and gaze checks", "MediaPipe in the browser, self-hosted", "Face count and looking-away events; video is not analysed on the server.", "Partly built (not tested with a real camera)"],
                    ["Staff sign-in", "Argon2id passwords, TOTP, server-side sessions", "Roles admin, recruiter, SME. Lockout, idle timeout, audit log.", "Built (SSO planned)"],
                    ["Email", "Amazon SES", "Invitations, reminders, password resets.", "Planned"],
                    ["Delivery", "Docker, Compose, GitHub Actions", "Images, CI on every push, migrations on deploy.", "Partly built (images not yet built)"]],
                   [26, 42, 70, 32], status_col=3))

    s += [P("4. Data architecture", h1), P("PostgreSQL", h2)]
    s.append(table([["Table", "Holds"],
                    ["roles", "Job roles, skills, and per-role overrides of platform settings"],
                    ["invitations", "Single-use personal links (token hash, candidate, slot, used flag)"],
                    ["sessions", "One row per screening. State stored as a versioned JSON document: interview turns, integrity events, coding, scorecard, decisions."],
                    ["users, auth_sessions", "Staff accounts (Argon2id hash, encrypted authenticator secret) and server-side sign-ins (token hash)"],
                    ["audit", "Who did what and when (staff email, action, session id). No candidate personal data."]], [40, 130]))
    s += [Spacer(1, 2 * mm)] + B([
        "<b>Concurrency:</b> each request runs in one transaction and takes a row lock (<font face='Courier'>SELECT ... FOR UPDATE</font>) on the session it changes, so two requests cannot overwrite each other.",
        "<b>Versioning:</b> session documents carry a version number; a change of shape adds an explicit migration step, so old rows stay readable.",
        "<b>Migrations:</b> Alembic, applied by a one-shot job at deploy; checked in CI that migrations match the models.",
        "<b>Sizing (planning):</b> a 60-minute session is a few hundred KB of JSON; thousands of sessions per month fit a small instance. Start with db.t4g.medium Multi-AZ and scale up on load."])
    s += [P("Amazon S3", h2)]
    s.append(table([["Setting", "Design"],
                    ["Bucket layout", "<font face='Courier'>media/{session_id}/audio/{turn}.webm</font> and <font face='Courier'>media/{session_id}/video.webm</font>; the database stores only the key"],
                    ["Access", "Private bucket, block public access, access only from the API role. Playback by short-lived signed URL, only for signed-in staff."],
                    ["Upload", "Candidate browser sends chunks to the API, which writes them (ordered, retry-safe) and assembles the object. Later option: direct signed uploads."],
                    ["Encryption", "KMS keys, TLS in transit"],
                    ["Retention", "Lifecycle rule expires objects after the media period (60 days, placeholder pending Legal); deleting a candidate also removes their objects"],
                    ["Size (planning)", "About 180 MB of video per hour at 400 kbps, plus audio. 1,000 sessions a month is roughly 200 GB before expiry."]], [32, 138]))
    s.append(PageBreak())

    s += [P("5. Key flows", h1), P("Candidate screening", h2)]
    s.append(table([["Step", "What happens"],
                    ["1. Invite", "Recruiter creates a role and invites a candidate. The API stores a hashed single-use token and returns the personal link and a calendar file. Planned: SES sends it."],
                    ["2. Consent and setup", "Candidate opens the link, accepts consent, checks camera, microphone and lighting, and looks at the screen for 3 seconds to calibrate."],
                    ["3. Knowledge questions", "8 questions in 16 minutes on one shared timer: 5 multiple choice and 3 short typed theory answers, chosen from the candidate's own skills (from the resume) or the role's. The candidate can move between questions and change answers until submitting. The server grades multiple choice and never sends correct answers to the browser; theory answers are rated against a rubric and reviewed by a person."],
                    ["4. Scenario questions", "2 questions at 7 minutes each. The AI reads each aloud with captions, a 5-second countdown follows, and the candidate answers by voice inside a server-timed window that opens by itself; audio and transcript are saved once per answer. The microphone stays on throughout; only the answer window is recorded."],
                    ["5. Coding", "3 questions on one 30-minute timer. The candidate moves freely between them and marks 2 as final; only those are graded in the sandbox and scored. Run-example tests are rate-limited. Paste and typing patterns are logged, not blocked."],
                    ["6. Monitoring", "Throughout: tab switches, window focus loss, paste, no face, second face, looking away. The server counts, warns and can end the session; a person reviews and can reinstate."],
                    ["7. Scorecard", "Rubric ratings with verified evidence quotes, integrity summary and a recommendation. A reviewer can adjust ratings and records the decision."]], [32, 138]))
    s += [P("Staff review", h2)] + B([
        "Recruiter or admin signs in (password, optional authenticator code), opens the dashboard, reads the scorecard with audio and video, adjusts ratings if needed, and records a decision. Every action is audited.",
        "Admins manage users, reset passwords or authenticators, read the audit log, and delete a candidate's data on request."])

    s += [P("6. Security and privacy", h1)]
    s.append(table([["Area", "Controls"],
                    ["Identity", "Argon2id passwords (12+ characters, common-password check, lockout after 5 failures for 15 minutes). Optional TOTP, with a policy of none, admins or all. Roles admin, recruiter, SME. 12-hour sessions with a 2-hour idle limit. Planned: single sign-on."],
                    ["Web", "HTTPS only, secure HttpOnly cookies, CSRF header on all unsafe requests, strict content security policy that blocks third-party connections, no framing, no content sniffing, API documentation hidden in production."],
                    ["Data", "Encryption at rest (KMS) and in transit. Secrets in Secrets Manager. Authenticator secrets encrypted in the database with the application key."],
                    ["Network", "Public load balancer only. Private subnets for everything else. VPC endpoints for AWS services. Security groups allow only the paths shown in the diagram."],
                    ["Audit", "Sign-ins, user changes, decisions, overrides and deletions, by staff identity. Retained per policy."],
                    ["Privacy", "Retention limits with scheduled purge jobs (recordings 60 days, records 365 days; placeholders pending Legal), per-candidate deletion, consent shown before start, a person always reviews concerns. Camera and microphone data stay in our systems; face detection runs in the browser."],
                    ["Fairness", "Looking-away and similar signals are evidence only and never reject a candidate automatically. Reviewers see why each flag was raised."]], [24, 146]))
    s.append(PageBreak())

    s += [P("7. Code sandbox and integrity monitoring", h1), P("Code sandbox", h2)] + B([
        "<b>Languages:</b> JavaScript, TypeScript, Python, Java, C#, C++ and Go. The candidate chooses the language on each coding question, from those installed. Questions read standard input and print the answer, so the sandbox only ever receives the input, never the expected output.",
        "<b>Where:</b> a Piston container on a dedicated host, reachable only from the API. It runs in privileged mode because that is how it builds its isolation boxes, so it must not share a host with other sensitive services.",
        "<b>Limits per submission:</b> no network, own process space, 10 seconds total (1 second per test), 256 MB memory, capped processes and output.",
        "<b>Second layer:</b> the code runs in a script context with no <font face='Courier'>process</font>, <font face='Courier'>require</font> or <font face='Courier'>console</font>; arguments and answers cross as text. A closed escape path was found and fixed during testing.",
        "<b>Hidden tests</b> stay on the server and their details are never returned to the candidate.",
        "<b>Verified by tests:</b> endless loop, memory hog, process flood, outbound network, escape attempts and forged results all fail safely."])
    s += [P("Integrity monitoring", h2)]
    s.append(table([["Signal", "Source", "Treatment"],
                    ["Tab switch, window focus loss", "Browser events", "Counted against a limit; warns the candidate; a person reviews"],
                    ["Paste, large insert, typing speed", "Editor events", "Logged and shown on the scorecard; not blocked"],
                    ["No face, second face", "Camera, MediaPipe in the browser", "Logged only"],
                    ["Looking away", "Head and iris position against a calibrated baseline", "Counted after a sustained look-away (default 3 seconds); session ends at the limit (default 5) pending human review"],
                    ["Camera lost", "Browser", "Logged"]], [48, 52, 70]))
    s += [Spacer(1, 2 * mm), P("Thresholds are placeholders in code today and become administrator settings. Limits to share with stakeholders: gaze estimation is approximate and varies with lighting, glasses and camera position, which is why it never decides on its own.")]

    s += [P("8. AI services", h1)]
    s.append(table([["Service", "Use", "Control"],
                    ["Claude on Amazon Bedrock", "Rate each answer against the rubric with quoted evidence; generate follow-up questions", "Evidence quotes are checked against the transcript; output is parsed and validated; the scorecard states which scorer produced it; a human reviews"],
                    ["Amazon Polly", "Natural AI voice for questions", "Captions are always shown; voice is never the only channel"],
                    ["Amazon Transcribe (streaming)", "Live transcripts of answers", "Candidate can see and the reviewer can check the audio against the transcript"]], [42, 62, 66]))
    s += [Spacer(1, 2 * mm), P("Today the proof of concept uses browser speech (audio goes to the browser vendor) and a placeholder scorer. Moving to Polly, Transcribe and Bedrock keeps audio and text under our control; the interfaces are already in place.")]
    s.append(PageBreak())

    s += [P("9. Deployment, environments and scaling", h1)]
    s.append(table([["Topic", "Design"],
                    ["Environments", "Development (local, SQLite, local runner), staging and production (PostgreSQL, S3, Piston). The same images and settings model throughout."],
                    ["Runtime", "ECS Fargate for the web app and API, behind an application load balancer. The sandbox on a dedicated EC2 host or isolated task group. Compose files exist for single-host deployment."],
                    ["Configuration", "Environment variables; secrets from Secrets Manager. Production refuses to start with an unsafe setting (short key, no database, disabled sign-in, no sandbox)."],
                    ["Delivery", "GitHub Actions: backend tests on PostgreSQL, migrations check, frontend type check, tests and build. Images pushed to a registry; migrations run as a one-shot job before the new version starts."],
                    ["Scaling", "Web and API scale out by task count once recordings are on S3 and session locks are in the database (today a single API instance is required). The sandbox scales by adding hosts behind an internal address."],
                    ["Demo area", "A separate sandbox under /demo with its own throw-away database and fake data. It can be switched off with one setting and can never see production records."]], [32, 138]))

    s += [P("10. Resilience, backup and monitoring", h1)]
    s.append(table([["Area", "Design"],
                    ["Database", "Multi-AZ with automated backups and point-in-time recovery; restore tested on a schedule"],
                    ["Recordings", "S3 versioning and cross-region replication if the recovery target requires it"],
                    ["Failure modes", "If the sandbox is down, interviews continue and coding shows a clear error; the readiness check reports it. A failed request rolls back, so no half-saved state."],
                    ["Logging", "Structured request logs with a request id and no candidate personal data, shipped to CloudWatch"],
                    ["Alarms", "Error rate, latency, database load and connections, sandbox failures and queue time, disk and bucket growth, failed sign-ins"],
                    ["Housekeeping", "Scheduled jobs for expired sign-ins, media purge and record purge (run on a schedule; not automatic in the proof of concept)"]], [32, 138]))
    s.append(PageBreak())

    s += [P("11. Readiness gaps and decisions needed", h1), P("Before real candidates use it", h2)]
    s.append(table([["#", "Gap", "Why it matters"],
                    ["1", "S3 recording storage and a shared session lock", "Needed to run more than one API instance and to meet retention targets"],
                    ["2", "Build and run the Docker images on the target environment", "The images have not yet been built; expect small fixes"],
                    ["3", "Test camera and gaze checks with real people and devices", "Thresholds are untuned; lighting, glasses and cameras vary"],
                    ["4", "Bedrock scoring tested and tuned, with sample human comparison", "Scorer is written but unproven"],
                    ["5", "Polly and Transcribe in place of browser speech", "Keeps candidate audio under our control"],
                    ["6", "Legal sign-off on consent text, retention periods and signal use", "Current values are placeholders"],
                    ["7", "Single sign-on, SES email, monitoring alarms", "Operational readiness"],
                    ["8", "Pin the sandbox image, patch the sandbox host, review its privileged mode with security", "The sandbox is only as strong as Piston and the host kernel"]], [8, 82, 80]))
    s += [P("Features still to build", h2)] + B([
        "SME question review queue; administrator settings screen (limits, scoring areas); consent timestamp record.",
        "Resume-to-job match score (optional first module); scheduling and reminders; optional identity verification."])
    s += [P("Decisions needed from stakeholders", h2)] + B([
        "Retention periods for recordings and records, and the consent wording (Legal).",
        "Single sign-on provider and who may hold each role.",
        "Recovery targets (how long and how much data loss is acceptable), which set the replication and backup choices.",
        "Region and data-residency requirements for recordings."])
    doc.build(s)
    print(OUT)


if __name__ == "__main__":
    build()
