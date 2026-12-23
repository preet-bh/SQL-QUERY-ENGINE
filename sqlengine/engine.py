"""The public interface: register files, then run SQL."""
import os

from .executor import execute
from .parser import parse
from .planner import bind, explain, optimize
from .storage import open_table


class Engine:
    def __init__(self):
        self.tables = {}

    def register(self, path, name=None):
        name = name or os.path.splitext(os.path.basename(path))[0]
        self.tables[name.lower()] = open_table(path)
        return name

    def plan(self, sql):
        return optimize(bind(parse(sql), self.tables))

    def query(self, sql):
        """Return (column_names, rows)."""
        return execute(self.plan(sql), self.tables)

    def explain(self, sql):
        return explain(self.plan(sql))