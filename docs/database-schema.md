# Database schema

PostgreSQL 16, migration revision **0010**. 12 tables (plus `alembic_version`, which stores the revision).

| Table | Columns | Primary key | Foreign keys | Indexes |
|---|---|---|---|---|
| `audit_log` | 6 | id | 0 | 2 |
| `auth_sessions` | 7 | id | 1 | 2 |
| `candidates` | 10 | id | 0 | 1 |
| `client_rounds` | 5 | id | 1 | 1 |
| `clients` | 5 | id | 0 | 0 |
| `coding_problems` | 11 | id | 0 | 3 |
| `invitations` | 17 | id | 2 | 6 |
| `journey_marks` | 5 | invitation_id, round_id | 2 | 0 |
| `questions` | 14 | id | 0 | 4 |
| `roles` | 13 | id | 1 | 1 |
| `sessions` | 8 | id | 2 | 3 |
| `users` | 15 | id | 0 | 1 |

## `audit_log`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | INTEGER | no | `nextval('audit_log_id_seq'::regclass)` | primary key |
| ts | DOUBLE PRECISION | no |  |  |
| actor | VARCHAR(200) | no |  |  |
| action | VARCHAR(80) | no |  |  |
| target | VARCHAR(80) | yes |  |  |
| detail | JSONB | no |  |  |

Indexes and unique rules: ix_audit_log_action (action); ix_audit_log_ts (ts)

## `auth_sessions`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(64) | no |  | primary key |
| user_id | VARCHAR(32) | no |  | -> users.id |
| created_at | DOUBLE PRECISION | no |  |  |
| expires_at | DOUBLE PRECISION | no |  |  |
| last_seen_at | DOUBLE PRECISION | no |  |  |
| ip | VARCHAR(64) | yes |  |  |
| user_agent | VARCHAR(300) | yes |  |  |

Indexes and unique rules: ix_auth_sessions_expires_at (expires_at); ix_auth_sessions_user_id (user_id)

## `candidates`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| first_name | VARCHAR(100) | no |  |  |
| last_name | VARCHAR(100) | no | `''::character varying` |  |
| email | VARCHAR(320) | no |  |  |
| phone | VARCHAR(30) | no | `''::character varying` |  |
| skills | JSONB | no | `'[]'::jsonb` |  |
| resume_name | VARCHAR(255) | yes |  |  |
| resume_key | VARCHAR(300) | yes |  |  |
| created_at | DOUBLE PRECISION | no |  |  |
| updated_at | DOUBLE PRECISION | no |  |  |

Indexes and unique rules: unique ix_candidates_email (email)

## `client_rounds`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| client_id | VARCHAR(32) | no |  | -> clients.id |
| name | VARCHAR(60) | no |  |  |
| position | INTEGER | no |  |  |
| active | BOOLEAN | no | `true` |  |

Indexes and unique rules: ix_client_rounds_client_id (client_id)

## `clients`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| name | VARCHAR(200) | no |  |  |
| email | VARCHAR(320) | no |  |  |
| status | VARCHAR(20) | no | `'active'::character varying` |  |
| created_at | DOUBLE PRECISION | no |  |  |

## `coding_problems`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(40) | no |  | primary key |
| title | VARCHAR(120) | no |  |  |
| prompt | TEXT | no |  |  |
| skill | VARCHAR(40) | no |  |  |
| level | INTEGER | no |  |  |
| visible | JSONB | no |  |  |
| hidden | JSONB | no |  |  |
| status | VARCHAR(12) | no | `'approved'::character varying` |  |
| source | VARCHAR(20) | no | `'import'::character varying` |  |
| created_at | DOUBLE PRECISION | no |  |  |
| updated_at | DOUBLE PRECISION | no |  |  |

Indexes and unique rules: ix_coding_problems_level (level); ix_coding_problems_skill (skill); ix_coding_problems_status (status)

## `invitations`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| role_id | VARCHAR(32) | no |  | -> roles.id |
| candidate_name | VARCHAR(200) | no |  |  |
| candidate_email | VARCHAR(320) | no |  |  |
| slot_start | DOUBLE PRECISION | no |  |  |
| expires_at | DOUBLE PRECISION | no |  |  |
| extra_time_pct | INTEGER | no |  |  |
| token_hash | VARCHAR(64) | no |  |  |
| used | BOOLEAN | no |  |  |
| session_id | VARCHAR(32) | yes |  |  |
| created_at | DOUBLE PRECISION | no |  |  |
| skills | JSONB | no | `'[]'::jsonb` |  |
| reminders | INTEGER | no | `0` |  |
| interview_mode | VARCHAR(10) | no | `'bank'::character varying` |  |
| invite_sent_at | DOUBLE PRECISION | yes |  |  |
| candidate_id | VARCHAR(32) | yes |  | -> candidates.id |
| open_link | BOOLEAN | no | `false` |  |

Indexes and unique rules: ix_invitations_candidate_email (candidate_email); ix_invitations_candidate_id (candidate_id); ix_invitations_role_id (role_id); ix_invitations_slot_start (slot_start); unique ix_invitations_token_hash (token_hash); unique uq_invitations_session_id (session_id); unique uq_invitations_session_id (session_id)

## `journey_marks`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| invitation_id | VARCHAR(32) | no |  | primary key; -> invitations.id |
| round_id | VARCHAR(32) | no |  | primary key; -> client_rounds.id |
| result | VARCHAR(20) | no |  |  |
| when_at | DOUBLE PRECISION | yes |  |  |
| updated_at | DOUBLE PRECISION | no |  |  |

## `questions`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(40) | no |  | primary key |
| type | VARCHAR(12) | no |  |  |
| skill | VARCHAR(40) | no |  |  |
| cluster | VARCHAR(40) | no | `''::character varying` |  |
| level | INTEGER | no |  |  |
| text | TEXT | no |  |  |
| rubric | JSONB | no |  |  |
| options | JSONB | no |  |  |
| answer | JSONB | no |  |  |
| minutes | DOUBLE PRECISION | no | `'0'::double precision` |  |
| status | VARCHAR(12) | no | `'approved'::character varying` |  |
| source | VARCHAR(20) | no | `'import'::character varying` |  |
| created_at | DOUBLE PRECISION | no |  |  |
| updated_at | DOUBLE PRECISION | no |  |  |

Indexes and unique rules: ix_questions_level (level); ix_questions_skill (skill); ix_questions_status (status); ix_questions_type (type)

## `roles`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| title | VARCHAR(200) | no |  |  |
| skills | JSONB | no |  |  |
| notes | TEXT | no |  |  |
| settings | JSONB | no |  |  |
| created_at | DOUBLE PRECISION | no |  |  |
| level | INTEGER | no | `3` |  |
| cluster | VARCHAR(40) | no | `''::character varying` |  |
| job_description | TEXT | no | `''::text` |  |
| secondary_skills | JSONB | no | `'[]'::jsonb` |  |
| client_id | VARCHAR(32) | yes |  | -> clients.id |
| status | VARCHAR(10) | no | `'open'::character varying` |  |
| client_req_number | VARCHAR(60) | no | `''::character varying` |  |

Indexes and unique rules: ix_roles_client_id (client_id)

## `sessions`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| invitation_id | VARCHAR(32) | no |  | -> invitations.id |
| role_id | VARCHAR(32) | no |  | -> roles.id |
| status | VARCHAR(20) | no |  |  |
| state | JSONB | no |  |  |
| version | INTEGER | no |  |  |
| created_at | DOUBLE PRECISION | no |  |  |
| updated_at | DOUBLE PRECISION | no |  |  |

Indexes and unique rules: ix_sessions_role_id (role_id); ix_sessions_status (status); unique sessions_invitation_id_key (invitation_id); unique sessions_invitation_id_key (invitation_id)

## `users`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| id | VARCHAR(32) | no |  | primary key |
| email | VARCHAR(320) | no |  |  |
| name | VARCHAR(200) | no |  |  |
| role | VARCHAR(20) | no |  |  |
| password_hash | VARCHAR(255) | no |  |  |
| must_change_password | BOOLEAN | no |  |  |
| active | BOOLEAN | no |  |  |
| failed_attempts | INTEGER | no |  |  |
| locked_until | DOUBLE PRECISION | no |  |  |
| totp_secret_enc | TEXT | yes |  |  |
| totp_enabled | BOOLEAN | no |  |  |
| totp_last_counter | INTEGER | no |  |  |
| created_at | DOUBLE PRECISION | no |  |  |
| password_changed_at | DOUBLE PRECISION | no |  |  |
| last_login_at | DOUBLE PRECISION | yes |  |  |

Indexes and unique rules: unique ix_users_email (email)
