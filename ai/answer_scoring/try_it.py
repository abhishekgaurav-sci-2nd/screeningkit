"""Try answer scoring on your own question and answer, without the web app.

From the project root:
  python -m ai.answer_scoring.try_it                                  sample question and answer, placeholder scorer
  python -m ai.answer_scoring.try_it --answer "I would profile it..."  your own answer
  python -m ai.answer_scoring.try_it --answer-file answer.txt --question "..." --rubric "weak" "basic" "good" "strong"
  python -m ai.answer_scoring.try_it --model <bedrock model id>       real Claude on Bedrock (needs boto3 and AWS access)
  python -m ai.answer_scoring.try_it --check --model <id>             only check the Bedrock connection
  python -m ai.answer_scoring.try_it --show-prompt                    print the prompt the model would get
"""
import argparse
import os
import sys
from dataclasses import dataclass
from typing import Tuple

if __package__ in (None, ""):  # also runnable as: python ai/answer_scoring/try_it.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ai.answer_scoring.evidence import verify_evidence  # noqa: E402
from ai.answer_scoring.scorer import MAX_RATING, build_prompt, check_bedrock, get_scorer  # noqa: E402


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    rubric: Tuple[str, ...]


SAMPLE_QUESTION = "Explain how you would find and fix a memory leak in a long-running Python service."
SAMPLE_RUBRIC = ("Cannot describe a method", "Names a tool but no method", "Profiles, isolates growth, fixes root cause",
                 "Adds monitoring and regression checks as well")
SAMPLE_ANSWER = ("I would reproduce it first and measure memory over time because guessing wastes time. Then I would use "
                 "tracemalloc to see which objects grow, fix the root cause, and add a regression test and a memory "
                 "metric with an alert so it cannot come back.")


def main() -> int:
    p = argparse.ArgumentParser(description="Rate one answer against a rubric, then check the evidence quotes.")
    p.add_argument("--question", default=SAMPLE_QUESTION)
    p.add_argument("--rubric", nargs=4, metavar=("WEAK", "BASIC", "GOOD", "STRONG"), default=SAMPLE_RUBRIC)
    p.add_argument("--answer", help="the candidate's answer (default: a sample answer)")
    p.add_argument("--answer-file", help="read the answer from a text file")
    p.add_argument("--model", help="Bedrock model id (default: BEDROCK_MODEL_ID; none = placeholder scorer)")
    p.add_argument("--check", action="store_true", help="only check the Bedrock connection")
    p.add_argument("--show-prompt", action="store_true", help="print the prompt sent to the model")
    args = p.parse_args()

    if args.model:
        os.environ["BEDROCK_MODEL_ID"] = args.model
    if args.check:
        print(check_bedrock())
        return 0

    answer = SAMPLE_ANSWER
    if args.answer_file:
        with open(args.answer_file, encoding="utf-8") as fh:
            answer = fh.read()
    elif args.answer is not None:
        answer = args.answer
    question = Question("try-it", args.question, tuple(args.rubric))

    if args.show_prompt:
        print(build_prompt(question, answer))
        print("-" * 60)

    scorer = get_scorer()
    print("Scorer:   %s%s" % (scorer.name, "  (placeholder, not an AI judgment)" if scorer.is_placeholder else ""))
    print("Question: %s" % question.text)
    print("Answer:   %s\n" % answer.strip())
    result = scorer.score(question, answer)
    check = verify_evidence(answer, result.evidence)
    rating = "not scored, a person needs to rate it" if result.rating is None else "%s / %d" % (result.rating, MAX_RATING)
    print("Rating:    %s" % rating)
    print("Rationale: %s" % result.rationale)
    print("Evidence found in the answer:")
    for e in check.verified:
        print('  + "%s"' % e["quote"])
    for e in check.rejected:
        print('  - "%s"  (rejected: %s)' % (e["quote"], e["reason"]))
    if not check.verified and not check.rejected:
        print("  (none)")
    print("Needs human review: %s" % ("yes" if result.needs_review or check.rejected or not check.verified else "no"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
