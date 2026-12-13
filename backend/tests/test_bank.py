import json
import unittest
from datetime import datetime, timezone

from app import bank
from app.core.questions import (SEED_BANK, Question, coverage, coverage_gaps, parse_level, question_from_raw, question_to_raw,
                                select_questions, suggest_skills)
from app.core.serialize import question_from_dict, question_to_dict
from helpers import HAVE_API, cleanup, make_client, JD

MCQ = {"id": "t-mcq-1", "type": "mcq", "skill": "java", "level": "L2", "text": "Which collection rejects duplicates?",
       "options": "ArrayList|HashSet|Vector", "answer": "hashset"}
SCN = {"id": "t-scn-1", "type": "scenario", "skill": "java", "level": 3, "text": "Your service is slow at peak. What do you do?",
       "rubric": "none|guess|measure and fix|also monitor"}


class QuestionModelTests(unittest.TestCase):
    def test_levels_accept_numbers_labels_and_old_words(self):
        self.assertEqual([parse_level(v) for v in (2, "2", "L2", "Level 3", "junior", "mid", "senior")], [2, 2, 2, 3, 1, 2, 3])
        for bad in (0, 4, 6, "x", ""):
            with self.assertRaises(ValueError):
                parse_level(bad)

    def test_old_levels_4_and_5_still_load_as_level_3(self):
        self.assertEqual([parse_level(v, clamp=True) for v in (1, 3, 4, 5)], [1, 3, 3, 3])
        with self.assertRaises(ValueError):
            parse_level(0, clamp=True)

    def test_mcq_answer_is_given_as_text_and_stored_as_an_index(self):
        q = question_from_raw(MCQ)
        self.assertEqual((q.type, q.level, q.options, q.answer), ("mcq", 2, ("ArrayList", "HashSet", "Vector"), (1,)))
        self.assertEqual(question_to_raw(q)["answer"], ["HashSet"])  # exports read back the same way

    def test_bad_questions_are_refused_with_a_plain_reason(self):
        cases = [({**MCQ, "options": "A"}, "2 to 8 options"), ({**MCQ, "answer": "Nope"}, "not one of the options"),
                 ({**MCQ, "options": "A|a|B"}, "different"), ({**MCQ, "answer": ""}, "correct answer"),
                 ({**SCN, "rubric": "only|three|anchors"}, "4 rubric"), ({**MCQ, "type": "essay"}, "type must be"),
                 ({**MCQ, "id": "bad id!"}, "id must be"), ({**MCQ, "skill": "Has Space"}, "skill must be"),
                 ({**MCQ, "text": "short"}, "text must be"), ({**MCQ, "minutes": 99}, "minutes"), ({**MCQ, "status": "live"}, "status")]
        for raw, expect in cases:
            with self.assertRaises(ValueError) as cm:
                question_from_raw(raw)
            self.assertIn(expect, str(cm.exception))

    def test_stored_sessions_from_before_the_change_still_load(self):
        old = {"id": "py-1", "text": "Explain generators in detail please.", "skill": "python", "level": "mid", "rubric": ["a", "b", "c", "d"]}
        q = question_from_dict(old)
        self.assertEqual((q.level, q.type, q.options), (2, "scenario", ()))
        self.assertEqual(question_from_dict(question_to_dict(q)), q)


class SpokenMergedIntoScenarioTests(unittest.TestCase):
    RAW = {"id": "old-1", "type": "spoken", "skill": "java", "level": 2, "text": "Explain how a HashMap works internally.",
           "rubric": "a|b|c|d"}

    def test_there_are_three_question_types_and_no_spoken(self):
        from app.core.questions import QUESTION_TYPES
        self.assertEqual(QUESTION_TYPES, ("mcq", "theory", "scenario"))
        self.assertTrue(all(q.type in QUESTION_TYPES for q in SEED_BANK))

    def test_old_files_that_say_spoken_are_read_as_scenario(self):
        self.assertEqual(question_from_raw(self.RAW).type, "scenario")
        self.assertEqual(question_from_raw({**self.RAW, "type": "Spoken"}).type, "scenario")

    def test_old_saved_sessions_say_spoken_and_still_load(self):
        d = question_to_dict(question_from_raw(self.RAW))
        d["type"] = "spoken"
        self.assertEqual(question_from_dict(d).type, "scenario")

    def test_old_saved_spoken_questions_are_converted_when_the_backend_starts(self):
        import os, tempfile
        from dataclasses import replace
        from app.db import Store
        path = os.path.join(tempfile.mkdtemp(prefix="screenkit-merge-"), "t.db")
        store = Store("sqlite:///" + path, create_schema=True)
        q = question_from_raw(SpokenMergedIntoScenarioTests.RAW)
        store.upsert_questions([replace(q, type="scenario")], "seed")
        with store.sessionmaker.begin() as db:  # what an older version left in the database
            from app.db import QuestionRow
            db.get(QuestionRow, "old-1").type = "spoken"
        self.assertEqual(store.questions()[0].type, "scenario")  # reading already treats it as scenario
        self.assertEqual(store.merge_spoken_into_scenario(), 1)
        self.assertEqual(store.merge_spoken_into_scenario(), 0)  # nothing left to change
        with store.sessionmaker() as db:
            self.assertEqual(db.get(QuestionRow, "old-1").type, "scenario")

    def test_csv_template_has_one_example_of_each_type(self):
        rows = bank.parse_rows("csv", bank.TEMPLATE_CSV)
        self.assertEqual([r["type"] for r in rows], ["mcq", "theory", "scenario"])
        questions, errors = bank.validate("csv", bank.TEMPLATE_CSV)
        self.assertEqual((len(questions), errors), (3, []))


class SelectionTests(unittest.TestCase):
    def test_default_selection_never_returns_multiple_choice(self):
        picked = select_questions(["java"], 10)
        self.assertTrue(picked and all(q.type == "scenario" for q in picked))

    def test_type_filter_picks_only_that_type(self):
        picked = select_questions(["java", "sql"], 6, types=("mcq",))
        self.assertEqual(len(picked), 6)
        self.assertTrue(all(q.type == "mcq" for q in picked))

    def test_closest_level_comes_first_and_the_choice_is_stable(self):
        bank_ = [Question("a2", "text of question A2", "x", 2, ("1", "2", "3", "4")), Question("a4", "text of question A4", "x", 4, ("1", "2", "3", "4")),
                 Question("a3", "text of question A3", "x", 3, ("1", "2", "3", "4"))]
        self.assertEqual([q.id for q in select_questions(["x"], 3, bank_, level=3)], ["a3", "a2", "a4"])
        self.assertEqual([q.id for q in select_questions(["x"], 1, bank_, level=4)], ["a4"])
        self.assertEqual(select_questions(["x"], 3, bank_, level=3), select_questions(["x"], 3, bank_, level=3))

    def test_exclude_and_unapproved_questions_are_skipped(self):
        retired = Question("r1", "a retired question here", "x", 3, ("1", "2", "3", "4"), status="retired")
        live = Question("l1", "a live question here", "x", 3, ("1", "2", "3", "4"))
        self.assertEqual([q.id for q in select_questions(["x"], 5, [retired, live])], ["l1"])
        self.assertEqual(select_questions(["x"], 5, [retired, live], exclude=["l1"]), [])

    def test_no_repeats_and_skills_are_taken_in_turns(self):
        picked = select_questions(["python", "sql", "javascript"], 6)
        self.assertEqual(len({q.id for q in picked}), len(picked))
        self.assertEqual({q.skill for q in picked[:3]}, {"python", "sql", "javascript"})

    def test_coverage_counts_questions_within_one_level(self):
        self.assertEqual(coverage(["java"], types=("mcq",), level=2)["java"], 4)  # levels 2 and 3 of the java mcqs
        self.assertEqual(coverage_gaps(["java", "rust"], level=3, types=("mcq",)), ["rust"])

    def test_suggest_skills_from_a_job_description(self):
        jd = "We need a Java developer with Spring Boot, Hibernate/JPA, Docker and REST experience. SQL a plus."
        self.assertEqual(suggest_skills(jd, SEED_BANK), ["api", "devops", "hibernate", "java", "spring", "sql"])
        self.assertEqual(suggest_skills("barista with latte art", SEED_BANK), [])


class FakeStore:
    def __init__(self):
        self.rows = {}

    def upsert_questions(self, qs, source="import", import_mode=False):
        from dataclasses import replace
        c = u = same = 0
        for q in qs:
            old = self.rows.get(q.id)
            if import_mode:  # new: draft. Changed: back to draft. Identical: left alone, status included
                if old and replace(q, status=old.status) == old:
                    same += 1
                    continue
                q = replace(q, status="draft")
            u, c = (u + 1, c) if old else (u, c + 1)
            self.rows[q.id] = q
        return {"created": c, "updated": u, "unchanged": same}

    def questions(self, include_inactive=False):
        return [q for q in self.rows.values() if include_inactive or q.status == "approved"]


class ImportTests(unittest.TestCase):
    CSV = ("id,type,skill,cluster,level,minutes,text,options,answer,rubric\n"
           "c1,mcq,java,backend-java,2,2,Which collection rejects duplicates?,ArrayList|HashSet|Vector,HashSet,\n"
           "c2,scenario,java,backend-java,3,7,Your service is slow at peak. What do you do?,,,none|guess|measure|also monitor\n"
           "c3,mcq,java,,9,2,A question with a bad level here,A|B,A,\n")

    def test_csv_import_saves_good_rows_and_reports_bad_ones_by_row(self):
        store = FakeStore()
        r = bank.import_questions(store, "csv", self.CSV)
        self.assertEqual((r["created"], r["updated"], r["valid"]), (2, 0, 2))
        self.assertEqual([(e["row"], e["id"]) for e in r["errors"]], [(3, "c3")])
        self.assertIn("level", r["errors"][0]["message"])
        again = bank.import_questions(store, "csv", self.CSV)
        self.assertEqual((again["created"], again["updated"], again["unchanged"]), (0, 0, 2))  # same ids never duplicate; identical rows are left alone

    def test_imports_arrive_as_drafts_an_edited_question_goes_back_to_draft_an_unchanged_one_keeps_its_status(self):
        store = FakeStore()
        with_status = self.CSV.replace("minutes,text", "minutes,status,text").replace(",2,2,", ",2,2,approved,").replace(",3,7,", ",3,7,approved,")
        bank.import_questions(store, "csv", with_status)  # a status column in a file is ignored
        self.assertEqual({q.status for q in store.rows.values()}, {"draft"})
        for qid in ("c1", "c2"):  # both approved in the app
            store.rows[qid] = __import__("dataclasses").replace(store.rows[qid], status="approved")
        edited = self.CSV.replace("Which collection rejects duplicates?", "Which collection type rejects duplicate elements?")
        r = bank.import_questions(store, "csv", edited)
        self.assertEqual((r["created"], r["updated"], r["unchanged"]), (0, 1, 1))
        self.assertEqual((store.rows["c1"].status, store.rows["c1"].text), ("draft", "Which collection type rejects duplicate elements?"))  # edited: approve again
        self.assertEqual(store.rows["c2"].status, "approved")  # not in the edit: untouched

    def test_exports_and_the_template_have_no_status_column(self):
        self.assertNotIn("status", bank.CSV_COLUMNS)
        self.assertNotIn("status", bank.TEMPLATE_CSV.split("\n")[0])
        store = FakeStore()
        bank.import_questions(store, "csv", self.CSV)
        self.assertNotIn("status", bank.export_questions(store, "csv").split("\n")[0])
        self.assertNotIn('"status"', bank.export_questions(store, "json"))
        self.assertEqual(bank.import_questions(FakeStore(), "csv", bank.TEMPLATE_CSV)["errors"], [])

    def test_dry_run_saves_nothing(self):
        store = FakeStore()
        r = bank.import_questions(store, "csv", self.CSV, dry_run=True)
        self.assertEqual((r["valid"], store.rows), (2, {}))

    def test_json_import_and_export_round_trip(self):
        store = FakeStore()
        bank.import_questions(store, "json", json.dumps({"questions": [MCQ, SCN]}))
        self.assertEqual(len(store.rows), 2)
        for fmt in ("json", "csv"):
            copy = FakeStore()
            self.assertEqual(bank.import_questions(copy, fmt, bank.export_questions(store, fmt))["errors"], [])
            self.assertEqual(copy.rows, store.rows)

    def test_unreadable_files_raise_plainly(self):
        with self.assertRaises(ValueError):
            bank.import_questions(FakeStore(), "json", "{not json")
        with self.assertRaises(ValueError):
            bank.import_questions(FakeStore(), "csv", "a,b\n1,2\n")  # header missing required columns
        with self.assertRaises(ValueError):
            bank.import_questions(FakeStore(), "json", '{"questions": "no"}')

    def test_duplicate_ids_in_one_file_are_reported(self):
        r = bank.import_questions(FakeStore(), "json", json.dumps([MCQ, MCQ]))
        self.assertEqual((r["valid"], len(r["errors"])), (1, 1))
        self.assertIn("duplicate", r["errors"][0]["message"])


def invite(c, role_id, name="Rahul"):
    now = datetime.now(timezone.utc).isoformat()
    return c.post("/roles/%s/invitations" % role_id, json={"candidate_name": name, "candidate_email": "r@example.com", "slot_start": now}).json()


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class BankApiTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def test_summary_lists_skills_clusters_types_and_levels(self):
        s = self.c.get("/question-bank/summary").json()
        java = next(x for x in s["skills"] if x["skill"] == "java")
        self.assertEqual(java["cluster"], "backend-java")
        self.assertEqual(java["types"], {"mcq": 4, "theory": 2, "scenario": 1})
        self.assertEqual(s["levels"], [1, 2, 3])

    def test_summary_counts_drafts_and_other_statuses_too(self):
        self.c.post("/question-bank/import", json={"format": "json", "content": json.dumps([
            {**MCQ, "id": "d-mcq-1"}, {**MCQ, "id": "d-mcq-2"}])})
        self.c.post("/question-bank/d-mcq-2/status", json={"status": "in_review"})
        s = self.c.get("/question-bank/summary").json()
        self.assertEqual(s["status_counts"]["mcq"]["draft"], 1)
        self.assertEqual(s["status_counts"]["mcq"]["in_review"], 1)
        self.assertEqual(s["status_counts"]["mcq"]["approved"], 24)
        self.assertEqual(next(x for x in s["skills"] if x["skill"] == "java")["types"]["mcq"], 4)  # role form counts stay approved only

    def test_importing_again_updates_an_edit_and_needs_approval_again_but_an_unchanged_row_keeps_it(self):
        body = lambda text: {"format": "json", "content": json.dumps([{**SCN, "id": "again-1", "skill": "rust", "text": text}])}
        self.assertEqual(self.c.post("/question-bank/import", json=body("Your service is slow at peak. What do you do first?")).json()["created"], 1)
        self.c.post("/question-bank/bulk-status", json={"ids": ["again-1", "no-such-id"], "status": "approved"})
        same = self.c.post("/question-bank/import", json=body("Your service is slow at peak. What do you do first?")).json()
        self.assertEqual((same["created"], same["updated"], same["unchanged"]), (0, 0, 1))  # identical: left alone
        self.assertEqual(self.c.get("/question-bank", params={"skill": "rust"}).json()["questions"][0]["status"], "approved")
        r = self.c.post("/question-bank/import", json=body("Your service is slow at peak hours. What is your first step?")).json()
        self.assertEqual((r["created"], r["updated"]), (0, 1))  # same id: updated, never duplicated
        q = self.c.get("/question-bank", params={"skill": "rust"}).json()
        self.assertEqual(q["total"], 1)
        self.assertEqual((q["questions"][0]["status"], q["questions"][0]["text"]), ("draft", "Your service is slow at peak hours. What is your first step?"))  # edited: back to draft
        self.assertEqual(self.c.post("/question-bank/bulk-status", json={"ids": ["again-1"], "status": "live"}).status_code, 422)
        self.assertEqual(self.c.post("/question-bank/bulk-status", json={"ids": [], "status": "approved"}).status_code, 422)

    def test_list_filters_and_hides_nothing_from_staff(self):
        r = self.c.get("/question-bank", params={"type": "mcq", "skill": "java", "level": 2}).json()
        self.assertEqual({q["id"] for q in r["questions"]}, {"mc-java-1", "mc-java-2", "mc-java-4"})
        self.assertEqual(r["questions"][0]["answer"], ["HashSet"])
        self.assertEqual(self.c.get("/question-bank", params={"q": "closure"}).json()["total"], 1)

    def test_role_level_and_skills_choose_the_questions(self):
        role = self.c.post("/roles", json={"job_description": JD, "title": "Java L2", "skills": ["java"], "level": 2 }).json()
        self.assertEqual(role["level"], 2)
        self.assertEqual(role["coverage_gaps"], [])
        gap = self.c.post("/roles", json={"job_description": JD, "title": "Rust", "skills": ["rust"], "level": 3}).json()
        self.assertEqual(gap["coverage_gaps"], ["rust"])
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "x", "skills": [], "level": 9}).status_code, 422)

    def test_the_saved_role_warning_agrees_with_the_coverage_table(self):
        """The role form shows a table (all four types) and, after saving, a warning. They must never contradict each other: a skill that has
        only multiple choice or written questions is not 'without questions'."""
        skills = sorted({q.skill for q in SEED_BANK}) + ["rust"]
        for level in (1, 2, 3):
            table = self.c.get("/question-bank/coverage", params={"skills": ",".join(skills), "level": level}).json()["gaps"]
            saved = self.c.post("/roles", json={"job_description": JD, "title": "All skills", "skills": skills, "level": level}).json()["coverage_gaps"]
            self.assertEqual(sorted(saved), sorted(table), "level %d" % level)
        no_spoken = [s for s in skills if not any(q.skill == s and q.type == "scenario" for q in SEED_BANK)]
        covered = [s for s in no_spoken if any(q.skill == s for q in SEED_BANK)]
        if covered:  # a skill with questions of another type is not reported as a gap, even without a spoken question
            saved = self.c.post("/roles", json={"job_description": JD, "title": "No spoken", "skills": covered, "level": 2}).json()["coverage_gaps"]
            self.assertFalse(set(saved) & {s for s in covered if any(q.skill == s and abs(q.level - 2) <= 1 for q in SEED_BANK)})

    def test_coverage_and_jd_suggestion_endpoints(self):
        cov = self.c.get("/question-bank/coverage", params={"skills": "java,rust", "level": 3}).json()
        self.assertEqual(cov["gaps"], ["rust"])
        self.assertEqual(next(r for r in cov["skills"] if r["skill"] == "java")["mcq"], 4)
        java = next(r for r in cov["skills"] if r["skill"] == "java")
        self.assertEqual(sorted(k for k in java if k != "skill"), ["coding", "mcq", "scenario", "theory"])  # the four categories, no "spoken"
        self.assertGreater(java["theory"], 0)
        self.assertGreaterEqual(java["coding"], 0)
        jd = self.c.post("/question-bank/suggest-skills", json={"text": "Senior Java and Hibernate engineer"}).json()
        self.assertEqual(jd["skills"], ["hibernate", "java"])

    def test_import_through_the_api_then_retire_a_question(self):
        body = {"format": "json", "content": json.dumps([{**SCN, "skill": "rust", "id": "rs-1"}])}
        dry = self.c.post("/question-bank/import", json={**body, "dry_run": True}).json()
        self.assertEqual((dry["valid"], dry["created"]), (1, 0))
        self.assertEqual(self.c.get("/question-bank", params={"skill": "rust"}).json()["total"], 0)
        done = self.c.post("/question-bank/import", json=body).json()
        self.assertEqual((done["created"], done["errors"]), (1, []))
        self.assertEqual(self.c.get("/question-bank", params={"skill": "rust"}).json()["questions"][0]["status"], "draft")  # imports are drafts
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "Rust", "skills": ["rust"], "level": 3}).json()["coverage_gaps"], ["rust"])  # a draft is not used
        self.assertEqual(self.c.post("/question-bank/bulk-status", json={"ids": ["rs-1"], "status": "approved"}).json()["changed"], 1)
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "Rust", "skills": ["rust"], "level": 3}).json()["coverage_gaps"], [])
        self.assertEqual(self.c.post("/question-bank/rs-1/status", json={"status": "retired"}).status_code, 200)
        self.assertEqual(self.c.post("/roles", json={"job_description": JD, "title": "Rust", "skills": ["rust"], "level": 3}).json()["coverage_gaps"], ["rust"])
        self.assertEqual(self.c.post("/question-bank/nope/status", json={"status": "retired"}).status_code, 404)
        self.assertEqual(self.c.post("/question-bank/rs-1/status", json={"status": "live"}).status_code, 422)
        bad = self.c.post("/question-bank/import", json={"format": "json", "content": "{oops"})
        self.assertEqual(bad.status_code, 422)

    def test_a_role_with_no_matching_questions_gives_the_link_back(self):
        for q in self.c.get("/question-bank").json()["questions"]:
            self.c.post("/question-bank/%s/status" % q["id"], json={"status": "retired"})
        role = self.c.post("/roles", json={"job_description": JD, "title": "Empty", "skills": ["python"], "level": 3}).json()
        inv = invite(self.c, role["id"])
        r = self.c.post("/candidate/redeem", json={"token": inv["token"]})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"]["reason"], "no_questions")
        self.c.post("/question-bank/mc-py-1/status", json={"status": "approved"})  # the link was not burned
        self.c.post("/question-bank/py-1/status", json={"status": "approved"})
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": inv["token"]}).status_code, 200)

    def test_a_recruiter_cannot_browse_import_or_retire_but_still_sees_the_counts_the_role_form_needs(self):
        locked = make_client(AUTH_DISABLED="false")
        self.addCleanup(cleanup, locked)
        auth = locked.app.state.contexts["prod"].auth
        auth.create_user("rec@example.com", "Rita Rao", "recruiter", "a long and unusual passphrase")
        h = {"X-Requested-With": "screenkit"}
        self.assertEqual(locked.get("/question-bank").status_code, 401)
        locked.post("/auth/login", json={"email": "rec@example.com", "password": "a long and unusual passphrase"}, headers=h)
        self.assertEqual(locked.get("/question-bank").status_code, 403)  # the bank pages are for admins and SMEs
        self.assertEqual(locked.get("/question-bank/summary").status_code, 200)  # the role form's counts
        self.assertEqual(locked.get("/question-bank/coverage", params={"skills": "java", "level": 2}).status_code, 200)
        self.assertEqual(locked.post("/question-bank/import", json={"format": "json", "content": "[]"}, headers=h).status_code, 403)
        self.assertEqual(locked.post("/question-bank/mc-py-1/status", json={"status": "retired"}, headers=h).status_code, 403)

    def test_production_bank_starts_empty_until_questions_are_imported(self):
        import os
        import tempfile
        from app.config import Config
        from app.db import Store
        d = tempfile.mkdtemp()
        store = Store("sqlite:///" + os.path.join(d, "p.db"), create_schema=True)
        self.assertEqual(store.question_count(), 0)
        self.assertEqual(bank.seed_placeholder_bank(store), len(SEED_BANK))  # only the explicit command loads the placeholders
        self.assertEqual(bank.seed_placeholder_bank(store), 0)
        store.dispose()


if __name__ == "__main__":
    unittest.main()


class UploadTimeTests(unittest.TestCase):
    """The question lists carry when a question was uploaded and when it last changed."""

    def test_uploaded_time_stays_and_updated_time_moves_only_when_a_question_changes(self):
        import shutil
        import tempfile
        import time
        from app.db import Store
        d = tempfile.mkdtemp(prefix="times-")
        self.addCleanup(shutil.rmtree, d, True)
        store = Store("sqlite:///%s/t.db" % d, create_schema=True)
        csv_text = bank.TEMPLATE_CSV
        bank.import_questions(store, "csv", csv_text)
        first = store.question_times()["ex-mcq-1"]
        self.assertAlmostEqual(first["uploaded_at"], first["updated_at"], places=3)
        time.sleep(0.05)
        bank.import_questions(store, "csv", csv_text)  # the same file again: nothing changes
        self.assertEqual(store.question_times()["ex-mcq-1"], first)
        time.sleep(0.05)
        bank.import_questions(store, "csv", csv_text.replace("Which collection does not allow", "Which Java collection never allows"))
        after = store.question_times()["ex-mcq-1"]
        self.assertEqual(after["uploaded_at"], first["uploaded_at"])  # the upload time is kept
        self.assertGreater(after["updated_at"], first["updated_at"])  # the change is dated
        self.assertEqual(store.question_times()["ex-scn-1"], {"uploaded_at": first["uploaded_at"], "updated_at": first["updated_at"]})
