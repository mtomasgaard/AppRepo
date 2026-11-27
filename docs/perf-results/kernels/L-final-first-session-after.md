**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 23:43, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 762 |
| open project (ms) | 1401 |
| load grid (ms) | 14.3 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 3.61 |
| import engine + endpoints (ms, incl. interpreter) | 873 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| spatial.open | 4 | 4254 | 1696 | 7 | 0.40 MB | 4.38 GB | MISS (1000) |
| variogram.fit | 1 | 813 | 890 | 1 | 0.01 MB | 4.04 GB | ok (1000) |
| gridqc.open | 13 | 30.9 s | 5441 | 34 | 11.28 MB | 5.07 GB | MISS (1000) |
| modeling.preview | 3 | 6354 | 1204 | 77 | 0.27 MB | 6.62 GB | ok (3000) |
| volumes | 2 | 2120 | 1699 | 6 | 0.01 MB | 6.09 GB | ok (3000) |

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
