"""Demo data for the dashboards: candidates in every state, built through the real core objects.

Nothing here is fake output from the product. Answers are written by hand, and the coding results
come from running the sample solutions through the actual runner. Used by POST /demo/seed.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .core.coding import CodingRound, tasks_for
from .core.integrity import LOOKING_AWAY, TAB_SWITCH
from .core.interview import Interview, Phase, Turn
from .core.runner import RunnerUnavailable
from .core.settings import Settings, resolve
from .core.typing_analysis import InputEvent

STRONG = ("I would start by reproducing the problem and measuring it, because guessing wastes time. Then I would isolate the "
          "cause, fix the root issue rather than the symptom, and add a regression test and monitoring. The trade-off is "
          "extra effort now against a repeat incident later, and I think the extra hour is clearly worth it.")
MEDIUM = "I would check the logs and try restarting the service to see if that helps, then look at the code that seems suspicious."
WEAK = "I am not sure. Maybe restart it and see."

GOOD_CODE = {
    "two-sum": ("function twoSum(nums, target) {\n  const seen = new Map();\n  for (let i = 0; i < nums.length; i++) {\n"
                "    if (seen.has(target - nums[i])) return [seen.get(target - nums[i]), i];\n    seen.set(nums[i], i);\n  }\n}\n"),
    "balanced-brackets": ("function isBalanced(s) {\n  const pairs = { ')': '(', ']': '[', '}': '{' };\n  const stack = [];\n"
                          "  for (const c of s) {\n    if ('([{'.includes(c)) stack.push(c);\n"
                          "    else if (pairs[c] && stack.pop() !== pairs[c]) return false;\n  }\n  return stack.length === 0;\n}\n"),
    "most-frequent": ("function mostFrequent(words) {\n  const counts = new Map();\n  for (const w of words) counts.set(w, (counts.get(w) || 0) + 1);\n"
                      "  let best = '', most = 0;\n  for (const [w, n] of counts) {\n    if (n > most || (n === most && w < best)) { best = w; most = n; }\n  }\n  return best;\n}\n"),
}
PARTIAL_CODE = {
    "two-sum": ("function twoSum(nums, target) {\n  for (let i = 0; i < nums.length; i++) {\n"
                "    const j = nums.indexOf(target - nums[i]);\n    if (j !== -1 && j > i) return [i, j];\n  }\n}\n"),
    "balanced-brackets": ("function isBalanced(s) {\n  let n = 0;\n  for (const c of s) {\n    if (c === '(') n++;\n"
                          "    if (c === ')') n--;\n    if (n < 0) return false;\n  }\n  return n === 0;\n}\n"),
    "most-frequent": ("function mostFrequent(words) {\n  const counts = {};\n  for (const w of words) counts[w] = (counts[w] || 0) + 1;\n"
                      "  return Object.keys(counts).sort((a, b) => counts[b] - counts[a])[0] || '';\n}\n"),
}

# name, email, role index, state, quality, extra
CANDIDATES: List[Tuple[str, str, int, str, str, str]] = [
    ("Priya Sharma", "priya.sharma@example.com", 0, "completed", "strong", "clean"),
    ("Rahul Verma", "rahul.verma@example.com", 0, "completed", "medium", "flags"),
    ("Ananya Iyer", "ananya.iyer@example.com", 0, "ended", "medium", "looking_away"),
    ("Karthik Rao", "karthik.rao@example.com", 0, "coding", "strong", "one_warning"),
    ("Sneha Kulkarni", "sneha.kulkarni@example.com", 0, "interview", "strong", "clean"),
    ("Vikram Singh", "vikram.singh@example.com", 0, "invited", "", ""),
    ("Meera Nair", "meera.nair@example.com", 1, "completed", "strong", "clean"),
    ("Arjun Patel", "arjun.patel@example.com", 1, "completed", "weak", "clean"),
    ("Divya Menon", "divya.menon@example.com", 1, "invited", "", ""),
    ("Kavya Reddy", "kavya.reddy@example.com", 1, "no_show", "", ""),
]

ROLE_DEFS = [
    ("Backend engineer (Python and SQL)", ["python", "sql"], "Hiring manager wants strong debugging and data skills."),
    ("Full stack engineer (JavaScript)", ["javascript", "api"], "Needs API design and front-end fundamentals."),
]


def _answer(quality: str) -> str:
    return {"strong": STRONG, "medium": MEDIUM, "weak": WEAK}[quality]


def _run_interview(iv: Interview, quality: str, main_to_answer: int, start: float) -> None:
    iv.start()
    t = start
    while iv.phase is not Phase.DONE:
        answered = sum(1 for x in iv.turns if x.transcript is not None)
        if iv.current is None or answered >= main_to_answer:
            break
        iv.open_window(t)
        iv.submit(t + 25, _answer(quality), "typed")
        t += 90


THEORY_ANSWERS = {
    "strong": ("It depends on the situation, but the core idea is to look at the trade-offs: how it behaves under load, how easy it is to test "
               "and change, and what can go wrong. I would explain it with a concrete example, compare the alternatives, and say which I would pick and why."),
    "medium": "It is mostly about how the thing works and when you would use it. I have used it in projects and it works fine for most cases.",
    "weak": "I am not sure. I think it has something to do with performance.",
}


def _run_mcq(mcq: Any, quality: str, start: float) -> None:
    """Answer the multiple-choice round the way a strong, medium or weak candidate would, through the real round object."""
    share = {"strong": 1.0, "medium": 0.6, "weak": 0.25}[quality]
    mcq.start(start)
    for n, q in enumerate(mcq.questions):
        if q.type == "theory":
            mcq.answer_text(start + 30 + n * 60, q.id, THEORY_ANSWERS[quality])
            continue
        order = mcq.option_order[q.id]
        right = [pos for pos, i in enumerate(order) if i in q.answer]
        wrong = [pos for pos in range(len(order)) if pos not in right]
        if (n + 0.5) / len(mcq.questions) <= share:  # share of the multiple-choice answers that are right
            mcq.answer(start + 30 + n * 60, q.id, right)
        elif wrong:
            mcq.answer(start + 30 + n * 60, q.id, wrong[:1])
    mcq.submit(start + 900)


def _run_coding_round(s: Dict[str, Any], session_id: str, runner: Any, quality: str, state: str, now: float) -> CodingRound:
    cfg: Settings = s["settings"]
    tasks = tasks_for(session_id, cfg.coding_task_count)
    rnd = CodingRound(tasks, cfg.coding_pick, cfg.coding_round_seconds, cfg.coding_round_warning_seconds, runner, 0)
    s["coding"] = rnd
    rnd.start(now - 1200)
    first, second, third = [t.id for t in tasks]
    if state == "coding":  # working on the first question, glanced at the second
        rnd.save(now - 900, first, PARTIAL_CODE[first])
        rnd.work[second].edited_at = 0.0
        return rnd
    codes = ({first: GOOD_CODE[first], second: GOOD_CODE[second]} if quality == "strong" else
             {first: PARTIAL_CODE[first], second: PARTIAL_CODE[second]} if quality == "medium" else {})
    for n, (tid, code) in enumerate(codes.items()):
        rnd.save(now - 1000 + n * 200, tid, code)
    rnd.save(now - 500, third, PARTIAL_CODE[third])  # tried the third and left it
    rnd.set_final(now - 400, [first, second])
    try:
        rnd.submit(now - 300)
    except RunnerUnavailable:
        pass  # Node 22 or newer is needed to grade
    return rnd


def seed(roles: Dict[str, Dict[str, Any]], invites: Any, make_session: Callable[[Any], Any],
         sessions: Dict[str, Dict[str, Any]], runner: Any, defaults: Settings, new_role_id: Callable[[], str],
         on_completed: Optional[Callable[[str], None]] = None) -> Dict[str, int]:
    now = time.time()
    role_ids: List[str] = []
    for title, skills, notes in ROLE_DEFS:
        rid = new_role_id()
        roles[rid] = {"id": rid, "title": title, "skills": skills, "notes": notes,
                      "settings": resolve(defaults, {}), "demo": True}
        role_ids.append(rid)

    created = {"candidates": 0}
    for i, (name, email, role_idx, state, quality, extra) in enumerate(CANDIDATES):
        rid = role_ids[role_idx]
        if state in ("invited", "no_show"):  # no_show: the slot was a few hours ago and nobody joined
            inv, _ = invites.create(rid, name, email, now + (i + 1) * 3600 if state == "invited" else now - 4 * 3600)
            invites.mark_sent(inv.id, now - 86400)
            created["candidates"] += 1
            continue
        slot = now - 300
        inv, token = invites.create(rid, name, email, slot)
        inv = invites.redeem(token, now=now)  # the redeemed copy carries the new session id
        make_session(inv)
        s = sessions[inv.session_id]
        s["started_at"] = now - 1800 + i * 60
        s["demo"] = True
        iv: Interview = s["interview"]
        monitor = s["monitor"]

        mcq = s.get("mcq")
        if mcq is not None and state in ("interview", "ended", "coding", "completed"):
            _run_mcq(mcq, quality, now - 3300)
        if state == "interview":
            _run_interview(iv, quality, 1, now - 300)
        elif state == "ended":
            _run_interview(iv, quality, 1, now - 900)
            for k in range(5):
                monitor.record(LOOKING_AWAY, 300 + k * 40, 4.0 + k)
        else:  # coding or completed
            _run_interview(iv, quality, iv.total_questions, now - 2400)
            coding = _run_coding_round(s, inv.session_id, runner, quality, state, now)
            first = coding.order[0]
            if extra == "flags":
                events = [InputEvent(40, "type", 1), InputEvent(95, "paste", 240)]
                coding.log_input(first, events)
                monitor.record("paste", 95)
        if extra in ("flags", "one_warning"):
            monitor.record(TAB_SWITCH, 420)
            if extra == "flags":
                monitor.record(TAB_SWITCH, 780)
        if state == "completed" and on_completed is not None:
            on_completed(inv.session_id)
        created["candidates"] += 1
    return {"roles": len(role_ids), "candidates": created["candidates"]}
