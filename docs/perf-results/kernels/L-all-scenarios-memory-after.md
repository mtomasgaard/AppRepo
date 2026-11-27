**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 23:19, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 809 |
| open project (ms) | 2816 |
| load grid (ms) | 15.3 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 3.67 |
| import engine + endpoints (ms, incl. interpreter) | 867 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.open | 8 | 11.1 s | 1554 | 107 | 4.04 MB | 5.15 GB | MISS (1000) |
| map.kriging | 1 | 602 | 374 | 10 | 0.23 MB | 5.01 GB | ok (1000) |
| logs.open | 2 | 24 | 24 | 10 | 0.20 MB | 4.91 GB | ok (300) |
| logs.correlation10 | 11 | 85 | 71 | 5 | 0.17 MB | 4.91 GB | ok (1000) |
| stats.open | 8 | 1044 | 1022 | 34 | 1.56 MB | 5.05 GB | MISS (300) |
| stats.zone | 7 | 542 | 360 | 9 | 0.53 MB | 4.94 GB | MISS (300) |
| stats.curve | 4 | 458 | 411 | 2 | 0.05 MB | 4.98 GB | MISS (300) |
| quality.rule | 8 | 512 | 426 | 21 | 1.48 MB | 5.00 GB | MISS (300) |
| well.toggle | 7 | 973 | 1107 | 25 | 1.55 MB | 5.15 GB | MISS (300) |
| marking.brush | 3 | 824 | 915 | 4 | 1.04 MB | 5.03 GB | MISS (300) |
| marking.lasso | 3 | 486 | 476 | 3 | 0.10 MB | 5.01 GB | MISS (300) |
| spatial.open | 4 | 1954 | 1647 | 6 | 0.40 MB | 5.52 GB | MISS (1000) |
| variogram.fit | 1 | 719 | 1076 | 1 | 0.01 MB | 5.53 GB | MISS (1000) |
| view3d.open | 5 | 4221 | 503 | 180 | 30.24 MB | 7.06 GB | ok (1000) |
| gridqc.open | 13 | 32.1 s | 5845 | 26 | 11.28 MB | 6.73 GB | MISS (1000) |
| modeling.preview | 3 | 6651 | 1294 | 78 | 0.27 MB | 7.71 GB | ok (3000) |
| volumes | 2 | 4987 | 4065 | 6 | 0.01 MB | 7.11 GB | MISS (3000) |
| workflow.status | 1 | 4 | 4 | 4 | 0.00 MB | 6.15 GB | ok (300) |
| modeling.run | 2 | 5261 | 1133 | - | 0.10 MB | 8.40 GB | ok (3000) |
| workflow.after | 1 | 180 | 221 | 195 | 0.00 MB | 6.41 GB | ok (300) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 7892 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
