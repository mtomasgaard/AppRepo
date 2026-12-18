"""Old-versus-new equality on Drogon for every benchmark scenario (scripts/bench.py).

Each scenario's calls are answered twice through the real API: with the current engine, and
with the code that was replaced for speed swapped back in (tests/perf_reference.py). The
JSON responses must be identical (timings aside).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from logatlas.api import Api
from logatlas.api import core as api_core

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import perf_reference as ref  # noqa: E402

pytestmark = pytest.mark.skipif(not (REPO / "data/drogon/project.json").is_file(), reason="data/drogon not present")


def load_bench():
    spec = importlib.util.spec_from_file_location("logatlas_bench", REPO / "scripts" / "bench.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["logatlas_bench"] = mod
    spec.loader.exec_module(mod)
    return mod


def reference_engine(m) -> None:
    """Swap the replaced implementations back in (``m`` is a monkeypatch context)."""
    for target, name, value in ref.REPLACED():
        m.setattr(target, name, value)
    api_core._discover()
    for method, fn in ref.REPLACED_ENDPOINTS().items():
        m.setattr(api_core._REGISTRY[method], "fn", fn)


def _without_timings(text: str) -> str:
    """The response with every ``ms`` (timing) entry removed, re-serialised canonically."""
    def strip(x):
        if isinstance(x, dict):
            return {k: strip(v) for k, v in x.items() if k != "ms"}
        if isinstance(x, list):
            return [strip(v) for v in x]
        return x

    return json.dumps(strip(json.loads(text)), sort_keys=True)


def scenario_answers(bench, monkeypatch, reference: bool, sample: str = "drogon") -> dict[str, str]:
    with monkeypatch.context() as m:
        if reference:
            reference_engine(m)
        api = Api()
        api.call("open_sample", json.dumps({"id": sample}))
        api.call("grid_load", "{}")
        summary = json.loads(api.call("project_summary", "{}"))["result"]

        def call(method, params):
            env = json.loads(api.call(method, json.dumps(params)))
            return bench.Reply(method, env["ok"], env.get("ms"), 0.0, 0, None, env.get("result"))

        ctx = bench.build_context(summary, call)
        out = {}
        for sc in bench.SCENARIOS:
            if sc.mutates or (sc.needs_grid and not ctx["grid"]):
                continue
            for v in (0, 1):
                prev = []
                for wave in sc.waves(ctx, v):
                    replies = []
                    for i, (method, params) in enumerate(bench.resolve(wave, prev)):
                        text = api.call(method, json.dumps(params))
                        out[f"{sc.name}/{v}/{len(prev)}/{i}/{method}"] = _without_timings(text)
                        env = json.loads(text)
                        replies.append(bench.Reply(method, env["ok"], None, 0.0, 0, None, env.get("result")))
                    prev.append(replies)
        return out


def test_every_scenario_answers_as_before(monkeypatch):
    bench = load_bench()
    new = scenario_answers(bench, monkeypatch, reference=False)
    old = scenario_answers(bench, monkeypatch, reference=True)
    assert new.keys() == old.keys()
    differ = [k for k in new if new[k] != old[k]]
    assert not differ, f"{len(differ)} of {len(new)} responses differ, e.g. {differ[:5]}"
    failed = [k for k, v in new.items() if not json.loads(v)["ok"]]
    assert len(failed) <= 2, failed


@pytest.mark.parametrize("exclusions", [[], [{"well": "55_33-A-4", "mdMin": 1700, "mdMax": 1760, "curves": ["PHIT", "KLOGH"]},
                                         {"well": "55_33-2", "mdMin": 1600, "mdMax": 1650}]])
def test_filter_summary_and_intervals_with_exclusions(monkeypatch, exclusions, tmp_path):
    """The per-row "logged" flag and the selection cache under manual exclusions."""
    import shutil

    from logatlas.samples import data_dir

    proj = tmp_path / "drogon"
    shutil.copytree(data_dir() / "drogon", proj, ignore=shutil.ignore_patterns("grid"))
    filters = [{}, {"zones": ["Therys"], "cutoffs": [{"curve": "VSH", "max": 0.5}]}, {"applyExclusions": False}]
    answers = []
    for reference in (False, True):
        with monkeypatch.context() as m:
            if reference:
                reference_engine(m)
            api = Api()
            api.call("open_project", json.dumps({"path": str(proj)}))
            api.call("set_exclusions", json.dumps({"exclusions": exclusions}))
            answers.append([_without_timings(api.call(meth, json.dumps({"filter": f, **extra})))
                            for f in filters for meth, extra in (("filter_summary", {}), ("filter_intervals", {"curve": "PHIT"}))])
    assert answers[0] == answers[1]
