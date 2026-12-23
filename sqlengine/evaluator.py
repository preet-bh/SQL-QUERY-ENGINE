"""Vectorized expression evaluation: work on whole columns, not single rows.

NULL is represented by None and follows SQL three-valued logic.
"""
import operator
import re

from . import ast_nodes as ast
from .errors import SQLError

OPERATORS = {
    "=": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
    ">": operator.gt, ">=": operator.ge, "+": operator.add, "-": operator.sub,
    "*": operator.mul,
    "/": lambda a, b: None if b == 0 else a / b,
    "%": lambda a, b: None if b == 0 else a % b,
}


def like_to_regex(pattern):
    parts = {"%": ".*", "_": "."}
    return re.compile("".join(parts.get(c, re.escape(c)) for c in pattern), re.DOTALL)


def sql_and(a, b):
    if a is False or b is False:
        return False
    return None if a is None or b is None else True


def sql_or(a, b):
    if a is True or b is True:
        return True
    return None if a is None or b is None else False


def evaluate(expr, batch, n):
    """Return a list of n values. batch maps column keys to lists."""
    if expr in batch:  # already computed (group keys, aggregates)
        return batch[expr]
    if isinstance(expr, ast.Literal):
        return [expr.value] * n
    if isinstance(expr, ast.Column):
        raise SQLError(f"Column {expr} must appear in GROUP BY or inside an aggregate")
    if isinstance(expr, ast.Aggregate):
        raise SQLError(f"{expr} is not allowed here")

    if isinstance(expr, ast.Unary):
        values = evaluate(expr.operand, batch, n)
        if expr.op == "IS NULL":
            return [v is None for v in values]
        if expr.op == "IS NOT NULL":
            return [v is not None for v in values]
        if expr.op == "NOT":
            return [None if v is None else not v for v in values]
        return [None if v is None else -v for v in values]

    if isinstance(expr, ast.InList):
        values = evaluate(expr.operand, batch, n)
        columns = [evaluate(item, batch, n) for item in expr.items]
        result = []
        for i, v in enumerate(values):
            options = [c[i] for c in columns]
            if v is None:
                result.append(None)
            elif v in options:
                result.append(True)
            else:
                result.append(None if None in options else False)
        return result

    left = evaluate(expr.left, batch, n)
    right = evaluate(expr.right, batch, n)
    if expr.op == "AND":
        return list(map(sql_and, left, right))
    if expr.op == "OR":
        return list(map(sql_or, left, right))
    if expr.op == "LIKE":
        cache = {}
        result = []
        for a, b in zip(left, right):
            if a is None or b is None:
                result.append(None)
                continue
            if b not in cache:
                cache[b] = like_to_regex(str(b))
            result.append(bool(cache[b].fullmatch(str(a))))
        return result
    fn = OPERATORS[expr.op]
    try:
        return [None if a is None or b is None else fn(a, b)
                for a, b in zip(left, right)]
    except TypeError:
        raise SQLError(f"Type mismatch in {expr}")