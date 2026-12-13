import json
import unittest

from app.core.coding import CodingRound, tasks_for
from app.core.integrity import IntegrityMonitor
from app.core.interview import Interview, Phase
from app.core.questions import select_questions
from app.core.runner import TestResult
from app.core.serialize import (STATE_VERSION, monitor_from_dict, monitor_to_dict, settings_from_dict, settings_to_dict,
                                state_from_json, state_to_json, window_from_dict, window_to_dict)
from app.core.settings import Settings
from app.core.answer_window import AnswerWindow
from app.core.typing_analysis import InputEvent


class FakeRunner:
    def run(self, code, fn, tests):
        return [TestResult(i, i < 4, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]


def roundtrip(obj):
    """What the database does: through JSON text and back."""
    return json.loads(json.dumps(obj))


def make_state(coding=True):
    settings = Settings(looking_away_limit=3)
    iv = Interview(select_questions(["python", "sql"], 4), settings, 25)
    iv.start()
    iv.open_window(100.0)
    iv.submit(110.0, "I would measure first because guessing wastes time and then fix the cause.", "typed")
    monitor = IntegrityMonitor(settings)
    monitor.record("tab_switch", 5.0)
    monitor.record("looking_away", 20.0, 4.0)
    state = {"role_id": "r" * 32, "invitation_id": "i" * 32, "candidate_name": "Rahul", "candidate_email": "r@example.com",
             "extra_time_pct": 25, "started_at": 1000.0, "settings": settings, "monitor": monitor, "interview": iv,
             "setup": {"camera": True}, "video": {"next": 2, "bytes": 10, "chunks": 2, "start_offset": 1.5},
             "scorecard": None, "overrides": {"q": {"rating": 3}}, "decisions": [{"decision": "hold", "t": 1.0}]}
    if coding:
        c = CodingRound(tasks_for("abc", 3), 2, 1800, 300, FakeRunner(), 0, 25)
        c.start(200.0)
        first = c.order[0]
        c.save(205.0, first, "function twoSum(){}")
        c.log_input(first, [InputEvent(1.0, "paste", 200)])
        c.set_final(208.0, [first])
        c.submit(210.0)
        state["coding"] = c
    return state


class SerializeTests(unittest.TestCase):
    def test_settings_roundtrip_keeps_tuples(self):
        s = Settings(bands=((90, "A"), (0, "B")))
        back = settings_from_dict(roundtrip(settings_to_dict(s)))
        self.assertEqual(back, s)
        self.assertIsInstance(back.dimensions, tuple)

    def test_unknown_settings_keys_are_ignored(self):
        d = roundtrip(settings_to_dict(Settings()))
        d["setting_from_the_future"] = 1
        settings_from_dict(d)

    def test_window_roundtrip_at_every_stage(self):
        w = AnswerWindow(100, 15, 120, 10)
        for stage in range(4):
            if stage == 1:
                w.open(0)
            if stage == 2:
                w.pause(30)
            if stage == 3:
                w.tick(500)
            back = window_from_dict(roundtrip(window_to_dict(w)))
            self.assertEqual(window_to_dict(back), window_to_dict(w))
        self.assertAlmostEqual(back.duration, 110)  # extra time is kept, not applied twice

    def test_restored_window_keeps_counting(self):
        w = AnswerWindow(60, 15)
        w.open(0)
        back = window_from_dict(roundtrip(window_to_dict(w)))
        self.assertEqual(back.tick(50), ["warning"])
        self.assertEqual(back.tick(61), ["closed"])

    def test_monitor_roundtrip_keeps_counts_and_can_continue(self):
        m = IntegrityMonitor(Settings(tab_switch_limit=2))
        m.record("tab_switch", 1)
        back = monitor_from_dict(roundtrip(monitor_to_dict(m)))
        self.assertEqual(back.counts, m.counts)
        self.assertTrue(back.record("tab_switch", 2).ended)  # the limit still applies after a reload

    def test_full_state_roundtrip_matches_the_original(self):
        original = make_state()
        data = roundtrip(state_to_json(original))
        self.assertEqual(data["v"], STATE_VERSION)
        back = state_from_json(data, FakeRunner())
        self.assertEqual(roundtrip(state_to_json(back)), data)  # saving the restored state gives the same document
        self.assertEqual(back["interview"].phase, Phase.ASKING)
        self.assertEqual(back["interview"].question_number, 2)
        self.assertEqual(back["monitor"].counts, original["monitor"].counts)
        first = original["coding"].order[0]
        self.assertEqual(back["coding"].work[first].submission.hidden_passed, original["coding"].work[first].submission.hidden_passed)
        self.assertEqual(back["coding"].work[first].input_events[0].chars, 200)
        self.assertEqual(back["decisions"], original["decisions"])

    def test_restored_interview_continues_where_it_stopped(self):
        back = state_from_json(roundtrip(state_to_json(make_state(coding=False))), FakeRunner())
        iv = back["interview"]
        iv.open_window(300.0)
        iv.submit(310.0, "answer to the second question", "typed")
        self.assertEqual(iv.question_number, 3)

    def test_restored_state_does_not_share_nested_data_with_the_stored_document(self):
        data = roundtrip(state_to_json(make_state()))
        before = json.dumps(data, sort_keys=True)
        back = state_from_json(data, FakeRunner())
        back["video"]["next"] = 99
        back["decisions"].append({"decision": "advance"})
        back["overrides"]["x"] = 1
        self.assertEqual(json.dumps(data, sort_keys=True), before)  # the stored document is untouched

    def test_a_session_saved_by_the_removed_single_question_plan_loads_without_its_coding_step(self):
        data = roundtrip(state_to_json(make_state(coding=False)))
        data["coding"] = {"task_id": "two-sum", "window": {}, "started_at": 1.0, "saved_code": "", "last_run": 0.0,
                          "input_events": [], "submission": None}  # the old shape had no "kind"
        back = state_from_json(data, FakeRunner())
        self.assertNotIn("coding", back)
        self.assertEqual(back["candidate_name"], "Rahul")

    def test_state_without_coding(self):
        back = state_from_json(roundtrip(state_to_json(make_state(coding=False))), FakeRunner())
        self.assertNotIn("coding", back)

    def test_unknown_state_version_is_refused(self):
        data = roundtrip(state_to_json(make_state(coding=False)))
        data["v"] = 99
        with self.assertRaises(ValueError):
            state_from_json(data, FakeRunner())


if __name__ == "__main__":
    unittest.main()
