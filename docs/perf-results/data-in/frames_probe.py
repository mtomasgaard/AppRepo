import gc, json, sys, time, warnings
repo, tier = sys.argv[1], sys.argv[2]
sys.path.insert(0, repo); sys.path.insert(0, repo + "/scripts")


def status(key):
    for line in open("/proc/self/status"):
        if line.startswith(key):
            return round(int(line.split()[1]) / 1e6, 2)


if __name__ == "__main__":
    import make_synthetic_field as g
    import logatlas
    from logatlas.api import Api
    t0 = time.perf_counter()
    fr = g.make_frames(tier, jobs=4)
    gen = time.perf_counter() - t0
    gc.collect()
    r0 = status("VmRSS")
    t0 = time.perf_counter()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        p = logatlas.from_frames(**fr)
    t1 = time.perf_counter()
    api = Api()
    api.set_project(p)
    r = json.loads(api.call("project_summary", "{}"))
    t2 = time.perf_counter()
    r1 = status("VmRSS")
    del fr
    from logatlas.api.core import release_memory
    release_memory()
    print(json.dumps({"generate_s": round(gen, 1), "rows": sum(len(w.data) for w in p.wells.values()),
                      "from_frames_s": round(t1 - t0, 1), "to_first_answer_s": round(t2 - t0, 1), "rss_frames_gb": r0,
                      "rss_frames_plus_project_gb": r1, "rss_project_gb": status("VmRSS"), "peak_gb": status("VmHWM"),
                      "ok": r["ok"]}))
