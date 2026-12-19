"""Conservative classification of Rattle's rendered diagnostics."""
from dataclasses import asdict, dataclass
import re

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
ERROR = re.compile(r"^error: (.+)$", re.M)
LOCATION = re.compile(r"^[ \t]*--> (.+):(\d+):(\d+)[ \t]*$", re.M)
PROOF = re.compile(
    r"`([^`]+)` has goals that (?:its tactic doesn't prove|proofs/ doesn't answer)"
)
GOAL = re.compile(r"^[ \t]+goal ([^\s,:]+)(?:, [^:\n]*)?[ \t]*:", re.M)
FRONT_END = re.compile(
    r"expected (?:.+, (?:but )?(?:found|got) .+|an? (?:expression|type|identifier|pattern)\b)"
    r"|mismatched types|type mismatch|unexpected token|no method (?:called|named)"
    r"|can't (?:find|resolve|borrow|move|assign|compare|add|subtract|multiply|divide) "
    r"|unknown (?:field|type|name|variable)\b|integer literal .*out of range"
)
INFRASTRUCTURE = re.compile(
    r"compiler bug:|internal error:|ResourceLimit\b|out of memory|no space left on device"
    r"|segmentation fault|broken pipe|killed by signal|timed out|exceeded (?:its|the) .*limit"
    r"|stopped at its own limit|^Traceback \(most recent call last\):", re.I | re.M
)


@dataclass(frozen=True)
class Target:
    file: str
    function: str
    first: int
    last: int
    goal: str


@dataclass
class Run:
    code: int | None
    output: str
    elapsed_ms: int
    timed_out: bool = False
    problem: str = ""

    def result(self, target: Target | None = None) -> dict:
        status, reason, goals = classify(self, target)
        return dict(**asdict(self), status=status, reason=reason, goals=goals)


def clean(text: str) -> str:
    text = ANSI.sub("", text.replace("\r\n", "\n"))
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", text).strip()


def _matches(expected: str, goal: str) -> bool:
    return expected == "any" or goal == expected or (
        expected == "returns" and goal.startswith("returns-clause-")
    )


def classify(run: Run, target: Target | None) -> tuple[str, str, list[str]]:
    """Credit only the requested function, file, location and obligation."""
    if run.timed_out:
        return "timeout", "The verifier exceeded its time budget.", []
    if run.problem:
        return "inconclusive", run.problem, []
    if run.code is None or run.code < 0 or INFRASTRUCTURE.search(run.output):
        return "inconclusive", "The verifier or its environment failed.", []
    errors = list(ERROR.finditer(run.output))
    if run.code == 0:
        if errors or re.search(r"^ERROR:|^FAILED:", run.output, re.M):
            return "inconclusive", "A zero exit code conflicted with error output.", []
        if target is None:
            return "passed", "The clean copy passed the verifier.", []
        return "survived", "The verifier accepted the edited implementation.", []
    if run.code != 1:
        return "inconclusive", "Unexpected verifier exit status.", []
    if len(errors) != 1:
        return "inconclusive", "Expected exactly one Rattle diagnostic.", []
    if target is None:
        return "inconclusive", "The unmodified project failed verification.", []
    error = errors[0]
    diagnostic = run.output[error.end():]
    where = LOCATION.search(diagnostic)
    if not where:
        return "inconclusive", "The diagnostic has no source location.", []
    file = where[1].removeprefix("./")
    if file != target.file or not target.first <= int(where[2]) <= target.last:
        return "inconclusive", "The failure points outside this function.", []
    proof = PROOF.fullmatch(error[1])
    if not proof:
        if FRONT_END.match(error[1]):
            return "compile_error", "Rattle could not compile the edited code.", []
        return "inconclusive", "The diagnostic does not identify an open proof goal.", []
    if proof[1] != target.function and not proof[1].endswith("-" + target.function):
        return "inconclusive", "The proof failure names another function.", []
    goals = list(dict.fromkeys(GOAL.findall(diagnostic)))
    if not goals:
        return "inconclusive", "No named goal could be read from this diagnostic.", []
    if any(_matches(target.goal, g) for g in goals):
        return "rejected", "The requested proof obligation was left open.", goals
    return "other_goal", "A different proof obligation was left open.", goals
