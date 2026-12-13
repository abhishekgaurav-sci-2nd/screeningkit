"""Question bank service: import from CSV or JSON, export, and seeding.

Import is all or nothing per file only when `dry_run` is true or every row is valid; rows with errors are reported by
row number and skipped, valid rows are saved (so one typo does not block a hundred good questions).
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from typing import Any, Dict, List, Tuple

from .core.coding import SEED_PROBLEMS, CodingProblem, problem_from_raw, problem_to_raw
from .core.questions import SEED_BANK, Question, question_from_raw, question_to_raw
from .db import Store

MAX_ROWS = 2000
CSV_COLUMNS = ["id", "type", "skill", "cluster", "level", "minutes", "text", "options", "answer", "rubric"]  # no status: new questions arrive as drafts and are approved in the app
# The type column takes exactly one of: mcq (Multiple choice), theory (Theoretical, written), scenario (Scenario-based, spoken).
# Coding questions have their own file and template. The old type "spoken" is still read, as scenario.
QUESTION_TYPE_GUIDE = (
    "mcq = Multiple choice: needs options and answer (separate options with |)\n"
    "theory = Theoretical, typed in a few sentences: needs 4 rubric anchors\n"
    "scenario = Scenario-based, answered by voice: needs 4 rubric anchors\n"
    "coding = Coding: use the separate coding question file"
)
TEMPLATE_CSV = (
    ",".join(CSV_COLUMNS) + "\n"
    'ex-mcq-1,mcq,java,backend-java,2,2,"Which collection does not allow duplicates?",ArrayList|LinkedList|HashSet|Vector,HashSet,\n'
    'ex-theory-1,theory,java,backend-java,2,2,"In a few sentences, explain the difference between an abstract class and an interface.",,,'
    '"No answer|Names one difference|Explains both and when to use each|Also covers default methods and a real example"\n'
    'ex-scn-1,scenario,java,backend-java,3,7,"Your service is slow only at peak hours. How do you find the cause?",,,'
    '"No method|Guesses a cause|Measures first and fixes the bottleneck|Also covers monitoring and rollback"\n'
)


def parse_rows(fmt: str, content: str) -> List[Dict[str, Any]]:
    """CSV (header row, options and rubric separated by |) or JSON (a list of objects, or {"questions": [...]})."""
    if fmt == "json":
        data = json.loads(content)
        if isinstance(data, dict):
            data = data.get("questions")
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValueError("JSON must be a list of question objects")
        return data
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
        missing = {"id", "type", "skill", "level", "text"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError("the CSV header is missing: %s" % ", ".join(sorted(missing)))
        return [dict(r) for r in reader]
    raise ValueError("format must be csv or json")


def validate(fmt: str, content: str) -> Tuple[List[Question], List[Dict[str, Any]]]:
    rows = parse_rows(fmt, content)
    if len(rows) > MAX_ROWS:
        raise ValueError("at most %d questions per import" % MAX_ROWS)
    questions: List[Question] = []
    errors: List[Dict[str, Any]] = []
    seen = set()
    for n, raw in enumerate(rows, start=1):
        try:
            q = question_from_raw({k: v for k, v in raw.items() if k != "status"})  # status is never read from a file
            if q.id in seen:
                raise ValueError("duplicate id %r in this file" % q.id)
            seen.add(q.id)
            questions.append(q)
        except ValueError as exc:
            errors.append({"row": n, "id": str(raw.get("id") or ""), "message": str(exc)})
    return questions, errors


def import_questions(store: Store, fmt: str, content: str, dry_run: bool = False) -> Dict[str, Any]:
    questions, errors = validate(fmt, content)
    result = {"valid": len(questions), "errors": errors, "created": 0, "updated": 0, "unchanged": 0, "dry_run": dry_run}
    if not dry_run and questions:
        result.update(store.upsert_questions(questions, "import", import_mode=True))
    return result


def export_questions(store: Store, fmt: str = "json") -> str:
    qs = store.questions(include_inactive=True)
    if fmt == "json":
        return json.dumps({"questions": [{k: v for k, v in question_to_raw(q).items() if k != "status"} for q in qs]}, indent=2)
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=CSV_COLUMNS, lineterminator="\n")
    w.writeheader()
    for q in qs:
        r = question_to_raw(q)
        r["options"] = "|".join(r.get("options", []))
        r["answer"] = "|".join(r.get("answer", []))
        r["rubric"] = "|".join(r.get("rubric", []))
        w.writerow({k: r.get(k, "") for k in CSV_COLUMNS})
    return out.getvalue()


def seed_placeholder_bank(store: Store) -> int:
    """Load the placeholder questions when the bank is empty. Never used automatically in production."""
    if store.question_count():
        return 0
    store.upsert_questions(list(SEED_BANK), "seed")
    return len(SEED_BANK)


# ---- Coding questions -------------------------------------------------------------------------------
# The CSV has one row per test. Rows that share an id are one question; the title, skill, level and prompt are read from the
# first row of that id that has them (so they only need to be typed once). test_type is "example" (the candidate sees it) or "hidden".
CODING_CSV_COLUMNS = ["id", "title", "skill", "level", "prompt", "test_type", "input", "expected"]
_EXAMPLE_WORDS = {"example", "examples", "visible", "sample", "shown"}
_HIDDEN_WORDS = {"hidden", "graded", "secret"}
CODING_TEMPLATE_CSV = (
    ",".join(CODING_CSV_COLUMNS) + "\n"
    'ex-sum,Sum of numbers,general,2,"Read n, then n integers on the next line. Print their sum.\n\nInput: line 1 is n, line 2 holds the n numbers separated by spaces.\nOutput: the sum.\nExample: the input 3 then 1 2 3 prints 6.",example,"3\n1 2 3",6\n'
    'ex-sum,,,,,example,"2\n-5 5",0\n'
    'ex-sum,,,,,hidden,"1\n7",7\n'
    'ex-sum,,,,,hidden,"4\n10 20 30 40",100\n'
    'ex-sum,,,,,hidden,"3\n-1 -2 -3",-6\n'
)
CODING_TEMPLATE_JSON = json.dumps({"coding_questions": [{
    "id": "ex-sum", "title": "Sum of numbers", "skill": "general", "level": 2,
    "prompt": "Read n, then n integers on the next line. Print their sum.\n\nInput format: line 1 is n, line 2 holds the n numbers separated by spaces.\nExample: the input 3, then 1 2 3 prints 6.",
    "visible_tests": [{"input": "3\n1 2 3\n", "expected": "6"}, {"input": "2\n-5 5\n", "expected": "0"}],
    "hidden_tests": [{"input": "1\n7\n", "expected": "7"}, {"input": "4\n10 20 30 40\n", "expected": "100"},
                     {"input": "3\n-1 -2 -3\n", "expected": "-6"}]}]}, indent=2)


def parse_coding_rows(fmt: str, content: str) -> List[Dict[str, Any]]:
    """JSON (a list, or {"coding_questions": [...]}) or CSV (one row per question; the two test columns hold JSON)."""
    if fmt == "json":
        data = json.loads(content)
        if isinstance(data, dict):
            data = data.get("coding_questions") or data.get("questions")
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValueError("JSON must be a list of coding question objects")
        return data
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
        fields = set(reader.fieldnames or [])
        if "test_type" in fields:  # the simple format: one row per test
            missing = {"id", "title", "prompt", "level", "test_type", "input", "expected"} - fields
            if missing:
                raise ValueError("the CSV header is missing: %s" % ", ".join(sorted(missing)))
            return _group_test_rows([dict(r) for r in reader])
        missing = {"id", "title", "prompt", "level", "visible_tests", "hidden_tests"} - fields  # older format: tests as JSON text
        if missing:
            raise ValueError("the CSV header is missing: %s" % ", ".join(sorted(missing)))
        return [dict(r) for r in reader]
    raise ValueError("format must be csv or json")


def _clean_input(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    return text + "\n" if text and not text.endswith("\n") else text  # spreadsheets drop the last newline; programs expect it


def _group_test_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per test in, one question per id out (in the order the ids first appear)."""
    grouped: Dict[str, Dict[str, Any]] = {}
    for n, r in enumerate(rows, start=2):  # row 1 of the sheet is the header
        pid = (r.get("id") or "").strip()
        if not pid and not any((v or "").strip() for v in r.values()):
            continue  # a blank line
        g = grouped.setdefault(pid or "row %d" % n, {"id": pid, "visible_tests": [], "hidden_tests": []})
        for key in ("title", "skill", "level", "prompt"):
            value = (r.get(key) or "").strip()
            if not value:
                continue
            if g.get(key) not in (None, "", value):
                g.setdefault("_error", "%s is different on two rows of this question (row %d); type it once" % (key, n))
            g.setdefault(key, value)
        kind = (r.get("test_type") or "").strip().lower()
        if kind in _EXAMPLE_WORDS or kind in _HIDDEN_WORDS:
            test = {"input": _clean_input(r.get("input") or ""), "expected": (r.get("expected") or "").rstrip()}
            g["visible_tests" if kind in _EXAMPLE_WORDS else "hidden_tests"].append(test)
        elif kind or (r.get("input") or r.get("expected")):
            g.setdefault("_error", "row %d: test_type must be example or hidden (it says %r)" % (n, kind))
    return list(grouped.values())


def import_coding(store: Store, fmt: str, content: str, dry_run: bool = False) -> Dict[str, Any]:
    rows = parse_coding_rows(fmt, content)
    if len(rows) > 500:
        raise ValueError("at most 500 coding questions per import")
    problems: List[CodingProblem] = []
    errors: List[Dict[str, Any]] = []
    seen = set()
    for n, raw in enumerate(rows, start=1):
        try:
            if raw.get("_error"):
                raise ValueError(raw["_error"])
            p = problem_from_raw({k: v for k, v in raw.items() if k not in ("status", "_error")})  # status is never read from a file
            if p.id in seen:
                raise ValueError("duplicate id %r in this file" % p.id)
            seen.add(p.id)
            problems.append(p)
        except ValueError as exc:
            errors.append({"row": n, "id": str(raw.get("id") or ""), "message": str(exc)})
    result: Dict[str, Any] = {"valid": len(problems), "errors": errors, "created": 0, "updated": 0, "unchanged": 0, "dry_run": dry_run}
    if not dry_run and problems:
        result.update(store.upsert_coding_problems(problems, "import", import_mode=True))
    return result


def export_coding(store: Store, fmt: str = "json") -> str:
    problems = store.coding_problems(include_inactive=True)
    if fmt == "json":
        return json.dumps({"coding_questions": [{k: v for k, v in problem_to_raw(p).items() if k != "status"} for p in problems]}, indent=2)
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=CODING_CSV_COLUMNS, lineterminator="\n")
    w.writeheader()
    for p in problems:
        first = {"id": p.id, "title": p.title, "skill": p.skill, "level": p.level, "prompt": p.prompt}
        tests = [("example", i, e) for i, e in p.visible] + [("hidden", i, e) for i, e in p.hidden]
        for n, (kind, i, e) in enumerate(tests):
            w.writerow({**(first if n == 0 else {"id": p.id}), "test_type": kind, "input": i, "expected": e})
    return out.getvalue()


def seed_placeholder_coding(store: Store) -> int:
    """Load the placeholder coding questions when the coding bank is empty. Never used automatically in production."""
    if store.coding_problem_count():
        return 0
    store.upsert_coding_problems(list(SEED_PROBLEMS), "seed")
    return len(SEED_PROBLEMS)


def link_invitations_to_candidates(store: Store) -> int:
    """Invitations made before candidate records existed get one: the record that owns the email, or a new one (one per email).
    Does nothing when every invitation already has its candidate. Returns how many invitations were linked."""
    from .db import SqlInviteRepo
    repo = SqlInviteRepo(store)
    todo = [i for i in repo.all() if not i.candidate_id]
    for inv in todo:
        email = inv.candidate_email.strip().lower()
        cand = store.candidate_by_email(email)
        if cand is None:
            first, _, last = " ".join(inv.candidate_name.split()).partition(" ")
            cand = store.add_candidate(first or email, last, email, "")
        repo.link_candidate(inv.id, cand["id"])
    return len(todo)


LEGACY_CLIENT_NAME = "Existing roles"


def map_existing_roles_to_a_client(store: Store) -> int:
    """Roles made before clients existed get one client (named "Existing roles", and editable like any other).
    Does nothing when every role already has a client. Returns how many roles were mapped."""
    if not store.roles_without_client():
        return 0
    client = next((c for c in store.list_clients() if c["name"] == LEGACY_CLIENT_NAME), None)
    if client is None:
        client = {"id": uuid.uuid4().hex, "name": LEGACY_CLIENT_NAME, "email": "unassigned@example.com", "status": "active"}
        store.add_client(client)
    return store.map_roles_without_client(client["id"])
