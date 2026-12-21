"""Lexical analysis: turn SQL text into a list of tokens."""
import re
from typing import NamedTuple

from .errors import SQLError

KEYWORDS = {
    "SELECT", "DISTINCT", "FROM", "WHERE", "GROUP", "BY", "HAVING", "ORDER",
    "LIMIT", "ASC", "DESC", "AS", "JOIN", "INNER", "LEFT", "OUTER", "ON",
    "AND", "OR", "NOT", "IS", "NULL", "IN", "BETWEEN", "LIKE", "TRUE", "FALSE",
}

TOKEN_RE = re.compile(
    r"""
    (?P<SPACE>\s+|--[^\n]*)
  | (?P<NUMBER>\d+(\.\d+)?)
  | (?P<STRING>'(?:[^']|'')*')
  | (?P<QUOTED>"[^"]+")
  | (?P<NAME>[A-Za-z_]\w*)
  | (?P<OP><>|!=|<=|>=|=|<|>|\+|-|\*|/|%|\(|\)|,|\.|;)
""",
    re.VERBOSE,
)


class Token(NamedTuple):
    kind: str    # KEYWORD, NAME, NUMBER, STRING, OP or EOF
    value: object
    pos: int


def tokenize(sql):
    tokens, pos = [], 0
    while pos < len(sql):
        match = TOKEN_RE.match(sql, pos)
        if not match:
            raise SQLError(f"Unexpected character {sql[pos]!r} at position {pos}")
        kind, text = match.lastgroup, match.group()
        if kind == "NUMBER":
            tokens.append(Token(kind, float(text) if "." in text else int(text), pos))
        elif kind == "STRING":
            tokens.append(Token(kind, text[1:-1].replace("''", "'"), pos))
        elif kind == "QUOTED":
            tokens.append(Token("NAME", text[1:-1], pos))
        elif kind == "NAME" and text.upper() in KEYWORDS:
            tokens.append(Token("KEYWORD", text.upper(), pos))
        elif kind != "SPACE":
            tokens.append(Token(kind, text, pos))
        pos = match.end()
    tokens.append(Token("EOF", None, pos))
    return tokens