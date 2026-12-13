import unittest

from app.core.coding import SEED_TASKS
from app.core.runner import NodeRunner, PistonRunner, TestCase, TestResult
from app.core.settings import Settings
from app.core.typing_analysis import InputEvent, analyze

NODE = NodeRunner()
HAVE_NODE = NODE.available()

TWO_SUM = """
function twoSum(nums, target) {
  const seen = new Map();
  for (let i = 0; i < nums.length; i++) {
    if (seen.has(target - nums[i])) return [seen.get(target - nums[i]), i];
    seen.set(nums[i], i);
  }
}
"""


class FakeRunner:
    """Passes every test when the code contains 'GOOD'."""

    def __init__(self):
        self.calls = []

    def run(self, code, function_name, tests):
        self.calls.append((code, len(tests)))
        ok = "GOOD" in code
        return [TestResult(i, ok, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]


@unittest.skipUnless(HAVE_NODE, "Node 22+ with --permission is not available")
class NodeRunnerTests(unittest.TestCase):
    RUNNER = NODE

    def run_code(self, code, tests=None, fn="twoSum"):
        tests = tests or [TestCase([[2, 7, 11, 15], 9], [0, 1]), TestCase([[3, 2, 4], 6], [1, 2], True)]
        return self.RUNNER.run(code, fn, tests)

    def test_correct_solution_passes_and_hidden_details_are_withheld(self):
        r = self.run_code(TWO_SUM)
        self.assertEqual([x.passed for x in r], [True, True])
        self.assertEqual(r[0].actual, "[0,1]")
        self.assertIsNone(r[1].actual)  # hidden test: no actual output revealed

    def test_wrong_answer_reports_actual_for_visible_test(self):
        r = self.run_code("function twoSum(a, t) { return [9, 9]; }")
        self.assertFalse(r[0].passed)
        self.assertEqual(r[0].actual, "[9,9]")

    def test_infinite_loop_times_out_per_test(self):
        r = self.run_code("function twoSum(a, t) { while (true) {} }")
        self.assertFalse(any(x.passed for x in r))
        self.assertIn("Timed out", r[0].error)

    def test_syntax_error_and_missing_function(self):
        self.assertIn("Unexpected", self.run_code("function twoSum( {")[0].error)
        self.assertIn("not defined", self.run_code("const x = 1;")[0].error)

    def test_candidate_code_cannot_read_files_or_use_the_network(self):
        probe = ("function twoSum() { try { return require('fs').readFileSync('/etc/hosts', 'utf8').length; } "
                 "catch (e) { return 'denied'; } }")
        r = self.run_code(probe, [TestCase([], "denied")])
        self.assertTrue(r[0].passed, r[0])
        probe = "function twoSum() { return typeof process === 'undefined' && typeof require === 'undefined'; }"
        self.assertTrue(self.run_code(probe, [TestCase([], True)])[0].passed)

    def test_seed_tasks_have_working_reference_solutions(self):
        refs = {
            "two-sum": TWO_SUM,
            "balanced-brackets": """function isBalanced(s) { const p = {')':'(',']':'[','}':'{'}; const st = [];
              for (const c of s) { if ('([{'.includes(c)) st.push(c); else if (p[c]) { if (st.pop() !== p[c]) return false; } }
              return st.length === 0; }""",
            "most-frequent": """function mostFrequent(words) { const c = new Map(); for (const w of words) c.set(w, (c.get(w) || 0) + 1);
              let best = '', n = 0; for (const [w, k] of c) { if (k > n || (k === n && w < best)) { best = w; n = k; } } return best; }""",
        }
        for task in SEED_TASKS:
            results = NODE.run(refs[task.id], task.function_name, list(task.visible) + list(task.hidden))
            self.assertTrue(all(r.passed for r in results), (task.id, [r for r in results if not r.passed]))
            self.assertFalse(NODE.run(task.starter_code, task.function_name, list(task.visible))[0].passed)


class TypingAnalysisTests(unittest.TestCase):
    def test_paste_is_flagged_not_blocked(self):
        r = analyze([InputEvent(5, "type", 1), InputEvent(20, "paste", 400)])
        self.assertEqual((r["paste_count"], r["pasted_chars"]), (1, 400))
        self.assertEqual(r["flags"][0]["type"], "paste")

    def test_large_single_insert_without_paste(self):
        flags = analyze([InputEvent(5, "other", 300)])["flags"]
        self.assertEqual(flags[0]["type"], "large_insert")

    def test_normal_typing_has_no_flags(self):
        events = [InputEvent(i * 0.2, "type", 1) for i in range(100)]  # 5 chars per second
        self.assertEqual(analyze(events)["flags"], [])

    def test_superhuman_typing_speed_flagged(self):
        events = [InputEvent(i * 0.05, "type", 1) for i in range(120)]  # 20 chars per second
        self.assertEqual(analyze(events)["flags"][0]["type"], "fast_typing")


import os as _os
_PISTON = _os.environ.get("PISTON_URL", "")


@unittest.skipUnless(_PISTON, "set PISTON_URL to run the same runner tests against the Piston sandbox")
class PistonRunnerSameTests(NodeRunnerTests):
    """Every runner test again, through the sandbox container."""
    RUNNER = PistonRunner(_PISTON) if _PISTON else None


if __name__ == "__main__":
    unittest.main()
