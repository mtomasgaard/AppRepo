**Synthetic mature field (XL)** - 2388 wells, 38,163,504 samples, 40 zones, 35 curves, grid None; 2026-11-26 19:03, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 771 |
| open project (ms) | 114.7 s |
| load grid (ms) | - |
| re-open, same process (ms) | 51.1 s |
| resident memory after open (GB) | 9.65 |
| open in a fresh process (ms) | 47.6 s (stdio) | |
| import engine + endpoints (ms, incl. interpreter) | 1216 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.open | 7 | 45.1 s | 4578 | 180 | 13.53 MB | 12.25 GB | MISS (1000) |
| map.kriging | 1 | 2380 | 2048 | 22 | 0.58 MB | 12.33 GB | MISS (1000) |
| logs.open | 2 | 79 | 36 | 2 | 0.17 MB | 11.83 GB | ok (300) |
| logs.correlation10 | 11 | 124 | 103 | 6 | 0.17 MB | 11.80 GB | ok (1000) |
| stats.open | 8 | 3984 | 3108 | 106 | 5.05 MB | 13.10 GB | MISS (300) |
| stats.zone | 7 | 1688 | 780 | 30 | 1.55 MB | 12.94 GB | MISS (300) |
| stats.curve | 4 | 1180 | 952 | 9 | 0.21 MB | 13.02 GB | MISS (300) |
| quality.rule | 8 | 2224 | 3440 | 66 | 4.86 MB | 13.77 GB | MISS (300) |
| well.toggle | 7 | 3442 | 2915 | 82 | 5.05 MB | 13.85 GB | MISS (300) |
| marking.brush | 3 | 6528 | 7015 | 11 | 2.41 MB | 13.00 GB | MISS (300) |
| marking.lasso | 3 | 5221 | 4886 | 9 | 0.38 MB | 12.66 GB | MISS (300) |
| spatial.open (errors) | 0 | - | - | - | 0.00 MB | 12.66 GB | engine died |
| variogram.fit (errors) | 0 | - | - | - | 0.00 MB | 12.66 GB | engine died |
| view3d.open (errors) | 0 | - | - | - | 0.00 MB | 12.66 GB | engine died |
| workflow.status | 1 | 5 | 1 | 0 | 0.00 MB | 9.57 GB | ok (300) |
| workflow.after | 1 | 0 | 0 | 0 | 0.00 MB | 9.57 GB | ok (300) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 33022 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
