"""Tests for gaze.py with a synthetic face, so no camera or model is needed. Same cases as frontend/lib/gaze.test.ts."""
import unittest
from dataclasses import replace

from ai.face_gaze.gaze import (DEFAULT_GAZE, Baseline, GazeTracker, Metrics, Point, Sample, calibrate, compute_metrics,
                               is_looking_away)


def face(yaw=0.0, pitch=0.0, iris=0.0, blink=False):
    """A synthetic face. All shifts are relative to a face looking straight at the camera."""
    lm = [Point(0, 0)] * 478
    lm[234], lm[454] = Point(0.3, 0.5), Point(0.7, 0.5)  # cheeks, width 0.4
    lm[33], lm[133], lm[362], lm[263] = Point(0.36, 0.42), Point(0.46, 0.42), Point(0.54, 0.42), Point(0.64, 0.42)
    lm[152] = Point(0.5, 0.8)  # chin
    lm[1] = Point(0.5 + yaw * 0.4, 0.42 + 0.38 * (0.45 + pitch))  # nose tip
    lm[468], lm[473] = Point(0.41 + iris * 0.1, 0.42), Point(0.59 + iris * 0.1, 0.42)
    lid = 0.005 if blink else 0.02
    lm[159], lm[145] = Point(0.41, 0.42 - lid / 2), Point(0.41, 0.42 + lid / 2)
    lm[386], lm[374] = Point(0.59, 0.42 - lid / 2), Point(0.59, 0.42 + lid / 2)
    return lm


def sample_of(faces=1, **opts):
    return Sample(faces, compute_metrics(face(**opts)))


BASE = Baseline(yaw=0, pitch=0.45, iris_x=0.5)
AWAY = {"yaw": 0.3}


def run(tracker, plan, seconds):
    """Runs a tracker at 10 samples per second. Returns (time, event type, duration) for every event."""
    out = []
    for i in range(int(seconds * 10) + 1):
        t = i / 10
        out += [(t, e.type, e.duration) for e in tracker.update(t, plan(t))]
    return out


def between(t, a, b):
    return a <= t < b


class MetricsTests(unittest.TestCase):
    def test_a_face_looking_at_the_camera_measures_as_centred(self):
        m = compute_metrics(face())
        self.assertAlmostEqual(m.yaw, 0, places=9)
        self.assertAlmostEqual(m.iris_x, 0.5, places=9)
        self.assertAlmostEqual(m.pitch, 0.45, places=9)

    def test_turning_tilting_and_moving_the_irises_change_the_measurements(self):
        self.assertAlmostEqual(compute_metrics(face(yaw=0.2)).yaw, 0.2, places=9)
        self.assertAlmostEqual(compute_metrics(face(pitch=0.2)).pitch, 0.65, places=9)
        self.assertAlmostEqual(compute_metrics(face(iris=0.2)).iris_x, 0.7, places=9)

    def test_a_blink_drops_the_iris_reading_instead_of_reporting_a_false_gaze(self):
        self.assertIsNone(compute_metrics(face(blink=True)).iris_x)
        self.assertIsNone(compute_metrics(face()[:100]))  # too few landmarks


class CalibrationTests(unittest.TestCase):
    def test_uses_the_median_of_single_face_samples_and_needs_enough_of_them(self):
        good = [sample_of(yaw=0.3 if i == 0 else 0.01) for i in range(10)]  # one outlier
        self.assertAlmostEqual(calibrate(good).yaw, 0.01, places=9)
        self.assertIsNone(calibrate(good[:3]))
        self.assertIsNone(calibrate(good[:5] + [None, None, sample_of(2), sample_of(2), sample_of(2)]))  # only 5 usable


class LookingAwayTests(unittest.TestCase):
    def test_small_movements_are_not_looking_away_large_ones_are(self):
        def m(**o):
            return compute_metrics(face(**o))
        self.assertFalse(is_looking_away(m(yaw=0.05, pitch=0.03, iris=0.04), BASE))
        self.assertTrue(is_looking_away(m(yaw=0.3), BASE))
        self.assertTrue(is_looking_away(m(pitch=0.25), BASE))
        self.assertTrue(is_looking_away(m(iris=0.25), BASE))
        self.assertFalse(is_looking_away(Metrics(0, 0.45, None), BASE))  # no iris data: head only


class TrackerTests(unittest.TestCase):
    def test_a_candidate_who_keeps_looking_at_the_screen_produces_no_events(self):
        self.assertEqual(run(GazeTracker(DEFAULT_GAZE, BASE), lambda t: sample_of(), 60), [])

    def test_a_short_glance_under_3_seconds_is_ignored(self):
        events = run(GazeTracker(DEFAULT_GAZE, BASE), lambda t: sample_of(**(AWAY if between(t, 5, 7.5) else {})), 20)
        self.assertEqual(events, [])

    def test_looking_away_for_more_than_3_seconds_is_reported_once_with_a_3_second_duration(self):
        events = run(GazeTracker(DEFAULT_GAZE, BASE), lambda t: sample_of(**(AWAY if between(t, 5, 9) else {})), 20)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][1:], ("looking_away", 3))
        self.assertTrue(8 <= events[0][0] <= 8.5, "reported at %s" % events[0][0])

    def test_a_long_look_away_is_reported_again_every_10_seconds(self):
        events = run(GazeTracker(DEFAULT_GAZE, BASE), lambda t: sample_of(**(AWAY if t >= 5 else {})), 30)
        self.assertEqual([e[2] for e in events], [3, 10, 10])
        self.assertLess(abs(events[1][0] - events[0][0] - 10), 0.2)

    def test_a_brief_return_inside_the_grace_period_does_not_restart_the_clock(self):
        cfg = replace(DEFAULT_GAZE, smoothing=1)
        events = run(GazeTracker(cfg, BASE),
                     lambda t: sample_of(**({} if between(t, 6.5, 6.8) else AWAY if t >= 5 else {})), 12)
        self.assertEqual(len(events), 1)
        self.assertLess(events[0][0], 8.5)

    def test_looking_back_for_longer_than_the_grace_period_starts_a_new_episode(self):
        cfg = replace(DEFAULT_GAZE, smoothing=1)
        # 2.9 s away, 1 s back, 2.9 s away: neither stretch reaches 3 seconds
        split = run(GazeTracker(cfg, BASE),
                    lambda t: sample_of(**(AWAY if between(t, 5, 7.9) or between(t, 8.9, 11.8) else {})), 15)
        self.assertEqual(split, [])

    def test_no_face_for_3_seconds_is_logged_once_and_is_not_counted_as_looking_away(self):
        events = run(GazeTracker(DEFAULT_GAZE, BASE), lambda t: None if between(t, 5, 12) else sample_of(), 20)
        self.assertEqual([e[1] for e in events], ["no_face"])
        again = run(GazeTracker(DEFAULT_GAZE, BASE),
                    lambda t: None if between(t, 2, 6) or between(t, 10, 14) else sample_of(), 20)
        self.assertEqual([e[1] for e in again], ["no_face", "no_face"])

    def test_a_second_face_for_3_seconds_is_logged_once(self):
        events = run(GazeTracker(DEFAULT_GAZE, BASE), lambda t: sample_of(2 if between(t, 4, 12) else 1), 20)
        self.assertEqual([e[1] for e in events], ["multi_face"])

    def test_coming_back_after_a_look_away_allows_the_next_one_to_be_reported(self):
        events = run(GazeTracker(DEFAULT_GAZE, BASE),
                     lambda t: sample_of(**(AWAY if between(t, 2, 6) or between(t, 12, 16) else {})), 25)
        self.assertEqual([e[1] for e in events], ["looking_away", "looking_away"])


if __name__ == "__main__":
    unittest.main()
