"""Question bank model, validation and selection (features F08, F09, F13).

Every question has a type, a skill, a cluster (a group of related skills, for example the Java cluster holds java, spring,
hibernate and microservices) and a difficulty level from 1 to 3: Level 1 for freshers, Level 2 for mid experience (3 to 5 years), Level 3 for experts (6+ years).

  mcq       multiple choice or conceptual question, answered on screen and graded by the server
  theory    theory question, answered in a few typed sentences, rated against a rubric
  scenario  scenario-based question, answered by voice, rated against a rubric

Coding questions are a separate bank (core/coding.py). The old type "spoken" was merged into "scenario"; files and saved data that still say
"spoken" are read as "scenario".

The real bank comes from the SME documents and is imported (admin screen or `python -m app.cli import-questions`).
SEED_BANK is a PLACEHOLDER set so the product runs end to end before the real bank arrives.
Selection never blocks an invite: gaps are reported, not raised (F09).
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

QUESTION_TYPES = ("mcq", "theory", "scenario")
SPOKEN_TYPES = ("scenario",)  # types that are answered by voice
TYPE_LABELS = {"mcq": "MCQ", "theory": "Written", "scenario": "Scenario-based(spoken)", "coding": "Coding"}
KNOWLEDGE_TYPES = ("mcq", "theory")  # types in the first round: answered on screen, by clicking or by typing
STATUSES = ("draft", "in_review", "approved", "retired")
LEVELS = (1, 2, 3)
LEVEL_LABELS = {1: "Level 1 (freshers)", 2: "Level 2 (3 to 5 years)", 3: "Level 3 (6+ years)"}
_LEVEL_WORDS = {"fresher": 1, "junior": 1, "mid": 2, "senior": 3, "expert": 3}  # older data used words
_TAG = re.compile(r"^[a-z0-9][a-z0-9+#._-]{0,39}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    skill: str  # lower-case tag, "general" fits any role
    level: int  # 1 to 3
    rubric: Tuple[str, ...]  # anchors for ratings 1 (weak) to 4 (strong); empty for mcq
    type: str = "scenario"  # mcq, theory or scenario
    cluster: str = ""
    options: Tuple[str, ...] = ()  # mcq only
    answer: Tuple[int, ...] = ()  # mcq only: indexes (from 0) of the correct options
    minutes: float = 0.0  # suggested time; 0 means use the round's default
    status: str = "approved"


def normal_type(value: Any) -> str:
    """Lower-case question type; the old name "spoken" is the same thing as "scenario"."""
    t = str(value or "").strip().lower()
    return "scenario" if t == "spoken" else t


def parse_level(value: Any, clamp: bool = False) -> int:
    """Accepts 2, "2", "L2", "Level 2" and the words fresher, junior, mid, senior, expert.

    clamp=True is for data saved when the scale ran from 1 to 5: Level 4 and 5 load as Level 3 instead of failing."""
    text = str(value).strip().lower()
    if text in _LEVEL_WORDS:
        return _LEVEL_WORDS[text]
    try:
        n = int(re.sub(r"^(level|l)\s*", "", text))
    except ValueError:
        raise ValueError("level must be a number from 1 to 3 (for example 2 or L2), got %r" % (value,))
    if clamp and n >= 1:
        n = min(n, max(LEVELS))
    if n not in LEVELS:
        raise ValueError("level must be from 1 to 3, got %d" % n)
    return n


def _tag(value: Any, what: str) -> str:
    s = str(value or "").strip().lower()
    if not _TAG.match(s):
        raise ValueError("%s must be 1 to 40 characters: letters, digits and + # . _ - only (got %r)" % (what, value))
    return s


def question_from_raw(raw: Mapping[str, Any]) -> Question:
    """Build a question from imported data (a CSV row or a JSON object) and check it. Raises ValueError with a plain message.

    Fields: id, type, skill, cluster (optional), level, text, minutes (optional), status (optional, default approved),
    rubric (4 anchors, for theory and scenario), options and answer (for mcq; the answer is the text of the correct
    option, or several separated by |)."""
    qid = str(raw.get("id") or "").strip()
    if not _ID.match(qid):
        raise ValueError("id must be 1 to 40 characters: letters, digits and . _ - only (got %r)" % qid)
    qtype = normal_type(raw.get("type"))
    if qtype not in QUESTION_TYPES:
        raise ValueError("type must be one of %s (got %r)" % (", ".join(QUESTION_TYPES), qtype))
    text = " ".join(str(raw.get("text") or "").split())
    if not 10 <= len(text) <= 2000:
        raise ValueError("text must be between 10 and 2000 characters")
    skill = _tag(raw.get("skill"), "skill")
    cluster = _tag(raw.get("cluster"), "cluster") if str(raw.get("cluster") or "").strip() else ""
    level = parse_level(raw.get("level"))
    status = str(raw.get("status") or "approved").strip().lower()
    if status not in STATUSES:
        raise ValueError("status must be one of %s" % ", ".join(STATUSES))
    try:
        minutes = float(raw.get("minutes") or 0)
    except (TypeError, ValueError):
        raise ValueError("minutes must be a number")
    if not 0 <= minutes <= 60:
        raise ValueError("minutes must be between 0 and 60")

    def as_list(v: Any) -> List[str]:
        if v is None or v == "":
            return []
        if isinstance(v, (list, tuple)):
            return [str(x).strip() for x in v if str(x).strip()]
        return [p.strip() for p in str(v).split("|") if p.strip()]

    if qtype == "mcq":
        options = as_list(raw.get("options"))
        if not 2 <= len(options) <= 8:
            raise ValueError("an mcq needs 2 to 8 options")
        if len({o.lower() for o in options}) != len(options):
            raise ValueError("the options must all be different")
        answers = as_list(raw.get("answer"))
        if not answers:
            raise ValueError("an mcq needs at least one correct answer")
        lowered = [o.lower() for o in options]
        idx = []
        for a in answers:
            if a.lower() not in lowered:
                raise ValueError("the answer %r is not one of the options" % a)
            idx.append(lowered.index(a.lower()))
        return Question(qid, text, skill, level, (), "mcq", cluster, tuple(options), tuple(sorted(set(idx))), minutes, status)
    rubric = as_list(raw.get("rubric"))
    if len(rubric) != 4:
        raise ValueError("a %s question needs exactly 4 rubric anchors (weak to strong), separated by | in a CSV" % qtype)
    return Question(qid, text, skill, level, tuple(rubric), qtype, cluster, (), (), minutes, status)


def question_to_raw(q: Question) -> Dict[str, Any]:
    """The same shape question_from_raw reads, so an export can be imported again."""
    d: Dict[str, Any] = {"id": q.id, "type": q.type, "skill": q.skill, "cluster": q.cluster, "level": q.level,
                         "minutes": q.minutes, "status": q.status, "text": q.text}
    if q.type == "mcq":
        d["options"] = list(q.options)
        d["answer"] = [q.options[i] for i in q.answer]
    else:
        d["rubric"] = list(q.rubric)
    return d


# ---- Seed bank (PLACEHOLDER content) ------------------------------------------------------------
CLUSTERS = {"python": "backend-python", "sql": "data", "javascript": "frontend", "api": "backend", "testing": "qa",
            "devops": "devops", "java": "backend-java", "spring": "backend-java", "hibernate": "backend-java",
            "microservices": "backend-java", "general": "general"}


def _spoken(qid, text, skill, level, rubric, qtype="scenario"):
    return Question(qid, text, skill, level, tuple(rubric), qtype, CLUSTERS.get(skill, ""))


def _theory(qid, text, skill, level, rubric):
    return Question(qid, text, skill, level, tuple(rubric), "theory", CLUSTERS.get(skill, ""), minutes=2.0)


def _mcq(qid, text, skill, level, options, answer, minutes=2.0):
    return Question(qid, text, skill, level, (), "mcq", CLUSTERS.get(skill, ""), tuple(options),
                    (list(options).index(answer),), minutes)


SEED_BANK: Tuple[Question, ...] = (
    _spoken("py-1", "Explain how you would find and fix a memory leak in a long-running Python service.", "python", 3,
            ("Cannot describe a method", "Names a tool but no method", "Profiles, isolates growth, fixes root cause",
             "Adds monitoring and regression checks as well")),
    _spoken("py-2", "How do generators differ from lists, and when would you choose each?", "python", 2,
            ("Confuses the two", "Knows the difference only", "Explains memory and laziness with an example",
             "Covers trade-offs, iteration limits and pipelines")),
    _spoken("sql-1", "A query on a large orders table became slow. Walk me through how you would speed it up.", "sql", 3,
            ("No plan", "Suggests adding indexes blindly", "Reads the plan, targets the bottleneck, validates",
             "Also weighs write cost, partitioning and caching")),
    _spoken("js-1", "What happens when you type a URL into the browser and the page renders? Focus on what a front-end engineer controls.",
            "javascript", 3,
            ("Very vague", "Lists steps without depth", "Covers network, parsing and rendering with control points",
             "Adds performance and caching strategy")),
    _spoken("js-2", "Explain closures and a bug they can cause in a loop.", "javascript", 2,
            ("Cannot explain", "Defines closures only", "Explains the loop bug and a fix", "Compares var, let and patterns")),
    _spoken("api-1", "Design a REST API for a booking system. What would you decide about errors and versioning?", "api", 3,
            ("No structure", "Lists endpoints only", "Covers resources, errors and versioning", "Adds idempotency and evolution strategy")),
    _spoken("test-1", "How do you decide what to test, and what to leave untested?", "testing", 3,
            ("No approach", "Tests everything or nothing", "Risk-based with a clear pyramid", "Covers flakiness and cost of tests")),
    _spoken("ops-1", "A deployment caused errors in production. What do you do in the first 30 minutes?", "devops", 3,
            ("Panics or no plan", "Rolls back only", "Triage, roll back, communicate, then investigate",
             "Adds postmortem and prevention")),
    _spoken("gen-1", "Tell me about a hard bug you debugged. How did you find the cause?", "general", 2,
            ("No concrete example", "Example without method", "Clear method and result", "Reflects on prevention")),
    _spoken("gen-2", "How would you design a system that must handle ten times today's traffic?", "general", 3,
            ("No structure", "Adds servers only", "Identifies bottlenecks and scales them", "Covers cost, failure modes and trade-offs")),
    _spoken("gen-3", "Describe a technical disagreement you had and how you resolved it.", "general", 3,
            ("No example", "Blames others", "Resolved with evidence", "Changed the decision process")),
    _spoken("gen-4", "What would you want to know before starting work on an unclear requirement?", "general", 2,
            ("Starts coding", "Asks one question", "Clarifies goals, users and constraints", "Proposes a small first slice")),
    # Scenario-based (answered by voice)
    _spoken("sc-java-1", "Your Spring service is slow only at peak hours. Walk me through how you would find the cause and what you would change.",
            "java", 3, ("No method", "Guesses a cause", "Measures first, finds the bottleneck, fixes it, verifies",
                        "Also covers load testing, monitoring and a rollback plan"), "scenario"),
    _spoken("sc-ops-1", "A release must go out tonight, but one automated test is failing and its owner is on leave. What do you do?",
            "devops", 3, ("Ships anyway or refuses without thought", "Decides on opinion only", "Investigates the failure, weighs risk, decides with the team",
                          "Also sets a fix-forward plan and tells stakeholders"), "scenario"),
    _spoken("sc-api-1", "A partner says your API returns different results for the same request. How do you investigate?",
            "api", 3, ("No plan", "Checks one thing only", "Reproduces, checks caching, data changes and versions, then fixes",
                       "Also adds tests, monitoring and communicates with the partner"), "scenario"),
    _spoken("sc-gen-1", "A teammate keeps merging code without tests. How do you handle it?",
            "general", 3, ("Ignores it or escalates at once", "Complains without a plan", "Talks to them, agrees a team rule and checks the pipeline",
                           "Also automates the rule and follows up on the outcome"), "scenario"),
    # Theory (answered in a few typed sentences)
    _theory("th-py-1", "In a few sentences, explain the difference between a list and a tuple in Python and when you would use each.", "python", 2,
            ("Cannot tell them apart", "Says one is mutable but nothing more", "Explains mutability, hashing and a clear use for each",
             "Also covers performance, safety and use as dictionary keys")),
    _theory("th-py-2", "What is the Global Interpreter Lock in Python, and how does it affect a program that uses threads?", "python", 3,
            ("Does not know", "Knows the name only", "Explains that one thread runs Python code at a time and the effect on CPU-bound work",
             "Also names processes, async or native extensions as ways around it")),
    _theory("th-sql-1", "Explain the difference between an INNER JOIN and a LEFT JOIN, with a small example.", "sql", 2,
            ("Confuses them", "Describes one correctly", "Describes both correctly with an example",
             "Also covers NULL handling and the effect on row counts")),
    _theory("th-sql-2", "What is a database transaction and why do the ACID properties matter?", "sql", 3,
            ("Does not know", "Names ACID without meaning", "Explains a transaction and each property briefly",
             "Also gives examples of what goes wrong without them and isolation trade-offs")),
    _theory("th-js-1", "Explain the difference between == and === in JavaScript and which you would normally use.", "javascript", 2,
            ("Does not know", "Says they are similar", "Explains type coercion and prefers ===",
             "Also gives surprising examples and when == is acceptable")),
    _theory("th-js-2", "What is the JavaScript event loop, and why does a long synchronous task freeze the page?", "javascript", 3,
            ("Does not know", "Names it only", "Explains the call stack, task queue and why blocking stops other work",
             "Also covers microtasks, promises and ways to keep the page responsive")),
    _theory("th-java-1", "What is the difference between an abstract class and an interface in Java, and how do you choose between them?", "java", 2,
            ("Confuses them", "States one difference", "Explains state, multiple inheritance and default methods with a use for each",
             "Also covers design guidance and evolution of APIs")),
    _theory("th-java-2", "Explain how garbage collection works in Java at a high level, and one thing a developer can do to help it.", "java", 3,
            ("Does not know", "Says memory is freed automatically", "Explains reachability, generations and pauses",
             "Also covers tuning, leaks through references and monitoring")),
    _theory("th-hib-1", "What are lazy and eager loading in Hibernate, and what problem can lazy loading cause?", "hibernate", 3,
            ("Does not know", "Names them only", "Explains both and the extra queries or lazy initialisation errors",
             "Also covers fetch joins, batch fetching and N+1")),
    _theory("th-spr-1", "What is dependency injection and what does Spring do for you with it?", "spring", 2,
            ("Does not know", "Says objects are created for you", "Explains passing dependencies in and the container managing them",
             "Also covers testing benefits, scopes and constructor injection")),
    _theory("th-api-1", "What does it mean for an HTTP method to be idempotent, and why does it matter for retries?", "api", 2,
            ("Does not know", "Says it is safe", "Explains that repeating the call has the same effect and links it to retries",
             "Also gives examples such as PUT versus POST and idempotency keys")),
    _theory("th-test-1", "What is the difference between a unit test and an integration test, and how many of each would you write?", "testing", 2,
            ("Does not know", "Says one is bigger", "Explains scope, speed and cost with a sensible balance",
             "Also covers the test pyramid, mocks and flakiness")),
    _theory("th-ops-1", "What problem does a container such as Docker solve compared with installing software directly on a server?", "devops", 2,
            ("Does not know", "Says it is a virtual machine", "Explains repeatable environments and isolation",
             "Also covers images, layers, differences from virtual machines and deployment")),
    _theory("th-gen-1", "How would you decide whether a piece of code needs to be refactored? Give the signs you look for.", "general", 2,
            ("No criteria", "Says when it looks bad", "Gives clear signs such as duplication, size and difficulty to change",
             "Also covers tests as a safety net and weighing cost against benefit")),
    # Multiple choice and conceptual
    _mcq("mc-py-1", "What does list.sort() return in Python?", "python", 2, ["A new sorted list", "None", "The same list", "A sorted tuple"], "None"),
    _mcq("mc-py-2", "Which built-in gives average constant-time lookup by key?", "python", 2, ["list", "tuple", "dict", "range"], "dict"),
    _mcq("mc-py-3", "Which keyword defines a function in Python?", "python", 2, ["func", "def", "function", "lambda"], "def"),
    _mcq("mc-sql-1", "Which clause filters groups after aggregation?", "sql", 2, ["WHERE", "HAVING", "GROUP BY", "ORDER BY"], "HAVING"),
    _mcq("mc-sql-2", "What does an index mainly trade away to speed up reads?", "sql", 3,
         ["Faster writes", "Storage space and write speed", "Read accuracy", "Transaction safety"], "Storage space and write speed"),
    _mcq("mc-js-1", "What does console.log(typeof null) print in JavaScript?", "javascript", 2, ["null", "undefined", "object", "number"], "object"),
    _mcq("mc-js-2", "Which keyword declares a block-scoped variable that cannot be reassigned?", "javascript", 2, ["var", "let", "const", "static"], "const"),
    _mcq("mc-java-1", "Which collection does not allow duplicate elements?", "java", 2, ["ArrayList", "LinkedList", "HashSet", "Vector"], "HashSet"),
    _mcq("mc-java-2", "What does the final keyword on a class mean in Java?", "java", 2,
         ["It cannot be instantiated", "It cannot be subclassed", "It has no methods", "It is thread-safe"], "It cannot be subclassed"),
    _mcq("mc-java-3", "Which statement about Java String objects is true?", "java", 3,
         ["They are mutable", "They are immutable", "They are always interned", "They cannot be compared"], "They are immutable"),
    _mcq("mc-java-4", "Which keyword makes a Java class inherit from another class?", "java", 2, ["implements", "extends", "inherits", "super"], "extends"),
    _mcq("mc-sql-3", "Which join returns only the rows that have a match in both tables?", "sql", 2,
         ["LEFT JOIN", "RIGHT JOIN", "INNER JOIN", "FULL OUTER JOIN"], "INNER JOIN"),
    _mcq("mc-hib-1", "What does the N+1 select problem describe?", "hibernate", 3,
         ["One query for the parent plus one per child", "N tables joined in one query", "N transactions in one request", "A query returning N+1 columns"],
         "One query for the parent plus one per child"),
    _mcq("mc-spr-1", "Which annotation marks a class as a Spring-managed service-layer bean?", "spring", 2,
         ["@Entity", "@Service", "@Table", "@Id"], "@Service"),
    _mcq("mc-ms-1", "What is the main purpose of an API gateway in a microservice system?", "microservices", 3,
         ["Store data for services", "Single entry point for routing, authentication and rate limiting", "Compile service code", "Replace the database"],
         "Single entry point for routing, authentication and rate limiting"),
    _mcq("mc-js-3", "What does the === operator check in JavaScript?", "javascript", 2,
         ["Value only", "Value and type", "Type only", "Reference only"], "Value and type"),
    _mcq("mc-js-4", "Which method creates a new array from the results of calling a function on every element?", "javascript", 3,
         ["forEach", "map", "reduce", "push"], "map"),
    _mcq("mc-api-3", "Which status code should an API return for a request with a missing or invalid login?", "api", 2, ["400", "401", "404", "500"], "401"),
    _mcq("mc-api-1", "Which HTTP method is idempotent by definition?", "api", 2, ["POST", "PUT", "PATCH", "CONNECT"], "PUT"),
    _mcq("mc-api-2", "Which status code means a resource was created?", "api", 2, ["200", "201", "204", "302"], "201"),
    _mcq("mc-test-1", "What is a flaky test?", "testing", 2,
         ["A test that is very slow", "A test that passes and fails without code changes", "A test with no assertions", "A test written by hand"],
         "A test that passes and fails without code changes"),
    _mcq("mc-ops-1", "What does a rolling deployment do?", "devops", 2,
         ["Replaces all instances at once", "Replaces instances gradually", "Runs two versions forever", "Skips health checks"], "Replaces instances gradually"),
    _mcq("mc-gen-1", "What is the time complexity of binary search on a sorted array?", "general", 2,
         ["O(n)", "O(log n)", "O(n log n)", "O(1)"], "O(log n)"),
    _mcq("mc-gen-2", "Errors spike right after a release. What is the best first step?", "general", 3,
         ["Wait and watch", "Check recent changes and roll back if needed", "Rewrite the module", "Restart the database"],
         "Check recent changes and roll back if needed"),
)


# ---- Selection --------------------------------------------------------------------------------
def _pool(bank: Iterable[Question], types: Optional[Sequence[str]]) -> List[Question]:
    wanted = tuple(types) if types else SPOKEN_TYPES
    return [q for q in bank if q.status == "approved" and q.type in wanted]


def coverage(skills: Sequence[str], bank: Sequence[Question] = SEED_BANK, level: Optional[int] = None,
             types: Optional[Sequence[str]] = None) -> Dict[str, int]:
    """Questions available per skill. With a level, only questions at that level or one step either side count."""
    pool = _pool(bank, types)
    counts: Dict[str, int] = {}
    for skill in skills:
        s = skill.strip().lower()
        counts[s] = sum(1 for q in pool if q.skill == s and (level is None or abs(q.level - level) <= 1))
    return counts


def coverage_gaps(skills: Sequence[str], bank: Sequence[Question] = SEED_BANK, level: Optional[int] = None,
                  types: Optional[Sequence[str]] = None) -> List[str]:
    """Skills with no bank question. The recruiter sees a warning and AI drafts go to the SME queue."""
    return [s for s, n in coverage(skills, bank, level, types).items() if n == 0]


def by_closeness(items: Sequence[Any], level: Optional[int], rng: Optional[random.Random] = None) -> List[Any]:
    """Items nearest to `level` first: the exact level, then one step away, then further. With `rng` the order inside each step is
    shuffled, so different candidates get different items of the same level. Without it the bank order is kept (stable)."""
    groups: Dict[int, List[Any]] = {}
    for item in items:
        groups.setdefault(abs(item.level - level) if level is not None else 0, []).append(item)
    out: List[Any] = []
    for distance in sorted(groups):
        group = groups[distance]
        if rng is not None:
            rng.shuffle(group)
        out.extend(group)
    return out


SECONDARY_SHARE = 0.3  # of the questions in each group: secondary skills 30%, primary skills 70%


def choose_items(items: Sequence[Any], skills: Sequence[str], count: int, level: Optional[int],
                 rng: Optional[random.Random] = None, secondary: Sequence[str] = (), general: bool = True) -> List[Any]:
    """Pick `count` of `items` (questions or coding problems; each has `.skill` and `.level`).

    The role's skills decide: their own items are used first, and "general" items only fill what is left. Within each group the
    items at the role's level come first, then one level away, then further, so a candidate gets questions at the role's level
    whenever the bank has enough of them. Skills share the picks in turns, so every skill is represented. Without `rng` the
    choice is stable (the same inputs give the same items); with a fresh `rng` for each candidate it is random inside each level
    and the skills' turn order is shuffled, so candidates for one role do not all get the same questions.

    With `secondary` skills, about 30% of the picks come from them and the rest from the primary `skills`, with half-up rounding
    (3 picks: 1 secondary, 2 primary; 5 picks: 2 and 3; 1 pick: all primary). If one side has too few items the other fills in,
    so the group keeps its length. `general=False` leaves out the general fill-in."""
    secondary = [x for x in dict.fromkeys(str(x).strip().lower() for x in secondary) if x and x != "general" and x not in
                 {str(y).strip().lower() for y in skills}]
    if secondary and count > 0:
        wanted_secondary = int(count * SECONDARY_SHARE + 0.5)
        picked = choose_items(items, secondary, wanted_secondary, level, rng, general=False)
        taken = {id(i) for i in picked}
        picked += choose_items([i for i in items if id(i) not in taken], skills, count - len(picked), level, rng, general=general)
        if len(picked) < count:  # the primary side ran out: more from the secondary skills
            taken = {id(i) for i in picked}
            picked += choose_items([i for i in items if id(i) not in taken], secondary, count - len(picked), level, rng, general=False)
        return picked
    wanted: List[str] = []
    for raw in skills:
        skill = raw.strip().lower()
        if skill and skill != "general" and skill not in wanted:
            wanted.append(skill)
    chosen: List[Any] = []
    for group_skills in ((wanted, ["general"]) if general else (wanted,)):
        if len(chosen) >= count:
            break
        order = list(group_skills)
        if rng is not None and len(order) > 1:
            rng.shuffle(order)
        tiers: Dict[str, Dict[int, List[Any]]] = {}
        for skill in order:
            tiers[skill] = {}
            for item in items:
                if item.skill == skill:
                    tiers[skill].setdefault(abs(item.level - level) if level is not None else 0, []).append(item)
            if rng is not None:
                for pool in tiers[skill].values():
                    rng.shuffle(pool)
        for distance in sorted({d for t in tiers.values() for d in t}):
            pools = [tiers[skill].get(distance, []) for skill in order]
            while len(chosen) < count and any(pools):
                for pool in pools:
                    if pool and len(chosen) < count:
                        chosen.append(pool.pop(0))
            if len(chosen) >= count:
                break
    return chosen


def select_questions(skills: Sequence[str], count: int, bank: Sequence[Question] = SEED_BANK, level: Optional[int] = None,
                     types: Optional[Sequence[str]] = None, exclude: Sequence[str] = (),
                     rng: Optional[random.Random] = None, secondary: Sequence[str] = ()) -> List[Question]:
    """Pick `count` approved questions of the given types (default: scenario) for a role: see `choose_items`.
    Questions in `exclude` and non-approved questions are never chosen."""
    skip = set(exclude)
    return choose_items([q for q in _pool(bank, types) if q.id not in skip], skills, count, level, rng, secondary)


def suggest_skills(text: str, bank: Sequence[Question]) -> List[str]:
    """Skills in the bank that a job description mentions (whole-word match, with a few common aliases)."""
    aliases = {"js": "javascript", "node": "javascript", "nodejs": "javascript", "react": "javascript", "typescript": "javascript",
               "postgres": "sql", "postgresql": "sql", "mysql": "sql", "rest": "api", "restful": "api", "spring boot": "spring",
               "jpa": "hibernate", "k8s": "devops", "kubernetes": "devops", "docker": "devops", "cicd": "devops", "jenkins": "devops",
               "selenium": "testing", "qa": "testing", "junit": "testing", "django": "python", "flask": "python", "fastapi": "python"}
    lowered = text.lower().replace("ci/cd", "cicd").replace("node.js", "nodejs")
    lowered = " " + re.sub(r"[^a-z0-9+#]+", " ", lowered) + " "
    known = {q.skill for q in bank if q.status == "approved"} - {"general"}
    found = []
    for skill in sorted(known):
        if " %s " % skill in lowered:
            found.append(skill)
    for alias, skill in aliases.items():
        if skill in known and skill not in found and " %s " % alias in lowered:
            found.append(skill)
    return sorted(found)
