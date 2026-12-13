"""The 60-minute plan: multiple-choice round, scenario round, coding round (choose 2 of 3)."""
import unittest
from datetime import datetime, timezone

from app.core.coding import SEED_TASKS, CodingRound, tasks_for
from app.core.mcq import McqRound
from app.core.questions import SEED_BANK
from app.core.runner import TestCase, TestResult
from app.core.serialize import coding_round_from_dict, coding_round_to_dict, mcq_from_dict, mcq_to_dict
from app.core.settings import Settings
from helpers import HAVE_API, cleanup, make_client, JD, agree

MCQS = [q for q in SEED_BANK if q.type == "mcq"][:8]


class FakeRunner:
    def run(self, code, function_name, tests):
        ok = "GOOD" in code
        return [TestResult(i, ok, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]


def correct_positions(round_, q):
    """Where the correct options sit in the list the candidate sees (the test plays the part of a candidate who knows)."""
    order = round_.option_order[q.id]
    return [pos for pos, i in enumerate(order) if i in q.answer]


class McqRoundTests(unittest.TestCase):
    def make(self, session="s1"):
        return McqRound(MCQS, session, 960, 120)

    def test_all_correct_scores_full_and_a_wrong_one_does_not(self):
        r = self.make()
        r.start(0)
        for q in r.questions:
            r.answer(10, q.id, correct_positions(r, q))
        res = r.submit(20)
        self.assertEqual((res.correct, res.total), (8, 8))
        r2 = self.make()
        r2.start(0)
        for q in r2.questions:
            r2.answer(10, q.id, correct_positions(r2, q))
        wrong = next(p for p in range(4) if p not in correct_positions(r2, r2.questions[0]))
        r2.answer(15, r2.questions[0].id, [wrong])  # changing an answer is allowed until submit
        self.assertEqual(r2.submit(20).correct, 7)

    def test_order_and_options_are_shuffled_but_stable_for_one_session(self):
        a, b = self.make("one"), self.make("two")
        self.assertEqual([q.id for q in self.make("one").questions], [q.id for q in a.questions])
        self.assertNotEqual([q.id for q in a.questions], [q.id for q in b.questions])
        self.assertTrue(any(a.option_order[q.id] != b.option_order[q.id] for q in a.questions if q.id in b.option_order))

    def test_the_candidate_view_never_contains_the_answers(self):
        r = self.make()
        r.start(0)
        view = r.candidate_view(1)
        self.assertEqual(len(view), 8)
        for v in view:
            self.assertEqual(set(v), {"id", "type", "text", "multi", "skill", "options", "selected", "answer_text"})

    def test_unanswered_and_cleared_answers_count_as_wrong(self):
        r = self.make()
        r.start(0)
        q = r.questions[0]
        r.answer(1, q.id, correct_positions(r, q))
        r.answer(2, q.id, [])  # clearing
        self.assertEqual(r.submit(3).correct, 0)

    def test_bad_input_is_refused(self):
        r = self.make()
        with self.assertRaises(ValueError):
            r.answer(0, r.questions[0].id, [0])  # not started
        r.start(0)
        with self.assertRaises(ValueError):
            r.answer(1, "nope", [0])
        with self.assertRaises(ValueError):
            r.answer(1, r.questions[0].id, [9])
        with self.assertRaises(ValueError):
            r.answer(1, r.questions[0].id, [0, 1])  # one answer expected

    def test_time_up_locks_answers_and_the_server_grades_what_it_has(self):
        r = self.make()
        r.start(0)
        r.answer(100, r.questions[0].id, correct_positions(r, r.questions[0]))
        r.tick(960)
        with self.assertRaises(ValueError):
            r.answer(965, r.questions[1].id, [0])  # time is up
        r.tick(960 + 11)  # the browser never submitted: graded automatically
        self.assertTrue(r.done and r.result.auto_submitted)
        self.assertEqual(r.result.correct, 1)

    def test_submit_is_idempotent_and_by_skill_totals_add_up(self):
        r = self.make()
        r.start(0)
        first = r.submit(5)
        self.assertIs(r.submit(6), first)
        self.assertEqual(sum(v["total"] for v in first.by_skill.values()), 8)

    def test_state_survives_saving_and_loading(self):
        r = self.make()
        r.start(0)
        r.answer(5, r.questions[0].id, correct_positions(r, r.questions[0]))
        back = mcq_from_dict(mcq_to_dict(r))
        self.assertEqual([q.id for q in back.questions], [q.id for q in r.questions])
        self.assertEqual((back.option_order, back.answers), (r.option_order, r.answers))
        self.assertEqual(back.candidate_view(6), r.candidate_view(6))


THEORY = [q for q in SEED_BANK if q.type == "theory"][:3]


class TheoryAnswerTests(unittest.TestCase):
    def make(self):
        return McqRound(MCQS[:5] + THEORY, "s1", 960, 120)

    def test_round_holds_both_kinds_and_counts_them(self):
        r = self.make()
        self.assertEqual((r.mcq_total, r.theory_total, len(r.questions)), (5, 3, 8))

    def test_typed_answer_is_saved_replaced_and_cleared(self):
        r = self.make()
        r.start(0)
        t = next(q for q in r.questions if q.type == "theory")
        r.answer_text(1, t.id, "  A list can change, a tuple cannot.  ")
        self.assertEqual(r.texts[t.id], "A list can change, a tuple cannot.")
        r.answer_text(2, t.id, "Second version")
        self.assertEqual((r.texts[t.id], r.answered), ("Second version", 1))
        r.answer_text(3, t.id, "   ")
        self.assertEqual((t.id in r.texts, r.answered), (False, 0))

    def test_each_kind_only_accepts_its_own_answer(self):
        r = self.make()
        r.start(0)
        t = next(q for q in r.questions if q.type == "theory")
        m = next(q for q in r.questions if q.type == "mcq")
        with self.assertRaises(ValueError):
            r.answer(1, t.id, [0])  # a theory question takes text
        with self.assertRaises(ValueError):
            r.answer_text(1, m.id, "text")  # a multiple-choice question takes a choice
        with self.assertRaises(ValueError):
            r.answer_text(1, t.id, "x" * 4001)

    def test_theory_is_not_graded_here_and_does_not_change_the_score(self):
        r = self.make()
        r.start(0)
        for q in r.questions:
            if q.type == "mcq":
                r.answer(5, q.id, correct_positions(r, q))
            else:
                r.answer_text(5, q.id, "An answer")
        res = r.submit(9)
        self.assertEqual((res.correct, res.total, res.theory_total, res.theory_answered), (5, 5, 3, 3))

    def test_the_candidate_sees_their_saved_text_and_no_rubric(self):
        r = self.make()
        r.start(0)
        t = next(q for q in r.questions if q.type == "theory")
        r.answer_text(1, t.id, "my answer")
        v = next(x for x in r.candidate_view(2) if x["id"] == t.id)
        self.assertEqual((v["type"], v["answer_text"], v["options"]), ("theory", "my answer", []))
        self.assertNotIn("rubric", v)

    def test_state_survives_saving_and_loading_with_typed_answers(self):
        r = self.make()
        r.start(0)
        t = next(q for q in r.questions if q.type == "theory")
        r.answer_text(1, t.id, "kept")
        r.submit(2)
        back = mcq_from_dict(mcq_to_dict(r))
        self.assertEqual((back.texts, back.result.theory_answered, back.theory_total), ({t.id: "kept"}, 1, 3))


class CodingRoundTests(unittest.TestCase):
    def make(self, pick=2):
        return CodingRound(tasks_for("abc", 3), pick, 1800, 300, FakeRunner())

    def test_three_tasks_are_offered_in_a_stable_order(self):
        self.assertEqual([t.id for t in tasks_for("abc", 3)], [t.id for t in tasks_for("abc", 3)])
        self.assertEqual({t.id for t in tasks_for("abc", 3)}, {t.id for t in SEED_TASKS})

    def test_work_is_kept_per_task_when_switching(self):
        r = self.make()
        r.start(0)
        a, b, c = r.order
        r.save(10, a, "code A GOOD")
        r.save(20, b, "code B")
        r.save(30, a, "code A GOOD v2")
        self.assertEqual((r.work[a].saved_code, r.work[b].saved_code, r.work[c].saved_code), ("code A GOOD v2", "code B", r.work[c].task.starter_code))

    def test_only_the_final_two_are_graded(self):
        r = self.make()
        r.start(0)
        a, b, c = r.order
        for t in (a, b, c):
            r.save(5, t, "GOOD " + t)
        r.set_final(6, [a, c])
        r.submit(7)
        self.assertTrue(r.done)
        self.assertEqual(r.final, [a, c])
        self.assertIsNotNone(r.work[a].submission)
        self.assertIsNone(r.work[b].submission)  # never graded, never scored
        self.assertIsNotNone(r.work[c].submission)

    def test_marking_more_than_the_allowed_number_is_refused(self):
        r = self.make()
        r.start(0)
        with self.assertRaises(ValueError):
            r.set_final(1, list(r.order))
        r.set_final(1, [r.order[0]])
        r.set_final(2, [r.order[1], r.order[2]])  # marks can change until submit
        self.assertEqual(r.final, [r.order[1], r.order[2]])

    def test_fewer_marked_are_topped_up_with_the_most_recently_edited(self):
        r = self.make()
        r.start(0)
        a, b, c = r.order
        r.save(10, a, "A1")
        r.save(50, c, "C1")
        r.save(30, b, "B1")
        r.set_final(60, [a])
        r.submit(70)
        self.assertEqual(r.final, [a, c])  # c was edited after b
        none_marked = self.make()
        none_marked.start(0)
        none_marked.save(5, none_marked.order[1], "x")
        none_marked.submit(9)
        self.assertEqual(len(none_marked.final), 2)
        self.assertIn(none_marked.order[1], none_marked.final)

    def test_time_up_grades_automatically_after_the_short_allowance(self):
        r = self.make()
        r.start(0)
        r.save(100, r.order[0], "GOOD")
        r.tick(1800)
        with self.assertRaises(ValueError):
            r.save(1805, r.order[0], "late")
        r.tick(1800 + 16)
        self.assertTrue(r.done and r.auto_submitted)
        self.assertEqual(len(r.final), 2)

    def test_the_hand_in_at_time_up_is_accepted_within_the_short_allowance(self):
        r = self.make()
        r.start(0)
        r.tick(1800)
        r.save(1803, r.order[0], "GOOD at the buzzer", grace=True)  # what the browser sends when the timer reaches zero
        r.submit(1804, [r.order[0]])
        self.assertTrue(r.done and not r.auto_submitted)
        self.assertEqual(r.work[r.order[0]].submission.code, "GOOD at the buzzer")

    def test_run_is_rate_limited_per_task(self):
        r = self.make()
        r.start(0)
        r.run_visible(10, r.order[0], "GOOD")
        with self.assertRaises(PermissionError):
            r.run_visible(10.5, r.order[0], "GOOD")
        r.run_visible(10.5, r.order[1], "GOOD")  # another task has its own limit

    def test_submit_before_start_and_unknown_task_are_refused(self):
        r = self.make()
        with self.assertRaises(ValueError):
            r.submit(1)
        r.start(0)
        with self.assertRaises(ValueError):
            r.save(1, "nope", "x")

    def test_state_survives_saving_and_loading(self):
        r = self.make()
        r.start(0)
        r.save(10, r.order[0], "GOOD")
        r.set_final(11, [r.order[0]])
        r.submit(12)
        back = coding_round_from_dict(coding_round_to_dict(r), FakeRunner())
        self.assertEqual((back.order, back.final, back.done), (r.order, r.final, True))
        self.assertEqual(back.work[r.order[0]].submission.hidden_passed, r.work[r.order[0]].submission.hidden_passed)


def invite_session(c, **overrides):
    role = c.post("/roles", json={"job_description": JD, "title": "Java L2", "skills": ["java", "sql"], "level": 2, "overrides": overrides}).json()
    now = datetime.now(timezone.utc).isoformat()
    inv = c.post("/roles/%s/invitations" % role["id"],
                 json={"candidate_name": "Rahul", "candidate_email": "r@example.com", "slot_start": now}).json()
    session = c.post("/candidate/redeem", json={"token": inv["token"]}).json()
    agree(c, session["session_id"])
    return session


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class StandardPlanApiTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def test_redeem_describes_the_sixty_minute_plan(self):
        s = invite_session(self.c)
        self.assertEqual([(r["id"], r["minutes"]) for r in s["rounds"]], [("mcq", 15), ("scenario", 15), ("coding", 30)])
        self.assertEqual(s["total_minutes"], 60)
        self.assertEqual(s["rounds"][2]["count"], 3)
        self.assertEqual(s["rounds"][2]["pick"], 2)
        self.assertEqual(s["answer_window_seconds"], 300)  # three scenario questions of five minutes

    def test_the_rounds_must_be_done_in_order(self):
        sid = invite_session(self.c)["session_id"]
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 409)  # multiple choice first
        self.assertEqual(self.c.post("/sessions/%s/coding/start" % sid).status_code, 409)

    def test_multiple_choice_round_end_to_end_without_leaking_answers(self):
        sid = invite_session(self.c)["session_id"]
        st = self.c.post("/sessions/%s/mcq/start" % sid).json()
        self.assertEqual(st["total"], 8)
        self.assertGreater(st["window"]["remaining"], 890)  # fifteen minutes
        for v in st["questions"]:
            self.assertFalse({"answer", "correct", "rubric"} & set(v))  # no answer key, correct option or rubric leaves the server
        q = next(x for x in st["questions"] if x["type"] == "mcq")  # the order is shuffled per candidate
        self.assertEqual(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": q["id"], "choices": [0]}).json()["answered"], 1)
        again = self.c.get("/sessions/%s/mcq" % sid).json()
        self.assertEqual(next(x for x in again["questions"] if x["id"] == q["id"])["selected"], [0])  # a refresh keeps the answer
        self.assertEqual(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": "nope", "choices": [0]}).status_code, 409)
        done = self.c.post("/sessions/%s/mcq/submit" % sid).json()
        self.assertTrue(done["submitted"])
        self.assertNotIn("correct", str(done))  # the candidate is not told the score
        self.assertEqual(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": q["id"], "choices": [1]}).status_code, 409)
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % sid).status_code, 200)  # scenario round opens

    def test_full_sixty_minute_flow_scores_mcq_and_the_two_final_coding_tasks(self):
        from app.core.runner import NodeRunner
        if not NodeRunner().available():
            self.skipTest("Node 22+ not available")
        sid = invite_session(self.c)["session_id"]
        self.c.post("/sessions/%s/mcq/start" % sid)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        n = 0
        while True:
            self.c.post(base + "/window")
            st = self.c.post(base + "/answer", json={"transcript": "a thorough answer because it matters, " * 3, "source": "typed"}).json()
            n += 1
            if st["phase"] == "done":
                break
        self.assertEqual(n, 3)  # three scenario questions
        cs = self.c.post("/sessions/%s/coding/start" % sid).json()
        self.assertEqual((cs["kind"], cs["pick"], len(cs["tasks"])), ("round", 2, 3))
        self.assertNotIn("hidden_tests", str(cs))
        self.assertEqual(self.c.post("/sessions/%s/coding/submit" % sid, json={}).status_code, 409)  # mark 2 first
        ids = [t["id"] for t in cs["tasks"]]
        self.assertEqual(self.c.put("/sessions/%s/coding/final" % sid, json={"task_ids": ids}).status_code, 409)  # three is too many
        solutions = {"two-sum": "function twoSum(n,t){const m=new Map();for(let i=0;i<n.length;i++){if(m.has(t-n[i]))return [m.get(t-n[i]),i];m.set(n[i],i);}}",
                     "balanced-brackets": "function isBalanced(s){const p={')':'(',']':'[','}':'{'};const st=[];for(const c of s){if('([{'.includes(c))st.push(c);else if(p[c]&&st.pop()!==p[c])return false;}return st.length===0;}"}
        for t in cs["tasks"]:  # work on all three, switching around
            code = solutions.get(t["id"], t["saved_code"])
            self.assertEqual(self.c.put("/sessions/%s/coding/code" % sid, json={"task_id": t["id"], "code": code}).status_code, 200)
        good = [i for i in ids if i in solutions]
        self.assertEqual(self.c.put("/sessions/%s/coding/final" % sid, json={"task_ids": good}).json()["final"], sorted(good, key=ids.index))
        done = self.c.post("/sessions/%s/coding/submit" % sid, json={}).json()
        self.assertTrue(done["submitted"])
        graded = [t for t in done["tasks"] if "submission" in t]
        self.assertEqual(sorted(t["id"] for t in graded), sorted(good))
        for t in graded:
            self.assertEqual(t["submission"]["visible_passed"], t["submission"]["visible_total"])
        detail = self.c.get("/sessions/%s/detail" % sid).json()
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(len(detail["coding"]["tasks"]), 3)
        self.assertEqual(sorted(t["task"]["id"] for t in detail["coding"]["tasks"] if t["final"]), sorted(good))
        self.assertEqual(detail["mcq"]["total"], 8)
        self.assertEqual(self.c.post("/sessions/%s/scorecard/score" % sid).status_code, 200)
        view = self.c.get("/sessions/%s/scorecard" % sid).json()
        kinds = [i["kind"] for i in view["items"]]
        self.assertEqual(kinds.count("coding"), 2)  # the unmarked task is not scored
        self.assertGreaterEqual(kinds.count("mcq"), 1)
        self.assertEqual(kinds.count("interview"), 3)

    def test_status_shows_the_multiple_choice_stage_and_the_dashboard_counts_it(self):
        sid = invite_session(self.c)["session_id"]
        self.c.post("/sessions/%s/mcq/start" % sid)
        rows = self.c.get("/dashboard").json()
        row = next(r for r in rows["candidates"] if r["session_id"] == sid)
        self.assertEqual(row["status"], "mcq")
        self.assertEqual(row["mcq"]["total"], 8)
        self.assertEqual(rows["stats"]["in_progress"], 1)

    def test_a_role_without_multiple_choice_questions_skips_that_round(self):
        for kind in ("mcq", "theory"):
            for q in self.c.get("/question-bank", params={"type": kind}).json()["questions"]:
                self.c.post("/question-bank/%s/status" % q["id"], json={"status": "retired"})
        s = invite_session(self.c)
        self.assertEqual([r["id"] for r in s["rounds"]], ["scenario", "coding"])
        self.assertEqual(self.c.post("/sessions/%s/interview/start" % s["session_id"]).status_code, 200)
        self.assertEqual(self.c.get("/sessions/%s/mcq" % s["session_id"]).status_code, 404)

    def test_demo_sample_data_shows_the_new_plan(self):
        from app.core.runner import NodeRunner
        if not NodeRunner().available():
            self.skipTest("Node 22+ not available")
        self.assertEqual(self.c.post("/demo/sandbox/seed").status_code, 200)
        rows = self.c.get("/demo/dashboard").json()["candidates"]
        done = [r for r in rows if r["status"] == "completed"]
        self.assertTrue(done)
        for r in done:
            self.assertEqual(r["mcq"]["total"], 8)
            self.assertIsNotNone(r["mcq"]["correct"])
            self.assertEqual(r["coding"]["task"].count(","), 1)  # two final questions
        detail = self.c.get("/demo/sessions/%s/detail" % done[0]["session_id"]).json()
        self.assertEqual(len(detail["coding"]["tasks"]), 3)
        self.assertEqual(sum(1 for t in detail["coding"]["tasks"] if t["final"]), 2)
        self.assertEqual(detail["mcq"]["total"], 8)
        self.assertGreaterEqual(len(self.c.get("/demo/dashboard").json()["status_breakdown"]), 7)

    def test_first_round_is_three_multiple_choice_and_five_theory_questions(self):
        sid = invite_session(self.c)["session_id"]
        qs = self.c.post("/sessions/%s/mcq/start" % sid).json()["questions"]
        self.assertEqual(sorted(q["type"] for q in qs), ["mcq"] * 3 + ["theory"] * 5)
        st = self.c.get("/sessions/%s/mcq" % sid).json()
        self.assertEqual((st["total"], st["mcq_total"], st["theory_total"]), (8, 3, 5))
        sess = self.c.post("/roles", json={"job_description": JD, "title": "x", "skills": ["java"], "level": 2}).json()
        self.assertEqual(sess["coverage_gaps"], [])

    def test_theory_answer_through_the_api_then_rated_on_the_scorecard(self):
        sid = invite_session(self.c)["session_id"]
        qs = self.c.post("/sessions/%s/mcq/start" % sid).json()["questions"]
        t = next(q for q in qs if q["type"] == "theory")
        r = self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": t["id"], "text": "Because it is clearer and safer to reason about, for example in tests."})
        self.assertEqual(r.json()["answered"], 1)
        kept = next(q for q in self.c.get("/sessions/%s/mcq" % sid).json()["questions"] if q["id"] == t["id"])
        self.assertIn("clearer", kept["answer_text"])  # a refresh keeps the typed answer
        m = next(q for q in qs if q["type"] == "mcq")
        self.assertEqual(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": m["id"], "text": "text"}).status_code, 409)
        self.assertEqual(self.c.put("/sessions/%s/mcq/answer" % sid, json={"question_id": t["id"], "choices": [0]}).status_code, 409)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        detail = self.c.get("/sessions/%s/detail" % sid).json()["mcq"]
        shown = next(q for q in detail["questions"] if q["id"] == t["id"])
        self.assertEqual((shown["type"], shown["is_correct"]), ("theory", None))
        self.assertIn("clearer", shown["answer_text"])
        self.assertEqual((detail["total"], detail["mcq_total"], detail["theory_total"]), (8, 3, 5))
        self.assertEqual(self.c.post("/sessions/%s/scorecard/score" % sid).status_code, 200)
        items = self.c.get("/sessions/%s/scorecard" % sid).json()["items"]
        theory = [i for i in items if i["kind"] == "theory"]
        self.assertEqual([i["question_id"] for i in theory], [t["id"]])  # only answered theory questions are scored
        self.assertEqual(len(theory[0]["rubric"]), 4)

    def test_the_roles_skills_decide_the_questions_not_the_candidates(self):
        role = self.c.post("/roles", json={"job_description": JD, "title": "Java L2", "skills": ["java"], "level": 2}).json()
        now = datetime.now(timezone.utc).isoformat()
        inv = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Asha", "candidate_email": "a@example.com",
                                                                     "slot_start": now, "skills": ["Python", "python", "SQL"]}).json()
        sid = self.c.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]
        agree(self.c, sid)
        qs = self.c.post("/sessions/%s/mcq/start" % sid).json()["questions"]
        self.assertTrue({q["skill"] for q in qs} <= {"java", "general"})  # the role asks about java, whatever the resume says
        self.assertIn("java", {q["skill"] for q in qs})
        detail = self.c.get("/sessions/%s/detail" % sid).json()
        self.assertEqual(detail["candidate"]["skills"], ["python", "sql"])  # kept for reference (lower case, no duplicates)
        too_many = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "B", "candidate_email": "b@example.com",
                                                                          "slot_start": now, "skills": ["s%d" % i for i in range(16)]})
        self.assertEqual(too_many.status_code, 422)

    def test_without_candidate_skills_nothing_changes_the_questions_follow_the_role(self):
        sid = invite_session(self.c)["session_id"]
        detail = self.c.get("/sessions/%s/detail" % sid).json()
        self.assertEqual((detail["candidate"]["skills"], detail["role"]["skills"]), ([], ["java", "sql"]))

    def test_the_round_keeps_eight_questions_when_the_bank_has_no_theory_questions(self):
        for q in self.c.get("/question-bank", params={"type": "theory"}).json()["questions"]:
            self.c.post("/question-bank/%s/status" % q["id"], json={"status": "retired"})
        sid = invite_session(self.c)["session_id"]
        qs = self.c.post("/sessions/%s/mcq/start" % sid).json()["questions"]
        self.assertEqual((len(qs), {q["type"] for q in qs}), (8, {"mcq"}))


if __name__ == "__main__":
    unittest.main()
