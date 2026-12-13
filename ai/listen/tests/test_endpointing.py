"""The listener's end-of-answer rules, each checked with simulated speech and silence (no audio, no models). The silence rules are
checked with auto_end=True; the default (silence never ends an answer) has its own tests at the bottom."""
import unittest

from ai.listen.endpointing import CUT, END, STILL_LISTENING, Endpointer, ListenSettings, only_fillers, sounds_complete, sounds_unfinished


def run(plan, texts, settings=None):
    """plan: [(is_speech, milliseconds)]. texts: the transcript after each piece is cut (like Whisper would return).
    Returns [(time_ms, kind, reason)] for every action."""
    ep = Endpointer(settings or ListenSettings(auto_end=True))  # the silence rules only exist with auto_end; the default is tested at the bottom
    out, cuts = [], 0
    for speech, ms in plan:
        for _ in range(ms // ep.settings.frame_ms):
            for a in ep.frame(speech):
                out.append((ep.now_ms, a.kind, a.reason))
                if a.kind == CUT:
                    ep.set_text(texts[min(cuts, len(texts) - 1)])
                    cuts += 1
            if ep.ended:
                return out
    return out


def end_of(actions):
    return next(((t, r) for t, k, r in actions if k == END), None)


class TextRulesTests(unittest.TestCase):
    def test_text_helpers(self):
        self.assertTrue(only_fillers("Um, uh..."))
        self.assertFalse(only_fillers("um I would"))
        self.assertTrue(sounds_unfinished("I would check the logs and"))
        self.assertTrue(sounds_unfinished("because..."))
        self.assertTrue(sounds_complete("I would check the logs."))
        self.assertFalse(sounds_complete("I would check the logs because."))


class EndOfAnswerTests(unittest.TestCase):
    def test_a_cough_or_click_does_not_start_the_answer(self):
        # one short burst at 2 s, then silence, and Whisper hears no words: the full wait for a first word still applies (20 s + 20 s)
        acts = run([(False, 2000), (True, 96), (False, 60000)], [""])
        t, reason = end_of(acts)
        self.assertEqual(reason, "no_response")
        self.assertTrue(t >= 39000, t)

    def test_real_speech_still_counts_after_a_quarter_of_a_second(self):
        t, reason = end_of(run([(False, 1000), (True, 600), (False, 12000)], ["hello there"]))
        self.assertEqual(reason, "silence")

    def test_a_thinking_pause_after_a_long_answer_is_not_cut_off_quickly(self):
        text = "I would profile the job first, find the slow query and add an index."
        acts = run([(True, 5000), (False, 1200)], [text])  # 1.2 s of silence used to end it
        self.assertEqual([k for _, k, _ in acts if k == "end"], [])

    def test_a_300_ms_pause_sends_the_piece_once(self):
        acts = run([(True, 2000), (False, 1500), (True, 1000), (False, 2500)], ["I would check", "I would check the logs"])
        cuts = [t for t, k, _ in acts if k == CUT]
        self.assertEqual(len(cuts), 2)
        self.assertTrue(2300 <= cuts[0] <= 2340, cuts)

    def test_normal_end_after_2_seconds_of_silence(self):
        t, reason = end_of(run([(True, 3000), (False, 5000)], ["I would profile the job first"]))
        self.assertEqual(reason, "silence")
        self.assertTrue(4990 <= t <= 5050, t)  # 3000 ms of speech + 2000 ms of silence

    def test_quick_end_when_the_answer_sounds_complete(self):
        text = "I would profile the job first, find the slow query and add an index."
        t, reason = end_of(run([(True, 5000), (False, 4000)], [text]))
        self.assertEqual(reason, "quick")
        self.assertTrue(6490 <= t <= 6550, t)  # 5000 ms of speech + 1500 ms

    def test_short_complete_answers_wait_the_normal_time(self):
        self.assertEqual(end_of(run([(True, 1500), (False, 4000)], ["I would restart it."]))[1], "silence")

    def test_unfinished_sentence_waits_3_5_seconds(self):
        t, reason = end_of(run([(True, 3000), (False, 5000)], ["I would profile the job because"]))
        self.assertEqual(reason, "unfinished")
        self.assertTrue(6490 <= t <= 6550, t)

    def test_only_um_waits_6_seconds_to_think(self):
        t, reason = end_of(run([(True, 800), (False, 8000)], ["Um, uh."]))
        self.assertEqual(reason, "think")
        self.assertTrue(6790 <= t <= 6850, t)

    def test_no_speech_prompts_once_then_ends(self):
        acts = run([(False, 45000)], [""])
        prompts = [t for t, k, _ in acts if k == STILL_LISTENING]
        self.assertEqual(len(prompts), 1)
        self.assertTrue(19990 <= prompts[0] <= 20050, prompts)
        t, reason = end_of(acts)
        self.assertEqual(reason, "no_response")
        self.assertTrue(39990 <= t <= 40100, t)

    def test_speaking_after_the_prompt_continues_normally(self):
        acts = run([(False, 21000), (True, 2000), (False, 3000)], ["I would check the logs"])
        self.assertEqual([k for _, k, _ in acts].count(STILL_LISTENING), 1)
        self.assertEqual(end_of(acts)[1], "silence")

    def test_20_seconds_of_talk_without_a_pause_is_sent_anyway(self):
        acts = run([(True, 25000)], ["a long answer"])
        cuts = [t for t, k, _ in acts if k == CUT]
        self.assertTrue(cuts and 19990 <= cuts[0] <= 20300, cuts)  # 20 s after the first counted speech (250 ms in)

    def test_the_answer_window_is_the_longest_possible_answer(self):
        acts = run([(True, 40000)], ["still talking"], ListenSettings(max_seconds=30))
        t, reason = end_of(acts)
        self.assertEqual(reason, "max_time")
        self.assertTrue(29990 <= t <= 30050, t)
        self.assertEqual(acts[-2][1], CUT)  # the last words are sent before the end


class ManualEndTests(unittest.TestCase):
    """The default: an answer ends only when the candidate presses Finish or the time limit is reached. Silence never ends it."""

    def test_the_default_is_manual(self):
        self.assertFalse(ListenSettings().auto_end)

    def test_silence_never_ends_an_answer(self):
        text = "I would profile the job first, find the slow query and add an index."
        # a complete answer, then two full minutes of silence: nothing ends it (with auto_end it ended 1.5 s after the last word)
        acts = run([(True, 5000), (False, 120000)], [text], ListenSettings(max_seconds=300))
        self.assertIsNone(end_of(acts))

    def test_a_short_pause_or_a_long_one_does_not_end_it(self):
        for pause_ms in (1500, 2500, 4000, 8000):
            acts = run([(True, 3000), (False, pause_ms), (True, 3000)], ["I would profile the job because", "and then add an index"], ListenSettings(max_seconds=300))
            self.assertIsNone(end_of(acts), pause_ms)

    def test_pieces_are_still_sent_after_each_pause_so_the_captions_keep_up(self):
        acts = run([(True, 2000), (False, 1500), (True, 1000), (False, 2500)], ["I would check", "I would check the logs"], ListenSettings(max_seconds=300))
        self.assertEqual(len([1 for _, k, _ in acts if k == CUT]), 2)

    def test_it_still_ends_when_the_time_limit_is_reached(self):
        acts = run([(True, 5000), (False, 40000)], ["I would profile the job first."], ListenSettings(max_seconds=30))
        t, reason = end_of(acts)
        self.assertEqual(reason, "max_time")
        self.assertTrue(29900 <= t <= 30100, t)

    def test_no_speech_at_all_prompts_once_and_keeps_waiting(self):
        acts = run([(False, 100000)], [""], ListenSettings(max_seconds=300))
        self.assertEqual(len([1 for _, k, _ in acts if k == STILL_LISTENING]), 1)  # "Take your time. I'm still listening." once
        self.assertIsNone(end_of(acts))  # and no ending: with auto_end it ended after 40 s as "no_response"

    def test_with_auto_end_switched_on_silence_does_end_it(self):
        acts = run([(True, 3000), (False, 5000)], ["I would profile the job first"], ListenSettings(auto_end=True))
        self.assertEqual(end_of(acts)[1], "silence")


if __name__ == "__main__":
    unittest.main()
