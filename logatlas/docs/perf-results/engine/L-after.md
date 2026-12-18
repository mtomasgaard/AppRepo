**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 18:35, Linux x86_64, 4 cpu, Python 3.13.18

| | inproc | stdio |
|---|---|---|
| start-up to first answer (ms) | 778 | 1348 |
| open project (ms) | 25.3 s | 26.7 s |
| load grid (ms) | 11.1 s | 11.6 s |
| re-open, same process (ms) | 13.6 s | 13.2 s |
| resident memory after open (GB) | 4.56 | 4.47 |
| open in a fresh process (ms) | 12.4 s (stdio) | |
| import engine + endpoints (ms, incl. interpreter) | 1163 | |

| scenario | calls | inproc cold | inproc warm | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|---|---|
| map.open | 8 | 8482 | 1224 | 11.6 s | 1581 | 121 | 4.04 MB | 5.38 GB | MISS (1000) |
| map.kriging | 1 | 542 | 390 | 537 | 463 | 2 | 0.23 MB | 5.57 GB | ok (1000) |
| logs.open | 2 | 23 | 21 | 45 | 30 | 2 | 0.20 MB | 5.44 GB | ok (300) |
| logs.correlation10 | 11 | 56 | 52 | 81 | 77 | 7 | 0.17 MB | 5.44 GB | ok (1000) |
| stats.open | 8 | 1914 | 1247 | 1503 | 1194 | 41 | 1.56 MB | 6.01 GB | MISS (300) |
| stats.zone | 7 | 676 | 208 | 646 | 249 | 9 | 0.53 MB | 6.04 GB | ok (300) |
| stats.curve | 4 | 540 | 461 | 404 | 454 | 7 | 0.05 MB | 6.18 GB | MISS (300) |
| quality.rule | 8 | 567 | 455 | 547 | 455 | 30 | 1.48 MB | 6.11 GB | MISS (300) |
| well.toggle | 7 | 1284 | 1259 | 1072 | 1053 | 24 | 1.55 MB | 6.26 GB | MISS (300) |
| marking.brush | 3 | 1267 | 1090 | 930 | 856 | 4 | 1.04 MB | 6.32 GB | MISS (300) |
| marking.lasso | 3 | 690 | 609 | 454 | 510 | 2 | 0.10 MB | 6.33 GB | MISS (300) |
| spatial.open | 4 | 4630 | 5060 | 3955 | 2885 | 6 | 0.40 MB | 8.07 GB | MISS (1000) |
| variogram.fit | 1 | 1761 | 3532 | 1709 | 2788 | 1 | 0.01 MB | 8.17 GB | MISS (1000) |
| view3d.open | 5 | 6618 | 386 | 4419 | 335 | 202 | 30.24 MB | 8.71 GB | ok (1000) |
| gridqc.open | 13 | 73.1 s | 9193 | 62.3 s | 6195 | 34 | 11.28 MB | 11.64 GB | MISS (1000) |
| modeling.preview | 3 | 91.0 s | 68.6 s | 89.2 s | 65.3 s | 100 | 0.27 MB | 9.74 GB | MISS (3000) |
| volumes | 2 | 17.4 s | 4049 | 17.9 s | 4037 | 7 | 0.01 MB | 9.08 GB | MISS (3000) |
| workflow.status | 1 | 5 | 4 | 5 | 5 | 5 | 0.00 MB | 8.12 GB | ok (300) |
| modeling.run | 2 | 6400 | 1208 | 5476 | 1430 | - | 0.10 MB | 10.38 GB | ok (3000) |
| workflow.after | 1 | 169 | 234 | 192 | 178 | 204 | 0.00 MB | 7.18 GB | ok (300) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 9696 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
