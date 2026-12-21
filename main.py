"""Command line interface.

  python main.py data/*.csv                     interactive mode
  python main.py data -q "SELECT * FROM employees"
"""
import argparse
import glob
import os
import sys
import time

from sqlengine import Engine, SQLError


def format_table(names, rows):
    def show(value):
        if value is None:
            return "NULL"
        if isinstance(value, float):
            return f"{value:.2f}"
        return str(value)

    cells = [[show(v) for v in row] for row in rows]
    widths = [max([len(n)] + [len(r[i]) for r in cells]) for i, n in enumerate(names)]
    line = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    def render(values):
        return "|" + "|".join(f" {v:<{w}} " for v, w in zip(values, widths)) + "|"

    return "\n".join([line, render(names), line] + [render(r) for r in cells] + [line])


def run(engine, text):
    try:
        if text.lower().startswith("explain "):
            print(engine.explain(text[8:]))
            return True
        start = time.perf_counter()
        names, rows = engine.query(text)
        elapsed = (time.perf_counter() - start) * 1000
        print(format_table(names, rows))
        print(f"{len(rows)} row(s) in {elapsed:.1f} ms")
        return True
    except SQLError as error:
        print(f"Error: {error}")
        return False


def expand(paths):
    """Accept files, folders and wildcards (Windows does not expand *)."""
    for path in paths:
        if os.path.isdir(path):
            for extension in ("*.csv", "*.parquet"):
                yield from sorted(glob.glob(os.path.join(path, extension)))
        else:
            yield from sorted(glob.glob(path)) or [path]


def main():
    args = argparse.ArgumentParser(description="Run SQL on CSV and Parquet files")
    args.add_argument("paths", nargs="+", help="data files or folders")
    args.add_argument("-q", "--query", help="run one query and exit")
    options = args.parse_args()

    engine = Engine()
    try:
        for path in expand(options.paths):
            engine.register(path)
    except SQLError as error:
        sys.exit(f"Error: {error}")

    if options.query:
        sys.exit(0 if run(engine, options.query) else 1)

    print(f"Tables: {', '.join(sorted(engine.tables))}")
    print("Type SQL ending with ; | EXPLAIN SELECT ... ; | .tables | .exit")
    buffer = ""
    while True:
        try:
            line = input("...> " if buffer else "sql> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not buffer and line == ".exit":
            break
        if not buffer and line == ".tables":
            for name, table in sorted(engine.tables.items()):
                print(f"{name}: {', '.join(table.columns)}")
            continue
        buffer = f"{buffer}\n{line}".strip()
        if buffer.endswith(";"):
            run(engine, buffer)
            buffer = ""


if __name__ == "__main__":
    main()