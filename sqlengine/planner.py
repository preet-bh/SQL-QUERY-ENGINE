"""Build a logical plan from the AST, then optimize it."""
from dataclasses import dataclass, field

from . import ast_nodes as ast
from .errors import SQLError
from .evaluator import evaluate


@dataclass
class Scan:
    table: str
    alias: str
    columns: list = field(default_factory=list)
    filters: list = field(default_factory=list)  # pushed down predicates


@dataclass
class Plan:
    query: ast.Select
    scans: list
    where: list  # predicates that could not be pushed down


def bind(query, catalog):
    """Expand * and attach the correct table alias to every column name."""
    refs = [query.table] + [j.table for j in query.joins]
    schemas = {}
    for ref in refs:
        if ref.name.lower() not in catalog:
            raise SQLError(f"Unknown table: {ref.name}")
        if ref.alias.lower() in schemas:
            raise SQLError(f"Duplicate table alias: {ref.alias}")
        columns = catalog[ref.name.lower()].columns
        schemas[ref.alias.lower()] = (ref.alias, {c.lower(): c for c in columns})

    def resolve(column):
        if column.table:
            entry = schemas.get(column.table.lower())
            matches = [entry] if entry and column.name.lower() in entry[1] else []
        else:
            matches = [s for s in schemas.values() if column.name.lower() in s[1]]
        if not matches:
            raise SQLError(f"Unknown column: {column}")
        if len(matches) > 1:
            raise SQLError(f"Ambiguous column: {column} (write table.column)")
        alias, names = matches[0]
        return ast.Column(names[column.name.lower()], alias)

    def bound(expr):
        return ast.transform(
            expr, lambda n: resolve(n) if isinstance(n, ast.Column) else None)

    items = []
    for item in query.items:
        if isinstance(item.expr, ast.Star):
            wanted = item.expr.table
            if wanted and wanted.lower() not in schemas:
                raise SQLError(f"Unknown table alias: {wanted}")
            for key, (alias, names) in schemas.items():
                if not wanted or key == wanted.lower():
                    items += [ast.SelectItem(ast.Column(c, alias), c)
                              for c in names.values()]
        else:
            name = item.alias or (item.expr.name if isinstance(item.expr, ast.Column)
                                  else str(item.expr))
            items.append(ast.SelectItem(bound(item.expr), name))

    # ORDER BY / GROUP BY may use a select alias or a position (ORDER BY 2)
    aliases = {i.alias.lower(): i.expr for i in items}

    def reference(expr):
        if isinstance(expr, ast.Literal) and expr.kind == "int":
            if not 1 <= expr.value <= len(items):
                raise SQLError(f"Position {expr.value} is out of range")
            return items[expr.value - 1].expr

        def replace(node):
            if isinstance(node, ast.Column) and not node.table:
                in_table = any(node.name.lower() in s[1] for s in schemas.values())
                if not in_table and node.name.lower() in aliases:
                    return aliases[node.name.lower()]
            return None

        return bound(ast.transform(expr, replace))

    canonical = {key: alias for key, (alias, _) in schemas.items()}
    return ast.Select(
        items=tuple(items),
        table=ast.TableRef(query.table.name.lower(), canonical[query.table.alias.lower()]),
        joins=tuple(ast.Join(j.kind,
                             ast.TableRef(j.table.name.lower(), j.table.alias),
                             bound(j.condition)) for j in query.joins),
        where=bound(query.where) if query.where else None,
        group_by=tuple(reference(e) for e in query.group_by),
        having=reference(query.having) if query.having else None,
        order_by=tuple(ast.OrderItem(reference(o.expr), o.descending)
                       for o in query.order_by),
        limit=query.limit,
        distinct=query.distinct,
    )


# ---- optimization rules ----
def fold_constants(expr):
    """Rule 1: compute things like 1000 * 50 once, before reading any data."""
    if isinstance(expr, (ast.Literal, ast.Column, ast.Star)):
        return expr
    if isinstance(expr, ast.Unary):
        expr = ast.Unary(expr.op, fold_constants(expr.operand))
    elif isinstance(expr, ast.Binary):
        expr = ast.Binary(expr.op, fold_constants(expr.left), fold_constants(expr.right))
    elif isinstance(expr, ast.InList):
        expr = ast.InList(fold_constants(expr.operand),
                          tuple(fold_constants(i) for i in expr.items))
    elif isinstance(expr, ast.Aggregate):
        return ast.Aggregate(expr.func, fold_constants(expr.arg), expr.distinct)
    if all(isinstance(c, ast.Literal) for c in ast.children(expr)):
        value = evaluate(expr, {}, 1)[0]
        return ast.Literal(value, type(value).__name__)
    return expr


def split_and(expr):
    if isinstance(expr, ast.Binary) and expr.op == "AND":
        return split_and(expr.left) + split_and(expr.right)
    return [expr]


def tables_in(expr):
    return {n.table for n in ast.walk(expr) if isinstance(n, ast.Column)}


def optimize(query):
    scans = [Scan(query.table.name, query.table.alias)]
    scans += [Scan(j.table.name, j.table.alias) for j in query.joins]
    by_alias = {s.alias: s for s in scans}
    nullable = {j.table.alias for j in query.joins if j.kind == "LEFT"}

    # Rule 2: predicate pushdown - filter rows before joining them
    remaining = []
    if query.where:
        for predicate in split_and(fold_constants(query.where)):
            used = tables_in(predicate)
            if len(used) == 1 and not used & nullable:
                by_alias[used.pop()].filters.append(predicate)
            else:
                remaining.append(predicate)

    # Rule 3: projection pruning - only load the columns the query uses
    expressions = [i.expr for i in query.items]
    expressions += [j.condition for j in query.joins]
    expressions += list(query.group_by) + [o.expr for o in query.order_by]
    expressions += [e for e in (query.where, query.having) if e]
    for expr in expressions:
        for node in ast.walk(expr):
            if isinstance(node, ast.Column):
                columns = by_alias[node.table].columns
                if node.name not in columns:
                    columns.append(node.name)
    return Plan(query, scans, remaining)


def explain(plan):
    q = plan.query
    lines = []
    if q.limit is not None:
        lines.append(f"Limit {q.limit}")
    if q.order_by:
        keys = ", ".join(f"{o.expr} {'DESC' if o.descending else 'ASC'}" for o in q.order_by)
        lines.append(f"Sort [{keys}]")
    if q.distinct:
        lines.append("Distinct")
    lines.append(f"Project [{', '.join(str(i.expr) for i in q.items)}]")
    if q.having:
        lines.append(f"Having {q.having}")
    if q.group_by or any(isinstance(n, ast.Aggregate)
                         for i in q.items for n in ast.walk(i.expr)):
        lines.append(f"Aggregate group_by=[{', '.join(map(str, q.group_by))}]")
    if plan.where:
        lines.append(f"Filter {' AND '.join(map(str, plan.where))}")
    for join in reversed(q.joins):
        lines.append(f"{join.kind.title()}Join on {join.condition}")
    for scan in plan.scans:
        text = f"Scan {scan.table} AS {scan.alias} columns={scan.columns}"
        if scan.filters:
            text += f" filter={' AND '.join(map(str, scan.filters))}"
        lines.append(text)
    return "\n".join("  " * min(i, len(lines) - len(plan.scans)) + line
                     for i, line in enumerate(lines))