**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-27 00:16, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 797 |
| open project (ms) | 1579 |
| load grid (ms) | 13.4 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 3.62 |
| import engine + endpoints (ms, incl. interpreter) | 858 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| variogram.fit | 1 | 3004 | 881 | 1 | 0.01 MB | 4.30 GB | ok (1000) |
| modeling.preview | 3 | 5521 | 1296 | 76 | 0.27 MB | 5.55 GB | ok (3000) |
| volumes | 2 | 1830 | 1362 | 6 | 0.01 MB | 5.02 GB | ok (3000) |

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
