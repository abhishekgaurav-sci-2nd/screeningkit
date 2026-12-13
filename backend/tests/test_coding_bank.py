"""The coding question bank: validation, selection, import and export, and use in a test."""
import json
import unittest
from datetime import datetime, timezone

from app import bank
from app.core.coding import (SEED_PROBLEMS, CodingProblem, problem_from_raw, problem_task, problem_to_raw, select_problems, stdio_tasks,
                             task_from_snapshot, task_snapshot)
from helpers import HAVE_API, cleanup, make_client, JD, agree
from test_languages import FakeIoRunner, with_runner

GOOD = {"id": "sum-list", "title": "Sum of numbers", "skill": "general", "level": 2,
        "prompt": "Read n, then n integers. Print their sum.\n\nExample: the input 3, then 1 2 3 prints 6.",
        "visible_tests": [{"input": "3\n1 2 3\n", "expected": "6"}],
        "hidden_tests": [{"input": "1\n7\n", "expected": "7"}, {"input": "2\n1 1\n", "expected": "2"}, {"input": "0\n\n", "expected": "0"}]}


def with_(**changes):
    d = dict(GOOD)
    d.update(changes)
    return d


class ValidationTests(unittest.TestCase):
    def test_a_good_question_reads_and_writes_back_the_same(self):
        p = problem_from_raw(GOOD)
        self.assertEqual((p.id, p.level, p.status, len(p.visible), len(p.hidden)), ("sum-list", 2, "approved", 1, 3))
        self.assertEqual(problem_from_raw(problem_to_raw(p)), p)

    def test_level_labels_and_json_text_in_the_test_cells_are_accepted(self):
        p = problem_from_raw(with_(level="L3", visible_tests=json.dumps(GOOD["visible_tests"]), hidden_tests=json.dumps(GOOD["hidden_tests"])))
        self.assertEqual((p.level, len(p.hidden)), (3, 3))

    def test_bad_questions_are_refused_with_a_plain_reason(self):
        tests = GOOD["hidden_tests"]
        cases = [(with_(id="bad id!"), "id must be"), (with_(title="x"), "title must be"), (with_(prompt="too short"), "prompt must be"),
                 (with_(skill="Has Space"), "skill must be"), (with_(level=9), "level"), (with_(status="live"), "status"),
                 (with_(visible_tests=[]), "visible_tests needs 1 to 5"), (with_(hidden_tests=tests[:2]), "hidden_tests needs 3 to 20"),
                 (with_(visible_tests=[{"input": "x"}]), "needs both input and expected"), (with_(visible_tests="{oops"), "must be a list"),
                 (with_(hidden_tests=tests + [{"input": "x" * 200_000, "expected": "1"}]), "too large"),
                 (with_(visible_tests=[1, 2]), "must be a list")]
        for raw, expect in cases:
            with self.assertRaises(ValueError) as cm:
                problem_from_raw(raw)
            self.assertIn(expect, str(cm.exception))

    def test_a_question_becomes_a_task_in_any_language_with_only_inputs_for_the_sandbox(self):
        p = problem_from_raw(GOOD)
        for lang in ("java", "python"):
            t = problem_task(p, lang)
            self.assertEqual((t.id, t.language, t.mode), ("sum-list:%s" % lang, lang, "stdio"))
            self.assertEqual([x.args for x in t.visible + t.hidden], [["3\n1 2 3\n"], ["1\n7\n"], ["2\n1 1\n"], ["0\n\n"]])
            self.assertTrue(all(x.hidden for x in t.hidden))
        self.assertEqual([t.id for t in stdio_tasks("go", [p])], ["sum-list:go"])

    def test_a_snapshot_keeps_the_question_as_the_candidate_got_it(self):
        t = problem_task(problem_from_raw(GOOD), "java")
        self.assertEqual(task_from_snapshot(task_snapshot(t)), t)


def problem(pid, skill, level, status="approved"):
    return CodingProblem(pid, "Title " + pid, "p" * 30, skill, level, (("1", "1"),), (("2", "2"), ("3", "3"), ("4", "4")), status)


class SelectionTests(unittest.TestCase):
    BANK = [problem("g1", "general", 2), problem("j1", "java", 3), problem("j2", "java", 2), problem("s1", "sql", 3), problem("g2", "general", 4)]

    def test_the_skills_own_questions_come_first_then_general_ones(self):
        self.assertEqual([p.id for p in select_problems(["java", "sql"], 3, self.BANK, 3)], ["j1", "s1", "j2"])
        self.assertEqual([p.id for p in select_problems(["sql"], 3, self.BANK, 3)], ["s1", "g1", "g2"])  # general ones only fill what is left
        self.assertEqual([p.id for p in select_problems(["python"], 3, self.BANK, 2)], ["g1", "g2"])  # no python ones: only general exist

    def test_nearest_level_first_and_stable(self):
        self.assertEqual([p.id for p in select_problems(["java"], 2, self.BANK, 2)], ["j2", "j1"])
        self.assertEqual(select_problems(["java"], 2, self.BANK, 3), select_problems(["java"], 2, self.BANK, 3))
        self.assertEqual(select_problems(["java"], 1, self.BANK, 3)[0].id, "j1")

    def test_retired_and_excluded_questions_are_never_chosen(self):
        bank_ = self.BANK + [problem("j3", "java", 3, "retired")]
        self.assertNotIn("j3", [p.id for p in select_problems(["java"], 9, bank_, 3)])
        self.assertNotIn("g1", [p.id for p in select_problems(["java"], 9, bank_, 3, exclude=["g1"])])

    def test_there_are_never_repeats_and_never_more_than_exist(self):
        picked = select_problems(["java", "sql"], 99, self.BANK, 3)
        self.assertEqual(len({p.id for p in picked}), len(picked))
        self.assertEqual(len(picked), 5)


class FakeStore:
    def __init__(self):
        self.rows = {}

    def upsert_coding_problems(self, ps, source="import", import_mode=False):
        from dataclasses import replace
        c = u = same = 0
        for p in ps:
            old = self.rows.get(p.id)
            if import_mode:  # new: draft. Changed: back to draft. Identical: left alone
                if old and replace(p, status=old.status) == old:
                    same += 1
                    continue
                p = replace(p, status="draft")
            u, c = (u + 1, c) if old else (u, c + 1)
            self.rows[p.id] = p
        return {"created": c, "updated": u, "unchanged": same}

    def coding_problems(self, include_inactive=False):
        return [p for p in self.rows.values() if include_inactive or p.status == "approved"]


class ImportTests(unittest.TestCase):
    def test_json_import_saves_good_ones_and_reports_bad_ones_by_row(self):
        store = FakeStore()
        r = bank.import_coding(store, "json", json.dumps({"coding_questions": [GOOD, with_(id="bad id!")]}))
        self.assertEqual((r["valid"], r["created"], r["updated"], [(e["row"], e["id"]) for e in r["errors"]]), (1, 1, 0, [(2, "bad id!")]))
        again = bank.import_coding(store, "json", json.dumps([GOOD]))
        self.assertEqual((again["created"], again["updated"], again["unchanged"]), (0, 0, 1))  # the same id never duplicates; identical is left alone
        changed = bank.import_coding(store, "json", json.dumps([with_(title="A new title")]))
        self.assertEqual((changed["created"], changed["updated"]), (0, 1))

    def test_dry_run_saves_nothing_and_duplicates_in_one_file_are_reported(self):
        store = FakeStore()
        self.assertEqual(bank.import_coding(store, "json", json.dumps([GOOD]), dry_run=True)["valid"], 1)
        self.assertEqual(store.rows, {})
        dup = bank.import_coding(store, "json", json.dumps([GOOD, GOOD]))
        self.assertIn("duplicate", dup["errors"][0]["message"])

    def test_csv_with_json_test_cells_and_both_export_formats_round_trip(self):
        store = FakeStore()
        bank.import_coding(store, "json", json.dumps([GOOD, with_(id="second", title="Second question")]))
        for fmt in ("json", "csv"):
            copy = FakeStore()
            r = bank.import_coding(copy, fmt, bank.export_coding(store, fmt))
            self.assertEqual(r["errors"], [])
            self.assertEqual(copy.rows, store.rows)

    SIMPLE = ("id,title,skill,level,prompt,test_type,input,expected\n"
              'q1,Sum of two,general,2,"Read two integers a and b on one line. Print a+b.",example,"1 2",3\n'
              'q1,,,,,example,"-5 5",0\n'
              'q1,,,,,hidden,"10 20",30\n'
              'q1,,,,,hidden,"0 0",0\n'
              'q1,,,,,hidden,"-1 -1",-2\n'
              'q2,Echo,general,L1,"Read one word. Print it back unchanged.",EXAMPLE,hi,hi\n'
              'q2,,,,,hidden,a,a\n'
              'q2,,,,,Hidden,b,b\n'
              'q2,,,,,hidden,c,c\n')

    def test_simple_csv_one_row_per_test_groups_rows_by_id(self):
        store = FakeStore()
        r = bank.import_coding(store, "csv", self.SIMPLE)
        self.assertEqual((r["valid"], r["created"], r["errors"]), (2, 2, []))
        q1, q2 = store.rows["q1"], store.rows["q2"]
        self.assertEqual((q1.title, q1.level, len(q1.visible), len(q1.hidden)), ("Sum of two", 2, 2, 3))
        self.assertEqual(q1.visible[0], ("1 2\n", "3"))  # the missing final newline is added to the input
        self.assertEqual((q2.level, len(q2.visible), len(q2.hidden)), (1, 1, 3))  # L1 and EXAMPLE, Hidden are accepted

    def test_simple_csv_problems_are_reported_per_question(self):
        text = self.SIMPLE + 'q3,Broken,general,2,"A prompt that is long enough to pass.",maybe,1,1\n' + 'q4,Few tests,general,2,"A prompt that is long enough to pass.",example,1,1\n'
        text += 'q2,Echo again,,,,hidden,d,d\n'
        r = bank.import_coding(FakeStore(), "csv", text)
        self.assertEqual(r["valid"], 1)  # q1 only: q2 has two different titles, q3 a bad test_type, q4 too few tests
        messages = {e["id"]: e["message"] for e in r["errors"]}
        self.assertIn("example or hidden", messages["q3"])
        self.assertIn("hidden_tests", messages["q4"])
        self.assertIn("different", messages["q2"])

    def test_the_csv_template_is_a_valid_import_and_the_older_json_cell_csv_still_works(self):
        r = bank.import_coding(FakeStore(), "csv", bank.CODING_TEMPLATE_CSV)
        self.assertEqual((r["valid"], r["errors"]), (1, []))
        old = ("id,title,skill,level,prompt,visible_tests,hidden_tests\n" + ",".join([
            "old-1", "Old style", "general", "2", '"Read n, then n integers. Print their sum."',
            '"' + json.dumps(GOOD["visible_tests"]).replace('"', '""') + '"', '"' + json.dumps(GOOD["hidden_tests"]).replace('"', '""') + '"']) + "\n")
        self.assertEqual(bank.import_coding(FakeStore(), "csv", old)["errors"], [])

    def test_unreadable_files_raise_plainly(self):
        for fmt, text in (("json", "{oops"), ("json", '{"coding_questions": "no"}'), ("csv", "a,b\n1,2\n")):
            with self.assertRaises(ValueError):
                bank.import_coding(FakeStore(), fmt, text)

    def test_the_template_is_itself_a_valid_import(self):
        r = bank.import_coding(FakeStore(), "json", bank.CODING_TEMPLATE_JSON)
        self.assertEqual((r["valid"], r["errors"]), (1, []))

    def test_the_built_in_questions_are_valid_bank_entries(self):
        for p in SEED_PROBLEMS:
            self.assertEqual(problem_from_raw(problem_to_raw(p)), p)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class CodingBankApiTests(unittest.TestCase):
    def setUp(self):
        from dataclasses import replace
        from app.core.languages import LANGUAGE_IDS
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        with_runner(self.c, FakeIoRunner({"javascript", "java", "python"}))
        for ctx in self.c.app.state.contexts.values():
            ctx.defaults = replace(ctx.defaults, coding_languages=LANGUAGE_IDS)

    def import_json(self, items, **extra):
        return self.c.post("/question-bank/coding/import", json={"format": "json", "content": json.dumps(items), **extra})

    def test_list_template_export_and_filters(self):
        listing = self.c.get("/question-bank/coding").json()
        self.assertEqual({q["id"] for q in listing["questions"]}, {"two-sum", "balanced-brackets", "most-frequent"})
        self.assertEqual(listing["questions"][0]["hidden_count"], 5)
        self.assertEqual((listing["bank_total"], listing["status_counts"]), (3, {"approved": 3}))
        filtered = self.c.get("/question-bank/coding", params={"q": "brackets"}).json()
        self.assertEqual((filtered["total"], filtered["bank_total"]), (1, 3))  # the bank total ignores the filters
        self.assertEqual(self.c.get("/question-bank/coding", params={"q": "brackets"}).json()["total"], 1)
        self.assertIn("coding_questions", self.c.get("/question-bank/coding/template").json()["json"])
        exported = self.c.get("/question-bank/coding/export", params={"format": "csv"}).json()["content"]
        self.assertTrue(exported.startswith("id,title,skill,level,prompt,test_type,input,expected"))
        self.assertEqual(self.c.get("/question-bank/coding/export", params={"format": "xml"}).status_code, 422)

    def test_imports_are_drafts_an_edit_sends_one_back_to_draft_an_unchanged_one_keeps_its_status(self):
        self.import_json([with_(id="draft-1", title="First title")])
        drafts = self.c.get("/question-bank/coding", params={"q": "draft-1", "status": "draft"}).json()
        self.assertEqual(drafts["total"], 1)
        self.c.post("/question-bank/coding/bulk-status", json={"ids": ["draft-1"], "status": "approved"})
        same = self.import_json([with_(id="draft-1", title="First title")]).json()
        self.assertEqual((same["updated"], same["unchanged"]), (0, 1))  # identical: stays approved
        self.assertEqual(self.c.get("/question-bank/coding", params={"q": "draft-1", "status": "approved"}).json()["total"], 1)
        r = self.import_json([with_(id="draft-1", title="Second title")]).json()
        self.assertEqual((r["created"], r["updated"]), (0, 1))
        got = self.c.get("/question-bank/coding", params={"q": "draft-1", "status": "draft"}).json()
        self.assertEqual((got["total"], got["questions"][0]["title"]), (1, "Second title"))  # edited: back to draft
        self.assertEqual(self.c.post("/question-bank/coding/bulk-status", json={"ids": ["draft-1"], "status": "live"}).status_code, 422)

    def test_import_check_then_save_then_retire(self):
        dry = self.import_json([GOOD], dry_run=True).json()
        self.assertEqual((dry["valid"], dry["created"]), (1, 0))
        self.assertEqual(self.c.get("/question-bank/coding", params={"skill": "general", "q": "sum-list"}).json()["total"], 0)
        done = self.import_json([GOOD, with_(id="bad id!")]).json()
        self.assertEqual((done["created"], len(done["errors"])), (1, 1))
        self.assertEqual(self.c.post("/question-bank/coding/sum-list/status", json={"status": "retired"}).status_code, 200)
        self.assertEqual(self.c.get("/question-bank/coding", params={"status": "retired"}).json()["total"], 1)
        self.assertEqual(self.c.post("/question-bank/coding/nope/status", json={"status": "retired"}).status_code, 404)
        self.assertEqual(self.c.post("/question-bank/coding/sum-list/status", json={"status": "live"}).status_code, 422)
        self.assertEqual(self.c.post("/question-bank/coding/import", json={"format": "json", "content": "{oops"}).status_code, 422)

    def test_a_recruiter_cannot_read_import_or_retire_so_the_hidden_tests_stay_private(self):
        locked = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, locked)
        locked.app.state.contexts["prod"].auth.create_user("rec@example.com", "Rita Rao", "recruiter", "a long and unusual passphrase")
        h = {"X-Requested-With": "screenkit"}
        self.assertEqual(locked.get("/question-bank/coding").status_code, 401)
        locked.post("/auth/login", json={"email": "rec@example.com", "password": "a long and unusual passphrase"}, headers=h)
        self.assertEqual(locked.get("/question-bank/coding").status_code, 403)  # hidden tests are in this listing: admins and SMEs only
        self.assertEqual(locked.post("/question-bank/coding/import", json={"format": "json", "content": "[]"}, headers=h).status_code, 403)
        self.assertEqual(locked.post("/question-bank/coding/two-sum/status", json={"status": "retired"}, headers=h).status_code, 403)

    def candidate_at_coding(self, role_overrides=None, skills=("java",)):
        role = self.c.post("/roles", json={"job_description": JD, "title": "Java", "skills": list(skills), "level": 2, "overrides": role_overrides or {}})
        self.assertEqual(role.status_code, 200)
        now = datetime.now(timezone.utc).isoformat()
        inv = self.c.post("/roles/%s/invitations" % role.json()["id"], json={"candidate_name": "Asha", "candidate_email": "a@example.com", "slot_start": now}).json()
        red = self.c.post("/candidate/redeem", json={"token": inv["token"]})
        if red.status_code != 200:
            return red, None
        sid = red.json()["session_id"]
        agree(self.c, sid)
        self.c.post("/sessions/%s/mcq/start" % sid)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        while True:
            self.c.post(base + "/window")
            if self.c.post(base + "/answer", json={"transcript": "a thorough answer " * 5, "source": "typed"}).json()["phase"] == "done":
                return red, sid

    def test_the_test_uses_the_imported_questions_and_keeps_them_even_if_retired_later(self):
        self.import_json([with_(id="alpha", title="Alpha question", skill="java"), with_(id="beta", title="Beta question", skill="java"),
                          with_(id="gamma", title="Gamma question", skill="java")])
        self.assertEqual(self.c.post("/question-bank/coding/bulk-status", json={"ids": ["alpha", "beta", "gamma"], "status": "approved"}).json()["changed"], 3)
        _, sid = self.candidate_at_coding()
        st = self.c.post("/sessions/%s/coding/start" % sid).json()
        titles = sorted(t["title"] for t in st["tasks"])
        self.assertEqual(titles, ["Alpha question", "Beta question", "Gamma question"])  # the java ones come before the general ones
        self.assertNotIn("hidden_tests", str(st))
        self.assertEqual(st["tasks"][0]["hidden_test_count"], 3)
        for pid in ("alpha", "beta", "gamma"):
            self.c.post("/question-bank/coding/%s/status" % pid, json={"status": "retired"})
        again = self.c.get("/sessions/%s/coding" % sid).json()
        self.assertEqual(sorted(t["title"] for t in again["tasks"]), titles)  # this candidate keeps what they were given
        sw = self.c.put("/sessions/%s/coding/language" % sid, json={"task_id": st["tasks"][0]["id"], "language": "java"})
        self.assertEqual(sw.status_code, 200)

    def test_a_role_cannot_start_when_the_bank_has_too_few_coding_questions(self):
        for pid in ("two-sum", "balanced-brackets", "most-frequent"):
            self.c.post("/question-bank/coding/%s/status" % pid, json={"status": "retired"})
        red, sid = self.candidate_at_coding()
        self.assertEqual(red.status_code, 409)
        self.assertEqual(red.json()["detail"]["reason"], "no_questions")
        self.assertIn("coding questions", red.json()["detail"]["detail"])

    def test_creating_a_role_says_how_many_coding_questions_fit(self):
        r = self.c.post("/roles", json={"job_description": JD, "title": "Java", "skills": ["java"], "level": 2}).json()
        self.assertEqual((r["coding_available"], r["coding_needed"]), (3, 3))
        for pid in ("two-sum", "balanced-brackets"):
            self.c.post("/question-bank/coding/%s/status" % pid, json={"status": "retired"})
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "Java", "skills": ["java"], "level": 2}).json()["coding_available"], 1)
        js = self.c.post("/roles", json={"job_description": JD, "title": "JS", "skills": ["javascript"], "overrides": {"coding_languages": ["javascript"]}}).json()
        self.assertIsNone(js["coding_available"])  # the original JavaScript questions are not in the bank


if __name__ == "__main__":
    unittest.main()
