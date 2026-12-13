import unittest

from app.core.answer_window import CloseReason
from app.core.interview import FINALIZE_SECONDS, Interview, Phase
from app.core.questions import SEED_BANK, Question, coverage, coverage_gaps, select_questions
from app.core.settings import Settings


def make(mode="bank", count=4, skills=("python", "sql")):
    return Interview(select_questions(skills, count), Settings(), mode=mode)


class FakeFlow:
    """Writes the next question like the AI would, from what has been said so far."""

    def __init__(self, fail_times=0):
        self.decisions = [{"difficulty": 3, "assessment": "none", "move": "start", "reason": ""}]
        self.history_seen = []
        self.fail_times = fail_times

    def next(self, history):
        self.history_seen.append([(q.id, a) for q, a in history])
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("the model is down")
        n = len(history)
        self.decisions.append({"difficulty": 3 + n, "assessment": "strong", "move": "harder", "reason": "easy answer"})
        return Question("ad-%d" % n, "A harder question number %d about the same system" % n, "python", 2, ("a", "b", "c", "d"), "scenario")


LONG = ("I would profile first because guessing wastes time, then isolate the growth, fix the root cause, "
        "add monitoring and a regression check to the build, and write up what I learned for the team.")


class QuestionTests(unittest.TestCase):
    def test_selects_role_skills_first_and_general_only_to_fill_the_rest(self):
        qs = select_questions(["python", "sql"], 6)
        skills = [q.skill for q in qs]
        self.assertEqual(skills[:2], ["python", "sql"])  # the skills share the picks in turns
        first_general = skills.index("general")
        self.assertNotIn("python", skills[first_general:])  # once general questions start, no role-skill questions are left
        self.assertNotIn("sql", skills[first_general:])
        self.assertEqual(len({q.id for q in qs}), 6)
        self.assertEqual({q.skill for q in select_questions(["python", "sql"], 2)}, {"python", "sql"})  # no general question while skills have enough

    def test_questions_at_the_roles_level_come_first_and_a_fresh_random_draw_differs(self):
        import random
        bank = [Question("q%d-%d" % (lv, i), "Question %d at level %d" % (i, lv), "python", lv, ("a", "b", "c", "d"), "theory")
                for lv in (1, 2, 3) for i in range(10)]
        self.assertEqual({q.level for q in select_questions(["python"], 8, bank, 3, ("theory",))}, {3})
        self.assertEqual({q.level for q in select_questions(["python"], 12, bank, 3, ("theory",))}, {3, 2})  # then the next level
        draws = {tuple(q.id for q in select_questions(["python"], 5, bank, 2, ("theory",), rng=random.Random(seed))) for seed in range(8)}
        self.assertGreater(len(draws), 1)
        self.assertTrue(all(i.startswith("q2-") for d in draws for i in d))
        same = [tuple(q.id for q in select_questions(["python"], 5, bank, 2, ("theory",))) for _ in range(3)]
        self.assertEqual(len(set(same)), 1)  # without rng the choice is stable

    def test_never_returns_more_than_available(self):
        self.assertLessEqual(len(select_questions(["python"], 40)), len(SEED_BANK))

    def test_coverage_gaps_are_reported_not_raised(self):
        self.assertEqual(coverage_gaps(["python", "rust"]), ["rust"])
        self.assertEqual(coverage(["Python"])["python"], 2)
        # a role with an uncovered skill still gets a full question set from general questions
        self.assertEqual(len(select_questions(["rust"], 4)), 4)


class InterviewTests(unittest.TestCase):
    def test_bank_mode_asks_the_chosen_questions_one_after_another(self):
        iv = make(mode="bank")
        first = iv.start()
        self.assertEqual((iv.phase, iv.question_number, iv.total_questions), (Phase.ASKING, 1, 4))
        iv.open_window(100)
        self.assertEqual(iv.phase, Phase.ANSWERING)
        nxt = iv.submit(110, LONG)
        self.assertNotEqual(nxt.question_id, first.question_id)
        self.assertEqual(iv.question_number, 2)

    def test_adaptive_mode_writes_each_next_question_from_the_answers_so_far(self):
        flow = FakeFlow()
        first = Question("ad-first", "Describe how you would find the cause of a slow service.", "python", 2, ("a", "b", "c", "d"), "scenario")
        iv = Interview([first], Settings(), mode="adaptive", flow=flow, total=3)
        self.assertEqual((iv.start().question_id, iv.total_questions), ("ad-first", 3))
        iv.open_window(0)
        second = iv.submit(10, "I would profile it first")
        self.assertEqual(second.question_id, "ad-1")
        self.assertEqual(second.adaptive["move"], "harder")  # why this question was chosen is kept for the recruiter
        iv.open_window(20)
        third = iv.submit(30, "I would add tracing and compare")
        self.assertEqual(third.question_id, "ad-2")
        self.assertEqual(flow.history_seen[1], [("ad-first", "I would profile it first"), ("ad-1", "I would add tracing and compare")])
        iv.open_window(40)
        self.assertIsNone(iv.submit(50, "last answer"))
        self.assertEqual((iv.phase, len(iv.turns), iv.turns[0].adaptive["move"]), (Phase.DONE, 3, "start"))

    def test_adaptive_mode_waits_and_tries_again_when_the_next_question_cannot_be_written(self):
        flow = FakeFlow(fail_times=2)
        first = Question("ad-first", "Describe how you would find the cause of a slow service.", "python", 2, ("a", "b", "c", "d"), "scenario")
        iv = Interview([first], Settings(), mode="adaptive", flow=flow, total=3)
        iv.start()
        iv.open_window(0)
        self.assertIsNone(iv.submit(10, "I would profile it first"))
        self.assertEqual(iv.phase, Phase.PREPARING)  # the answer is saved, the candidate waits
        self.assertIsNone(iv.current)
        self.assertEqual(iv.turns[0].transcript, "I would profile it first")
        with self.assertRaises(ValueError):
            iv.submit(11, "a second try at the same answer")  # no retakes while waiting either
        self.assertIsNone(iv.prepare_next())
        self.assertEqual(iv.phase, Phase.PREPARING)  # still failing
        self.assertEqual(iv.prepare_next().question_id, "ad-1")
        self.assertEqual(iv.phase, Phase.ASKING)
        with self.assertRaises(ValueError):
            iv.prepare_next()  # nothing is being prepared any more

    def test_runs_to_done_and_keeps_transcript(self):
        iv = make(mode="bank", count=4)
        iv.start()
        for i in range(4):
            iv.open_window(i * 200)
            iv.submit(i * 200 + 10, "answer number %d with enough words to count" % i)
        self.assertEqual(iv.phase, Phase.DONE)
        self.assertIsNone(iv.current)
        self.assertEqual(len(iv.transcript()), 4)

    def test_answer_saved_once_no_retakes(self):
        iv = make(mode="bank")
        iv.start()
        iv.open_window(0)
        iv.submit(5, "first answer")
        with self.assertRaises(ValueError):
            iv.submit(6, "second try")  # next question has no window yet
        self.assertEqual(iv.transcript()[0]["transcript"], "first answer")

    def test_cannot_open_window_twice(self):
        iv = make()
        iv.start()
        iv.open_window(0)
        with self.assertRaises(ValueError):
            iv.open_window(1)

    def test_submit_before_window_opened_is_rejected(self):
        iv = make()
        iv.start()
        with self.assertRaises(ValueError):
            iv.submit(1, "hello")

    def test_window_timeout_then_finalize_allowance(self):
        iv = make(mode="bank")
        iv.start()
        iv.open_window(0)  # 120 s window
        self.assertEqual(iv.tick(121), ["closed"])
        self.assertEqual(iv.phase, Phase.AWAITING_ANSWER)
        iv.submit(121 + FINALIZE_SECONDS - 1, "text captured before the deadline")
        self.assertEqual(iv.transcript()[0]["window_close_reason"], CloseReason.TIMEOUT.value)

    def test_too_late_after_close_is_rejected(self):
        iv = make(mode="bank")
        iv.start()
        iv.open_window(0)
        with self.assertRaises(ValueError):
            iv.submit(120 + FINALIZE_SECONDS + 1, "way too late")

    def test_an_answer_whose_browser_is_gone_is_saved_with_what_the_server_heard(self):
        """A refresh or a closed tab during an answer: the window closes, nobody sends the answer, and a late one is refused. Without this the
        candidate would be stuck on the question for good."""
        iv = make(mode="bank")
        iv.start()
        iv.open_window(0)
        iv.tick(121)
        self.assertFalse(iv.overdue(121 + FINALIZE_SECONDS - 1))  # still inside the allowance: the browser may yet send it
        self.assertTrue(iv.overdue(121 + FINALIZE_SECONDS + 1))
        with self.assertRaises(ValueError):
            iv.submit(121 + FINALIZE_SECONDS + 1, "late from the browser")
        iv.finalize_late(121 + FINALIZE_SECONDS + 1, "what the server heard before the page went away")
        first = iv.transcript()[0]
        self.assertEqual((first["transcript"], first["no_response"], first["source"]), ("what the server heard before the page went away", False, "whisper"))
        self.assertEqual((iv.phase, iv.current.index), (Phase.ASKING, 1))  # the interview moved on

    def test_an_overdue_answer_with_nothing_heard_is_saved_as_no_answer(self):
        iv = make(mode="bank")
        iv.start()
        iv.open_window(0)
        iv.finalize_late(120 + FINALIZE_SECONDS + 5, "")
        self.assertTrue(iv.transcript()[0]["no_response"])

    def test_only_an_overdue_answer_can_be_saved_late(self):
        iv = make(mode="bank")
        iv.start()
        iv.open_window(0)
        with self.assertRaises(ValueError):
            iv.finalize_late(30, "too early: the window is still open")
        self.assertFalse(iv.overdue(30))

    def test_silence_is_recorded(self):
        iv = make()
        iv.start()
        iv.open_window(0)
        iv.submit(30, "   ")
        self.assertTrue(iv.transcript()[0]["no_response"])

    def test_bad_source_rejected(self):
        iv = make()
        iv.start()
        iv.open_window(0)
        with self.assertRaises(ValueError):
            iv.submit(5, "x", source="telepathy")


if __name__ == "__main__":
    unittest.main()
