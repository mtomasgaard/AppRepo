**Synthetic mature field (M)** - 150 wells, 1,975,252 samples, 20 zones, 20 curves, grid [100, 100, 100]; 2026-11-26 18:48, Linux x86_64, 4 cpu, Python 3.13.18

| | inproc | stdio |
|---|---|---|
| start-up to first answer (ms) | 828 | 908 |
| open project (ms) | 5693 | 5522 |
| load grid (ms) | 1450 | 1040 |
| re-open, same process (ms) | 2258 | 2079 |
| resident memory after open (GB) | 0.85 | 0.85 |
| open in a fresh process (ms) | 2000 (stdio) | |
| import engine + endpoints (ms, incl. interpreter) | 1047 | |

| scenario | calls | inproc cold | inproc warm | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|---|---|
| map.open | 8 | 1394 | 369 | 2392 | 443 | 54 | 0.89 MB | 1.16 GB | ok (1000) |
| map.kriging | 1 | 202 | 170 | 111 | 192 | 4 | 0.11 MB | 1.16 GB | ok (1000) |
| logs.open | 2 | 21 | 15 | 24 | 24 | 7 | 0.18 MB | 1.16 GB | ok (300) |
| logs.correlation10 | 11 | 71 | 43 | 62 | 65 | 6 | 0.17 MB | 1.16 GB | ok (1000) |
| stats.open | 8 | 331 | 269 | 322 | 280 | 18 | 0.37 MB | 1.24 GB | ok (300) |
| stats.zone | 7 | 196 | 61 | 179 | 67 | 3 | 0.26 MB | 1.24 GB | ok (300) |
| stats.curve | 4 | 137 | 106 | 129 | 107 | 4 | 0.05 MB | 1.23 GB | ok (300) |
| quality.rule | 8 | 152 | 131 | 172 | 152 | 8 | 0.36 MB | 1.23 GB | ok (300) |
| well.toggle | 7 | 285 | 253 | 283 | 293 | 10 | 0.37 MB | 1.25 GB | ok (300) |
| marking.brush | 3 | 147 | 125 | 145 | 130 | 3 | 0.25 MB | 1.25 GB | ok (300) |
| marking.lasso | 3 | 48 | 49 | 60 | 50 | 1 | 0.02 MB | 1.25 GB | ok (300) |
| spatial.open | 4 | 506 | 643 | 566 | 511 | 3 | 0.10 MB | 1.33 GB | ok (1000) |
| variogram.fit | 1 | 199 | 292 | 211 | 283 | 1 | 0.01 MB | 1.31 GB | ok (1000) |
| view3d.open | 5 | 864 | 50 | 981 | 63 | 50 | 6.48 MB | 1.46 GB | ok (1000) |
| gridqc.open | 13 | 6221 | 1095 | 5946 | 863 | 6 | 1.36 MB | 1.79 GB | ok (1000) |
| modeling.preview | 3 | 1107 | 1784 | 1253 | 1875 | 43 | 0.06 MB | 1.85 GB | ok (3000) |
| volumes | 2 | 1362 | 323 | 1253 | 375 | 3 | 0.01 MB | 1.78 GB | ok (3000) |
| workflow.status | 1 | 1 | 1 | 2 | 1 | 1 | 0.00 MB | 1.76 GB | ok (300) |
| modeling.run | 2 | 565 | 191 | 562 | 217 | - | 0.04 MB | 1.94 GB | ok (3000) |
| workflow.after | 1 | 18 | 14 | 18 | 20 | 19 | 0.00 MB | 1.39 GB | ok (300) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 1232 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
