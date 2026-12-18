"""Sample projects, built on first use into the user cache folder.

* ``synthetic`` - the seeded synthetic field, tier S (60 x 80 x 20, 24 wells, 40 report steps, 3 runs).
* ``synthetic-m`` - tier M (0.9 M active cells, 120 wells, 120 report steps, 2 runs; ~3.3 GB, a minute or two).
* ``synthetic-ens`` - a small field (48 x 60 x 12, 20 wells, 40 steps) with a base run and an ensemble of
  40 realisations (prior on aquifer, permeability, decline, breakthrough and zone contrast).
* ``reek`` - Equinor's synthetic Reek model with real Eclipse output (downloaded once from GitHub,
  ~40 MB, res2df test data, GPL-3.0), converted to the store.
"""

from __future__ import annotations

import os
import sys
import urllib.request
from pathlib import Path

SAMPLES = {
    "synthetic": {"label": "Synthetic field (S)", "kind": "synthetic", "tier": "S"},
    "synthetic-m": {"label": "Synthetic field (M, 0.9 M cells)", "kind": "synthetic", "tier": "M"},
    "synthetic-ens": {"label": "Synthetic ensemble (40 realisations)", "kind": "synthetic", "tier": "ENS", "runs": 1,
                      "ensemble": 40},
    "reek": {"label": "Reek (Eclipse output)", "kind": "reek"},
}
# bump to rebuild cached samples after a generator (synthetic) or converter (reek) change
_VERSIONS = {"synthetic": "6", "reek": "5"}


def version(sample_id: str) -> str:
    return _VERSIONS[SAMPLES[sample_id]["kind"]]
REEK_URL = "https://raw.githubusercontent.com/equinor/res2df/master/tests/data/reek/eclipse/model/2_R001_REEK-0"
REEK_EXT = ("DATA", "EGRID", "INIT", "UNRST", "SMSPEC", "UNSMRY", "RFT")


def cache_dir() -> Path:
    env = os.environ.get("SIMATLAS_CACHE_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "simatlas"


def sample_path(sample_id: str, progress=None) -> Path:
    if sample_id not in SAMPLES:
        raise KeyError(f"unknown sample {sample_id!r} (have {', '.join(SAMPLES)})")
    spec = SAMPLES[sample_id]
    out = cache_dir() / f"{sample_id}-v{version(sample_id)}.simatlas"
    if (out / "manifest.json").exists() and (out / ".complete").exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    if spec["kind"] == "synthetic":
        from . import synth

        synth.make(out, spec["tier"], overwrite=True, progress=progress, runs=spec.get("runs"),
                   ensemble=spec.get("ensemble"))
    else:
        raw = cache_dir() / "raw" / "reek"
        raw.mkdir(parents=True, exist_ok=True)
        for ext in REEK_EXT:
            f = raw / f"2_R001_REEK-0.{ext}"
            if not f.exists():
                tmp = f.with_suffix(f".{ext}.part")
                urllib.request.urlretrieve(f"{REEK_URL}.{ext}", tmp)
                os.replace(tmp, f)
        from .io import eclipse

        eclipse.convert(raw / "2_R001_REEK-0", out, name="Reek", run_id="base", run_name="Reek",
                        overwrite=True, crs="ED50 / UTM zone 31N (assumed)", progress=progress)
    (out / ".complete").write_text("ok")
    return out
