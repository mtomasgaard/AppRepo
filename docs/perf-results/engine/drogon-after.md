**Drogon (synthetic)** - 9 wells, 11,342 samples, 3 zones, 13 curves, grid [92, 146, 67]; 2026-11-26 18:50, Linux x86_64, 4 cpu, Python 3.13.18

| | inproc | stdio |
|---|---|---|
| start-up to first answer (ms) | 803 | 882 |
| open project (ms) | 228 | 239 |
| load grid (ms) | 905 | 940 |
| re-open, same process (ms) | 185 | 262 |
| resident memory after open (GB) | 0.34 | 0.34 |
| open in a fresh process (ms) | 268 (stdio) | |
| import engine + endpoints (ms, incl. interpreter) | 1068 | |

| scenario | calls | inproc cold | inproc warm | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|---|---|
| map.open | 8 | 88 | 38 | 210 | 59 | 6 | 0.10 MB | 0.37 GB | ok (1000) |
| map.kriging | 1 | 19 | 9 | 28 | 24 | 1 | 0.10 MB | 0.37 GB | ok (1000) |
| logs.open | 2 | 4 | 2 | 6 | 4 | 1 | 0.15 MB | 0.37 GB | ok (300) |
| logs.correlation10 | 10 | 18 | 1 | 27 | 2 | 2 | 0.15 MB | 0.37 GB | ok (1000) |
| stats.open | 8 | 43 | 32 | 117 | 48 | 3 | 0.26 MB | 0.38 GB | ok (300) |
| stats.zone | 7 | 16 | 21 | 19 | 31 | 1 | 0.04 MB | 0.38 GB | ok (300) |
| stats.curve | 4 | 13 | 12 | 38 | 16 | 4 | 0.04 MB | 0.38 GB | ok (300) |
| quality.rule | 8 | 23 | 22 | 44 | 54 | 10 | 0.09 MB | 0.38 GB | ok (300) |
| well.toggle | 7 | 21 | 35 | 49 | 68 | 6 | 0.09 MB | 0.39 GB | ok (300) |
| marking.brush | 3 | 9 | 9 | 19 | 11 | 1 | 0.20 MB | 0.39 GB | ok (300) |
| marking.lasso | 3 | 8 | 8 | 15 | 10 | 1 | 0.17 MB | 0.39 GB | ok (300) |
| spatial.open | 4 | 218 | 100 | 443 | 161 | 2 | 0.04 MB | 0.39 GB | ok (1000) |
| variogram.fit | 1 | 77 | 65 | 69 | 55 | 1 | 0.01 MB | 0.39 GB | ok (1000) |
| view3d.open | 5 | 104 | 45 | 166 | 61 | 15 | 9.09 MB | 0.42 GB | ok (1000) |
| gridqc.open | 13 | 611 | 174 | 585 | 195 | 5 | 0.79 MB | 0.68 GB | ok (1000) |
| modeling.preview | 3 | 972 | 561 | 984 | 596 | 42 | 0.07 MB | 0.56 GB | ok (3000) |
| volumes | 2 | 1259 | 340 | 1224 | 330 | 2 | 0.01 MB | 0.66 GB | ok (3000) |
| workflow.status | 1 | 4 | 4 | 5 | 4 | 4 | 0.01 MB | 0.66 GB | ok (300) |
| modeling.run | 2 | 321 | 282 | 334 | 286 | - | 0.02 MB | 0.67 GB | ok (3000) |
| workflow.after | 1 | 18 | 16 | 19 | 17 | 17 | 0.01 MB | 0.59 GB | ok (300) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 23 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
