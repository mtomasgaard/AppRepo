**Synthetic mature field (L)** - 600 wells, 11,968,614 samples, 30 zones, 25 curves, grid [250, 200, 200]; 2026-11-26 16:46, Linux x86_64, 4 cpu, Python 3.13.18

| | stdio |
|---|---|
| start-up to first answer (ms) | 814 |
| open project (ms) | 121.9 s |
| load grid (ms) | 23.5 s |
| re-open, same process (ms) | 117.6 s |
| resident memory after open (GB) | 6.33 |
| open in a fresh process (ms) | 119.9 s (stdio) | |
| import engine + endpoints (ms, incl. interpreter) | 1053 | |

| scenario | calls | stdio cold | stdio warm | cached | largest response | peak RSS | budget |
|---|---|---|---|---|---|---|---|
| map.open | 8 | 78.0 s | 67.2 s | 122 | 4.04 MB | 9.85 GB | MISS (1000) |
| map.kriging | 1 | 8901 | 8051 | 3 | 0.23 MB | 9.81 GB | MISS (1000) |
| logs.open | 2 | 3345 | 3259 | 1 | 0.20 MB | 9.82 GB | MISS (300) |
| logs.correlation10 | 11 | 4124 | 3593 | 7 | 0.17 MB | 9.82 GB | MISS (1000) |
| stats.open | 8 | 36.7 s | 53.1 s | 46 | 1.56 MB | 9.92 GB | MISS (300) |
| stats.zone | 7 | 33.3 s | 32.2 s | 10 | 0.53 MB | 9.90 GB | MISS (300) |
| stats.curve | 4 | 13.7 s | 13.9 s | 3 | 0.05 MB | 9.99 GB | MISS (300) |
| quality.rule | 8 | 49.3 s | 47.7 s | 24 | 1.48 MB | 9.93 GB | MISS (300) |
| well.toggle | 7 | 35.5 s | 37.2 s | 28 | 1.55 MB | 9.99 GB | MISS (300) |
| marking.brush | 3 | 9671 | 10.5 s | 4 | 1.04 MB | 9.96 GB | MISS (300) |
| marking.lasso | 3 | 9688 | 9506 | 3 | 0.10 MB | 9.93 GB | MISS (300) |
| spatial.open (errors) | 4 | 46.9 s | - | - | 0.40 MB | 12.87 GB | engine died |
| variogram.fit | 1 | 8651 | 9006 | 1 | 0.01 MB | 10.34 GB | MISS (1000) |
| view3d.open | 5 | 15.4 s | 2585 | 2520 | 30.24 MB | 13.16 GB | MISS (1000) |
| gridqc.open (errors) | 0 | - | - | - | 0.00 MB | 13.16 GB | engine died |
| modeling.preview (errors) | 0 | - | - | - | 0.00 MB | 13.16 GB | engine died |
| volumes | 2 | 19.3 s | 4144 | 7 | 0.01 MB | 9.81 GB | MISS (3000) |
| workflow.status | 1 | 10 | 6 | 4 | 0.00 MB | 8.85 GB | ok (300) |
| modeling.run (errors) | 0 | - | - | - | 0.00 MB | 8.85 GB | engine died |

Brush drag over stdio: 10 updates 40 ms apart (30 calls); the last update was answered 105770 ms after it was sent.

Times are wall-clock ms per scenario (all its calls; over stdio a wave is sent at once). Budget = warm target at tier L over stdio; the verdict uses the last transport's warm time.
