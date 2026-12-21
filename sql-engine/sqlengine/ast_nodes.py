"""Abstract Syntax Tree node types. Frozen so they can be compared and hashed."""
from dataclasses import dataclass
from typing import Optional, Tuple


class Expr:
    pass


@dataclass(frozen=True)
class Literal(Expr):
    value: object
    kind: str = ""

    def __str__(self):
        if self.value is None:
            return "NULL"
        return repr(self.value)


@dataclass(frozen=True)
class Column(Expr):
    name: str
    table: Optional[str] = None

    def __str__(self):
        return f"{self.table}.{self.name}" if self.table else self.name


@dataclass(frozen=True)
class Star(Expr):
    table: Optional[str] = None

    def __str__(self):
        return f"{self.table}.*" if self.table else "*"


@dataclass(frozen=True)
class Unary(Expr):
    op: str  # NOT, -, IS NULL, IS NOT NULL
    operand: Expr

    def __str__(self):
        if self.op.startswith("IS"):
            return f"{self.operand} {self.op}"
        return f"{self.op} {self.operand}"


@dataclass(frozen=True)
class Binary(Expr):
    op: str
    left: Expr
    right: Expr

    def __str__(self):
        return f"({self.left} {self.op} {self.right})"


@dataclass(frozen=True)
class InList(Expr):
    operand: Expr
    items: Tuple[Expr, ...]

    def __str__(self):
        return f"{self.operand} IN ({', '.join(map(str, self.items))})"


@dataclass(frozen=True)
class Aggregate(Expr):
    func: str  # COUNT, SUM, AVG, MIN, MAX
    arg: Expr
    distinct: bool = False

    def __str__(self):
        prefix = "DISTINCT " if self.distinct else ""
        return f"{self.func}({prefix}{self.arg})"


@dataclass(frozen=True)
class SelectItem:
    expr: Expr
    alias: Optional[str] = None


@dataclass(frozen=True)
class TableRef:
    name: str
    alias: str


@dataclass(frozen=True)
class Join:
    kind: str  # INNER or LEFT
    table: TableRef
    condition: Expr


@dataclass(frozen=True)
class OrderItem:
    expr: Expr
    descending: bool = False


@dataclass(frozen=True)
class Select:
    items: Tuple[SelectItem, ...]
    table: TableRef
    joins: Tuple[Join, ...] = ()
    where: Optional[Expr] = None
    group_by: Tuple[Expr, ...] = ()
    having: Optional[Expr] = None
    order_by: Tuple[OrderItem, ...] = ()
    limit: Optional[int] = None
    distinct: bool = False


def children(expr):
    if isinstance(expr, Unary):
        return (expr.operand,)
    if isinstance(expr, Binary):
        return (expr.left, expr.right)
    if isinstance(expr, InList):
        return (expr.operand,) + expr.items
    if isinstance(expr, Aggregate):
        return (expr.arg,)
    return ()


def walk(expr):
    """Yield an expression and everything nested inside it."""
    yield expr
    for child in children(expr):
        yield from walk(child)


def transform(expr, fn):
    """Rebuild a tree. fn(node) returns a replacement, or None to keep going."""
    replacement = fn(expr)
    if replacement is not None:
        return replacement
    if isinstance(expr, Unary):
        return Unary(expr.op, transform(expr.operand, fn))
    if isinstance(expr, Binary):
        return Binary(expr.op, transform(expr.left, fn), transform(expr.right, fn))
    if isinstance(expr, InList):
        return InList(transform(expr.operand, fn),
                      tuple(transform(i, fn) for i in expr.items))
    if isinstance(expr, Aggregate):
        return Aggregate(expr.func, transform(expr.arg, fn), expr.distinct)
    return expr