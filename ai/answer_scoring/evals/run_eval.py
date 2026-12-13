"""Grade the answer scorer against human ratings.

Tests check that the code works. This checks that the scores are good: it runs a scorer over answers that people have
already rated (dataset.jsonl) and reports how often the scorer agrees with them. Run it before you change the model,
the prompt or the parsing, and compare the numbers.

From the project root:
  python -m ai.answer_scoring.evals.run_eval                        placeholder scorer (no AWS needed)
  python -m ai.answer_scoring.evals.run_eval --model <bedrock id>   real Claude (or an open-weight model) on Bedrock
  # Not used (Claude only), kept for later: an open model served by Ollama, vLLM or similar
  # python -m ai.answer_scoring.evals.run_eval --provider openai --base-url http://localhost:11434 --model llama3.1:8b
  python -m ai.answer_scoring.evals.run_eval --out results.json     also save every case's result
  python -m ai.answer_scoring.evals.run_eval --fail-under 0.8       exit 1 if fewer than 80% are within 1 point

Dataset format: one JSON object per line in dataset.jsonl:
  {"id": "sql-slow-03", "question": "...", "rubric": ["weak", "basic", "good", "strong"], "answer": "...",
   "human_rating": 7, "rated_by": "SME initials or team", "notes": "optional"}
human_rating uses the same 0 to 10 scale as the scorer. Rows whose rated_by starts with "example" are made-up
starting points: replace them with real ratings from your subject experts.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

if __package__ in (None, ""):  # also runnable as: python ai/answer_scoring/evals/run_eval.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from ai.answer_scoring.evidence import verify_evidence  # noqa: E402
from ai.answer_scoring.scorer import MAX_RATING, Scorer, get_scorer  # noqa: E402

DATASET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset.jsonl")
BAND_NAMES = ("0 nothing", "1 weak", "2 basic", "3 good", "4 strong")


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    text: str
    rubric: Tuple[str, ...]


@dataclass(frozen=True)
class EvalCase:
    id: str
    question: EvalQuestion
    answer: str
    human_rating: int
    rated_by: str
    notes: str = ""

    @property
    def is_example(self) -> bool:
        return self.rated_by.lower().startswith("example")


@dataclass
class CaseResult:
    id: str
    human_rating: int
    model_rating: Optional[int]  # None: the scorer could not score it (a person would rate it)
    rationale: str
    verified_quotes: int
    rejected_quotes: int
    needs_review: bool

    @property
    def error(self) -> Optional[int]:
        return None if self.model_rating is None else self.model_rating - self.human_rating


@dataclass
class Summary:
    cases: int
    scored: int
    unscored: int
    exact: float  # share of scored cases where the scorer gave the same number
    within_1: float
    within_2: float
    mean_abs_error: float
    bias: float  # mean of (model - human): above 0 means the scorer rates higher than people do
    band_agreement: float  # same rubric band (weak, basic, good, strong)
    with_verified_quote: float  # share of scored, non-empty answers with at least one quote found in the answer
    rejected_quotes: int  # quotes the model invented or changed
    confusion: Dict[str, Dict[str, int]] = field(default_factory=dict)  # human band -> model band -> count


def band(rating: int) -> int:
    """The rubric band a 0 to 10 rating falls in, as the scoring prompt defines it."""
    if rating <= 0:
        return 0
    if rating <= 3:
        return 1
    if rating <= 5:
        return 2
    if rating <= 8:
        return 3
    return 4


def load_dataset(path: str = DATASET) -> List[EvalCase]:
    cases, seen = [], set()
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            try:
                row = json.loads(line)
                rubric = tuple(str(r) for r in row["rubric"])
                rating = row["human_rating"]
                case = EvalCase(str(row["id"]), EvalQuestion(str(row.get("question_id", row["id"])), str(row["question"]), rubric),
                                str(row["answer"]), rating, str(row.get("rated_by", "")), str(row.get("notes", "")))
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError("line %d: %s" % (n, exc)) from None
            if len(rubric) != 4:
                raise ValueError("line %d: rubric needs exactly 4 descriptions, weak to strong" % n)
            if isinstance(rating, bool) or not isinstance(rating, int) or not 0 <= rating <= MAX_RATING:
                raise ValueError("line %d: human_rating must be a whole number from 0 to %d" % (n, MAX_RATING))
            if case.id in seen:
                raise ValueError("line %d: duplicate id %s" % (n, case.id))
            seen.add(case.id)
            cases.append(case)
    if not cases:
        raise ValueError("the dataset is empty: " + path)
    return cases


def evaluate(cases: Sequence[EvalCase], scorer: Scorer) -> List[CaseResult]:
    results = []
    for case in cases:
        scored = scorer.score(case.question, case.answer)
        check = verify_evidence(case.answer, scored.evidence)
        results.append(CaseResult(case.id, case.human_rating, scored.rating, scored.rationale, len(check.verified),
                                  len(check.rejected), bool(scored.needs_review or check.rejected)))
    return results


def summarize(results: Sequence[CaseResult], cases: Sequence[EvalCase]) -> Summary:
    scored = [r for r in results if r.model_rating is not None]
    n = len(scored) or 1  # avoid dividing by zero; shares are 0 when nothing was scored
    errors = [r.error for r in scored]
    answered = {c.id for c in cases if c.answer.strip()}
    with_answer = [r for r in scored if r.id in answered]
    confusion: Dict[str, Dict[str, int]] = {h: {m: 0 for m in BAND_NAMES} for h in BAND_NAMES}
    for r in scored:
        confusion[BAND_NAMES[band(r.human_rating)]][BAND_NAMES[band(r.model_rating)]] += 1
    return Summary(
        cases=len(results), scored=len(scored), unscored=len(results) - len(scored),
        exact=sum(e == 0 for e in errors) / n,
        within_1=sum(abs(e) <= 1 for e in errors) / n,
        within_2=sum(abs(e) <= 2 for e in errors) / n,
        mean_abs_error=sum(abs(e) for e in errors) / n,
        bias=sum(errors) / n,
        band_agreement=sum(band(r.human_rating) == band(r.model_rating) for r in scored) / n,
        with_verified_quote=sum(r.verified_quotes > 0 for r in with_answer) / (len(with_answer) or 1),
        rejected_quotes=sum(r.rejected_quotes for r in results),
        confusion=confusion,
    )


def report(summary: Summary, results: Sequence[CaseResult], cases: Sequence[EvalCase], scorer: Scorer, worst: int = 5) -> str:
    by_id = {c.id: c for c in cases}
    pct = lambda x: "%5.1f%%" % (100 * x)  # noqa: E731
    lines = [
        "Scorer: %s (version %s)%s" % (scorer.name, scorer.version, "  - PLACEHOLDER, not an AI judgment" if scorer.is_placeholder else ""),
        "Cases:  %d (%d scored, %d could not be scored)" % (summary.cases, summary.scored, summary.unscored),
        "",
        "Agreement with human ratings (0 to 10):",
        "  exact match            %s" % pct(summary.exact),
        "  within 1 point         %s" % pct(summary.within_1),
        "  within 2 points        %s" % pct(summary.within_2),
        "  same rubric band       %s" % pct(summary.band_agreement),
        "  mean absolute error    %5.2f points" % summary.mean_abs_error,
        "  bias (model - human)   %+5.2f points  (%s)" % (summary.bias, "rates higher than people" if summary.bias > 0.25
                                                         else "rates lower than people" if summary.bias < -0.25 else "no clear lean"),
        "",
        "Evidence:",
        "  answers with a quote found in the answer   %s" % pct(summary.with_verified_quote),
        "  quotes rejected (invented or changed)      %d" % summary.rejected_quotes,
        "",
        "Rubric bands (rows: human, columns: model):",
        "  %-10s" % "" + "".join("%10s" % b.split()[1] for b in BAND_NAMES),
    ]
    for h in BAND_NAMES:
        lines.append("  %-10s" % h.split()[1] + "".join("%10d" % summary.confusion[h][m] for m in BAND_NAMES))
    off = sorted((r for r in results if r.model_rating is not None and r.error != 0), key=lambda r: -abs(r.error))[:worst]
    if off:
        lines += ["", "Biggest disagreements:"]
        for r in off:
            answer = by_id[r.id].answer.strip().replace("\n", " ")
            lines.append("  %-16s human %2d  model %2d  \"%s\"" % (r.id, r.human_rating, r.model_rating,
                                                                answer[:70] + ("..." if len(answer) > 70 else "")))
    unscored = [r.id for r in results if r.model_rating is None]
    if unscored:
        lines += ["", "Could not be scored: " + ", ".join(unscored)]
    examples = sum(c.is_example for c in cases)
    if examples:
        lines += ["", "Note: %d of %d ratings are made-up examples (rated_by \"example...\"). Replace them with real ratings "
                      "from your subject experts before trusting these numbers." % (examples, len(cases))]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Compare the answer scorer with human ratings.")
    p.add_argument("--dataset", default=DATASET)
    p.add_argument("--provider", choices=("bedrock", "openai"), help="bedrock (default) or openai (an OpenAI-compatible server)")
    p.add_argument("--model", help="model id: a Bedrock model with bedrock, the served model name with openai (none = placeholder)")
    p.add_argument("--base-url", help="with --provider openai: the server, e.g. http://localhost:11434 for Ollama")
    p.add_argument("--limit", type=int, help="only the first N cases (to keep a trial run cheap)")
    p.add_argument("--out", help="write every case's result and the summary to this JSON file")
    p.add_argument("--fail-under", type=float, metavar="SHARE",
                   help="exit with status 1 if the 'within 1 point' share is below this, for example 0.8")
    args = p.parse_args(argv)

    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider
    if args.base_url:
        os.environ["LLM_BASE_URL"] = args.base_url
    if args.model:
        os.environ["LLM_MODEL" if os.environ.get("LLM_PROVIDER") == "openai" else "BEDROCK_MODEL_ID"] = args.model
    cases = load_dataset(args.dataset)[: args.limit]
    scorer = get_scorer()
    results = evaluate(cases, scorer)
    summary = summarize(results, cases)
    print(report(summary, results, cases, scorer))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"scorer": {"name": scorer.name, "version": scorer.version, "is_placeholder": scorer.is_placeholder},
                       "summary": asdict(summary), "results": [asdict(r) for r in results]}, fh, indent=2)
        print("\nSaved", args.out)
    if args.fail_under is not None and summary.within_1 < args.fail_under:
        print("\nFAIL: within 1 point is %.1f%%, below the %.1f%% required." % (100 * summary.within_1, 100 * args.fail_under))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
