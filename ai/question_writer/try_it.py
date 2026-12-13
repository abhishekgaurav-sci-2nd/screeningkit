"""Try the AI question writer for a role of your own, without the web app.

From the project root:
  python -m ai.question_writer.try_it --fake                         whole flow with canned replies (no AWS needed)
  python -m ai.question_writer.try_it --fake --show-prompt           also print what the model would be sent
  python -m ai.question_writer.try_it --model <bedrock id>           real Claude: knowledge round, then an adaptive interview
  python -m ai.question_writer.try_it --model <id> --title "Data engineer" --level 3 --skills python sql airflow \
      --jd-file jd.txt --notes "Owns the nightly pipelines"
  python -m ai.question_writer.try_it --model <id> --only knowledge  (or --only interview)

In the interview part you type each answer; the writer judges it and writes a harder question (strong), a same-level question (weak), or a new topic (no answer).
"""
import argparse
import json
import os
import sys

if __package__ in (None, ""):  # also runnable as: python ai/question_writer/try_it.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.question_writer.writer import AdaptiveError, Exchange, LLMQuestionWriter, RoleBrief, build_writer  # noqa: E402

SAMPLE_JD = ("Build and run REST services in Python on AWS for a payments team. Own PostgreSQL schemas and queries, "
             "keep nightly data loads fast and reliable, and help with on-call.")
RUBRIC = ["Names no concrete step", "Names a step but gives no reason", "Clear steps with reasons",
          "Clear steps, trade-offs and how they would measure success"]


def fake_complete(show_prompt: bool):
    """Canned replies in the shape the writer expects, so the whole flow runs without a model."""
    turn = {"n": 0}

    def complete(prompt, max_tokens=None, temperature=None):
        if show_prompt:
            print("\n----- prompt sent to the model -----\n%s\n------------------------------------\n" % prompt)
        if "written knowledge round" in prompt:
            return json.dumps({
                "mcq": [{"question": "Which index type does PostgreSQL use by default for CREATE INDEX?", "skill": "sql",
                         "options": ["Hash", "B-tree", "GIN", "BRIN"], "correct_index": 1}],
                "theory": [{"question": "Explain how you would find out why an API endpoint became slow.", "skill": "python",
                            "rubric": RUBRIC}]})
        turn["n"] += 1
        return json.dumps({
            "question": ["The nightly payments load now takes twice as long. How would you find out why and fix it?",
                         "The load is fast again, but data volume will grow ten times this year. What would you change?",
                         "A teammate wants to add an index to speed up one report. How would you decide?"][min(turn["n"] - 1, 2)],
            "skill": "sql", "rubric": RUBRIC, "difficulty": [3, 4, 2][min(turn["n"] - 1, 2)],
            "assessment": "none" if turn["n"] == 1 else "strong" if turn["n"] == 2 else "weak",
            "move": "start" if turn["n"] == 1 else "harder" if turn["n"] == 2 else "easier",
            "reason": "Canned reply from --fake."})

    return complete


def show_question(q, decision=None):
    print("\n[%s, skill %s%s] %s" % (q.type, q.skill, (", difficulty %s" % decision["difficulty"]) if decision else "", q.text))
    for i, o in enumerate(q.options):
        print("   %s %s%s" % ("ABCD"[i], o, "   <- correct" if i in q.answer else ""))
    for i, anchor in enumerate(q.rubric, 1):
        print("   rubric %d: %s" % (i, anchor))
    if decision and decision.get("assessment") not in (None, "none"):
        print("   writer judged the last answer: %s -> move: %s (%s)" % (decision["assessment"], decision["move"], decision["reason"]))


def main() -> int:
    p = argparse.ArgumentParser(description="Let the AI write interview questions for a role.")
    p.add_argument("--model", help="Bedrock model id (default: BEDROCK_MODEL_ID)")
    p.add_argument("--fake", action="store_true", help="use canned replies instead of a model")
    p.add_argument("--show-prompt", action="store_true", help="print every prompt sent to the model")
    p.add_argument("--title", default="Backend engineer")
    p.add_argument("--level", type=int, choices=(1, 2, 3), default=2, help="1 freshers, 2 three to five years, 3 six+ years")
    p.add_argument("--skills", nargs="+", default=["python", "sql", "aws"])
    p.add_argument("--jd", default=SAMPLE_JD, help="job description text")
    p.add_argument("--jd-file", help="read the job description from a file")
    p.add_argument("--notes", default="", help="the hiring manager's notes")
    p.add_argument("--mcq", type=int, default=5)
    p.add_argument("--theory", type=int, default=3)
    p.add_argument("--rounds", type=int, default=3, help="scenario questions in the interview part")
    p.add_argument("--only", choices=("knowledge", "interview"))
    args = p.parse_args()

    if args.fake:
        writer = LLMQuestionWriter(fake_complete(args.show_prompt), "fake")
        args.mcq, args.theory = 1, 1
    else:
        if args.model:
            os.environ["BEDROCK_MODEL_ID"] = args.model
        writer = build_writer()
        if writer is None:
            print("No model set up. Use --model <bedrock id> (needs boto3 and AWS access), or --fake to see the flow.")
            return 1
        if args.show_prompt:
            real = writer._complete
            writer._complete = lambda prompt, **kw: (print("\n----- prompt -----\n%s\n------------------\n" % prompt), real(prompt, **kw))[1]
    jd = open(args.jd_file, encoding="utf-8").read() if args.jd_file else args.jd
    brief = RoleBrief(args.title, args.level, tuple(args.skills), jd, args.notes)
    print("Writer: %s   Role: %s, level %d, skills %s" % (writer.name, brief.title, brief.level, ", ".join(brief.skills)))

    try:
        if args.only != "interview":
            print("\n=== Knowledge round (%d multiple choice + %d theory) ===" % (args.mcq, args.theory))
            for q in writer.knowledge_round(brief, args.mcq, args.theory):
                show_question(q)
        if args.only != "knowledge":
            print("\n=== Adaptive interview: type your answer, or press Enter for no answer ===")
            q, decision = writer.first_scenario(brief)
            history = []
            for n in range(args.rounds):
                show_question(q, decision)
                if n == args.rounds - 1:
                    break
                answer = input("\nYour answer: ") if sys.stdin.isatty() else ""
                history.append(Exchange(q, answer, decision["difficulty"]))
                q, decision = writer.next_scenario(brief, history)
    except AdaptiveError as exc:
        print("\nThe writer failed: %s" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
