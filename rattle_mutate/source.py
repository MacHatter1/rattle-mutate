"""A conservative Rattle lexer for edits to executable expressions only.

AnTT clauses are opaque, including closure clauses and inline proofs. Keep
character offsets into the original UTF-8 text so a mutation is one splice.
"""
from dataclasses import dataclass
import re


class InputError(ValueError):
    """The selected inputs cannot be handled without guessing."""


@dataclass(frozen=True)
class Token:
    start: int
    end: int
    text: str
    kind: str = "code"


@dataclass(frozen=True)
class Function:
    name: str
    start: int
    opening: int
    closing: int
    header: str
    body: tuple[Token, ...]


WORD = re.compile(r"[^\W\d]\w*")
RAW = re.compile(r'(?:br|cr|r)(#*)"')
QUOTED = re.compile(r'(?:b|c)?"(?:[^"\\]|\\.)*"', re.S)
CHAR = re.compile(r"""b?'(?:[^'\\\n]|\\(?:x[\da-fA-F]{2}|u\{[\da-fA-F_]+\}|.))'""")
NUMBER = re.compile(r"\d\w*(?:\.(?!\.)\d\w*)?")
OP = re.compile(r">>=|<<=|\.\.=|>>|<<|=>|->|::|\.\.|&&|\|\||[<>!=%&|+*/^-]=")
CLAUSES = {"requires", "ensures", "always", "spec", "total_if", "panics_only_if", "canceled"}
PAIRS = {"(": ")", "[": "]", "{": "}"}


def _block(text: str, pos: int, start: str, stop: str) -> int:
    depth = 1
    pos += 2
    while depth:
        if pos >= len(text):
            raise InputError(f"Unclosed {start} comment")
        pair = text[pos:pos + 2]
        if pair == stop or pair == start:
            depth += 1 if pair == start else -1
            pos += 2
        else:
            pos += 1
    return pos


def _line(text: str, pos: int) -> int:
    end = text.find("\n", pos)
    return len(text) if end == -1 else end


def _antt(text: str, pos: int) -> int:
    """Scan the outer braces using AnTT's comment and quoting rules."""
    depth, gap = 1, True
    pos += 1
    while pos < len(text):
        ch = text[pos]
        if gap and text.startswith("--", pos):
            pos = _line(text, pos)
            continue
        if text.startswith("{-", pos):
            pos, gap = _block(text, pos, "{-", "-}"), True
            continue
        if ch == '"':
            s = QUOTED.match(text, pos)
            if not s:
                raise InputError("Unclosed string in AnTT expression")
            pos, gap = s.end(), True
            continue
        if ch == "«":
            end = text.find("»", pos)
            if end == -1:
                raise InputError("Unclosed AnTT identifier")
            pos, gap = end + 1, True
            continue
        if gap and ch == "b" and (char := CHAR.match(text, pos)):
            pos, gap = char.end(), False
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if not depth:
                return pos + 1
        gap = ch in " \n(){}.;,@⦃⦄" and not text.startswith(".b'", pos)
        pos += 1
    raise InputError("Unclosed AnTT expression")


def _clause_start(tokens: list[Token]) -> int | None:
    """Identify a clause immediately before its opening brace."""
    if not tokens:
        return None
    last = tokens[-1].text
    prev = tokens[-2].text if len(tokens) >= 2 else ""
    if last == "!" and prev == "prove":
        return len(tokens) - 2
    if prev == "for" and tokens[-1].kind == "literal":
        return len(tokens) - 2
    if last == "ghost":
        return len(tokens) - 1
    if len(tokens) >= 3 and last in {":", "="} and tokens[-3].text == "ghost":
        return len(tokens) - 3
    i = len(tokens) - 1
    if WORD.fullmatch(last) and last not in CLAUSES:
        i -= 1
    if i >= 0 and tokens[i].text == "*":
        i -= 1
    if i >= 0 and tokens[i].text in CLAUSES:
        return i
    return None


def _tokens(text: str) -> list[Token]:
    pos, tokens = 0, []
    while pos < len(text):
        ch = text[pos]
        if ch.isspace():
            pos += 1
            continue
        if text.startswith("//", pos):
            pos = _line(text, pos)
            continue
        if text.startswith("/*", pos):
            pos = _block(text, pos, "/*", "*/")
            continue
        start, kind = pos, "code"
        if ch == "{" and (i := _clause_start(tokens)) is not None:
            start = tokens[i].start
            del tokens[i:]
            pos, kind = _antt(text, pos), "contract"
        elif raw := RAW.match(text, pos):
            stop = '"' + raw.group(1)
            end = text.find(stop, raw.end())
            if end == -1:
                raise InputError("Unclosed raw string")
            pos, kind = end + len(stop), "literal"
        elif literal := QUOTED.match(text, pos) or CHAR.match(text, pos):
            pos, kind = literal.end(), "literal"
        elif ch == '"':
            raise InputError("Unclosed string")
        elif match := WORD.match(text, pos) or NUMBER.match(text, pos) or OP.match(text, pos):
            pos = match.end()
        else:
            pos += 1
        tokens.append(Token(start, pos, text[start:pos], kind))
    return tokens


def _pairs(tokens: list[Token]) -> dict[int, int]:
    opened, closed = [], {}
    for i, tok in enumerate(tokens):
        if tok.text in PAIRS:
            opened.append(i)
        if tok.text in PAIRS.values():
            if not opened or PAIRS[tokens[opened[-1]].text] != tok.text:
                raise InputError(f"Mismatched delimiter at character {tok.start + 1}")
            closed[opened.pop()] = i
    if opened:
        raise InputError("Unclosed Rattle delimiter")
    return closed


def _opaque(text: str, tokens: list[Token]) -> list[Token]:
    """Make attributes, macro definitions and calls ineligible for editing."""
    pairs = _pairs(tokens)
    out = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        prev = tokens[i - 1].text if i else ""
        # Include ! in a macro but preserve !x and !(x) as unary operators.
        macro = (t.text == "!" and WORD.fullmatch(prev)
                 and prev not in {"if", "while", "return", "else", "break", "match", "let"})
        j = i + 1
        if t.text == "#" and j < len(tokens) and tokens[j].text == "!":
            j += 1
        if macro and prev == "macro_rules":
            j += 1
        if (t.text == "#" or macro) and j in pairs:
            end = pairs[j]
            out.append(Token(t.start, tokens[end].end, text[t.start:tokens[end].end], "opaque"))
            i = end + 1
        else:
            out.append(t)
            i += 1
    return out


def functions(text: str) -> list[Function]:
    """Find named free functions and methods. Skip declarations and nested items."""
    tokens = _opaque(text, _tokens(text))
    pairs = _pairs(tokens)
    result = []
    i = 0
    while i + 1 < len(tokens):
        if tokens[i].text != "fn" or not WORD.fullmatch(tokens[i + 1].text):
            i += 1
            continue
        name, j = tokens[i + 1].text, i + 2
        while j < len(tokens) and tokens[j].text not in {";", "{"}:
            j = pairs.get(j, j) + 1
        if j == len(tokens) or tokens[j].text == ";":
            i = j + 1
            continue
        end = pairs[j]
        body = tuple(tokens[j + 1:end])
        # A nested item could introduce another signature or contract.
        if not any(t.text in {"fn", "mod", "trait", "impl", "enum", "struct"} for t in body):
            start = tokens[i].start
            result.append(Function(
                name, start, tokens[j].start, tokens[end].start,
                text[start:tokens[j].start].strip(), body,
            ))
        i = end + 1
    return result
