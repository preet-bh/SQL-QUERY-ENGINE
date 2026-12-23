"""Columnar storage: every column is one contiguous, typed array."""
import csv
import os
import re
from array import array

from .errors import SQLError

INT_RE = re.compile(r"-?(0|[1-9]\d*)$")
FLOAT_RE = re.compile(r"-?(0|[1-9]\d*)\.\d+([eE][+-]?\d+)?$")


class ColumnData:
    """Typed values plus a null mask (1 byte per row)."""

    def __init__(self, values):
        self.nulls = bytearray(v is None for v in values)
        kinds = {type(v) for v in values if v is not None}
        self.dtype = "object"
        self.data = list(values)
        try:
            if kinds == {int}:
                self.data = array("q", (0 if v is None else v for v in values))
                self.dtype = "int64"
            elif kinds and kinds <= {int, float}:
                self.data = array("d", (0.0 if v is None else v for v in values))
                self.dtype = "float64"
            elif kinds == {str}:
                self.dtype = "string"
        except OverflowError:
            self.data = list(values)

    def to_list(self):
        if 1 not in self.nulls:
            return list(self.data)
        return [None if n else v for v, n in zip(self.data, self.nulls)]


def infer_column(raw):
    """Turn CSV strings into ints, floats or strings. Empty means NULL."""
    present = [v for v in raw if v != ""]
    if present and all(INT_RE.match(v) for v in present):
        convert = int
    elif present and all(INT_RE.match(v) or FLOAT_RE.match(v) for v in present):
        convert = float
    else:
        convert = str
    return ColumnData([None if v == "" else convert(v) for v in raw])


class CSVTable:
    def __init__(self, path):
        self.path = path
        self.cache = {}
        self._rows = None
        with open(path, newline="", encoding="utf-8-sig") as f:
            self.columns = next(csv.reader(f), [])
        if not self.columns:
            raise SQLError(f"{path} has no header row")

    def _read_rows(self):
        if self._rows is None:
            with open(self.path, newline="", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                next(reader)
                self._rows = [row for row in reader if row]
            width = len(self.columns)
            for number, row in enumerate(self._rows, 1):
                if len(row) != width:
                    raise SQLError(f"{self.path}: data row {number} has "
                                   f"{len(row)} fields, expected {width}")
        return self._rows

    def load(self, names):
        """Build only the requested columns. Returns (row_count, {name: ColumnData})."""
        rows = self._read_rows()
        for name in names:
            if name not in self.cache:
                index = self.columns.index(name)
                self.cache[name] = infer_column([row[index] for row in rows])
        return len(rows), {name: self.cache[name] for name in names}


class ParquetTable:
    """pyarrow only decodes the file format. All query work is done by us."""

    def __init__(self, path):
        try:
            import pyarrow.parquet as pq
        except ImportError:
            raise SQLError("Parquet files need pyarrow: pip install pyarrow")
        self.pq = pq
        self.path = path
        self.columns = pq.read_schema(path).names
        self.row_count = pq.read_metadata(path).num_rows
        self.cache = {}

    def load(self, names):
        missing = [n for n in names if n not in self.cache]
        if missing:
            table = self.pq.read_table(self.path, columns=missing)
            for name in missing:
                self.cache[name] = ColumnData(table.column(name).to_pylist())
        return self.row_count, {name: self.cache[name] for name in names}


def open_table(path):
    if not os.path.isfile(path):
        raise SQLError(f"File not found: {path}")
    extension = os.path.splitext(path)[1].lower()
    if extension == ".csv":
        return CSVTable(path)
    if extension == ".parquet":
        return ParquetTable(path)
    raise SQLError(f"Unsupported file type: {extension}")