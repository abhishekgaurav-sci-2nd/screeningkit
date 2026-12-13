"""Coding in several languages: the task catalogue, the standard input and output runner, and the sandbox itself."""
import json
import os
import unittest
from datetime import datetime, timezone

from app.core.coding import (IO_PROBLEMS, STARTERS, CodingRound, find_task, run_task, stdio_tasks, tasks_for)
from app.core.languages import LANGUAGE_IDS, LANGUAGES, language
from app.core.runner import (PistonRunner, RunnerUnavailable, TestCase, TestResult, compare_output, install_runtime, judge_stdio)
from app.core.serialize import coding_round_from_dict, coding_round_to_dict
from app.core.settings import Settings
from helpers import HAVE_API, cleanup, make_client, JD, agree
from reference_solutions import SOLUTIONS


class CatalogueTests(unittest.TestCase):
    def test_every_language_has_a_starter_and_three_tasks(self):
        self.assertEqual(set(STARTERS), set(LANGUAGE_IDS))
        for lang in LANGUAGE_IDS:
            tasks = stdio_tasks(lang)
            self.assertEqual([t.id for t in tasks], ["%s:%s" % (p["id"], lang) for p in IO_PROBLEMS])
            for t in tasks:
                self.assertEqual((t.language, t.mode, len(t.visible), len(t.hidden)), (lang, "stdio", 2, 5))
                self.assertTrue(all(x.hidden for x in t.hidden) and not any(x.hidden for x in t.visible))
                self.assertTrue(all(len(x.args) == 1 and isinstance(x.args[0], str) for x in t.visible + t.hidden))  # only input text

    def test_find_task_reads_both_kinds_of_id(self):
        self.assertEqual(find_task("two-sum").mode, "function")
        self.assertEqual((find_task("two-sum:java").language, find_task("most-frequent:go").mode), ("java", "stdio"))
        with self.assertRaises(KeyError):
            find_task("nope:java")
        with self.assertRaises(KeyError):
            find_task("two-sum:cobol")

    def test_a_role_in_one_language_is_offered_only_tasks_in_that_language(self):
        for lang in ("java", "python"):
            offered = tasks_for("abc", 3, lang)
            self.assertEqual(len(offered), 3)
            self.assertEqual({t.language for t in offered}, {lang})
            self.assertEqual([t.id for t in offered], [t.id for t in tasks_for("abc", 3, lang)])  # stable
        self.assertEqual({t.mode for t in tasks_for("abc", 3)}, {"function"})  # JavaScript keeps the function tasks

    def test_language_table(self):
        self.assertEqual((language("java").filename, language("cpp").piston_language, language("csharp").piston_package), ("Main.java", "c++", "mono"))
        with self.assertRaises(ValueError):
            language("cobol")
        self.assertIn("reference", language("typescript").preamble)

    def test_the_languages_setting_is_checked(self):
        from dataclasses import replace
        from app.core.settings import resolve
        self.assertEqual(Settings().validate().coding_languages, LANGUAGE_IDS)  # by default the candidate may choose any
        self.assertEqual(replace(Settings(), coding_languages=("java",)).validate().coding_languages, ("java",))
        self.assertEqual(resolve(Settings(), {"coding_languages": ["java", "python"]}).coding_languages, ("java", "python"))  # lists become tuples
        for bad in ((), ("java", "java"), ("cobol",), ("java", "cobol")):
            with self.assertRaises(ValueError):
                replace(Settings(), coding_languages=bad).validate()

    def test_a_candidate_can_switch_language_on_a_question_and_nothing_is_lost(self):
        class Rec:
            def __init__(self): self.calls = []
            def run_stdio(self, lang, code, tests):
                self.calls.append(lang)
                return [TestResult(i, "GOOD" in code, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]
        rec = Rec()
        tasks = tasks_for("s1", 3, "javascript" if False else "python")
        r = CodingRound(tasks, 2, 1800, 300, rec, languages=("python", "java", "go"))
        r.start(0)
        t = tasks[0].id
        r.save(1, t, "print('GOOD python')")
        java_starter = r.set_language(2, t, "java", "print('GOOD python')")
        self.assertEqual(java_starter, STARTERS["java"])  # a new language starts from its own template
        r.save(3, t, "class Main { /* GOOD java */ }")
        self.assertEqual(r.set_language(4, t, "python", "class Main { /* GOOD java */ }"), "print('GOOD python')")  # python code kept
        self.assertEqual(r.set_language(5, t, "java"), "class Main { /* GOOD java */ }")  # java code kept too
        self.assertEqual(r.current_task(t).language, "java")
        self.assertEqual(r.current_task(t).starter_code, STARTERS["java"])
        r.run_visible(10, t, "class Main { /* GOOD java */ }")
        self.assertEqual(rec.calls[-1], "java")  # the code runs in the language chosen now
        r.set_final(11, [t])
        r.submit(12)
        self.assertIn("java", rec.calls)  # graded as Java (the second scored question, topped up, stays in its own language)
        self.assertEqual(r.work[t].submission.hidden_passed, 5)

    def test_switching_is_limited_to_the_offered_languages_and_to_input_and_output_questions(self):
        tasks = tasks_for("s1", 3, "python")
        r = CodingRound(tasks, 2, 1800, 300, object(), languages=("python", "java"))
        r.start(0)
        for bad in ("go", "cobol"):
            with self.assertRaises(ValueError):
                r.set_language(1, tasks[0].id, bad)
        function_round = CodingRound(tasks_for("s1", 3), 2, 1800, 300, object())
        function_round.start(0)
        with self.assertRaises(ValueError):
            function_round.set_language(1, function_round.order[0], "java")  # the original JavaScript questions have one language
        r.tick(1800)
        with self.assertRaises(ValueError):
            r.set_language(1805, tasks[0].id, "java")  # time is up

    def test_the_chosen_language_survives_saving_and_loading(self):
        class Fake:
            def run_stdio(self, lang, code, tests): return [TestResult(i, True, t.hidden, None) for i, t in enumerate(tests)]
        tasks = tasks_for("s1", 3, "python")
        r = CodingRound(tasks, 2, 1800, 300, Fake(), languages=("python", "java"))
        r.start(0)
        t = tasks[1].id
        r.save(1, t, "py code")
        r.set_language(2, t, "java", "py code")
        r.save(3, t, "java code")
        back = coding_round_from_dict(coding_round_to_dict(r), Fake())
        self.assertEqual((back.languages, back.work[t].language, back.work[t].saved_code, back.work[t].drafts), (("python", "java"), "java", "java code", {"python": "py code"}))
        self.assertEqual(back.current_task(t).language, "java")
        self.assertEqual(back.set_language(5, t, "python"), "py code")


class JudgeTests(unittest.TestCase):
    def test_output_comparison_ignores_trailing_space_and_blank_lines_only(self):
        self.assertTrue(compare_output("0 1\n", "0 1"))
        self.assertTrue(compare_output("a  \nb\n\n\n", "a\nb"))
        self.assertTrue(compare_output("a\r\nb\r\n", "a\nb"))
        self.assertTrue(compare_output("", ""))
        self.assertTrue(compare_output("\n", ""))
        self.assertFalse(compare_output("0  1", "0 1"))
        self.assertFalse(compare_output("a\nb", "a\n\nb"))
        self.assertFalse(compare_output("True", "true"))

    def test_results_never_reveal_hidden_tests(self):
        hidden, visible = TestCase(["in"], "secret", True), TestCase(["in"], "ok", False)
        r = judge_stdio(0, hidden, None, "wrong output", "", 0, None)
        self.assertEqual((r.passed, r.actual, r.error), (False, None, None))
        self.assertIsNone(judge_stdio(0, hidden, "error: boom", "", "", None, None).error)
        self.assertEqual(judge_stdio(0, visible, None, "wrong", "", 0, None).actual, "wrong")
        self.assertIn("Compilation failed", judge_stdio(0, visible, "error: boom", "", "", None, None).error)
        self.assertIn("too long", judge_stdio(0, visible, None, "", "", None, "SIGKILL").error)
        self.assertIn("crashed", judge_stdio(0, visible, None, "", "Exception: x", 1, None).error)
        java_error = judge_stdio(0, visible, None, "", "Main.java:1: error: ';' expected\n1 error\nerror: compilation failed", 1, None)
        self.assertTrue(java_error.error.startswith("Compilation failed") and "';' expected" in java_error.error)


class FakePiston:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.bodies = reply, error, []

    def __call__(self, url, body, timeout):
        self.bodies.append(body)
        if self.error:
            raise self.error
        r = self.reply(body) if callable(self.reply) else self.reply
        return r


def ok(stdout):
    return {"run": {"stdout": stdout, "stderr": "", "code": 0, "signal": None}}


class StdioRunnerTests(unittest.TestCase):
    TESTS = [TestCase(["1 2\n"], "3"), TestCase(["5 5\n"], "10", True), TestCase(["0 0\n"], "0", True)]

    def test_only_the_input_is_sent_and_results_keep_their_order(self):
        fake = FakePiston(lambda b: ok(str(sum(int(x) for x in b["stdin"].split())) + "\n"))
        r = PistonRunner("http://x", post=fake).run_stdio("java", "class Main {}", self.TESTS)
        self.assertEqual([x.passed for x in r], [True, True, True])
        self.assertEqual([x.index for x in r], [0, 1, 2])
        self.assertEqual(r[0].actual, "3\n")
        self.assertIsNone(r[1].actual)  # hidden
        for b in fake.bodies:
            self.assertEqual((b["language"], b["files"][0]["name"]), ("java", "Main.java"))
            self.assertNotIn("expected", b)
            self.assertNotIn('"10"', json.dumps(b))
        self.assertEqual(sorted(b["stdin"] for b in fake.bodies), sorted(t.args[0] for t in self.TESTS))

    def test_typescript_gets_the_library_directive_and_other_languages_are_untouched(self):
        fake = FakePiston(ok("3"))
        PistonRunner("http://x", post=fake).run_stdio("typescript", "console.log(3);", self.TESTS[:1])
        self.assertTrue(fake.bodies[0]["files"][0]["content"].startswith('/// <reference lib="es2020" />'))
        fake2 = FakePiston(ok("3"))
        PistonRunner("http://x", post=fake2).run_stdio("python", "print(3)", self.TESTS[:1])
        self.assertEqual(fake2.bodies[0]["files"][0]["content"], "print(3)")

    def test_compile_errors_are_shown_for_example_tests_only(self):
        fake = FakePiston({"compile": {"code": 1, "stderr": "Main.java:3: error: ';' expected"}, "run": {"stdout": "", "stderr": "", "code": None}})
        r = PistonRunner("http://x", post=fake).run_stdio("java", "bad", self.TESTS)
        self.assertIn("';' expected", r[0].error)
        self.assertEqual((r[1].error, r[2].error, r[1].passed), (None, None, False))

    def test_timeouts_crashes_and_wrong_answers_fail_safely(self):
        killed = FakePiston({"run": {"stdout": "", "stderr": "", "code": None, "signal": "SIGKILL"}})
        self.assertTrue(all(not x.passed for x in PistonRunner("http://x", post=killed).run_stdio("go", "x", self.TESTS)))
        crashed = FakePiston({"run": {"stdout": "", "stderr": "panic: boom", "code": 2, "signal": None}})
        self.assertIn("panic: boom", PistonRunner("http://x", post=crashed).run_stdio("go", "x", self.TESTS)[0].error)
        wrong = FakePiston(ok("42"))
        self.assertEqual([x.passed for x in PistonRunner("http://x", post=wrong).run_stdio("go", "x", self.TESTS)], [False] * 3)

    def test_an_unreachable_or_odd_sandbox_is_reported_as_unavailable(self):
        with self.assertRaises(RunnerUnavailable):
            PistonRunner("http://x", post=FakePiston(error=OSError("refused"))).run_stdio("java", "x", self.TESTS)
        with self.assertRaises(RunnerUnavailable):
            PistonRunner("http://x", post=FakePiston({"message": "nope"})).run_stdio("java", "x", self.TESTS)

    def test_supports_reads_the_installed_runtimes_including_aliases(self):
        runner = PistonRunner("http://x")
        runner._runtimes = lambda: [{"language": "java", "aliases": []}, {"language": "csharp", "aliases": ["mono", "c#"]}]  # type: ignore
        self.assertEqual([runner.supports(l) for l in ("java", "csharp", "python")], [True, True, False])

    def test_install_picks_the_right_package_and_newest_version(self):
        import app.core.runner as mod
        original = mod._http_get_json
        packages = [{"language": "java", "language_version": "15.0.2"}, {"language": "mono", "language_version": "6.12.0"},
                    {"language": "mono", "language_version": "6.9.1"}, {"language": "python", "language_version": "3.9.1"},
                    {"language": "python", "language_version": "3.12.0"}]
        mod._http_get_json = lambda url, t: ([{"language": "java", "version": "15.0.2", "aliases": []}] if url.endswith("runtimes") else packages)
        try:
            fake = FakePiston({})
            message = install_runtime("http://x", ["java", "csharp", "python"], post=fake)
            self.assertEqual([(b["language"], b["version"]) for b in fake.bodies], [("mono", "6.12.0"), ("python", "3.12.0")])
            self.assertIn("already installed", message)
        finally:
            mod._http_get_json = original

    def test_run_task_uses_the_way_the_task_is_written(self):
        class Both:
            def run(self, code, fn, tests): return "function"
            def run_stdio(self, lang, code, tests): return "stdio:" + lang
        self.assertEqual(run_task(Both(), find_task("two-sum"), "", []), "function")
        self.assertEqual(run_task(Both(), find_task("two-sum:java"), "", []), "stdio:java")

    def test_a_coding_round_in_java_saves_and_loads_and_grades(self):
        class Fake:
            def run_stdio(self, lang, code, tests):
                return [TestResult(i, "GOOD" in code, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]
        tasks = tasks_for("s1", 3, "java")
        r = CodingRound(tasks, 2, 1800, 300, Fake())
        r.start(0)
        for t in tasks:
            self.assertEqual(r.work[t.id].saved_code, STARTERS["java"])
        r.save(5, tasks[0].id, "GOOD one")
        r.save(6, tasks[1].id, "bad two")
        r.set_final(7, [tasks[0].id, tasks[1].id])
        r.submit(8)
        back = coding_round_from_dict(coding_round_to_dict(r), Fake())
        self.assertEqual((back.order, back.final, back.done), (r.order, r.final, True))
        self.assertEqual(back.work[tasks[0].id].submission.hidden_passed, 5)
        self.assertEqual(back.work[tasks[1].id].submission.hidden_passed, 0)
        self.assertEqual(back.work[tasks[0].id].task.language, "java")


class FakeIoRunner:
    """A sandbox stand-in for the API tests: supports some languages, and passes code that contains GOOD."""
    def __init__(self, languages):
        self.languages = set(languages)
        self.calls = []

    def supports(self, language_id):
        return language_id in self.languages

    def available(self):
        return True

    def run(self, code, function_name, tests):
        return [TestResult(i, "GOOD" in code, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]

    def run_stdio(self, language_id, code, tests):
        self.calls.append(language_id)
        return [TestResult(i, "GOOD" in code, t.hidden, None if t.hidden else "x") for i, t in enumerate(tests)]


def with_runner(client, runner):
    for ctx in client.app.state.contexts.values():
        ctx.runner = runner


@unittest.skipUnless(HAVE_API, "fastapi and httpx are not installed")
class LanguageApiTests(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.addCleanup(cleanup, self.c)
        with_runner(self.c, FakeIoRunner({"javascript", "java", "python"}))
        from dataclasses import replace
        for ctx in self.c.app.state.contexts.values():  # the real default: the candidate may choose any language the sandbox has
            ctx.defaults = replace(ctx.defaults, coding_languages=LANGUAGE_IDS)

    def role(self, **overrides):
        return self.c.post("/roles", json={"job_description": JD, "title": "Java L2", "skills": ["java"], "level": 2, "overrides": overrides})

    def session_at_coding(self, role):
        now = datetime.now(timezone.utc).isoformat()
        inv = self.c.post("/roles/%s/invitations" % role["id"], json={"candidate_name": "Asha", "candidate_email": "a@example.com", "slot_start": now}).json()
        sid = self.c.post("/candidate/redeem", json={"token": inv["token"]}).json()["session_id"]
        agree(self.c, sid)
        self.c.post("/sessions/%s/mcq/start" % sid)
        self.c.post("/sessions/%s/mcq/submit" % sid)
        base = "/sessions/%s/interview" % sid
        self.c.post(base + "/start")
        while True:
            self.c.post(base + "/window")
            if self.c.post(base + "/answer", json={"transcript": "a thorough answer " * 5, "source": "typed"}).json()["phase"] == "done":
                return sid

    def test_by_default_the_candidate_may_choose_any_language_the_sandbox_has(self):
        r = self.role()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["settings"]["coding_languages"], list(LANGUAGE_IDS))

    def test_a_role_with_no_language_the_sandbox_has_is_refused_with_a_clear_message(self):
        r = self.role(coding_languages=["go"])
        self.assertEqual(r.status_code, 422)
        self.assertIn("cannot run any of these languages", r.json()["detail"])
        self.assertIn("Go", r.json()["detail"])
        self.assertEqual(self.role(coding_languages=["cobol"]).status_code, 422)
        self.assertEqual(self.role(coding_languages=[]).status_code, 422)

    def test_the_candidate_chooses_the_language_on_the_question_page(self):
        role = self.role().json()
        sid = self.session_at_coding(role)
        st = self.c.post("/sessions/%s/coding/start" % sid).json()
        self.assertEqual([l["id"] for l in st["languages"]], ["javascript", "python", "java"])  # only what the sandbox has, in the usual order
        self.assertEqual({t["language"] for t in st["tasks"]}, {"javascript"})
        t = st["tasks"][0]
        self.assertEqual((t["mode"], len(t["visible_tests"])), ("stdio", 2))
        base = "/sessions/%s/coding" % sid
        sw = self.c.put(base + "/language", json={"task_id": t["id"], "language": "java", "code": "// GOOD javascript"}).json()
        self.assertEqual((sw["language"], sw["language_label"]), ("java", "Java"))
        self.assertIn("public class Main", sw["saved_code"])
        self.assertEqual(self.c.put(base + "/code", json={"task_id": t["id"], "code": "// GOOD java"}).status_code, 200)
        back = self.c.put(base + "/language", json={"task_id": t["id"], "language": "javascript", "code": "// GOOD java"}).json()
        self.assertEqual(back["saved_code"], "// GOOD javascript")  # what was written before is still there
        self.assertEqual(self.c.put(base + "/language", json={"task_id": t["id"], "language": "go"}).status_code, 409)  # not installed
        self.assertEqual(self.c.put(base + "/language", json={"task_id": t["id"], "language": "cobol"}).status_code, 409)
        self.assertEqual(self.c.put(base + "/language", json={"task_id": "nope", "language": "java"}).status_code, 409)
        # each question has its own language
        again = self.c.get(base).json()
        self.assertEqual([x["language"] for x in again["tasks"]], ["javascript", "javascript", "javascript"])
        other = again["tasks"][1]["id"]
        self.c.put(base + "/language", json={"task_id": other, "language": "python"})
        self.c.put(base + "/language", json={"task_id": t["id"], "language": "java"})
        langs = {x["id"]: x["language"] for x in self.c.get(base).json()["tasks"]}
        self.assertEqual((langs[t["id"]], langs[other]), ("java", "python"))
        runner = self.c.app.state.contexts["demo"].runner
        runner.calls.clear()
        self.c.put(base + "/code", json={"task_id": t["id"], "code": "// GOOD java"})
        ran = self.c.post(base + "/run", json={"task_id": t["id"], "code": "// GOOD java"}).json()
        self.assertEqual([x["passed"] for x in ran["results"]], [True, True])
        self.assertEqual(set(runner.calls), {"java"})  # it ran as the language chosen for that question
        self.c.put(base + "/code", json={"task_id": other, "code": "# GOOD python"})
        ids = [x["id"] for x in again["tasks"]]
        self.c.put(base + "/final", json={"task_ids": [t["id"], other]})
        done = self.c.post(base + "/submit", json={}).json()
        self.assertTrue(done["submitted"])
        detail = self.c.get("/sessions/%s/detail" % sid).json()
        shown = {x["task"]["id"]: x["task"]["language_label"] for x in detail["coding"]["tasks"]}
        self.assertEqual((shown[t["id"]], shown[other]), ("Java", "Python"))
        self.assertEqual(sorted(x["task"]["id"] for x in detail["coding"]["tasks"] if x["final"]), sorted([t["id"], other]))

    def test_a_role_fixed_to_one_language_shows_no_choice(self):
        role = self.role(coding_languages=["java"]).json()
        sid = self.session_at_coding(role)
        st = self.c.post("/sessions/%s/coding/start" % sid).json()
        self.assertEqual(st["languages"], [])  # nothing to choose
        self.assertEqual({t["language_label"] for t in st["tasks"]}, {"Java"})
        self.assertIn("public class Main", st["tasks"][0]["saved_code"])
        r = self.c.put("/sessions/%s/coding/language" % sid, json={"task_id": st["tasks"][0]["id"], "language": "python"})
        self.assertEqual(r.status_code, 409)

    def test_the_original_javascript_questions_have_no_choice(self):
        role = self.role(coding_languages=["javascript"]).json()
        sid = self.session_at_coding(role)
        st = self.c.post("/sessions/%s/coding/start" % sid).json()
        self.assertEqual((st["languages"], st["tasks"][0]["mode"]), ([], "function"))


LIVE = os.environ.get("PISTON_URL", "")


@unittest.skipUnless(LIVE, "set PISTON_URL to test the real sandbox in every language")
class LiveLanguageTests(unittest.TestCase):
    """Every language in the real sandbox: a correct solution passes every test, and the starter does not."""

    @classmethod
    def setUpClass(cls):
        cls.runner = PistonRunner(LIVE)

    def needs(self, lang):
        if not self.runner.supports(lang):
            self.skipTest("%s is not installed in the sandbox (python -m app.cli sandbox-install)" % language(lang).label)

    def sandbox_crash(self, results):
        return any("mono_gdb_render_native_backtraces" in (r.error or "") for r in results)

    def check_language(self, lang):
        self.needs(lang)
        for task in stdio_tasks(lang):
            pid = task.id.split(":")[0]
            tests = list(task.visible) + list(task.hidden)
            results = self.runner.run_stdio(lang, SOLUTIONS[lang][pid], tests)
            if self.sandbox_crash(results):
                self.skipTest("the C# compiler (mono) crashes under Apple Silicon emulation; test it on an Intel server")
            self.assertTrue(all(r.passed for r in results), (lang, pid, [(r.index, r.error) for r in results if not r.passed]))
            starter = self.runner.run_stdio(lang, task.starter_code, tests)
            self.assertFalse(any(r.passed for r in starter), (lang, pid, "the starter code must not pass"))
            self.assertTrue(all(r.error is None and r.actual is None for r in starter if r.hidden))  # nothing leaks from hidden tests

    def test_python(self): self.check_language("python")
    def test_javascript(self): self.check_language("javascript")
    def test_typescript(self): self.check_language("typescript")
    def test_java(self): self.check_language("java")
    def test_csharp(self): self.check_language("csharp")
    def test_cpp(self): self.check_language("cpp")
    def test_go(self): self.check_language("go")

    def test_compile_errors_runaway_code_and_the_network_are_handled_in_java(self):
        self.needs("java")
        tests = [TestCase(["1\n"], "1"), TestCase(["2\n"], "2", True)]
        bad = self.runner.run_stdio("java", "public class Main { void x( }", tests)
        self.assertIn("Compilation failed", bad[0].error)
        self.assertIsNone(bad[1].error)
        loop = self.runner.run_stdio("java", "public class Main { public static void main(String[] a) { while (true) {} } }", tests)
        self.assertIn("too long", loop[0].error)
        net = self.runner.run_stdio("java", 'import java.net.*; public class Main { public static void main(String[] a) throws Exception { '
                                    'try { new URL("https://example.com").openStream(); System.out.println("REACHED"); } catch (Exception e) { System.out.println("BLOCKED"); } } }',
                                    [TestCase([""], "BLOCKED")])
        self.assertTrue(net[0].passed, net[0])


if __name__ == "__main__":
    unittest.main()
