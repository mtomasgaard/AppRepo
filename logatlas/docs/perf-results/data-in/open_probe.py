"""Fresh-process open probe: python open_probe.py <repo> <project folder> [frames]
Prints JSON: import, open (to the first answered request = open_project's summary), a statistics
view's first call, resident memory after open and after the call, peak."""
import json, os, sys, time

t_start = time.perf_counter()
repo, path = sys.argv[1], sys.argv[2]
sys.path.insert(0, repo)


def mem():
    out = {}
    for line in open("/proc/self/status"):
        if line.startswith(("VmRSS", "VmHWM")):
            out[line.split(":")[0]] = int(line.split()[1]) / 1e6  # GB
    return out


from logatlas.api import Api  # noqa: E402
from logatlas.api.core import _discover  # noqa: E402

_discover()
t_import = time.perf_counter() - t_start
api = Api()
t0 = time.perf_counter()
r = json.loads(api.call("open_project", json.dumps({"path": path})))
assert r["ok"], r
t_open = time.perf_counter() - t0
m_open = mem()
p = api.project
curves = [c for c, m in p.curves.items() if m.kind == "continuous" and m.family not in ("geometry", "zone")][:3]
t0 = time.perf_counter()
r2 = json.loads(api.call("statistics", json.dumps({"curves": curves, "groupBy": "zone"})))
assert r2["ok"], r2
t_stats = time.perf_counter() - t0
print(json.dumps({"import": round(t_import, 2), "open": round(t_open, 2), "stats": round(t_stats, 2),
                  "rss_open": round(m_open["VmRSS"], 2), "rss_after": round(mem()["VmRSS"], 2),
                  "peak": round(mem()["VmHWM"], 2), "wells": len(p.wells),
                  "samples": int(sum(len(w.data) for w in p.wells.values()))}))
