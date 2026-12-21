# SQL Query Engine From Scratch

Runs SQL directly on CSV and Parquet files. No Pandas, no DuckDB, no SQLite.

## How it works

    SQL text -> Lexer -> Parser (AST) -> Binder -> Optimizer -> Executor

| Stage | File | What it does |
|---|---|---|
| Lexing | `sqlengine/lexer.py` | Splits text into tokens |
| Parsing | `sqlengine/parser.py` | Recursive descent parser that builds an AST |
| Optimizing | `sqlengine/planner.py` | Constant folding, predicate pushdown, projection pruning |
| Storage | `sqlengine/storage.py` | Typed column arrays with null masks |
| Execution | `sqlengine/executor.py` | Column-at-a-time filters, hash join, hash aggregation |

## Supported SQL

SELECT, DISTINCT, aliases, WHERE, INNER and LEFT JOIN, GROUP BY, HAVING,
ORDER BY, LIMIT, COUNT, SUM, AVG, MIN, MAX, AND, OR, NOT, IN, BETWEEN, LIKE,
IS NULL, arithmetic.

## Run it

    python main.py data

Example:

    SELECT d.dept_name, COUNT(*) AS people, AVG(e.salary) AS avg_salary
    FROM employees e JOIN departments d ON e.dept_id = d.id
    GROUP BY d.dept_name ORDER BY avg_salary DESC;

## Parquet (optional)

    pip install -r requirements.txt
    python make_parquet.py

CSV parsing uses Python's built-in `csv` module. Parquet files are decoded with
`pyarrow`. All query processing is custom.

## Tests

    python -m unittest -v

## Limitations

No subqueries, window functions, UNION or writes. Data must fit in memory.