"""Recursive descent parser: tokens -> AST."""
from . import ast_nodes as ast
from .errors import SQLError
from .lexer import tokenize

AGGREGATES = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
COMPARISONS = {"=", "!=", "<>", "<", "<=", ">", ">="}


class Parser:
    def __init__(self, sql):
        self.tokens = tokenize(sql)
        self.i = 0

    # ---- token helpers ----
    @property
    def current(self):
        return self.tokens[self.i]

    def advance(self):
        token = self.current
        self.i += 1
        return token

    def accept(self, *values):
        if self.current.kind in ("KEYWORD", "OP") and self.current.value in values:
            return self.advance().value
        return None

    def expect(self, value):
        if not self.accept(value):
            self.fail(f"Expected {value}")

    def fail(self, message):
        found = "end of query" if self.current.kind == "EOF" else repr(self.current.value)
        raise SQLError(f"{message}, found {found} at position {self.current.pos}")

    def name(self):
        if self.current.kind != "NAME":
            self.fail("Expected a name")
        return self.advance().value

    def comma_list(self, parse_one):
        items = [parse_one()]
        while self.accept(","):
            items.append(parse_one())
        return tuple(items)

    # ---- statement ----
    def parse(self):
        self.expect("SELECT")
        distinct = bool(self.accept("DISTINCT"))
        items = self.comma_list(self.select_item)
        self.expect("FROM")
        table = self.table_ref()

        joins = []
        while True:
            if self.accept("LEFT"):
                self.accept("OUTER")
                self.expect("JOIN")
                kind = "LEFT"
            elif self.accept("INNER"):
                self.expect("JOIN")
                kind = "INNER"
            elif self.accept("JOIN"):
                kind = "INNER"
            else:
                break
            joined = self.table_ref()
            self.expect("ON")
            joins.append(ast.Join(kind, joined, self.expr()))

        where = self.expr() if self.accept("WHERE") else None
        group_by = ()
        if self.accept("GROUP"):
            self.expect("BY")
            group_by = self.comma_list(self.expr)
        having = self.expr() if self.accept("HAVING") else None
        order_by = ()
        if self.accept("ORDER"):
            self.expect("BY")
            order_by = self.comma_list(self.order_item)
        limit = None
        if self.accept("LIMIT"):
            if not isinstance(self.current.value, int):
                self.fail("LIMIT needs a whole number")
            limit = self.advance().value
        self.accept(";")
        if self.current.kind != "EOF":
            self.fail("Unexpected input")
        return ast.Select(items, table, tuple(joins), where, group_by,
                          having, order_by, limit, distinct)

    def select_item(self):
        if self.accept("*"):
            return ast.SelectItem(ast.Star())
        # table.*
        ahead = self.tokens[self.i:self.i + 3]
        if (len(ahead) == 3 and ahead[0].kind == "NAME"
                and ahead[1].value == "." and ahead[2].value == "*"):
            self.i += 3
            return ast.SelectItem(ast.Star(ahead[0].value))
        expr = self.expr()
        alias = None
        if self.accept("AS"):
            alias = self.name()
        elif self.current.kind == "NAME":
            alias = self.advance().value
        return ast.SelectItem(expr, alias)

    def table_ref(self):
        name = self.name()
        alias = name
        if self.accept("AS"):
            alias = self.name()
        elif self.current.kind == "NAME":
            alias = self.advance().value
        return ast.TableRef(name, alias)

    def order_item(self):
        expr = self.expr()
        direction = self.accept("ASC", "DESC")
        return ast.OrderItem(expr, direction == "DESC")

    # ---- expressions, lowest precedence first ----
    def expr(self):
        left = self.and_expr()
        while self.accept("OR"):
            left = ast.Binary("OR", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.accept("AND"):
            left = ast.Binary("AND", left, self.not_expr())
        return left

    def not_expr(self):
        if self.accept("NOT"):
            return ast.Unary("NOT", self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.additive()
        op = self.accept(*COMPARISONS)
        if op:
            return ast.Binary("!=" if op == "<>" else op, left, self.additive())
        if self.accept("IS"):
            negated = self.accept("NOT")
            self.expect("NULL")
            return ast.Unary("IS NOT NULL" if negated else "IS NULL", left)

        negated = bool(self.accept("NOT"))
        if self.accept("IN"):
            self.expect("(")
            result = ast.InList(left, self.comma_list(self.expr))
            self.expect(")")
        elif self.accept("BETWEEN"):
            low = self.additive()
            self.expect("AND")
            high = self.additive()
            result = ast.Binary("AND", ast.Binary(">=", left, low),
                                ast.Binary("<=", left, high))
        elif self.accept("LIKE"):
            result = ast.Binary("LIKE", left, self.additive())
        elif negated:
            self.fail("Expected IN, BETWEEN or LIKE after NOT")
        else:
            return left
        return ast.Unary("NOT", result) if negated else result

    def additive(self):
        left = self.term()
        while True:
            op = self.accept("+", "-")
            if not op:
                return left
            left = ast.Binary(op, left, self.term())

    def term(self):
        left = self.factor()
        while True:
            op = self.accept("*", "/", "%")
            if not op:
                return left
            left = ast.Binary(op, left, self.factor())

    def factor(self):
        if self.accept("-"):
            return ast.Unary("-", self.factor())
        if self.accept("("):
            inner = self.expr()
            self.expect(")")
            return inner
        token = self.current
        if token.kind in ("NUMBER", "STRING"):
            self.advance()
            return ast.Literal(token.value, type(token.value).__name__)
        if self.accept("NULL"):
            return ast.Literal(None, "null")
        boolean = self.accept("TRUE", "FALSE")
        if boolean:
            return ast.Literal(boolean == "TRUE", "bool")

        name = self.name()
        if name.upper() in AGGREGATES and self.accept("("):
            func = name.upper()
            distinct = bool(self.accept("DISTINCT"))
            if func == "COUNT" and not distinct and self.accept("*"):
                arg = ast.Star()
            else:
                arg = self.expr()
            self.expect(")")
            return ast.Aggregate(func, arg, distinct)
        if self.accept("."):
            return ast.Column(self.name(), name)
        return ast.Column(name)


def parse(sql):
    return Parser(sql).parse()