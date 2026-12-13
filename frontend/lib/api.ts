import { friendlyDetail, NETWORK_ERROR } from "./errors";

// The product name is still an open decision, so it lives in one place.
export const PRODUCT_NAME = process.env.NEXT_PUBLIC_PRODUCT_NAME ?? "Candidate screening";
// The browser only talks to this web app. Calls go to /api/*, which the web server forwards to the Python backend
// (see next.config.js). The demo sandbox lives under /demo in the web app and under /api/demo in the API.
const API_ROOT = process.env.NEXT_PUBLIC_API_URL ?? "/api";

export const isDemoPath = (path: string) => path === "/demo" || path.startsWith("/demo/");

/** The API address for the page we are on: the real one, or the sandbox when the page is under /demo. */
export function apiBase(): string {
  const demo = typeof window !== "undefined" && isDemoPath(window.location.pathname);
  return demo ? `${API_ROOT}/demo` : API_ROOT;
}

// Recordings are played by the browser with the staff member's sign-in cookie, so the URL carries no secret.
export const videoUrl = (sessionId: string, part = 0) => `${apiBase()}/sessions/${sessionId}/video${part ? `?part=${part}` : ""}`;
export const audioUrl = (sessionId: string, turn: number) => `${apiBase()}/sessions/${sessionId}/interview/audio/${turn}`;

export class ApiError extends Error {
  constructor(public status: number, public detail: unknown) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  /** The short machine reason from the server, such as invalid_credentials. */
  get reason(): string | undefined {
    const d = this.detail as { reason?: string } | string;
    return typeof d === "object" && d !== null ? d.reason : undefined;
  }
  get message_text(): string | undefined {
    const d = this.detail as { message?: string } | string;
    return typeof d === "object" && d !== null ? d.message : undefined;
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}`, {
      ...init,
      credentials: "same-origin",
      // This header is what stops another website from making changes with a staff member's cookie.
      headers: { "Content-Type": "application/json", "X-Requested-With": "screenkit", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, NETWORK_ERROR);  // the server or the connection is down: a sentence, not the browser's "Failed to fetch"
  }
  const body = await res.json().catch(() => ({}));
  if (res.status === 401 && typeof window !== "undefined" && !isDemoPath(window.location.pathname)) {
    window.dispatchEvent(new Event("screenkit:unauthorized"));
  }
  if (res.status === 409 && typeof window !== "undefined" && (body as { detail?: { reason?: string } }).detail?.reason === "session_ended") {
    window.dispatchEvent(new Event("screenkit:session-ended"));  // the candidate's page shows "This session has ended" wherever it was
  }
  if (!res.ok) throw new ApiError(res.status, friendlyDetail(res.status, (body as { detail?: unknown }).detail));
  return body as T;
}

export type StaffRole = "admin" | "recruiter" | "sme";
export type StaffUser = {
  id: string; email: string; name: string; role: StaffRole; must_change_password: boolean;
  mfa_enabled: boolean; active: boolean; created_at: number; last_login_at: number | null;
};
export type Me = { user: StaffUser; demo: boolean; mfa_setup_required: boolean };
export type AuditEntry = { id: number; ts: number; actor: string; action: string; target: string | null; detail: Record<string, unknown> };

export type RoundInfo = { id: "mcq" | "scenario" | "coding"; title: string; count: number; minutes: number; pick?: number; mcq?: number; theory?: number; choose_language?: boolean; adaptive?: boolean };

export type Session = {
  rounds: RoundInfo[];
  total_minutes: number;
  session_id: string;
  camera_required: boolean;
  role_title: string;
  candidate_name: string;
  answer_window_seconds: number;
  warning_seconds: number;
  question_count: number;
  extra_time_pct: number;
  face_match?: boolean; // same-person check switched on (FACE_MATCH_ENABLED): ask for consent and a reference photo
  face_check_seconds?: number; // how often a camera frame is compared (FACE_CHECK_SECONDS, default 30)
  tab_away_seconds?: number; // staying away from the test window this long ends the test (Admin setting)
  looking_away_min_seconds?: number; // the shortest look away the camera check reports (Admin setting)
};

export type IntegrityOutcome = {
  type: string;
  counted: boolean;
  count: number;
  limit: number;
  ended: boolean;
  message: string;
};

export type Turn = { index: number; text: string };

export type WindowInfo = {
  state: string;
  remaining: number;
  duration: number;
  deadline: number; // server epoch seconds
  server_time: number; // server epoch seconds when this was computed
  accepts_audio: boolean;
};

export type InterviewState = {
  phase: "not_started" | "asking" | "answering" | "awaiting_answer" | "preparing" | "done";
  turn: Turn | null;
  question_number: number;
  total_questions: number;
  window: WindowInfo | null;
  events: string[];
  session_ended: boolean;
  voice?: boolean;  // the server reads questions with Amazon Polly (the browser voice is the fallback)
  voice_pipeline?: "open" | "browser";  // open: Kokoro voice + Whisper listening on the server
};

export type McqQuestion = { id: string; type: "mcq" | "theory"; text: string; multi: boolean; skill: string; options: string[]; selected: number[]; answer_text: string };

export type McqState = {
  started: boolean;
  submitted: boolean;
  session_ended: boolean;
  total: number;
  answered: number;
  mcq_total: number;
  theory_total: number;
  events: string[];
  window: { state: string; remaining: number; duration: number; deadline: number; server_time: number; warning_seconds: number };
  questions?: McqQuestion[]; // present while the round is running; the correct answers are never sent
};

/** A function task shows calls and results (args). An input and output task shows what goes in (input) and what must be printed. */
export type CodingTest = { args?: unknown[]; input?: string; expected: unknown };

export const LANGUAGE_OPTIONS: { id: string; label: string; file: string }[] = [
  { id: "javascript", label: "JavaScript", file: "main.js" }, { id: "typescript", label: "TypeScript", file: "main.ts" },
  { id: "python", label: "Python", file: "main.py" }, { id: "java", label: "Java", file: "Main.java" },
  { id: "csharp", label: "C#", file: "Main.cs" }, { id: "cpp", label: "C++", file: "main.cpp" }, { id: "go", label: "Go", file: "main.go" },
];

export type CodingTaskState = {
  id: string;
  title: string;
  prompt: string;
  function_name: string;
  language: string;
  language_label: string;
  mode: "function" | "stdio";
  visible_tests: CodingTest[];
  hidden_test_count: number;
  saved_code: string;
  edited: boolean;
  final: boolean;
  submission?: { visible_passed: number; visible_total: number };
};

export type CodingRoundState = {
  kind: "round";
  pick: number;
  languages: { id: string; label: string }[]; // more than one means the candidate chooses the language on each question
  tasks: CodingTaskState[];
  final: string[];
  window: { state: string; remaining: number; duration: number; deadline: number; server_time: number; warning_seconds: number };
  events: string[];
  submitted: boolean;
  auto_submitted: boolean;
  session_ended: boolean;
};

export type CodingState = {
  task: {
    id: string;
    title: string;
    prompt: string;
    function_name: string;
    visible_tests: CodingTest[];
    hidden_test_count: number;
  };
  saved_code: string;
  window: { state: string; remaining: number; duration: number; deadline: number; server_time: number; warning_seconds: number };
  events: string[];
  submitted: boolean;
  session_ended: boolean;
  // Visible results only. Hidden test details never reach the candidate.
  submission?: { auto_submitted: boolean; visible_passed: number; visible_total: number };
};

export type RunResult = { index: number; passed: boolean; actual: string | null; error: string | null };

export type InputEventOut = { t: number; kind: "type" | "paste" | "delete" | "other"; chars: number };

// ---- Staff dashboards -------------------------------------------------------------------------
export type Status = "invited" | "opened" | "mcq" | "interview" | "coding" | "completed" | "incomplete" | "ended" | "no_show";
// opened: the link was opened, no round started. incomplete: left without finishing. no_show: invited, but nobody opened the link before it stopped working.

export type CandidateRow = {
  invitation_id: string;
  session_id: string | null;
  name: string;
  email: string;
  role_id: string;
  role_title: string;
  slot_start: number;
  open_link?: boolean;
  invite_sent_at: number | null;  // when the invitation email was sent (null: not emailed)
  link_closes_at: number;
  interview_mode?: string;
  status: Status;
  interview: { answered: number; total: number } | null;
  mcq?: { submitted: boolean; answered: number; total: number; correct: number | null; mcq_total: number; theory_total: number } | null;
  coding: {
    submitted: boolean;
    task: string;
    visible_passed: number | null;
    visible_total: number;
    hidden_passed: number | null;
    hidden_total: number;
  } | null;
  integrity: { warnings: number; ended: boolean; typing_flags: number };
  score: { total: number; band: string; band_note?: string; needs_review: boolean; is_placeholder: boolean } | null;
  decision: DecisionKind | null;
};

export type Dashboard = {
  stats: { roles: number; candidates: number; completed: number; in_progress: number; flagged: number; ended: number };
  status_breakdown: { status: Status; count: number }[];
  roles: { id: string; title: string; skills: string[]; question_count: number; candidates: number; completed: number }[];
  candidates: CandidateRow[];
};

export type TurnDetail = {
  index: number;
  text: string;
  adaptive: { difficulty: number; assessment: string; move: string; reason: string } | null;  // adaptive mode: why the AI chose this question
  transcript: string | null;
  source: string | null;
  no_response: boolean;
  window_close_reason: string | null;
  words: number;
  has_audio: boolean;
};

export type IntegrityEventDetail = { type: string; t: number; duration: number; counted: boolean; clip: [number, number] };

export type CodingTaskDetail = {
  task: { id: string; title: string; prompt: string; language?: string; language_label?: string };
  code: string;
  submitted: boolean;
  auto_submitted: boolean;
  final: boolean;
  visible: { index: number; passed: boolean; actual: string | null; error: string | null }[];
  hidden: boolean[];
  typing: { paste_count: number; pasted_chars: number; typed_chars: number; flags: { type: string; t: number; chars?: number; chars_per_second?: number }[] };
};

/** What the welcome page shows and what the server saved when the candidate agreed. */
export type ConsentInfo = { version: string; text: string; final: boolean; privacy_url: string; accepted: ConsentRecord | null };
export type ConsentRecord = { version: string; final: boolean; text: string; text_sha256: string; accepted_at: number; kept_days?: number | null };

export type SessionDetail = {
  session_id: string;
  setup: { camera: boolean; face_detected: boolean; mic: boolean; lighting: string; calibrated: boolean; note: string; t: number } | null;
  consent?: ConsentRecord | null;
  identity?: { model: string | null; reference_at: number | null; checks: number; no_face: number; mismatches: number;
    last_score: number | null; lowest_score: number | null; reference_replaced?: number; consent_version?: string; withdrawn_at?: number | null;
    id_photo: { same_person: boolean | null; score: number | null; reason: string } | null;
    second_voice?: { checks: number; turns: { turn: number; speakers: number; talk_seconds?: number[] | null }[]; skipped?: number; errors?: number } } | null;
  video: { available: boolean; bytes: number; chunks: number; start_offset: number;
    parts: { n: number; start: number; bytes: number; available: boolean }[] };  // a page refresh during the test starts a new recording part
  candidate: { name: string; email: string; extra_time_pct: number; skills?: string[] };
  role: { id: string; title: string; skills: string[]; mode: string; question_count: number };
  status: Status;
  interview: { turns: TurnDetail[]; answered: number; total_questions: number };
  mcq?: {
    submitted: boolean;
    total: number;
    mcq_total: number;
    theory_total: number;
    answered: number;
    correct: number | null;
    auto_submitted: boolean;
    by_skill: Record<string, { correct: number; total: number }>;
    questions: { id: string; type: "mcq" | "theory"; text: string; skill: string; level: number; options: string[]; correct: string[]; chosen: string[]; is_correct: boolean | null; answer_text: string; rubric: string[] }[];
  } | null;
  coding: (CodingTaskDetail & { kind: "round"; pick?: number; tasks: CodingTaskDetail[] }) | null;
  integrity: {
    events: IntegrityEventDetail[];
    counts: Record<string, number>;
    limits: { looking_away: number; tab_switch: number };
    tab_away_seconds: number;
    ended: boolean;
    ended_by: string | null;
    reinstatements: { reviewer: string; note: string; t: number; reason_ended: string | null }[];
    reinstate_allowed: boolean;
  };
};

// ---- Scorecard --------------------------------------------------------------------------------
export type DecisionKind = "advance" | "hold" | "decline";
export type Decision = { decision: DecisionKind; reviewer: string; note: string; t: number };

export type ScoreItem = {
  kind: "interview" | "coding" | "mcq" | "theory";
  question_id: string;
  text: string;
  skill: string;
  dimension: string;
  rubric: string[];
  answer: string;
  model_rating: number | null;
  max_rating?: number; // 10 now; scorecards saved on the older scale say 4 or nothing
  rating: number | null;
  rationale: string;
  evidence: { quote: string; start: number; end: number }[];
  rejected_evidence: number;
  needs_review: boolean;
  unscored: boolean;
  weight: number;
  override: { question_id: string; rating: number; reviewer: string; note: string; t: number; model_rating: number | null } | null;
};

export type Scorecard = {
  scored: boolean;
  scorer: { name: string; version: string; is_placeholder: boolean };
  decisions: Decision[];
  items?: ScoreItem[];
  total?: number;
  band?: string;
  band_note?: string;  // what the band means for the candidate, for example "Cannot be shared with the client"
  dimension_scores?: Record<string, number>;
  dimension_max?: number;
  coverage?: number;
  dimensions?: string[];
  needs_review?: boolean;
  interview_answered?: number;
  interview_total?: number;
};

export type Client = { id: string; name: string; email: string; status: "active" | "inactive"; requirements: number; created_at: number };

export type ClientRound = { id: string; name: string; position: number; active: boolean };
export type JourneyState = "" | "scheduled" | "cleared" | "selected" | "rejected" | "withdrew" | "backed_out" | "another_selected" | "skipped";
export type ClientStatusId = "selected" | "rejected" | "withdrawn" | "backed_out" | "another_selected" | "other";
export type ClientTile = { status: ClientStatusId; label: string; count: number; percent: number; rounds: Record<string, number> };
export type JourneyRow = {
  invitation_id: string; session_id: string | null; name: string; email: string; role_id: string; role_title: string; client_req_number: string;
  score: { total: number; band: string; band_note?: string } | null; submitted_at: number; updated_at: number;
  journey: Record<string, { state: JourneyState; when_at: number | null }>;
  client_status: ClientStatusId; client_status_round: string | null;
};
export type ClientOverview = {
  client: { id: string; name: string; email: string; status: "active" | "inactive" };
  rounds: ClientRound[];
  stats: { open_requirements: number; total_requirements: number; test_links_sent: number; attended: number; opened_not_finished: number; selections: number };
  tiles: ClientTile[];
  candidates: JourneyRow[];
  requirements: { id: string; title: string; client_req_number: string; req_no: string; status: "open" | "closed"; candidates: number }[];
};
export type CandidateRecord = { id: string; first_name: string; last_name: string; name: string; email: string; phone: string; skills: string[]; resume: { name: string } | null;
  /** Only in search results for a requirement: this person is already on it, and where they stand. */
  on_requirement?: boolean; requirement_status?: string; requirement_status_label?: string; invited_at?: number; test_at?: number | null; open_link?: boolean };
export const resumeUrl = (candidateId: string) => `${apiBase()}/candidates/${candidateId}/resume`;
export type CandidateEntry = CandidateRecord & { clients: string[]; roles: { title: string; client: string }[]; status: string; status_label: string;
  test_at: number | null; interview_at: number | null; session_id: string | null; invited_at: number;
};
