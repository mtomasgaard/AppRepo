**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid None; 2026-11-26 20:54, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 834 |
| open project (ms) | 40.1 s |
| load grid (ms) | - |
| re-open, same process (ms) | 1907 |
| resident memory after open (GB) | 3.59 |
| open in a fresh process (ms) | 1515 (stdio) | |
| open from frames, in-process: from_frames / to the first answer (ms) | 10.5 s / 21.9 s | |
| resident memory: frames alone / frames + project (GB) | 3.89 / 4.16 | |
| open the columnar folder, fresh process (ms) | 1522 (stdio) | |
| resident memory after that open (GB) | 0.96 | |
| import engine + endpoints (ms, incl. interpreter) | 1128 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.kriging | 1 | 3591 | 700 | 2 | 0.23 MB | 1.63 GB | ok (1000) |
| logs.open | 2 | 107 | 27 | 1 | 0.20 MB | 1.62 GB | ok (300) |
| logs.correlation10 | 11 | 84 | 75 | 6 | 0.17 MB | 1.64 GB | ok (1000) |
| stats.open | 8 | 3764 | 1109 | 60 | 1.56 MB | 3.24 GB | MISS (300) |
| stats.zone | 7 | 608 | 264 | 10 | 0.53 MB | 3.23 GB | ok (300) |
| stats.curve | 4 | 482 | 469 | 6 | 0.05 MB | 3.32 GB | MISS (300) |

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
