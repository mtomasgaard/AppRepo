**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 23:05, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 707 |
| open project (ms) | 1065 |
| load grid (ms) | 14.4 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 2.35 |
| import engine + endpoints (ms, incl. interpreter) | 1160 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.open | 8 | 12.2 s | 1454 | 101 | 4.04 MB | 4.70 GB | MISS (1000) |
| map.kriging | 1 | 641 | 531 | 8 | 0.23 MB | 4.69 GB | ok (1000) |
| stats.open | 8 | 1078 | 938 | 40 | 1.56 MB | 4.77 GB | MISS (300) |
| stats.zone | 7 | 518 | 264 | 13 | 0.53 MB | 4.65 GB | ok (300) |
| stats.curve | 4 | 435 | 389 | 5 | 0.05 MB | 4.68 GB | MISS (300) |
| marking.brush | 3 | 943 | 930 | 4 | 1.04 MB | 4.64 GB | MISS (300) |
| marking.lasso | 3 | 497 | 479 | 2 | 0.10 MB | 4.64 GB | MISS (300) |
| spatial.open | 4 | 3156 | 3549 | 6 | 0.40 MB | 6.13 GB | MISS (1000) |
| variogram.fit | 1 | 1648 | 2838 | 1 | 0.01 MB | 6.24 GB | MISS (1000) |
| gridqc.open | 13 | 65.2 s | 5883 | 21 | 11.28 MB | 9.52 GB | MISS (1000) |
| modeling.preview | 3 | 88.5 s | 67.9 s | 104 | 0.27 MB | 7.46 GB | MISS (3000) |
| volumes | 2 | 18.0 s | 4832 | 7 | 0.01 MB | 6.81 GB | MISS (3000) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 8521 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
