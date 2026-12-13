"""Editing roles, listing them, and choosing the interview mode when a candidate is invited."""
import itertools
import unittest
from datetime import datetime, timezone

from helpers import HAVE_API, cleanup, make_client, JD, agree

NO_KNOWLEDGE_ROUND = {"mcq_count": 0, "theory_count": 0}


_people = itertools.count(1)


def invite(c, role_id, **extra):
    # a different person each time: the same email cannot be on the same requirement twice
    body = {"candidate_name": "Rahul", "candidate_email": "r%d@example.com" % next(_people), "slot_start": datetime.now(timezone.utc).isoformat(), **extra}
    return c.post("/roles/%s/invitations" % role_id, json=body)


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class RoleEditingTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def make_role(self, title="Backend engineer", **extra):
        return self.c.post("/roles", json={"job_description": JD, "title": title, "skills": ["python"], "level": 2, **extra}).json()

    def test_roles_are_listed_newest_first_with_how_many_were_invited(self):
        first, second = self.make_role("First"), self.make_role("Second")
        self.assertEqual(invite(self.c, first["id"]).status_code, 200)
        roles = self.c.get("/roles").json()["roles"]
        self.assertEqual([r["title"] for r in roles], ["Second", "First"])
        self.assertEqual({r["title"]: r["invited"] for r in roles}, {"First": 1, "Second": 0})
        one = self.c.get("/roles/%s" % first["id"]).json()
        self.assertEqual((one["skills"], one["level"], one["invited"]), (["python"], 2, 1))
        self.assertEqual(one["coding_languages"], ["javascript"])
        self.assertEqual(self.c.get("/roles/nope").status_code, 404)

    def test_a_role_can_be_edited_and_the_change_shows_everywhere(self):
        role = self.make_role()
        r = self.c.put("/roles/%s" % role["id"], json={"job_description": JD, "title": "  Platform engineer ", "skills": ["Java", "java", "SQL", ""], "level": 3,
                                                        "notes": "Needs on-call", "cluster": "Backend-Java"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["title"], "Platform engineer")
        got = self.c.get("/roles/%s" % role["id"]).json()
        self.assertEqual((got["title"], got["skills"], got["level"], got["notes"], got["cluster"]),
                         ("Platform engineer", ["java", "sql"], 3, "Needs on-call", "backend-java"))
        self.assertEqual([x["title"] for x in self.c.get("/dashboard").json()["roles"]], ["Platform engineer"])
        audit = [a for a in self.c.app.state.contexts["prod"].store.audit_entries() if a["action"] == "role.update"]
        self.assertEqual(len(audit), 1)

    def test_editing_an_unknown_role_or_with_a_bad_value_is_refused(self):
        role = self.make_role()
        self.assertEqual(self.c.put("/roles/nope", json={"job_description": JD, "title": "x"}).status_code, 404)
        self.assertEqual(self.c.put("/roles/%s" % role["id"], json={"job_description": JD, "title": ""}).status_code, 422)
        self.assertEqual(self.c.put("/roles/%s" % role["id"], json={"job_description": JD, "title": "x", "level": 9}).status_code, 422)
        self.assertEqual(self.c.put("/roles/%s" % role["id"], json={"job_description": JD, "title": "x", "overrides": {"coding_languages": ["cobol"]}}).status_code, 422)
        self.assertEqual(self.c.get("/roles/%s" % role["id"]).json()["title"], "Backend engineer")  # nothing half-saved

    def test_a_candidate_who_has_started_keeps_the_settings_they_were_given(self):
        role = self.make_role(overrides=NO_KNOWLEDGE_ROUND)
        token = invite(self.c, role["id"]).json()["token"]
        sid = self.c.post("/candidate/redeem", json={"token": token}).json()["session_id"]
        agree(self.c, sid)
        self.c.put("/roles/%s" % role["id"], json={"job_description": JD, "title": "Changed", "skills": ["python"], "overrides": {"scenario_count": 4}})
        self.assertEqual(self.c.get("/sessions/%s/detail" % sid).json()["interview"]["total_questions"], 3)  # the plan it started with


class FakeWriter:
    """Stands in for the AI question writer: the same calls, canned questions, and a record of what it was asked."""
    name = "fake"

    def __init__(self, fail_next=0, fail_start=False):
        self.briefs, self.histories = [], []
        self.fail_next, self.fail_start = fail_next, fail_start

    def knowledge_round(self, brief, mcq_count, theory_count):
        from app.core.adaptive import AdaptiveError
        from app.core.questions import Question
        if self.fail_start:
            raise AdaptiveError("down")
        self.briefs.append(brief)
        mcq = [Question("ad-m%d" % i, "Which option is right for question %d of this role?" % i, "python", brief.level, (), "mcq",
                        options=("a", "b", "c", "d"), answer=(i % 4,)) for i in range(mcq_count)]
        theory = [Question("ad-t%d" % i, "Explain, in a few sentences, how you would handle case %d." % i, "python", brief.level,
                           ("none", "some", "good", "excellent"), "theory") for i in range(theory_count)]
        return mcq + theory

    def first_scenario(self, brief):
        from app.core.questions import Question
        return (Question("ad-s0", "Your service is slow only at peak hours. Walk me through how you would find the cause.", "python", brief.level,
                         ("none", "some", "good", "excellent"), "scenario"), {"difficulty": 3, "assessment": "none", "move": "start", "reason": ""})

    def next_scenario(self, brief, history):
        from app.core.adaptive import AdaptiveError
        from app.core.questions import Question
        self.histories.append([(e.question.id, e.answer) for e in history])
        if self.fail_next:
            self.fail_next -= 1
            raise AdaptiveError("down")
        n = len(history)
        strong = len(history[-1].answer.split()) > 10
        move = "harder" if strong else "easier"
        return (Question("ad-s%d" % n, "A %s follow-on question number %d about the same system." % (move, n), "python", brief.level,
                         ("none", "some", "good", "excellent"), "scenario"),
                {"difficulty": 3 + n if strong else 2, "assessment": "strong" if strong else "weak", "move": move, "reason": "test"})


LONG_ANSWER = "I would profile first, then isolate the slow path, fix the cause, add monitoring and a regression test, and write it up."


def approved_bank(store, skill="python", per_level=12):
    """Plenty of approved questions at every level, so random choice has something to choose from."""
    from app.core.questions import Question
    qs = []
    for level in (1, 2, 3):
        for i in range(per_level):
            qs.append(Question("t-%s-m-%d-%d" % (skill, level, i), "Multiple choice %d at level %d" % (i, level), skill, level, (), "mcq",
                               options=("a", "b", "c", "d"), answer=(0,)))
            qs.append(Question("t-%s-t-%d-%d" % (skill, level, i), "Theory %d at level %d" % (i, level), skill, level, ("a", "b", "c", "d"), "theory"))
            qs.append(Question("t-%s-s-%d-%d" % (skill, level, i), "Scenario %d at level %d" % (i, level), skill, level, ("a", "b", "c", "d"), "scenario"))
    store.upsert_questions(qs, "test")


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class BankModeTests(unittest.TestCase):
    """Question bank mode: random questions, at the role's level, about the role's skills."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        approved_bank(self.ctx.store, "python")
        approved_bank(self.ctx.store, "sql")

    def role(self, level=2, skills=("python",)):
        return self.c.post("/roles", json={"job_description": JD, "title": "Backend", "skills": list(skills), "level": level}).json()

    def candidate(self, role, **extra):
        token = invite(self.c, role["id"], **extra).json()["token"]
        sid = self.c.post("/candidate/redeem", json={"token": token}).json()["session_id"]
        agree(self.c, sid)
        return sid

    def asked(self, sid):
        d = self.c.get("/sessions/%s/detail" % sid).json()
        return d, [q["id"] for q in d["mcq"]["questions"]]

    def test_the_mode_defaults_to_question_bank_and_a_bad_value_is_refused(self):
        role = self.role()
        self.assertEqual(invite(self.c, role["id"], interview_mode="robot").status_code, 422)
        sid = self.candidate(role)
        d, _ = self.asked(sid)
        self.assertEqual(d["role"]["mode"], "bank")

    def test_the_first_round_is_three_multiple_choice_and_five_theory_questions(self):
        d, _ = self.asked(self.candidate(self.role()))
        self.assertEqual((d["mcq"]["total"], d["mcq"]["mcq_total"], d["mcq"]["theory_total"]), (8, 3, 5))
        self.assertEqual(d["interview"]["total_questions"], 3)

    def test_questions_match_the_roles_level_and_skills_not_the_candidates(self):
        for level in (1, 3):
            role = self.role(level=level)
            d, _ = self.asked(self.candidate(role, skills=["sql"]))  # the resume says sql; the role says python
            self.assertEqual({q["level"] for q in d["mcq"]["questions"]}, {level})
            self.assertEqual({q["skill"] for q in d["mcq"]["questions"]}, {"python"})

    def test_different_candidates_for_one_role_get_different_questions(self):
        role = self.role()
        sets = {tuple(sorted(self.asked(self.candidate(role))[1])) for _ in range(6)}
        self.assertGreater(len(sets), 1)  # with 36 level-2 questions to choose from, six identical draws would be (almost) impossible

    def test_a_refresh_shows_the_same_questions(self):
        sid = self.candidate(self.role())
        first = self.asked(sid)[1]
        self.assertEqual(self.asked(sid)[1], first)

    def test_the_bank_falls_back_to_the_nearest_level_when_a_level_has_too_few_questions(self):
        approved_bank(self.ctx.store, "go", per_level=12)
        for q in self.c.get("/question-bank", params={"skill": "go", "limit": 1000}).json()["questions"]:
            if q["level"] != 1:
                self.c.post("/question-bank/%s/status" % q["id"], json={"status": "retired"})  # go has questions at level 1 only
        d, _ = self.asked(self.candidate(self.role(level=3, skills=("go",))))
        self.assertEqual(({q["level"] for q in d["mcq"]["questions"]}, d["mcq"]["total"]), ({1}, 8))  # nothing at level 3 or 2: the nearest there is


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class AdaptiveModeTests(unittest.TestCase):
    """Adaptive mode: the AI writes the questions from the role, its job description and the hiring manager's notes."""

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        self.ctx = self.c.app.state.contexts["prod"]
        self.writer = FakeWriter()
        self.ctx.writer = self.writer
        self.role = self.c.post("/roles", json={"job_description": "Build payment services in Java with Spring Boot and Kafka.", "title": "Payments engineer",
                                                "skills": ["java", "spring"], "secondary_skills": ["kafka"], "level": 3, "notes": "Needs incident experience."}).json()

    def start(self, **extra):
        token = invite(self.c, self.role["id"], interview_mode="adaptive", **extra).json()["token"]
        session = self.c.post("/candidate/redeem", json={"token": token}).json()
        agree(self.c, session["session_id"])
        return session

    def answer(self, sid, text):
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/window")
        return self.c.post(base + "/answer", json={"transcript": text, "source": "typed"}).json()

    def test_every_question_comes_from_the_writer_and_the_brief_is_the_role(self):
        s = self.start(skills=["python"])
        d = self.c.get("/sessions/%s/detail" % s["session_id"]).json()
        self.assertTrue(all(q["id"].startswith("ad-") for q in d["mcq"]["questions"]))  # none from the bank
        self.assertEqual((d["mcq"]["total"], d["mcq"]["mcq_total"], d["mcq"]["theory_total"]), (8, 3, 5))
        brief = self.writer.briefs[0]
        self.assertEqual((brief.title, brief.level, brief.skills), ("Payments engineer", 3, ("java", "spring")))  # the role's skills, not the candidate's
        self.assertEqual((brief.secondary_skills, brief.scenario_count), (("kafka",), 3))  # the writer gets both lists, to keep the 70/30 mix
        self.assertIn("Kafka", brief.job_description)
        self.assertEqual(brief.notes, "Needs incident experience.")
        self.assertEqual([(r["id"], r["minutes"], r.get("adaptive")) for r in s["rounds"]], [("mcq", 15, None), ("scenario", 15, True), ("coding", 30, None)])

    def test_a_strong_answer_gets_a_harder_next_question_and_a_weak_one_an_easier_one(self):
        sid = self.start()["session_id"]
        base = "/sessions/%s/interview" % sid
        # the knowledge round comes first
        self.c.post("/sessions/%s/mcq/start" % sid)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        st = self.c.post(base + "/start").json()
        self.assertEqual((st["phase"], st["total_questions"], st["turn"]["text"][:20]), ("asking", 3, "Your service is slow"))
        st = self.answer(sid, LONG_ANSWER)
        self.assertIn("harder follow-on question number 1", st["turn"]["text"])
        st = self.answer(sid, "No idea")
        self.assertIn("easier follow-on question number 2", st["turn"]["text"])
        self.assertEqual(self.writer.histories[1][-1], ("ad-s1", "No idea"))  # the writer saw every earlier question and answer
        st = self.answer(sid, LONG_ANSWER)
        self.assertEqual(st["phase"], "done")
        turns = self.c.get(base + "/transcript").json()
        self.assertEqual([t["adaptive"]["move"] for t in turns], ["start", "harder", "easier"])
        self.assertNotIn("adaptive", self.c.get(base).json().get("turn") or {})  # the candidate never sees why a question was chosen

    def test_when_the_next_question_cannot_be_written_the_candidate_waits_and_nothing_is_lost(self):
        self.writer.fail_next = 1
        sid = self.start()["session_id"]
        self.c.post("/sessions/%s/mcq/start" % sid)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        st = self.answer(sid, LONG_ANSWER)
        self.assertEqual((st["phase"], st["turn"]), ("preparing", None))
        self.assertEqual(self.c.get(base + "/transcript").json()[0]["transcript"], LONG_ANSWER)  # the answer is saved
        st = self.c.post(base + "/next").json()
        self.assertEqual(st["phase"], "asking")
        self.assertIn("follow-on question number 1", st["turn"]["text"])

    def test_if_the_questions_cannot_be_written_the_link_is_given_back(self):
        self.writer.fail_start = True
        token = invite(self.c, self.role["id"], interview_mode="adaptive").json()["token"]
        r = self.c.post("/candidate/redeem", json={"token": token})
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("Traceback", r.text)
        self.writer.fail_start = False
        self.assertEqual(self.c.post("/candidate/redeem", json={"token": token}).status_code, 200)  # the same link works once the writer is back

    def test_adaptive_needs_the_writer_and_a_job_description(self):
        self.ctx.writer = None
        r = invite(self.c, self.role["id"], interview_mode="adaptive")
        self.assertEqual(r.status_code, 422)
        self.assertIn("not set up", r.json()["detail"])
        self.assertTrue(self.c.get("/settings/defaults").json()["adaptive_available"] is False)
        self.ctx.writer = self.writer
        self.assertTrue(self.c.get("/settings/defaults").json()["adaptive_available"])
        role = self.ctx.store.get_role(self.role["id"])
        self.ctx.store.update_role(self.role["id"], {**role, "job_description": ""})  # a role made before descriptions were required
        r = invite(self.c, self.role["id"], interview_mode="adaptive")
        self.assertEqual(r.status_code, 422)
        self.assertIn("job description", r.json()["detail"])
        self.assertEqual(invite(self.c, self.role["id"]).status_code, 200)  # question bank mode still works for it

    def test_the_session_survives_a_restart_in_the_middle_of_the_adaptive_interview(self):
        sid = self.start()["session_id"]
        self.c.post("/sessions/%s/mcq/start" % sid)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        self.answer(sid, LONG_ANSWER)
        restarted = make_client(data_dir=self.c.data_dir)
        self.addCleanup(cleanup, restarted)
        restarted.app.state.contexts["prod"].writer = self.writer
        st = restarted.get(base).json()
        self.assertEqual((st["phase"], st["question_number"]), ("asking", 2))
        restarted.post(base + "/window")
        st = restarted.post(base + "/answer", json={"transcript": "No idea", "source": "typed"}).json()
        self.assertIn("easier follow-on question number 2", st["turn"]["text"])  # the flow carried on with its saved brief


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class ResumeEndpointTests(unittest.TestCase):
    RESUME = (b"Rahul Verma\nSenior Java Developer\nrahul.verma@example.com | +91 98765 43210\n\n"
              b"Skills: Java, Spring Boot, PostgreSQL, Kubernetes, Kafka\n")

    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)

    def test_a_resume_gives_the_name_email_phone_and_skills_for_a_person_to_check(self):
        r = self.c.post("/resume/parse", content=self.RESUME)
        self.assertEqual(r.status_code, 200)
        got = r.json()
        self.assertEqual((got["name"], got["email"]), ("Rahul Verma", "rahul.verma@example.com"))
        self.assertIn("98765", got["phone"].replace(" ", ""))
        self.assertIn("java", got["skills"])  # a skill the question bank can ask about
        self.assertIn("kafka", got["other_technologies"])  # mentioned, but no questions for it

    def test_nothing_is_stored_or_logged(self):
        self.c.post("/resume/parse", content=self.RESUME)
        store = self.c.app.state.contexts["prod"].store
        self.assertEqual([a["detail"] for a in store.audit_entries() if a["action"] == "resume.parse"], [{}])
        self.assertNotIn("rahul.verma", str(store.audit_entries()))

    def test_a_huge_upload_is_refused_as_it_arrives_not_after_it_was_all_read(self):
        """Like the resume upload, the parse endpoint stops at 5 MB, also when the upload has no declared size (sent in pieces)."""
        def pieces():
            for _ in range(7):
                yield b"x" * (1024 * 1024)  # 7 MB in 1 MB pieces, over the 5 MB limit
        self.assertEqual(self.c.post("/resume/parse", content=pieces()).status_code, 413)
        declared = self.c.post("/resume/parse", content=b"x" * (6 * 1024 * 1024))
        self.assertEqual(declared.status_code, 413)
        self.assertEqual(self.c.post("/resume/parse", content=self.RESUME).status_code, 200)  # a normal one still works

    def test_unreadable_or_empty_files_are_refused_with_a_plain_message(self):
        for body in (b"", bytes(range(256)) * 50):
            r = self.c.post("/resume/parse", content=body)
            self.assertEqual(r.status_code, 422)
            self.assertNotIn("Traceback", r.text)
