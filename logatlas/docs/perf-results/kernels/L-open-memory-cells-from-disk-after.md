**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-27 00:18, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 752 |
| open project (ms) | 1460 |
| load grid (ms) | 12.6 s |
| re-open, same process (ms) | - |
| resident memory after open (GB) | 2.60 |
| import engine + endpoints (ms, incl. interpreter) | 786 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| volumes | 2 | 1537 | 1671 | 7 | 0.01 MB | 4.07 GB | ok (3000) |

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
