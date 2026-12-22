"""Datasets: an in-memory catalog backed by a tiny column store that the C# host reads too.

On disk a dataset is a folder::

    wells/
      dataset.json     {"format": "dashatlas-dataset/1", "id", "name", "description", "kind": "table"|"grid",
                        "rows", "grid": {nx, ny, x0, y0, dx, dy} | null, "source",
                        "columns": [{"name", "kind": "num"|"cat"|"date", "dtype", "unit", "labels", "file"}]}
      c000.bin ...     one raw little-endian array per column

Column kinds:

* ``num``  - f4 (or f8 when the values need it: UTM northings), NaN = missing
* ``cat``  - integer codes (u1 / i2 / i4) into ``labels``; -1 (or 255 for u1) = missing
* ``date`` - f8 milliseconds since 1970-01-01 UTC (JavaScript ``Date`` time), NaN = missing

A ``grid`` dataset is a regular lattice: row ``j * nx + i`` is node (i, j) at
``x0 + i * dx, y0 + j * dy``; its columns are surfaces (depth, thickness, porosity...).

The frontend receives column metadata from ``datasets`` and the arrays from ``dataset_columns``
(binary ``$nd``), so filtering, marking and aggregation run in the UI on typed arrays.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from .tabletext import parse_dates, read_text

FORMAT = "dashatlas-dataset/1"
_NUMPY = {"f4": "<f4", "f8": "<f8", "i4": "<i4", "i2": "<i2", "u1": "u1"}


class StoreError(Exception):
    """A dataset that cannot be read or written (message is shown to the user)."""


@dataclass
class Column:
    name: str
    kind: str  # num | cat | date
    data: np.ndarray
    unit: str | None = None
    labels: list[str] | None = None  # cat only
    title: str | None = None  # the name people read; without it the UI makes one (lib/data/names.ts)

    @property
    def dtype(self) -> str:
        k = self.data.dtype
        out = {("f", 4): "f4", ("f", 8): "f8", ("i", 4): "i4", ("i", 2): "i2", ("u", 1): "u1"}.get((k.kind, k.itemsize))
        if out is None:
            raise StoreError(f"column {self.name!r}: unsupported dtype {k}")
        return out

    def meta(self) -> dict:
        out: dict[str, Any] = {"name": self.name, "kind": self.kind, "dtype": self.dtype, "unit": self.unit}
        if self.title:
            out["title"] = self.title
        if self.kind == "cat":
            out["labels"] = self.labels or []
        else:
            v = np.asarray(self.data, dtype=np.float64)
            fin = v[np.isfinite(v)]
            out["min"] = float(fin.min()) if fin.size else None
            out["max"] = float(fin.max()) if fin.size else None
            out["missing"] = int(v.size - fin.size)
        return out


def num(name: str, values, unit: str | None = None, precise: bool | None = None, title: str | None = None) -> Column:
    """A numeric column; f8 when ``precise`` or the values exceed what f4 keeps to ~0.1."""
    v = np.asarray(values, dtype=np.float64)
    if precise is None:
        fin = v[np.isfinite(v)]
        precise = bool(fin.size and np.abs(fin).max() >= 1e6)
    return Column(name, "num", v.astype("<f8" if precise else "<f4"), unit, title=title)


def cat(name: str, values, order: Iterable[str] | None = None) -> Column:
    """A category column from strings (None / NaN / '' = missing). ``order`` fixes the label order."""
    vals = ["" if v is None or (isinstance(v, float) and v != v) else str(v) for v in values]
    labels = list(order) if order is not None else sorted({v for v in vals if v != ""}, key=_natural)
    extra = sorted({v for v in vals if v != "" and v not in set(labels)}, key=_natural)
    labels += extra
    index = {lab: i for i, lab in enumerate(labels)}
    dt = "u1" if len(labels) < 255 else "<i2" if len(labels) < 32767 else "<i4"
    missing = 255 if dt == "u1" else -1
    codes = np.fromiter((index.get(v, missing) for v in vals), dtype=dt, count=len(vals))
    return Column(name, "cat", codes, None, labels)


def date(name: str, values) -> Column:
    """A date column from numpy datetime64 / pandas timestamps / ISO strings."""
    arr = np.asarray(values)
    if arr.dtype.kind in "OUS":
        import pandas as pd

        arr = pd.to_datetime(pd.Series(arr), errors="coerce", utc=True).dt.tz_localize(None).to_numpy()
    if arr.dtype.kind == "M":
        ms = arr.astype("datetime64[ms]").astype(np.int64).astype(np.float64)
        ms[np.isnat(arr)] = np.nan
    else:
        ms = np.asarray(arr, dtype=np.float64)
    return Column(name, "date", ms.astype("<f8"))


def _natural(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return s or "dataset"


@dataclass
class Dataset:
    id: str
    name: str
    columns: list[Column]
    description: str = ""
    kind: str = "table"  # table | grid
    grid: dict | None = None
    source: str = "sample"  # sample | import | simatlas | logatlas
    path: str | None = None
    # the category column whose every label holds a full set of rows (a simulation run): a tile that does not use it shows one
    case: str | None = None
    _index: dict[str, Column] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        n = {len(c.data) for c in self.columns}
        if len(n) > 1:
            raise StoreError(f"dataset {self.id!r}: columns of different lengths {sorted(n)}")
        names = [c.name for c in self.columns]
        if len(set(names)) != len(names):
            raise StoreError(f"dataset {self.id!r}: duplicate column names")
        self._index = {c.name: c for c in self.columns}
        if self.case is not None and (self.case not in self._index or self._index[self.case].kind != "cat"):
            raise StoreError(f"dataset {self.id!r}: case {self.case!r} is not one of its category columns")
        if self.kind == "grid":
            g = self.grid or {}
            if int(g.get("nx", 0)) * int(g.get("ny", 0)) != self.rows:
                raise StoreError(f"dataset {self.id!r}: grid {g.get('nx')} x {g.get('ny')} does not match {self.rows} rows")

    @property
    def rows(self) -> int:
        return len(self.columns[0].data) if self.columns else 0

    def column(self, name: str) -> Column:
        c = self._index.get(name)
        if c is None:
            raise StoreError(f"dataset {self.id!r} has no column {name!r}")
        return c

    def meta(self) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description, "kind": self.kind,
                "rows": self.rows, "grid": self.grid, "source": self.source,
                # an imported file: dashboards record it, so it is read again when they open
                **({"path": self.path} if self.source == "import" and self.path else {}),
                **({"case": self.case} if self.case else {}),
                "columns": [c.meta() for c in self.columns]}

    # ----------------------------------------------------------------- disk
    def write(self, folder: str | Path) -> Path:
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        for old in out.glob("c*.bin"):
            old.unlink()
        cols = []
        for i, c in enumerate(self.columns):
            fname = f"c{i:03d}.bin"
            np.ascontiguousarray(c.data, dtype=_NUMPY[c.dtype]).tofile(out / fname)
            m = {"name": c.name, "kind": c.kind, "dtype": c.dtype, "file": fname}
            if c.unit:
                m["unit"] = c.unit
            if c.title:
                m["title"] = c.title
            if c.kind == "cat":
                m["labels"] = c.labels or []
            cols.append(m)
        doc = {"format": FORMAT, "id": self.id, "name": self.name, "description": self.description,
               "kind": self.kind, "rows": self.rows, "grid": self.grid, "source": self.source,
               **({"case": self.case} if self.case else {}), "columns": cols}
        (out / "dataset.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        return out

    @classmethod
    def read(cls, folder: str | Path) -> "Dataset":
        folder = Path(folder)
        try:
            doc = json.loads((folder / "dataset.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StoreError(f"{folder}: not a dataset ({exc})") from exc
        if doc.get("format") != FORMAT:
            raise StoreError(f"{folder}: format {doc.get('format')!r}, expected {FORMAT!r}")
        rows = int(doc["rows"])
        cols = []
        for m in doc["columns"]:
            dt = _NUMPY.get(m["dtype"])
            if dt is None:
                raise StoreError(f"{folder}: column {m['name']!r} has unknown dtype {m['dtype']!r}")
            data = np.fromfile(folder / m["file"], dtype=dt)
            if data.size != rows:
                raise StoreError(f"{folder}: column {m['name']!r} has {data.size} values, expected {rows}")
            cols.append(Column(m["name"], m["kind"], data, m.get("unit"), m.get("labels"), m.get("title")))
        return cls(doc["id"], doc.get("name") or doc["id"], cols, doc.get("description", ""), doc.get("kind", "table"),
                   doc.get("grid"), doc.get("source", "sample"), str(folder), doc.get("case"))


# --------------------------------------------------------------------- import
_DATE_HINT = re.compile(r"date|time|day|month|spud|start|end", re.I)


def from_frame(df, id: str, name: str | None = None, description: str = "", source: str = "import") -> Dataset:
    """A dataset from a pandas DataFrame: numbers stay numeric, datetimes (or text columns that parse
    as dates and are named like one) become dates, everything else a category."""
    import pandas as pd

    cols: list[Column] = []
    for col in df.columns:
        s = df[col]
        cname = str(col).strip() or f"col{len(cols)}"
        if pd.api.types.is_bool_dtype(s):
            cols.append(_cat_series(cname, s.map({True: "true", False: "false"})))
        elif pd.api.types.is_numeric_dtype(s):
            cols.append(num(cname, s.to_numpy(dtype=np.float64, na_value=np.nan)))
        elif pd.api.types.is_datetime64_any_dtype(s):
            cols.append(date(cname, s.dt.tz_localize(None) if getattr(s.dt, "tz", None) else s))
        else:
            txt = s.astype("string")
            parsed = None
            if _DATE_HINT.search(cname):
                uniq = txt.dropna().unique().tolist()  # dates repeat (one row per well): read each text once
                ms = txt.map(dict(zip(uniq, parse_dates(uniq)))).to_numpy(dtype=np.float64, na_value=np.nan)
                if uniq and np.isfinite(ms).sum() >= 0.9 * txt.notna().sum():
                    parsed = ms
            if parsed is not None:
                cols.append(date(cname, parsed))
            else:
                numeric = pd.to_numeric(txt, errors="coerce")
                if txt.notna().sum() and numeric.notna().sum() >= 0.98 * txt.notna().sum():
                    cols.append(num(cname, numeric.to_numpy(dtype=np.float64, na_value=np.nan)))
                else:
                    cols.append(_cat_series(cname, txt))
    # unique names after stripping
    seen: dict[str, int] = {}
    for c in cols:
        k = seen.get(c.name, 0)
        seen[c.name] = k + 1
        if k:
            c.name = f"{c.name}_{k + 1}"
    return Dataset(id, name or id, cols, description, source=source)


def import_types() -> list[str]:
    """the file extensions this engine reads"""
    from importlib.util import find_spec

    return ["csv", "tsv", "tab", "txt", *(["parquet", "feather", "arrow"] if find_spec("pyarrow") else []),
            *(["xlsx"] if find_spec("openpyxl") else [])]


def _cat_series(name: str, s) -> Column:
    """A category column from a pandas Series: only the distinct texts are handled one by one (missing cells stay missing)."""
    import pandas as pd

    codes, uniq = pd.factorize(s)
    texts = [str(u) for u in uniq]
    if texts and set(texts) <= {"True", "False"}:
        texts = [t.lower() for t in texts]
    small = cat(name, texts)  # one row per distinct text, "" as missing
    to = np.append(small.data, 255 if small.dtype == "u1" else -1).astype(small.data.dtype)  # code -1 picks the last: missing
    return Column(name, "cat", to[codes], None, small.labels)


def read_table_file(path: str | Path):
    """CSV / TSV / TXT, Parquet, Arrow / Feather, Excel -> DataFrame."""
    import pandas as pd

    p = Path(path)
    ext = p.suffix.lower()
    try:
        if ext in (".parquet", ".pq"):
            return pd.read_parquet(p)
        if ext in (".arrow", ".feather", ".ipc"):
            return pd.read_feather(p)
        if ext in (".xlsx", ".xls"):
            return pd.read_excel(p)
        return read_text(p)
    except FileNotFoundError as exc:
        raise StoreError(f"{p}: file not found") from exc
    except ImportError as exc:
        raise StoreError(f"{p}: reading {ext} files needs an extra package ({exc})") from exc
    except Exception as exc:  # noqa: BLE001 - parser errors of every kind
        raise StoreError(f"{p}: could not read ({type(exc).__name__}: {exc})") from exc


# -------------------------------------------------------------------- catalog
def samples_dir() -> Path:
    return Path(__file__).resolve().parent / "samples"


class Catalog:
    """The datasets the app knows, by id (samples first, then imports and sources)."""

    def __init__(self, load_samples: bool = True) -> None:
        self._lock = threading.Lock()
        self._sets: dict[str, Dataset] = {}
        if load_samples:
            self.load_folder(samples_dir() / "datasets")

    def load_folder(self, folder: Path) -> list[str]:
        ids = []
        if folder.is_dir():
            for d in sorted(folder.iterdir()):
                if (d / "dataset.json").exists():
                    ds = Dataset.read(d)
                    self.add(ds)
                    ids.append(ds.id)
        return ids

    def add(self, ds: Dataset, replace: bool = True) -> Dataset:
        with self._lock:
            if not replace and ds.id in self._sets:
                base, k = ds.id, 2
                while f"{base}_{k}" in self._sets:
                    k += 1
                ds.id = f"{base}_{k}"
            self._sets[ds.id] = ds
        return ds

    def remove(self, id: str) -> None:
        with self._lock:
            self._sets.pop(id, None)

    def get(self, id: str) -> Dataset:
        ds = self._sets.get(id)
        if ds is None:
            raise StoreError(f"no dataset {id!r}")
        return ds

    def __contains__(self, id: str) -> bool:
        return id in self._sets

    def all(self) -> list[Dataset]:
        return list(self._sets.values())
