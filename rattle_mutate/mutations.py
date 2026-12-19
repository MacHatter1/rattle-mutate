"""Small, stable, single-site edits. A plan selects exact source fragments."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from .source import Function, InputError, Token, functions


BOUNDARY = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
COMPARISON = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}
ARITHMETIC = {"+": "-", "-": "+", "*": "/", "/": "*", "%": "/",
              "+=": "-=", "-=": "+=", "*=": "/=", "/=": "*="}
LOGIC = {"&&": "||", "||": "&&", "true": "false", "false": "true"}
OPERATORS = {
    "comparison": COMPARISON, "boundary": BOUNDARY, "literal": {},
    "arithmetic": ARITHMETIC, "logic": LOGIC,
}
INTEGER = re.compile(r"([0-9][0-9_]*)([ui](?:8|16|32|64|128|size))?")
GOAL = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*")


def digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def location(text: str, index: int) -> tuple[int, int]:
    return text.count("\n", 0, index) + 1, index - text.rfind("\n", 0, index)


@dataclass(frozen=True)
class Mutation:
    file: str
    function: Function
    start: int
    old: str
    new: str
    operator: str
    goal: str

    @property
    def id(self) -> str:
        fields = [self.file, self.function.name, self.start, self.old, self.new]
        return digest(json.dumps(fields, ensure_ascii=False))[:12]

    def apply(self, text: str) -> str:
        if not text.startswith(self.old, self.start):
            raise InputError(f"Stale edit {self.id}")
        return text[:self.start] + self.new + text[self.start + len(self.old):]

    def describe(self, text: str) -> dict:
        """Construct one hunk at the exact changed line, even for repeated bodies."""
        line, column = location(text, self.start)
        lines = text.split("\n")
        if lines[-1] == "":
            lines.pop()
        row = line - 1
        lo, hi = max(row - 2, 0), min(row + 3, len(lines))
        before = lines[row]
        after = before[:column - 1] + self.new + before[column - 1 + len(self.old):]
        hunk = [
            f"--- a/{self.file}", f"+++ b/{self.file}",
            f"@@ -{lo + 1},{hi - lo} +{lo + 1},{hi - lo} @@",
            *(" " + s for s in lines[lo:row]), "-" + before, "+" + after,
            *(" " + s for s in lines[row + 1:hi]),
        ]
        if hi == len(lines) and not text.endswith("\n"):
            marker = r"\ No newline at end of file"
            if hi == row + 1:
                hunk.insert(-1, marker)
            hunk.append(marker)
        return {
            "id": self.id, "file": self.file, "function": self.function.name,
            "line": line, "column": column, "old": self.old, "new": self.new,
            "operator": self.operator, "expected_goal": self.goal,
            "header": self.function.header, "before": before.rstrip("\r"),
            "after": after.rstrip("\r"), "diff": "\n".join(hunk) + "\n",
        }


def _replacement(kind: str, tok: Token, left: str, right: str) -> str | None:
    op = tok.text
    if tok.kind != "code":
        return None
    if kind == "literal":
        m = INTEGER.fullmatch(op)
        if not m or left == "." or (right == "." and m[2] is None):
            return None
        return ("1" if not m[1].strip("0_") else "0") + (m[2] or "")
    change = OPERATORS[kind].get(op)
    if not change:
        return None
    # Suppress obvious generic brackets, pointers, unary signs and closures.
    if op in {"<", ">"} and (left == "::" or right in {"(", "::", "{", ";", ","}):
        return None
    if op in {"-", "*", "||", "&&"} and (
        not left or left in {"(", "[", "{", "=", "=>", ":", ",", "return", "if", "let",
                              "+", "-", "/", "*", "!", "&", "&&", "|", "||"}
    ):
        return None
    return change


def generate(sources: dict[str, str], selectors: list[str], kinds: list[str], goal: str):
    for file, text in sources.items():
        for fn in functions(text):
            if selectors and fn.name not in selectors:
                continue
            for i, tok in enumerate(fn.body):
                left = fn.body[i - 1].text if i else ""
                right = fn.body[i + 1].text if i + 1 < len(fn.body) else ""
                for kind in kinds or OPERATORS:
                    replacement = _replacement(kind, tok, left, right)
                    if replacement is None:
                        continue
                    # Operator substitutions must not create a comment boundary.
                    context = text[max(0, tok.start - 1):tok.start] + replacement + text[tok.end:tok.end + 1]
                    if any(x in context for x in ("/*", "//", "*/")):
                        continue
                    yield Mutation(file, fn, tok.start, tok.text, replacement, kind, goal)


def read_plan(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise InputError("A plan must be a nonempty JSON list")
    required = {"file", "function", "from", "to"}
    for number, row in enumerate(data, 1):
        if (not isinstance(row, dict) or not required <= row.keys()
                or row.keys() - required - {"goal", "line"}):
            raise InputError(f"Invalid keys in plan item {number}")
        for field in required | ({"goal"} & row.keys()):
            value = row[field]
            if (not isinstance(value, str) or ("\n" in value or "\r" in value or "\x00" in value)
                    or (not value.strip() and field != "to")):
                raise InputError(f"Invalid {field} in plan item {number}")
        if row["from"] == row["to"] or not GOAL.fullmatch(row.get("goal", "returns")):
            raise InputError(f"No change or invalid goal in plan item {number}")
        if "line" in row and (type(row["line"]) is not int or row["line"] < 1):
            raise InputError(f"Invalid line in plan item {number}")
    return data


def _fingerprint(fns: list[Function]):
    return [
        (fn.header, [t.text for t in fn.body if t.kind != "code"])
        for fn in fns
    ]


def _is_code(fn: Function, text: str, start: int, end: int) -> bool:
    cursor = start
    for tok in fn.body:
        if tok.end <= start or tok.start >= end:
            continue
        if (tok.kind != "code" or tok.start < start or tok.end > end
                or text[cursor:tok.start].strip()):
            return False
        cursor = tok.end
    return cursor > start and not text[cursor:end].strip()


def scripted(sources: dict[str, str], plan: list[dict], goal: str):
    by_file = {name: functions(text) for name, text in sources.items()}
    for number, row in enumerate(plan, 1):
        file = row["file"]
        text, fns = sources[file], by_file[file]
        old, new = row["from"], row["to"]
        if any(part in new for part in ("//", "/*", "*/", "#", '"', "'")):
            raise InputError(f"Use a plain code expression in plan item {number}")
        found = []
        for fn in fns:
            if fn.name != row["function"]:
                continue
            start = fn.opening
            while (start := text.find(old, start + 1, fn.closing)) != -1:
                if "line" in row and row["line"] != location(text, start)[0]:
                    continue
                if _is_code(fn, text, start, start + len(old)):
                    found.append((fn, start))
        if len(found) != 1:
            raise InputError(f"Plan item {number} matched {len(found)} code sites, expected one")
        fn, start = found[0]
        edit = Mutation(file, fn, start, old, new, "manual", row.get("goal", goal))
        updated = edit.apply(text)
        if _fingerprint(fns) != _fingerprint(functions(updated)):
            raise InputError(f"Plan item {number} changes a header or protected expression")
        yield edit
