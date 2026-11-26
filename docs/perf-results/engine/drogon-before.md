**Drogon (synthetic)** - 9 wells, 11,342 samples, 3 zones, 13 curves, grid [92, 146, 67]; 2026-11-26 18:49, Linux x86_64, 4 cpu, Python 3.13.18

| | inproc | stdio |
|---|---|---|
| start-up to first answer (ms) | 862 | 821 |
| open project (ms) | 186 | 206 |
| load grid (ms) | 1164 | 1113 |
| re-open, same process (ms) | 180 | 166 |
| resident memory after open (GB) | 0.39 | 0.40 |
| open in a fresh process (ms) | 171 (stdio) | |
| import engine + endpoints (ms, incl. interpreter) | 1036 | |

| scenario | calls | inproc cold | inproc warm | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|---|---|
| map.open | 8 | 366 | 250 | 635 | 466 | 4 | 0.10 MB | 0.46 GB | ok (1000) |
| map.kriging | 1 | 75 | 55 | 76 | 48 | 2 | 0.10 MB | 0.46 GB | ok (1000) |
| logs.open | 2 | 25 | 23 | 27 | 21 | 0 | 0.15 MB | 0.45 GB | ok (300) |
| logs.correlation10 | 10 | 47 | 1 | 43 | 2 | 2 | 0.15 MB | 0.45 GB | ok (1000) |
| stats.open | 8 | 268 | 306 | 356 | 680 | 3 | 0.26 MB | 0.46 GB | MISS (300) |
| stats.zone | 7 | 200 | 214 | 426 | 413 | 3 | 0.04 MB | 0.46 GB | MISS (300) |
| stats.curve | 4 | 106 | 129 | 232 | 106 | 5 | 0.04 MB | 0.46 GB | ok (300) |
| quality.rule | 8 | 331 | 297 | 566 | 666 | 2 | 0.09 MB | 0.46 GB | MISS (300) |
| well.toggle | 7 | 216 | 289 | 400 | 409 | 2 | 0.09 MB | 0.46 GB | MISS (300) |
| marking.brush | 3 | 75 | 80 | 131 | 78 | 1 | 0.20 MB | 0.46 GB | ok (300) |
| marking.lasso | 3 | 78 | 80 | 95 | 161 | 2 | 0.17 MB | 0.46 GB | ok (300) |
| spatial.open | 4 | 355 | 222 | 1078 | 525 | 2 | 0.04 MB | 0.47 GB | ok (1000) |
| variogram.fit | 1 | 95 | 98 | 131 | 102 | 1 | 0.01 MB | 0.47 GB | ok (1000) |
| view3d.open | 5 | 234 | 147 | 262 | 135 | 142 | 9.09 MB | 0.59 GB | ok (1000) |
| gridqc.open | 13 | 1488 | 741 | 1283 | 773 | 111 | 0.79 MB | 0.92 GB | ok (1000) |
| modeling.preview | 3 | 1172 | 609 | 1006 | 571 | 39 | 0.07 MB | 0.96 GB | ok (3000) |
| volumes | 2 | 1302 | 308 | 1174 | 317 | 2 | 0.01 MB | 0.98 GB | ok (3000) |
| workflow.status | 1 | 4 | 3 | 4 | 4 | 4 | 0.01 MB | 0.98 GB | ok (300) |
| modeling.run | 2 | 293 | 203 | 294 | 234 | - | 0.02 MB | 0.99 GB | ok (3000) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 1223 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
