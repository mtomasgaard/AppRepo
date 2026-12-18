import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def xs_store(tmp_path_factory) -> Path:
    from simatlas import synth

    return synth.make(tmp_path_factory.mktemp("xs") / "xs.simatlas", "XS")


@pytest.fixture(scope="session")
def reek_store() -> Path:
    """The converted Reek sample if it is in the cache (no download in tests unless SIMATLAS_FETCH=1)."""
    from simatlas import samples

    p = samples.cache_dir() / f"reek-v{samples.version('reek')}.simatlas"
    if (p / ".complete").exists():
        return p
    if os.environ.get("SIMATLAS_FETCH") == "1":
        return samples.sample_path("reek")
    pytest.skip("Reek sample not in cache (python scripts/fetch_reek.py, or SIMATLAS_FETCH=1)")
