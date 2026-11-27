**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 23:22, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 816 |
| open project (ms) | 1133 |
| load grid (ms) | 14.0 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 2.35 |
| import engine + endpoints (ms, incl. interpreter) | 959 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.open | 8 | 11.7 s | 1597 | 104 | 4.04 MB | 4.68 GB | MISS (1000) |
| map.kriging | 1 | 454 | 472 | 8 | 0.23 MB | 4.67 GB | ok (1000) |
| stats.open | 8 | 1162 | 1146 | 41 | 1.56 MB | 4.74 GB | MISS (300) |
| stats.zone | 7 | 645 | 277 | 17 | 0.53 MB | 4.63 GB | ok (300) |
| stats.curve | 4 | 526 | 393 | 5 | 0.05 MB | 4.65 GB | MISS (300) |
| marking.brush | 3 | 1000 | 970 | 4 | 1.04 MB | 4.62 GB | MISS (300) |
| marking.lasso | 3 | 536 | 564 | 3 | 0.10 MB | 4.60 GB | MISS (300) |
| spatial.open | 4 | 3602 | 3159 | 6 | 0.40 MB | 6.14 GB | MISS (1000) |
| variogram.fit | 1 | 1696 | 2782 | 1 | 0.01 MB | 6.22 GB | MISS (1000) |
| gridqc.open | 13 | 53.6 s | 5224 | 22 | 11.28 MB | 9.47 GB | MISS (1000) |
| modeling.preview | 3 | 81.3 s | 65.1 s | 101 | 0.27 MB | 7.37 GB | MISS (3000) |
| volumes | 2 | 16.6 s | 4681 | 6 | 0.01 MB | 6.65 GB | MISS (3000) |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 8358 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
