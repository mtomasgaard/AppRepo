**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 23:13, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 872 |
| open project (ms) | 3167 |
| load grid (ms) | 15.9 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 3.67 |
| import engine + endpoints (ms, incl. interpreter) | 1066 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.open | 8 | 12.3 s | 1683 | 108 | 4.04 MB | 5.00 GB | MISS (1000) |
| map.kriging | 1 | 615 | 614 | 19 | 0.23 MB | 5.03 GB | ok (1000) |
| stats.open | 8 | 1201 | 1175 | 43 | 1.56 MB | 5.06 GB | MISS (300) |
| stats.zone | 7 | 684 | 279 | 9 | 0.53 MB | 4.98 GB | ok (300) |
| stats.curve | 4 | 418 | 438 | 8 | 0.05 MB | 5.02 GB | MISS (300) |
| marking.brush | 3 | 913 | 886 | 4 | 1.04 MB | 4.97 GB | MISS (300) |
| marking.lasso | 3 | 577 | 473 | 2 | 0.10 MB | 4.94 GB | MISS (300) |
| spatial.open | 4 | 2093 | 1744 | 8 | 0.40 MB | 5.59 GB | MISS (1000) |
| variogram.fit | 1 | 946 | 1013 | 1 | 0.01 MB | 5.59 GB | MISS (1000) |
| gridqc.open | 13 | 34.8 s | 5840 | 21 | 11.28 MB | 6.59 GB | MISS (1000) |
| modeling.preview | 3 | 6459 | 1312 | 84 | 0.27 MB | 7.52 GB | ok (3000) |
| volumes | 2 | 4858 | 4233 | 6 | 0.01 MB | 6.90 GB | MISS (3000) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 8459 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
