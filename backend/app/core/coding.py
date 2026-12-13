"""Coding step: tasks, the timed session and scoring of test results (features F29, F30, F33).

One task per candidate. Visible tests run on demand. Hidden tests run only on submit and their
details never go to the candidate. The code is autosaved so a closed timer can still be graded.
"""
from __future__ import annotations

import hashlib
import random
import json
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .answer_window import AnswerWindow, WindowState
from .languages import language
from .runner import CodeRunner, TestCase, TestResult
from .settings import Settings
from .typing_analysis import InputEvent, analyze

FINALIZE_SECONDS = 15.0


@dataclass(frozen=True)
class CodingTask:
    id: str
    title: str
    prompt: str
    function_name: str
    starter_code: str
    visible: Tuple[TestCase, ...]
    hidden: Tuple[TestCase, ...]
    language: str = "javascript"
    mode: str = "function"  # "function": JavaScript, checked by calling the function. "stdio": any language, standard input and output.


# PLACEHOLDER tasks. Real tasks come from the ScreenKit SMEs and are tagged by skill and level.
SEED_TASKS: Tuple[CodingTask, ...] = (
    CodingTask(
        "two-sum", "Two sum",
        "Write twoSum(nums, target). Return the indices [i, j], with i < j, of the two numbers that add up to target. "
        "There is exactly one solution.",
        "twoSum",
        "function twoSum(nums, target) {\n  // your code here\n}\n",
        (TestCase([[2, 7, 11, 15], 9], [0, 1]), TestCase([[3, 2, 4], 6], [1, 2])),
        (TestCase([[3, 3], 6], [0, 1], True), TestCase([[-1, -2, -3, -4, -5], -8], [2, 4], True),
         TestCase([[0, 4, 3, 0], 0], [0, 3], True), TestCase([[1, 5, 9, 14, 20], 34], [3, 4], True),
         TestCase([list(range(1, 2001)), 3999], [1998, 1999], True)),
    ),
    CodingTask(
        "balanced-brackets", "Balanced brackets",
        "Write isBalanced(s). Return true if every (, [ and { in s is closed in the correct order, otherwise false. "
        "Ignore other characters.",
        "isBalanced",
        "function isBalanced(s) {\n  // your code here\n}\n",
        (TestCase(["([]{})"], True), TestCase(["(]"], False)),
        (TestCase([""], True, True), TestCase(["((("], False, True), TestCase(["a(b)c[d]{e}"], True, True),
         TestCase(["([)]"], False, True), TestCase(["}{"], False, True)),
    ),
)


SEED_TASKS = SEED_TASKS + (
    CodingTask(
        "most-frequent", "Most frequent word",
        "Write mostFrequent(words). words is an array of strings. Return the word that appears most often. "
        "If several words tie, return the one that comes first alphabetically. For an empty array return the empty string.",
        "mostFrequent",
        "function mostFrequent(words) {\n  // your code here\n}\n",
        (TestCase([["a", "b", "a"]], "a"), TestCase([["x", "y"]], "x")),
        (TestCase([[]], "", True), TestCase([["b", "a", "b", "a"]], "a", True), TestCase([["z"]], "z", True),
         TestCase([["cat", "dog", "dog", "cat", "bird"]], "cat", True),
         TestCase([["w" + str(i % 7) for i in range(3000)]], "w0", True)),
    ),
)


# ---- Tasks in any language: the program reads standard input and prints the answer -----------------------------------
# Written once, offered in every language. The task id is "<problem>:<language>", for example "two-sum:java".
def _t(stdin: str, expected: str, hidden: bool = False) -> TestCase:
    return TestCase([stdin], expected, hidden)


IO_PROBLEMS: Tuple[Dict[str, Any], ...] = (
    {"id": "two-sum", "title": "Two sum",
     "prompt": ("Read n, then n integers, then a target. Print the two positions (counting from 0) of the numbers that add up to the "
                "target, smaller position first, separated by a space. There is exactly one solution.\n\n"
                "Input format: line 1 is n, line 2 holds the n numbers separated by spaces, line 3 is the target.\n"
                "Example: the input 4, then 2 7 11 15, then 9 prints 0 1."),
     "visible": (_t("4\n2 7 11 15\n9\n", "0 1"), _t("3\n3 2 4\n6\n", "1 2")),
     "hidden": (_t("2\n3 3\n6\n", "0 1", True), _t("5\n-1 -2 -3 -4 -5\n-8\n", "2 4", True), _t("4\n0 4 3 0\n0\n", "0 3", True),
                _t("5\n1 5 9 14 20\n34\n", "3 4", True),
                _t("2000\n" + " ".join(str(i) for i in range(1, 2001)) + "\n3999\n", "1998 1999", True))},
    {"id": "balanced-brackets", "title": "Balanced brackets",
     "prompt": ("Read one line of text. Print true if every (, [ and { in it is closed in the correct order, otherwise print false. "
                "Ignore all other characters. An empty line counts as balanced.\n\n"
                "Example: the input ([]{}) prints true, and the input (] prints false."),
     "visible": (_t("([]{})\n", "true"), _t("(]\n", "false")),
     "hidden": (_t("\n", "true", True), _t("(((\n", "false", True), _t("a(b)c[d]{e}\n", "true", True), _t("([)]\n", "false", True),
                _t("}{\n", "false", True))},
    {"id": "most-frequent", "title": "Most frequent word",
     "prompt": ("Read n, then n words. Print the word that appears most often. If several words tie, print the one that comes first "
                "alphabetically. If n is 0, print an empty line.\n\n"
                "Input format: line 1 is n, line 2 holds the n words separated by spaces.\n"
                "Example: the input 3, then a b a prints a."),
     "visible": (_t("3\na b a\n", "a"), _t("2\nx y\n", "x")),
     "hidden": (_t("0\n\n", "", True), _t("4\nb a b a\n", "a", True), _t("1\nz\n", "z", True),
                _t("5\ncat dog dog cat bird\n", "cat", True),
                _t("3000\n" + " ".join("w%d" % (i % 7) for i in range(3000)) + "\n", "w0", True))},
)

# What the candidate starts with, for each language: it reads the input and prints a placeholder, so it compiles and fails.
STARTERS: Dict[str, str] = {
    "javascript": 'const lines = require("fs").readFileSync(0, "utf8").split("\\n");\n// Read the input from `lines`, then print the answer with console.log.\nconsole.log("your answer here");\n',
    "typescript": 'declare const require: any;\nconst lines: string[] = require("fs").readFileSync(0, "utf8").split("\\n");\n// Read the input from `lines`, then print the answer with console.log.\nconsole.log("your answer here");\n',
    "python": 'import sys\n\n\ndef main():\n    lines = sys.stdin.read().split("\\n")\n    # Read the input from `lines`, then print the answer.\n    print("your answer here")\n\n\nmain()\n',
    "java": ('import java.util.*;\n\npublic class Main {\n    public static void main(String[] args) {\n        Scanner in = new Scanner(System.in);\n'
             '        // Read the input with in.nextInt(), in.next() or in.nextLine(), then print the answer.\n        System.out.println("your answer here");\n    }\n}\n'),
    "csharp": ('using System;\n\npublic class Program {\n    public static void Main() {\n'
               '        // Read the input with Console.ReadLine(), then print the answer with Console.WriteLine.\n        Console.WriteLine("your answer here");\n    }\n}\n'),
    "cpp": ('#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n'
            '    // Read the input with cin or getline, then print the answer with cout.\n    cout << "your answer here" << endl;\n    return 0;\n}\n'),
    "go": ('package main\n\nimport (\n\t"bufio"\n\t"fmt"\n\t"os"\n)\n\nfunc main() {\n\tin := bufio.NewReader(os.Stdin)\n'
           '\t// Read the input with fmt.Fscan(in, &value) or in.ReadString(\'\\n\'), then print the answer with fmt.Println.\n\t_ = in\n\tfmt.Println("your answer here")\n}\n'),
}


# ---- Coding questions as data: the bank (imported by admins) --------------------------------------------------------
import re

_TAG = re.compile(r"^[a-z0-9][a-z0-9+#._-]{0,39}$")
_PID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
PROBLEM_STATUSES = ("draft", "in_review", "approved", "retired")
MAX_TEST_TEXT = 100_000  # characters in one test's input (a large hidden test is fine, a book is not)


@dataclass(frozen=True)
class CodingProblem:
    """A coding question in the bank. Language-neutral: the program reads standard input and prints the answer."""
    id: str
    title: str
    prompt: str
    skill: str  # the topic it tests ("general" fits any role)
    level: int  # 1 to 3
    visible: Tuple[Tuple[str, str], ...]  # (input, expected output): shown to the candidate as examples
    hidden: Tuple[Tuple[str, str], ...]  # graded on submit, never shown
    status: str = "approved"


def _pairs(raw: Any, what: str, low: int, high: int) -> Tuple[Tuple[str, str], ...]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            raise ValueError("%s must be a list of {\"input\": ..., \"expected\": ...} (JSON)" % what)
    if not isinstance(raw, list) or not all(isinstance(t, dict) for t in raw):
        raise ValueError("%s must be a list of {\"input\": ..., \"expected\": ...}" % what)
    if not low <= len(raw) <= high:
        raise ValueError("%s needs %d to %d tests (got %d)" % (what, low, high, len(raw)))
    out = []
    for n, t in enumerate(raw, start=1):
        if "input" not in t or "expected" not in t:
            raise ValueError("%s, test %d needs both input and expected" % (what, n))
        i, e = str(t["input"]), str(t["expected"])
        if len(i) > MAX_TEST_TEXT or len(e) > MAX_TEST_TEXT:
            raise ValueError("%s, test %d is too large" % (what, n))
        out.append((i, e))
    return tuple(out)


def problem_from_raw(raw: Dict[str, Any]) -> CodingProblem:
    """Build a coding question from imported data (a JSON object or a CSV row) and check it. Raises ValueError, plain message.

    Fields: id, title, prompt, skill, level (1 to 3 or L2), status (optional, default approved),
    visible_tests (1 to 5) and hidden_tests (3 to 20), each a list of {"input": "...", "expected": "..."}."""
    from .questions import parse_level
    pid = str(raw.get("id") or "").strip()
    if not _PID.match(pid):
        raise ValueError("id must be 1 to 40 characters: letters, digits and . _ - only (got %r)" % pid)
    title = " ".join(str(raw.get("title") or "").split())
    if not 3 <= len(title) <= 120:
        raise ValueError("title must be between 3 and 120 characters")
    prompt = str(raw.get("prompt") or "").strip()
    if not 20 <= len(prompt) <= 6000:
        raise ValueError("prompt must be between 20 and 6000 characters. Say what the input looks like and what to print.")
    skill = str(raw.get("skill") or "general").strip().lower()
    if not _TAG.match(skill):
        raise ValueError("skill must be 1 to 40 characters: letters, digits and + # . _ - only (got %r)" % skill)
    level = parse_level(raw.get("level"))
    status = str(raw.get("status") or "approved").strip().lower()
    if status not in PROBLEM_STATUSES:
        raise ValueError("status must be one of %s" % ", ".join(PROBLEM_STATUSES))
    visible = _pairs(raw.get("visible_tests"), "visible_tests", 1, 5)
    hidden = _pairs(raw.get("hidden_tests"), "hidden_tests", 3, 20)
    return CodingProblem(pid, title, prompt, skill, level, visible, hidden, status)


def problem_to_raw(p: CodingProblem) -> Dict[str, Any]:
    return {"id": p.id, "title": p.title, "skill": p.skill, "level": p.level, "status": p.status, "prompt": p.prompt,
            "visible_tests": [{"input": i, "expected": e} for i, e in p.visible],
            "hidden_tests": [{"input": i, "expected": e} for i, e in p.hidden]}


# The built-in questions (placeholders until the SMEs supply the real ones) as bank entries.
SEED_PROBLEMS: Tuple[CodingProblem, ...] = tuple(
    CodingProblem(p["id"], p["title"], p["prompt"], "general", 2, tuple((t.args[0], t.expected) for t in p["visible"]),
                  tuple((t.args[0], t.expected) for t in p["hidden"])) for p in IO_PROBLEMS)


def problem_task(p: CodingProblem, language_id: str) -> CodingTask:
    """A bank question as a task in one language (the task id is '<question id>:<language>')."""
    return CodingTask("%s:%s" % (p.id, language_id), p.title, p.prompt, "", STARTERS[language_id],
                      tuple(TestCase([i], e) for i, e in p.visible), tuple(TestCase([i], e, True) for i, e in p.hidden),
                      language_id, "stdio")


def stdio_tasks(language_id: str, problems: Optional[Sequence[CodingProblem]] = None) -> Tuple[CodingTask, ...]:
    """Input and output tasks in one language, from the given bank questions (default: the built-in ones)."""
    if language_id not in STARTERS:
        raise ValueError("no coding tasks for language %r" % language_id)
    return tuple(problem_task(p, language_id) for p in (SEED_PROBLEMS if problems is None else problems))


def select_problems(skills: Sequence[str], count: int, bank: Sequence[CodingProblem], level: Optional[int] = None,
                    exclude: Sequence[str] = (), rng: Optional[random.Random] = None,
                    secondary: Sequence[str] = ()) -> List[CodingProblem]:
    """Pick `count` approved coding questions for a role: the role's skills first, general ones only to fill the rest, nearest
    level first. Without `rng` the same inputs always give the same questions; with it (a fresh generator per candidate) the
    questions are random inside each level, so candidates for one role do not all get the same ones."""
    from .questions import choose_items
    skip = set(exclude)
    return choose_items([p for p in bank if p.status == "approved" and p.id not in skip], skills, count, level, rng, secondary)


def task_snapshot(task: CodingTask) -> Dict[str, Any]:
    """A coding question as it was when the candidate got it, so editing or retiring it later never changes a live session."""
    return {"id": task.id, "title": task.title, "prompt": task.prompt, "language": task.language,
            "visible": [[t.args[0], t.expected] for t in task.visible], "hidden": [[t.args[0], t.expected] for t in task.hidden]}


def task_from_snapshot(d: Dict[str, Any]) -> CodingTask:
    return CodingTask(d["id"], d["title"], d["prompt"], "", STARTERS[d["language"]],
                      tuple(TestCase([i], e) for i, e in d["visible"]), tuple(TestCase([i], e, True) for i, e in d["hidden"]),
                      d["language"], "stdio")


def find_task(task_id: str) -> CodingTask:
    """A task by id: the JavaScript function tasks, or '<problem>:<language>'."""
    for t in SEED_TASKS:
        if t.id == task_id:
            return t
    if ":" in task_id:
        problem, lang = task_id.split(":", 1)
        if lang in STARTERS:
            for t in stdio_tasks(lang):
                if t.id == task_id:
                    return t
    raise KeyError("unknown coding task: %s" % task_id)


def run_task(runner: CodeRunner, task: CodingTask, code: str, tests: Sequence[TestCase]) -> List[TestResult]:
    """Run tests for a task the way the task is written: by calling a function, or through standard input and output."""
    if task.mode == "stdio":
        return runner.run_stdio(task.language, code, tests)  # type: ignore[attr-defined]
    return runner.run(code, task.function_name, tests)


def tasks_for(session_id: str, count: int, language_id: str = "javascript", tasks: Optional[Sequence[CodingTask]] = None) -> Tuple[CodingTask, ...]:
    """The tasks a candidate is offered, in a stable order for one session (a refresh shows the same list).
    JavaScript uses the function tasks. Every other language uses the standard input and output tasks."""
    if tasks is None:
        tasks = SEED_TASKS if language_id == "javascript" else stdio_tasks(language_id)
    n = min(count, len(tasks))
    start = int(hashlib.sha256(session_id.encode()).hexdigest(), 16) % len(tasks)
    return tuple(tasks[(start + i) % len(tasks)] for i in range(n))


@dataclass
class Submission:
    code: str
    auto_submitted: bool
    visible_passed: int
    visible_total: int
    hidden_passed: int
    hidden_total: int
    results: List[TestResult] = field(default_factory=list)

    def recruiter_view(self) -> Dict[str, Any]:
        return {"auto_submitted": self.auto_submitted, "visible": "%d/%d" % (self.visible_passed, self.visible_total),
                "hidden": "%d/%d" % (self.hidden_passed, self.hidden_total), "code": self.code}


@dataclass
class TaskWork:
    """One candidate's work on one task of the round."""
    task: CodingTask
    saved_code: str
    language: str = ""  # the language the candidate chose for this question ("" means the task's own language)
    drafts: Dict[str, str] = field(default_factory=dict)  # code written in the languages the candidate switched away from
    edited_at: float = 0.0  # when the code last changed (0 = never touched)
    last_run: float = -1e9
    input_events: List[InputEvent] = field(default_factory=list)
    submission: Optional[Submission] = None


class CodingRound:
    """Several tasks, one shared clock. The candidate moves freely between tasks and must mark exactly `pick` as final.

    Only final tasks are graded and scored. When time ends with fewer than `pick` marked, the most recently edited
    tasks fill the gap (then untouched ones in the order shown), so a candidate always has `pick` tasks scored."""

    MIN_SECONDS_BETWEEN_RUNS = 2.0

    def __init__(self, tasks: Sequence[CodingTask], pick: int, seconds: int, warning_seconds: int, runner: CodeRunner,
                 pause_max_seconds: int = 0, extra_time_pct: float = 0, languages: Sequence[str] = ()) -> None:
        if not 1 <= pick <= len(tasks):
            raise ValueError("pick must be between 1 and the number of tasks")
        self.runner = runner
        self.pick = pick
        self.window = AnswerWindow(seconds, warning_seconds, pause_max_seconds, extra_time_pct)
        self.order: List[str] = [t.id for t in tasks]
        self.languages: Tuple[str, ...] = tuple(languages)  # languages the candidate may switch between (input and output tasks only)
        self.work: Dict[str, TaskWork] = {t.id: TaskWork(t, t.starter_code, t.language) for t in tasks}
        self.final: List[str] = []
        self.started_at: Optional[float] = None
        self.graded = False
        self.auto_submitted = False

    # ---- clock ------------------------------------------------------------------------------
    def start(self, now: float) -> None:
        if self.started_at is None:
            self.started_at = now
            self.window.open(now)

    def tick(self, now: float) -> List[str]:
        events = self.window.tick(now)
        closed_at = self.window.closed_at
        if self.window.state is WindowState.CLOSED and not self.graded and closed_at is not None and now - closed_at > FINALIZE_SECONDS:
            self._grade(auto=True)
        return events

    @property
    def done(self) -> bool:
        return self.graded

    def _task(self, task_id: str) -> TaskWork:
        w = self.work.get(task_id)
        if w is None:
            raise ValueError("unknown task")
        return w

    def _running(self, now: float, grace: bool = False) -> None:
        """Work is only accepted while the clock runs. `grace` also accepts the final hand-in sent within the short
        allowance after time ends (the browser sends the code it is showing at the moment the timer reaches zero)."""
        self.tick(now)
        if self.graded:
            raise ValueError("the coding round is already submitted")
        if self.started_at is None:
            raise ValueError("the coding round has not started")
        if self.window.state is WindowState.CLOSED and not (grace and self.window.closed_at is not None
                                                            and now - self.window.closed_at <= FINALIZE_SECONDS):
            raise ValueError("time is up for the coding round")

    # ---- work -------------------------------------------------------------------------------
    def save(self, now: float, task_id: str, code: str, grace: bool = False) -> None:
        self._running(now, grace)
        w = self._task(task_id)
        if code != w.saved_code:
            w.saved_code, w.edited_at = code, now

    def run_visible(self, now: float, task_id: str, code: str) -> List[TestResult]:
        self._running(now)
        w = self._task(task_id)
        if now - w.last_run < self.MIN_SECONDS_BETWEEN_RUNS:
            raise PermissionError("please wait a moment before running again")
        w.last_run = now
        if code != w.saved_code:
            w.saved_code, w.edited_at = code, now
        return run_task(self.runner, self.current_task(task_id), code, w.task.visible)

    def set_final(self, now: float, task_ids: Sequence[str]) -> None:
        """Mark which tasks count. At most `pick`; a candidate may change the marks until they submit or time ends."""
        self._running(now)
        ids = list(dict.fromkeys(task_ids))
        if len(ids) > self.pick:
            raise ValueError("choose %d question%s as final" % (self.pick, "" if self.pick == 1 else "s"))
        for i in ids:
            self._task(i)
        self.final = [i for i in self.order if i in ids]

    def current_task(self, task_id: str) -> CodingTask:
        """The task in the language the candidate is using for it now (same statement and tests, that language's starter)."""
        w = self._task(task_id)
        if w.task.mode != "stdio" or not w.language or w.language == w.task.language:
            return w.task
        return replace(w.task, language=w.language, starter_code=STARTERS[w.language])

    def set_language(self, now: float, task_id: str, language_id: str, current_code: Optional[str] = None) -> str:
        """Switch the language of one question. The code written so far is kept for that language, and the code last
        written in the new language (or its starter) is returned. Nothing is lost by switching back and forth."""
        self._running(now)
        w = self._task(task_id)
        if w.task.mode != "stdio":
            raise ValueError("this question can only be answered in %s" % language(w.task.language).label)
        if language_id not in self.languages:
            raise ValueError("%s is not available for this test" % (language(language_id).label if language_id in STARTERS else language_id))
        current = w.language or w.task.language
        if current_code is not None and current_code != w.saved_code:
            w.saved_code, w.edited_at = current_code, now
        if language_id == current:
            return w.saved_code
        w.drafts[current] = w.saved_code
        w.language = language_id
        w.saved_code = w.drafts.get(language_id, STARTERS[language_id])
        return w.saved_code

    def log_input(self, task_id: str, events: Sequence[InputEvent]) -> None:
        self._task(task_id).input_events.extend(events)

    def typing_report(self, task_id: Optional[str] = None) -> Dict[str, object]:
        if task_id is not None:
            return analyze(self._task(task_id).input_events)
        merged: List[InputEvent] = []
        for i in self.order:
            merged.extend(self.work[i].input_events)
        return analyze(merged)

    # ---- grading ----------------------------------------------------------------------------
    def submit(self, now: float, final_ids: Optional[Sequence[str]] = None) -> None:
        """Hand in the round. Optionally sets the final marks in the same step (what the browser sends at time-up)."""
        self.tick(now)
        if self.graded:
            return  # idempotent
        if self.started_at is None:
            raise ValueError("the coding round has not started")
        if final_ids is not None:
            ids = list(dict.fromkeys(final_ids))
            if len(ids) > self.pick:
                raise ValueError("choose %d question%s as final" % (self.pick, "" if self.pick == 1 else "s"))
            for i in ids:
                self._task(i)
            self.final = [i for i in self.order if i in ids]
        self._grade(auto=False)

    def counted_ids(self) -> List[str]:
        """The tasks that are scored: the marked ones, topped up if fewer than `pick` were marked."""
        chosen = list(self.final)
        if len(chosen) < self.pick:
            rest = [i for i in self.order if i not in chosen]
            rest.sort(key=lambda i: (-self.work[i].edited_at, self.order.index(i)))  # most recently edited first
            chosen += rest[: self.pick - len(chosen)]
        return [i for i in self.order if i in chosen]

    def _grade(self, auto: bool) -> None:
        self.auto_submitted = auto
        self.final = self.counted_ids()
        for i in self.final:
            w = self.work[i]
            tests = list(w.task.visible) + list(w.task.hidden)
            results = run_task(self.runner, self.current_task(i), w.saved_code, tests)
            vis = [r for r in results if not r.hidden]
            hid = [r for r in results if r.hidden]
            w.submission = Submission(w.saved_code, auto, sum(r.passed for r in vis), len(vis), sum(r.passed for r in hid), len(hid), results)
        self.graded = True
