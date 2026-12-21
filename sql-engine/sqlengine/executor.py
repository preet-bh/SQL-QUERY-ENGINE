"""Run an optimized plan against columnar data."""
from . import ast_nodes as ast
from .errors import SQLError
from .evaluator import evaluate
from .planner import split_and


def take(batch, indices):
    """Pick rows by position. An index of None produces a NULL row."""
    return {k: [None if i is None else col[i] for i in indices]
            for k, col in batch.items()}


def apply_filters(batch, n, predicates):
    for predicate in predicates:
        mask = evaluate(predicate, batch, n)
        keep = [i for i, v in enumerate(mask) if v is True]
        batch, n = take(batch, keep), len(keep)
    return batch, n


def scan(node, catalog):
    n, columns = catalog[node.table].load(node.columns)
    batch = {ast.Column(name, node.alias): col.to_list()
             for name, col in columns.items()}
    return apply_filters(batch, n, node.filters)


def join(left, n_left, right, n_right, kind, condition):
    """Hash join for equality conditions, nested loop for anything else."""
    equal_keys, others = [], []
    for part in split_and(condition):
        if (isinstance(part, ast.Binary) and part.op == "="
                and isinstance(part.left, ast.Column)
                and isinstance(part.right, ast.Column)):
            if part.left in left and part.right in right:
                equal_keys.append((part.left, part.right))
                continue
            if part.right in left and part.left in right:
                equal_keys.append((part.right, part.left))
                continue
        others.append(part)

    if equal_keys:
        table = {}
        for j, key in enumerate(zip(*(right[r] for _, r in equal_keys))):
            if None not in key:
                table.setdefault(key, []).append(j)
        probes = zip(*(left[l] for l, _ in equal_keys))
        candidates = [table.get(key, []) for key in probes]
    else:
        candidates = [range(n_right)] * n_left

    left_idx, right_idx = [], []
    for i, matches in enumerate(candidates):
        matches = list(matches)
        if others and matches:
            pair = take(left, [i] * len(matches))
            pair.update(take(right, matches))
            count = len(matches)
            for predicate in others:
                mask = evaluate(predicate, pair, count)
                keep = [k for k, v in enumerate(mask) if v is True]
                pair, count = take(pair, keep), len(keep)
                matches = [matches[k] for k in keep]
        if not matches and kind == "LEFT":
            matches = [None]
        left_idx += [i] * len(matches)
        right_idx += matches

    result = take(left, left_idx)
    result.update(take(right, right_idx))
    return result, len(left_idx)


def compute_aggregate(agg, values):
    if not isinstance(agg.arg, ast.Star):
        values = [v for v in values if v is not None]
    if agg.distinct:
        values = list(dict.fromkeys(values))
    if agg.func == "COUNT":
        return len(values)
    if not values:
        return None
    try:
        if agg.func == "SUM":
            return sum(values)
        if agg.func == "AVG":
            return sum(values) / len(values)
        return min(values) if agg.func == "MIN" else max(values)
    except TypeError:
        raise SQLError(f"{agg} needs numbers or values of one type")


def aggregate(batch, n, group_by, aggregates):
    """Hash aggregation. The result is keyed by the expressions themselves."""
    if group_by:
        keys = list(zip(*(evaluate(e, batch, n) for e in group_by)))
        groups = {}
        for i, key in enumerate(keys):
            groups.setdefault(key, []).append(i)
    else:
        groups = {(): range(n)}  # one group, even for an empty table

    result = {e: [key[p] for key in groups] for p, e in enumerate(group_by)}
    for agg in aggregates:
        column = ([1] * n if isinstance(agg.arg, ast.Star)
                  else evaluate(agg.arg, batch, n))
        result[agg] = [compute_aggregate(agg, [column[i] for i in rows])
                       for rows in groups.values()]
    return result, len(groups)


def sort_order(keys, order_by, n):
    """Stable multi-key sort. NULLs go last ascending, first descending."""
    order = list(range(n))
    for values, item in reversed(list(zip(keys, order_by))):
        try:
            order.sort(key=lambda i: (values[i] is None,
                                      0 if values[i] is None else values[i]),
                       reverse=item.descending)
        except TypeError:
            raise SQLError(f"Cannot sort mixed types in {item.expr}")
    return order


def execute(plan, catalog):
    query = plan.query
    batch, n = scan(plan.scans[0], catalog)
    for join_node, scan_node in zip(query.joins, plan.scans[1:]):
        right, n_right = scan(scan_node, catalog)
        batch, n = join(batch, n, right, n_right, join_node.kind, join_node.condition)
    batch, n = apply_filters(batch, n, plan.where)

    outputs = [i.expr for i in query.items]
    searched = outputs + [o.expr for o in query.order_by]
    if query.having:
        searched.append(query.having)
    aggregates = list(dict.fromkeys(
        node for expr in searched for node in ast.walk(expr)
        if isinstance(node, ast.Aggregate)))

    if query.group_by or aggregates:
        batch, n = aggregate(batch, n, query.group_by, aggregates)
    if query.having:
        batch, n = apply_filters(batch, n, [query.having])

    columns = [evaluate(e, batch, n) for e in outputs]
    sort_keys = [evaluate(o.expr, batch, n) for o in query.order_by]
    rows = list(zip(*columns))

    if query.distinct:
        if any(o.expr not in outputs for o in query.order_by):
            raise SQLError("With DISTINCT, ORDER BY must use selected columns")
        first = {}
        for i, row in enumerate(rows):
            first.setdefault(row, i)
        keep = list(first.values())
        rows = [rows[i] for i in keep]
        sort_keys = [[k[i] for i in keep] for k in sort_keys]

    if query.order_by:
        rows = [rows[i] for i in sort_order(sort_keys, query.order_by, len(rows))]
    if query.limit is not None:
        rows = rows[:query.limit]
    return [i.alias for i in query.items], rows