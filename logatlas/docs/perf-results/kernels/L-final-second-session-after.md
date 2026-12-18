**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 23:45, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 755 |
| open project (ms) | 1520 |
| load grid (ms) | 13.6 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 2.60 |
| import engine + endpoints (ms, incl. interpreter) | 1014 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| spatial.open | 4 | 3427 | 1584 | 6 | 0.40 MB | 3.82 GB | MISS (1000) |
| variogram.fit | 1 | 783 | 892 | 1 | 0.01 MB | 3.82 GB | ok (1000) |
| gridqc.open | 13 | 31.4 s | 5255 | 21 | 11.28 MB | 4.92 GB | MISS (1000) |
| modeling.preview | 3 | 5268 | 1298 | 85 | 0.27 MB | 6.05 GB | ok (3000) |
| volumes | 2 | 2015 | 1720 | 7 | 0.01 MB | 5.40 GB | ok (3000) |

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
