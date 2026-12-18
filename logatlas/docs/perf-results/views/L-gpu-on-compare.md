Comparing docs/perf-results/views/L-gpu-on-before.json (a) with docs/perf-results/views/L-gpu-on-after.json (b)

### GPU on: L -> L

| view / interaction | settled a | settled b | b/a | worst frame a | worst frame b | frames > 50 ms a / b | calls a / b | superseded a / b |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) | 41 ms | 47 ms | 1.15 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| overview.scroll | 455 ms | 421 ms | 0.93 | 33 ms | 33 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| **map** (open) | 15.0 s | 12.2 s | 0.81 | 1.20 s | 433 ms | 7 / 4 | 9 / 9 | 0 / 0 |
| map.wellPicker | 149 ms | 125 ms | 0.84 | 67 ms | 33 ms | 1 / 0 | 0 / 0 | 0 / 0 |
| map.zone | 4.43 s | 1.41 s | 0.32 | 1.10 s | 183 ms | 5 / 4 | 6 / 6 | 0 / 0 |
| map.rule | 3.61 s | 1.51 s | 0.42 | 1.02 s | 150 ms | 6 / 3 | 7 / 7 | 0 / 0 |
| map.wellToggle | 5.98 s | 2.14 s | 0.36 | 1.53 s | 367 ms | 5 / 5 | 6 / 6 | 0 / 0 |
| map.curve | 6.46 s | 1.95 s | 0.30 | 1.48 s | 450 ms | 4 / 4 | 3 / 3 | 0 / 0 |
| map.pan | 38.2 s | 785 ms | 0.02 | 983 ms | 33 ms | 46 / 0 | 0 / 0 | 0 / 0 |
| map.zoom | 5.67 s | 612 ms | 0.11 | 817 ms | 33 ms | 9 / 0 | 0 / 0 | 0 / 0 |
| map.hover | 23.7 s | 709 ms | 0.03 | 1.10 s | 17 ms | 29 / 0 | 0 / 0 | 0 / 0 |
| map.lasso | 1.50 s | 1.37 s | 0.91 | 1.03 s | 150 ms | 1 / 2 | 0 / 1 | 0 / 0 |
| map.dockOpen | 1.01 s | 414 ms | 0.41 | 933 ms | 50 ms | 1 / 0 | 2 / 2 | 0 / 0 |
| map.brush | 26.3 s | 2.83 s | 0.11 | 1.22 s | 200 ms | 31 / 3 | 60 / 12 | 58 / 8 |
| **logs** (open) | 330 ms | 313 ms | 0.95 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.switchWell | 340 ms | 354 ms | 1.04 | 17 ms | 33 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.wellList | 651 ms | 633 ms | 0.97 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.search | 490 ms | 488 ms | 1.00 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.pan | 899 ms | 861 ms | 0.96 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.zoom | 647 ms | 603 ms | 0.93 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.zone | 180 ms | 175 ms | 0.97 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.correlation | 276 ms | 229 ms | 0.83 | 33 ms | 17 ms | 0 / 0 | 8 / 8 | 0 / 0 |
| **statistics** (open) | 3.56 s | 2.13 s | 0.60 | 467 ms | 450 ms | 2 / 1 | 7 / 7 | 0 / 0 |
| statistics.zone | 2.22 s | 1.29 s | 0.58 | 517 ms | 483 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.curve | 942 ms | 625 ms | 0.66 | 33 ms | 33 ms | 0 / 0 | 4 / 4 | 0 / 0 |
| statistics.rule | 1.31 s | 981 ms | 0.75 | 217 ms | 183 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.wellToggle | 2.78 s | 1.71 s | 0.61 | 167 ms | 217 ms | 1 / 2 | 8 / 8 | 0 / 0 |
| statistics.scroll | 695 ms | 558 ms | 0.80 | 117 ms | 33 ms | 1 / 0 | 0 / 0 | 0 / 0 |
| **view3d** (open) | 6.33 s | 7.01 s | 1.11 | 733 ms | 650 ms | 6 / 6 | 5 / 5 | 0 / 0 |
| view3d.rotate | 24.2 s | 13.9 s | 0.58 | 200 ms | 167 ms | 183 / 163 | 0 / 0 | 0 / 0 |
| view3d.zoom | 4.17 s | 2.13 s | 0.51 | 217 ms | 100 ms | 29 / 31 | 0 / 0 | 0 / 0 |
| view3d.zone | 2.11 s | 1.91 s | 0.90 | 683 ms | 683 ms | 10 / 13 | 2 / 2 | 0 / 0 |
| view3d.dockOpen | 1.02 s | 223 ms | 0.22 | 233 ms | 117 ms | 8 / 2 | 2 / 2 | 0 / 0 |
| view3d.brush | 6.87 s | 2.92 s | 0.43 | 1.30 s | 717 ms | 9 / 4 | 18 / 9 | 5 / 2 |

