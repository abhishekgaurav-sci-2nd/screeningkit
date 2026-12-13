"""Runs candidate JavaScript against test cases (features F29, F30, F32).

Two runners sit behind one CodeRunner interface:
  * PistonRunner (production): sends the code to a Piston container sandbox over HTTP. Piston runs each
    submission in its own isolated box with no network, a separate process space, and hard limits on time,
    memory, processes and output.
  * NodeRunner (development and tests only): Node's permission mode in a local subprocess plus resource limits.
    It is NOT a hardened sandbox, and production refuses to use it unless explicitly told to (see config.py).
Hidden tests stay on the server so the candidate never sees them.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence

from .languages import LANGUAGE_IDS, LANGUAGES, language


@dataclass(frozen=True)
class TestCase:
    args: list
    expected: Any
    hidden: bool = False


@dataclass
class TestResult:
    index: int
    passed: bool
    hidden: bool
    actual: Optional[str] = None  # only filled for visible tests
    error: Optional[str] = None


class RunnerUnavailable(RuntimeError):
    pass


class CodeRunner(Protocol):
    def run(self, code: str, function_name: str, tests: Sequence[TestCase]) -> List[TestResult]:
        """JavaScript tasks that call a function (checked through a small harness)."""
        ...

    def run_stdio(self, language_id: str, code: str, tests: Sequence[TestCase]) -> List[TestResult]:
        """Tasks in any language: each test feeds `args[0]` to the program's standard input and compares what it prints."""
        ...


_HARNESS = r"""
'use strict';
const vm = require('node:vm');
const fs = require('node:fs');
const out = (o) => fs.writeSync(1, JSON.stringify(o) + '\n');
const tests = __TESTS__;
const code = __CODE__;
const fn = __FN__;
// Null-prototype global: nothing from this program's own realm is reachable through `this.constructor`.
const ctx = vm.createContext(Object.create(null));
try {
  vm.runInContext(code, ctx, { timeout: 1000 });
} catch (e) {
  out({ fatal: 'The code could not be loaded' + ((e && typeof e.message === 'string') ? ': ' + e.message : '').slice(0, 300) });
  process.exit(0);
}
if (vm.runInContext('typeof ' + fn, ctx) !== 'function') {
  out({ fatal: 'Function ' + fn + ' is not defined' });
  process.exit(0);
}
// Arguments go in as text and are parsed INSIDE the box, and the answer comes back as text, so no object created
// here is ever handed to the candidate's code (that is the usual way out of a vm box).
tests.forEach((t, i) => {
  try {
    ctx.__a = JSON.stringify(t.args);
    const got = vm.runInContext('(function () { var r = ' + fn + '.apply(null, JSON.parse(__a)); return JSON.stringify(r === undefined ? null : r); })()', ctx, { timeout: 1000 });
    const a = typeof got === 'string' ? got : 'null';
    out({ i, passed: a === JSON.stringify(t.expected), actual: a.slice(0, 200) });
  } catch (e) {
    const timeout = e && e.code === 'ERR_SCRIPT_EXECUTION_TIMEOUT';
    let msg = 'The code raised an error';
    try { if (e && typeof e.message === 'string') msg = e.message; } catch (_) { /* ignore */ }
    out({ i, passed: false, error: timeout ? 'Timed out (1 second)' : msg.slice(0, 200) });
  }
});
"""


def _limit_resources() -> None:  # pragma: no cover - runs in the child process before node starts
    """Caps on the child process, on top of node's permission mode: CPU seconds, no big files, no core dumps."""
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def build_script(code: str, function_name: str, tests: Sequence[TestCase]) -> str:
    return (_HARNESS
            .replace("__TESTS__", json.dumps([{"args": t.args, "expected": t.expected} for t in tests]))
            .replace("__CODE__", json.dumps(code))
            .replace("__FN__", json.dumps(function_name)))


def parse_output(stdout: str, crashed: bool, tests: Sequence[TestCase]) -> List[TestResult]:
    """Turn the harness's output lines into one TestResult per test. Anything missing counts as failed."""
    results: List[Optional[TestResult]] = [None] * len(tests)
    fatal: Optional[str] = None
    for line in stdout.splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        if "fatal" in msg:
            fatal = str(msg["fatal"])[:300]
        elif isinstance(msg.get("i"), int) and 0 <= msg["i"] < len(tests):
            t = tests[msg["i"]]
            results[msg["i"]] = TestResult(msg["i"], bool(msg.get("passed")), t.hidden,
                                           None if t.hidden else msg.get("actual"),
                                           None if t.hidden else msg.get("error"))
    fill = fatal or ("Stopped before finishing (crash or timeout)" if crashed else "No result")
    return [r if r is not None else TestResult(i, False, tests[i].hidden, None, None if tests[i].hidden else fill)
            for i, r in enumerate(results)]


def compare_output(actual: str, expected: str) -> bool:
    """Same text, ignoring trailing spaces on each line and blank lines at the end (a missing final newline is fine)."""
    def norm(t: str) -> List[str]:
        lines = [ln.rstrip() for ln in t.replace("\r\n", "\n").split("\n")]
        while lines and lines[-1] == "":
            lines.pop()
        return lines
    return norm(actual) == norm(expected)


def judge_stdio(index: int, test: TestCase, compile_failed: Optional[str], stdout: str, stderr: str, exit_code: Optional[int],
                signal: Optional[str]) -> TestResult:
    """Turn what a program did for one test into a result. Hidden tests never carry any detail."""
    def fail(message: str) -> TestResult:
        return TestResult(index, False, test.hidden, None, None if test.hidden else message)
    if compile_failed is not None:
        return fail("Compilation failed: " + compile_failed.strip()[:400])
    if signal:
        return fail("Stopped: it took too long or used too much memory")
    if exit_code not in (0, None):
        if "error: compilation failed" in stderr:  # Java compiles and runs in one step, so its compile errors arrive as a crash
            return fail("Compilation failed: " + stderr.replace("error: compilation failed", "").strip()[:400])
        return fail("The program crashed: " + (stderr.strip()[:300] or "exit code %s" % exit_code))
    passed = compare_output(stdout, str(test.expected))
    return TestResult(index, passed, test.hidden, None if test.hidden else stdout[:200], None)


class NodeRunner:
    """Development and tests only. See the module note."""

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        self.timeout = timeout_seconds
        self.node = shutil.which("node")

    def available(self) -> bool:
        if not self.node:
            return False
        probe = subprocess.run([self.node, "--permission", "-p", "1"], capture_output=True, text=True, timeout=10)
        return probe.returncode == 0

    def run(self, code: str, function_name: str, tests: Sequence[TestCase]) -> List[TestResult]:
        if not self.available():
            raise RunnerUnavailable("Node 22 or newer with --permission is required for the POC runner")
        script = build_script(code, function_name, tests)
        try:
            proc = subprocess.run(
                [self.node, "--permission", "--max-old-space-size=128", "-"],
                input=script, capture_output=True, text=True, timeout=self.timeout, env={}, cwd="/",
                preexec_fn=_limit_resources if sys.platform != "win32" else None,
            )
            stdout, crashed = proc.stdout, proc.returncode != 0
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            crashed = True
        return parse_output(stdout, crashed, tests)

    def supports(self, language_id: str) -> bool:
        return language_id == "javascript" and self.available()

    def run_stdio(self, language_id: str, code: str, tests: Sequence[TestCase]) -> List[TestResult]:
        """Standard input and output tasks in JavaScript only. Other languages need the code sandbox (PISTON_URL)."""
        if language_id != "javascript":
            raise RunnerUnavailable("%s needs the code sandbox. Set PISTON_URL (see the README)." % language(language_id).label)
        if not self.available():
            raise RunnerUnavailable("Node 22 or newer with --permission is required for the POC runner")
        import os
        import tempfile
        results: List[TestResult] = []
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "main.js")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(code)
            for i, t in enumerate(tests):
                try:
                    proc = subprocess.run([self.node, "--permission", "--allow-fs-read=" + path, "--max-old-space-size=128", path],
                                          input=str(t.args[0]) if t.args else "", capture_output=True, text=True,
                                          timeout=self.timeout, env={}, cwd="/",
                                          preexec_fn=_limit_resources if sys.platform != "win32" else None)
                    results.append(judge_stdio(i, t, None, proc.stdout, proc.stderr, proc.returncode, None))
                except subprocess.TimeoutExpired:
                    results.append(judge_stdio(i, t, None, "", "", None, "SIGKILL"))
        return results


class PistonRunner:
    """Runs the code in a Piston sandbox container (https://github.com/engineer-man/piston).

    The Piston server must have the JavaScript (node) runtime installed, no network, and these limits raised so the
    harness's one-line-per-test output fits: PISTON_RUN_TIMEOUT >= our timeout, PISTON_OUTPUT_MAX_SIZE >= 65536.
    Piston itself should be reachable only from the backend (never published to the internet).
    """

    def __init__(self, url: str, timeout_seconds: float = 10.0, memory_bytes: int = 256 * 1024 * 1024,
                 post: Optional[Callable[[str, dict, float], dict]] = None) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout_seconds
        self.memory_bytes = memory_bytes
        self._post = post or _http_post_json

    def available(self) -> bool:
        try:
            runtimes = _http_get_json(self.url + "/api/v2/runtimes", 5)
        except Exception:
            return False
        return any(r.get("language") == "javascript" for r in runtimes)

    def run(self, code: str, function_name: str, tests: Sequence[TestCase]) -> List[TestResult]:
        body = {
            "language": "javascript", "version": "*",
            "files": [{"name": "main.js", "content": build_script(code, function_name, tests)}],
            "run_timeout": int(self.timeout * 1000), "compile_timeout": 5000,
            "run_memory_limit": self.memory_bytes,
        }
        try:
            reply = self._post(self.url + "/api/v2/execute", body, self.timeout + 15)
        except Exception as exc:
            raise RunnerUnavailable("The code sandbox could not be reached: %s" % type(exc).__name__)
        run = reply.get("run") if isinstance(reply, dict) else None
        if not isinstance(run, dict):
            raise RunnerUnavailable("The code sandbox gave an unexpected answer")
        crashed = bool(run.get("signal")) or run.get("code") not in (0, None)
        return parse_output(str(run.get("stdout") or run.get("output") or ""), crashed, tests)


    # ---- any language, standard input and output --------------------------------------------
    IO_TIMEOUT_SECONDS = 5.0  # for one test: the program's own running time (compiling has its own limit)
    PARALLEL_TESTS = 4

    def _runtimes(self) -> List[Dict[str, Any]]:
        try:
            return _http_get_json(self.url + "/api/v2/runtimes", 5)
        except Exception:
            return []

    def supports(self, language_id: str) -> bool:
        """True when the sandbox has this language installed."""
        wanted = LANGUAGES[language_id].piston_language if language_id in LANGUAGES else language_id
        for r in self._runtimes():
            names = {r.get("language"), *(r.get("aliases") or [])}
            if wanted in names:
                return True
        return False

    def run_stdio(self, language_id: str, code: str, tests: Sequence[TestCase]) -> List[TestResult]:
        from concurrent.futures import ThreadPoolExecutor
        lang = language(language_id)

        def one(item):
            i, t = item
            body = {
                "language": lang.piston_language, "version": "*",
                "files": [{"name": lang.filename, "content": lang.preamble + code}],
                "stdin": str(t.args[0]) if t.args else "",  # only the input goes to the sandbox, never the expected output
                "run_timeout": int(self.IO_TIMEOUT_SECONDS * 1000), "compile_timeout": 10000,
                "run_memory_limit": self.memory_bytes,
            }
            try:
                reply = self._post(self.url + "/api/v2/execute", body, self.IO_TIMEOUT_SECONDS + 25)
            except Exception as exc:
                raise RunnerUnavailable("The code sandbox could not be reached: %s" % type(exc).__name__)
            run = reply.get("run") if isinstance(reply, dict) else None
            if not isinstance(run, dict):
                raise RunnerUnavailable("The code sandbox gave an unexpected answer")
            comp = reply.get("compile")
            failed = None
            if isinstance(comp, dict) and comp.get("code") not in (0, None):
                failed = str(comp.get("stderr") or comp.get("output") or "")
            return judge_stdio(i, t, failed, str(run.get("stdout") or ""), str(run.get("stderr") or ""), run.get("code"), run.get("signal"))

        with ThreadPoolExecutor(max_workers=self.PARALLEL_TESTS) as pool:
            return list(pool.map(one, list(enumerate(tests))))


def _http_post_json(url: str, body: dict, timeout: float) -> dict:
    import urllib.request
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _http_get_json(url: str, timeout: float):
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def install_runtime(url: str, languages: Sequence[str] = ("javascript",), wait_seconds: float = 90.0,
                    post: Callable[[str, dict, float], dict] = _http_post_json) -> str:
    """Make sure the sandbox has these languages. Safe to run again: languages already installed are skipped.
    The Piston container needs internet access for this one step (it downloads each runtime from Piston's package
    server). The result is kept in the sandbox's data volume."""
    import time
    url = url.rstrip("/")
    deadline = time.time() + wait_seconds
    while True:
        try:
            runtimes = _http_get_json(url + "/api/v2/runtimes", 5)
            break
        except Exception:
            if time.time() > deadline:
                raise RunnerUnavailable("The code sandbox at %s did not start" % url)
            time.sleep(2)
    packages = None
    messages = []
    for lid in languages:
        lang = language(lid)
        have = [r for r in runtimes if lang.piston_language in {r.get("language"), *(r.get("aliases") or [])}]
        if have:
            messages.append("%s %s is already installed." % (lang.label, have[0].get("version")))
            continue
        if packages is None:
            packages = _http_get_json(url + "/api/v2/packages", 30)
        offered = [p for p in packages if p.get("language") == lang.piston_package]
        if not offered:
            raise RunnerUnavailable("The sandbox offers no %s runtime to install" % lang.label)
        version = max((p["language_version"] for p in offered), key=lambda v: [int(x) for x in v.split(".")])
        post(url + "/api/v2/packages", {"language": lang.piston_package, "version": version}, 900)
        messages.append("Installed %s %s in the sandbox." % (lang.label, version))
    return "\n".join(messages)
