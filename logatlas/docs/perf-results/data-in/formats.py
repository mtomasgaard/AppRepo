"""Format comparison on the tier-L sample table (docs/performance.md section 16).

python formats.py write <samples.arrow> <outdir>      write the variants, print time and size
python formats.py open <file> <kind> [cold]          fresh process: open + numpy columns, RSS
"""
import json, os, sys, time

import numpy as np
import pyarrow as pa
import pyarrow.ipc as ipc
import pyarrow.parquet as pq


def rss():
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1]) / 1e6


def evict(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(fd)


VARIANTS = {
    "ipc": ("arrow", None), "ipc-lz4": ("arrow", "lz4"), "ipc-zstd": ("arrow", "zstd"),
    "parquet-snappy": ("parquet", "snappy"), "parquet-zstd": ("parquet", "zstd"),
}

if sys.argv[1] == "write":
    src, out = sys.argv[2], sys.argv[3]
    os.makedirs(out, exist_ok=True)
    table = ipc.open_file(pa.memory_map(src)).read_all()
    only = sys.argv[4].split(",") if len(sys.argv) > 4 else list(VARIANTS)
    for name in only:
        kind, comp = VARIANTS[name]
        path = os.path.join(out, f"{name}.{kind}")
        t0 = time.perf_counter()
        if kind == "arrow":
            opts = ipc.IpcWriteOptions(compression=comp)
            with pa.OSFile(path, "wb") as sink, ipc.new_file(sink, table.schema, options=opts) as w:
                w.write_table(table, max_chunksize=table.num_rows)
        else:
            pq.write_table(table, path, compression=comp)
        fd = os.open(path, os.O_RDONLY)
        os.fsync(fd)
        os.close(fd)
        dt = time.perf_counter() - t0
        evict(path)
        print(json.dumps({"variant": name, "write_s": round(dt, 1), "size_gb": round(os.path.getsize(path) / 1e9, 2)}),
              flush=True)
else:
    path, name = sys.argv[2], sys.argv[3]
    cold = len(sys.argv) > 4 and sys.argv[4] == "cold"
    if cold:
        evict(path)
    t0 = time.perf_counter()
    kind, comp = VARIANTS[name]
    if kind == "arrow":
        table = ipc.open_file(pa.memory_map(path)).read_all()
    else:
        table = pq.read_table(path, memory_map=True)
    t_open = time.perf_counter() - t0
    cols = {}
    for c in table.column_names:
        col = table.column(c)
        cols[c] = col.chunk(0).to_numpy(zero_copy_only=False) if col.num_chunks == 1 else col.to_numpy()
    t_np = time.perf_counter() - t0
    r1 = rss()
    s = float(sum(np.nansum(v[::997]) for v in cols.values() if v.dtype.kind == "f"))  # touch a sample of pages
    t_touch = time.perf_counter() - t0
    full = float(sum(np.nansum(v) for v in cols.values() if v.dtype.kind == "f"))  # read everything once
    t_all = time.perf_counter() - t0
    print(json.dumps({"variant": name, "cold": cold, "open_s": round(t_open, 2), "numpy_s": round(t_np, 2),
                      "touch_sample_s": round(t_touch, 2), "read_all_s": round(t_all, 2),
                      "rss_after_open_gb": round(r1, 2), "rss_after_reading_all_gb": round(rss(), 2)}))
