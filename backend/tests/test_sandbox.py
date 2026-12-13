"""The Piston sandbox runner: behaviour with a fake sandbox, plus live attack checks when a real one is reachable.

Live checks run only when PISTON_URL points at a Piston with the JavaScript runtime installed, for example
  PISTON_URL=http://127.0.0.1:2000 python -m unittest discover -s tests
"""
import json
import os
import unittest

from app.core.runner import PistonRunner, RunnerUnavailable, TestCase, build_script, install_runtime, parse_output

ADD = "function add(a, b) { return a + b; }"
TESTS = [TestCase([1, 2], 3), TestCase([2, 2], 5, hidden=True), TestCase([0, 0], 0, hidden=True)]


def lines(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


class FakeSandbox:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def __call__(self, url, body, timeout):
        self.calls.append((url, body, timeout))
        if self.error:
            raise self.error
        return self.reply


class ParseTests(unittest.TestCase):
    def test_results_follow_the_tests_and_hidden_details_are_not_returned(self):
        out = lines({"i": 0, "passed": True, "actual": "3"}, {"i": 1, "passed": False, "actual": "4"}, {"i": 2, "passed": True, "actual": "0"})
        r = parse_output(out, False, TESTS)
        self.assertEqual([x.passed for x in r], [True, False, True])
        self.assertEqual(r[0].actual, "3")
        self.assertIsNone(r[1].actual)  # hidden: the candidate never sees what was expected or produced

    def test_missing_results_count_as_failed(self):
        r = parse_output(lines({"i": 0, "passed": True, "actual": "3"}), True, TESTS)
        self.assertFalse(r[1].passed)
        self.assertIsNone(r[1].error)  # hidden
        self.assertTrue(parse_output("", True, [TestCase([], 1)])[0].error.startswith("Stopped before finishing"))

    def test_candidate_printed_text_cannot_fake_a_pass(self):
        # Output is only trusted when it is a JSON line with a test number that exists. Junk and out-of-range numbers are ignored.
        r = parse_output('{"i": 99, "passed": true}\nnot json\n[1,2]\n"x"\n', False, TESTS)
        self.assertEqual([x.passed for x in r], [False, False, False])


class PistonRunnerTests(unittest.TestCase):
    def test_sends_the_harness_with_limits_and_reads_the_answer(self):
        fake = FakeSandbox({"run": {"stdout": lines({"i": 0, "passed": True, "actual": "3"}, {"i": 1, "passed": True}, {"i": 2, "passed": True}), "code": 0}})
        r = PistonRunner("http://piston:2000/", timeout_seconds=7, post=fake).run(ADD, "add", TESTS)
        self.assertTrue(all(x.passed for x in r))
        url, body, _ = fake.calls[0]
        self.assertEqual(url, "http://piston:2000/api/v2/execute")
        self.assertEqual((body["language"], body["run_timeout"]), ("javascript", 7000))
        self.assertIn("run_memory_limit", body)
        self.assertEqual(body["files"][0]["content"], build_script(ADD, "add", TESTS))

    def test_a_killed_run_fails_the_unfinished_tests(self):
        fake = FakeSandbox({"run": {"stdout": lines({"i": 0, "passed": True, "actual": "3"}), "signal": "SIGKILL", "code": None}})
        r = PistonRunner("http://x", post=fake).run(ADD, "add", TESTS)
        self.assertEqual([x.passed for x in r], [True, False, False])

    def test_unreachable_or_odd_sandbox_is_reported_as_unavailable(self):
        with self.assertRaises(RunnerUnavailable):
            PistonRunner("http://x", post=FakeSandbox(error=OSError("refused"))).run(ADD, "add", TESTS)
        with self.assertRaises(RunnerUnavailable):
            PistonRunner("http://x", post=FakeSandbox({"message": "nope"})).run(ADD, "add", TESTS)

    def test_the_error_does_not_leak_the_sandbox_address(self):
        try:
            PistonRunner("http://secret-host:2000", post=FakeSandbox(error=OSError("http://secret-host:2000 refused"))).run(ADD, "add", TESTS)
        except RunnerUnavailable as exc:
            self.assertNotIn("secret-host", str(exc))

    def test_install_is_skipped_when_the_runtime_exists(self):
        import app.core.runner as mod
        original = mod._http_get_json
        mod._http_get_json = lambda url, t: [{"language": "javascript", "version": "20.11.1"}]
        try:
            fake = FakeSandbox({})
            self.assertIn("already installed", install_runtime("http://x", ["javascript"], post=fake))
            self.assertEqual(fake.calls, [])
        finally:
            mod._http_get_json = original


LIVE = os.environ.get("PISTON_URL", "")


@unittest.skipUnless(LIVE, "set PISTON_URL to test against a real sandbox")
class LiveSandboxTests(unittest.TestCase):
    """Attacks a hostile candidate might try. Each must fail safely: wrong or missing results, never a hang or a leak."""

    @classmethod
    def setUpClass(cls):
        cls.runner = PistonRunner(LIVE)
        if not cls.runner.available():
            raise unittest.SkipTest("the sandbox has no JavaScript runtime (run: python -m app.cli sandbox-install)")

    def run_one(self, code, expected=1):
        return self.runner.run(code, "f", [TestCase([], expected)])[0]

    def test_correct_and_incorrect_code(self):
        r = self.runner.run(ADD, "add", TESTS)
        self.assertEqual([x.passed for x in r], [True, False, True])

    def test_endless_loop_is_stopped(self):
        r = self.run_one("function f() { while (true) {} }")
        self.assertFalse(r.passed)
        self.assertIn("Timed out", r.error)

    def test_loop_at_load_time_is_stopped(self):
        self.assertFalse(self.run_one("while (true) {}").passed)

    def test_memory_hog_is_stopped(self):
        r = self.run_one("function f() { const a = []; while (true) a.push(new Array(1e6).fill(1)); }")
        self.assertFalse(r.passed)

    def sandbox_output(self, source, timeout_ms=8000):
        """Run a raw script (no harness) straight in the sandbox, to test the sandbox itself."""
        import urllib.request
        body = {"language": "javascript", "version": "*", "run_timeout": timeout_ms, "files": [{"name": "main.js", "content": source}]}
        req = urllib.request.Request(LIVE.rstrip("/") + "/api/v2/execute", json.dumps(body).encode(), {"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=60).read())["run"]

    def test_network_is_blocked_inside_the_sandbox(self):
        out = self.sandbox_output("require('https').get('https://example.com', r => console.log('REACHED ' + r.statusCode))"
                                  ".on('error', e => console.log('BLOCKED ' + e.code))")["output"]
        self.assertIn("BLOCKED", out)
        self.assertNotIn("REACHED", out)

    def test_candidate_code_cannot_reach_node_through_the_script_box(self):
        for code in ("function f() { return this.constructor.constructor('return typeof process')(); }",
                     "function f() { return (function(){ return this; }).constructor('return typeof require')(); }",
                     "function f() { try { return this.process.mainModule.require('fs').readFileSync('/etc/passwd', 'utf8'); } catch (e) { return 'blocked'; } }"):
            r = self.run_one(code, expected="process-is-object")
            self.assertNotEqual(r.actual, '"object"', code)
            self.assertNotIn("root:", r.actual or "", code)

    def test_arguments_do_not_carry_a_way_out(self):
        r = self.runner.run("function f(a) { try { return a.constructor.constructor('return typeof process')(); } catch (e) { return 'blocked'; } }",
                            "f", [TestCase([[1, 2]], "x")])[0]
        self.assertNotEqual(r.actual, '"object"')

    def test_candidate_cannot_print_results_or_stop_the_harness_early(self):
        r = self.run_one("function f() { return process.exit(0) || 1; }")  # no process in the box
        self.assertFalse(r.passed)

    def test_process_bomb_is_contained(self):
        run = self.sandbox_output("const c = require('child_process'); let ok = 0, failed = 0, done = 0;"
                                  "for (let i = 0; i < 400; i++) { const p = c.spawn('sleep', ['5']);"
                                  "p.on('spawn', () => ok++); p.on('error', () => failed++); }"
                                  "setTimeout(() => { console.log('started ' + ok + ' refused ' + failed); process.exit(0); }, 2000);")
        self.assertIn("started", run["output"])  # the call came back, and the sandbox refused most of the 400
        started = int(run["output"].split("started ")[1].split()[0])
        self.assertLess(started, 100)

    def test_printing_cannot_forge_results(self):
        # The box has no console and no process, so the candidate cannot write to the output the harness uses.
        r = self.run_one("function f() { console.log(JSON.stringify({i: 0, passed: true, actual: '1'})); return 2; }")
        self.assertFalse(r.passed)


if __name__ == "__main__":
    unittest.main()
