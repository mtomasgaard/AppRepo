Comparing docs/perf-results/views/L-gpu-off-before.json (a) with docs/perf-results/views/L-gpu-off-after.json (b)

### GPU off: L -> L

| view / interaction | settled a | settled b | b/a | worst frame a | worst frame b | frames > 50 ms a / b | calls a / b | superseded a / b |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) | 31 ms | 38 ms | 1.23 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| overview.scroll | 459 ms | 424 ms | 0.92 | 33 ms | 33 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| **map** (open) | 14.9 s | 12.8 s | 0.86 | 1.63 s | 500 ms | 7 / 5 | 9 / 9 | 0 / 0 |
| map.wellPicker | 135 ms | 154 ms | 1.14 | 33 ms | 67 ms | 0 / 1 | 0 / 0 | 0 / 0 |
| map.zone | 4.28 s | 1.53 s | 0.36 | 867 ms | 233 ms | 5 / 4 | 6 / 6 | 0 / 0 |
| map.rule | 3.33 s | 1.48 s | 0.44 | 1.13 s | 167 ms | 5 / 4 | 7 / 7 | 0 / 0 |
| map.wellToggle | 5.21 s | 2.26 s | 0.43 | 1.32 s | 417 ms | 4 / 3 | 6 / 6 | 0 / 0 |
| map.curve | 5.79 s | 2.00 s | 0.34 | 1.37 s | 450 ms | 4 / 4 | 3 / 3 | 0 / 0 |
| map.pan | 36.8 s | 809 ms | 0.02 | 967 ms | 33 ms | 46 / 0 | 0 / 0 | 0 / 0 |
| map.zoom | 5.48 s | 626 ms | 0.11 | 817 ms | 33 ms | 9 / 0 | 0 / 0 | 0 / 0 |
| map.hover | 23.1 s | 714 ms | 0.03 | 883 ms | 17 ms | 29 / 0 | 0 / 0 | 0 / 0 |
| map.lasso | 1.20 s | 1.49 s | 1.24 | 733 ms | 200 ms | 1 / 2 | 0 / 1 | 0 / 0 |
| map.dockOpen | 897 ms | 464 ms | 0.52 | 800 ms | 33 ms | 1 / 0 | 2 / 2 | 0 / 0 |
| map.brush | 25.1 s | 2.21 s | 0.09 | 1.18 s | 234 ms | 32 / 4 | 60 / 10 | 58 / 6 |
| **logs** (open) | 314 ms | 313 ms | 1.00 | 33 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.switchWell | 352 ms | 357 ms | 1.01 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.wellList | 619 ms | 645 ms | 1.04 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.search | 489 ms | 487 ms | 1.00 | 17 ms | 83 ms | 0 / 1 | 0 / 0 | 0 / 0 |
| logs.pan | 813 ms | 820 ms | 1.01 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.zoom | 455 ms | 686 ms | 1.51 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.zone | 176 ms | 174 ms | 0.99 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.correlation | 242 ms | 230 ms | 0.95 | 33 ms | 17 ms | 0 / 0 | 8 / 8 | 0 / 0 |
| **statistics** (open) | 2.37 s | 2.14 s | 0.90 | 383 ms | 417 ms | 1 / 2 | 7 / 7 | 0 / 0 |
| statistics.zone | 1.28 s | 1.33 s | 1.04 | 417 ms | 433 ms | 1 / 2 | 8 / 8 | 0 / 0 |
| statistics.curve | 665 ms | 582 ms | 0.88 | 33 ms | 167 ms | 0 / 1 | 4 / 4 | 0 / 0 |
| statistics.rule | 1.01 s | 861 ms | 0.85 | 150 ms | 150 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.wellToggle | 1.69 s | 1.62 s | 0.96 | 150 ms | 150 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.scroll | 562 ms | 580 ms | 1.03 | 17 ms | 50 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| **spatial** (open) | 5.83 s | 6.28 s | 1.08 | 33 ms | 50 ms | 0 / 0 | 4 / 4 | 0 / 0 |
| spatial.zone | 1.59 s | 1.59 s | 1.00 | 33 ms | 17 ms | 0 / 0 | 5 / 5 | 0 / 0 |
| spatial.curve | 6.86 s | 7.48 s | 1.09 | 83 ms | 17 ms | 2 / 0 | 4 / 4 | 0 / 0 |
| **view3d** (open) | 7.50 s | 5.00 s | 0.67 | 783 ms | 700 ms | 7 / 5 | 5 / 5 | 0 / 0 |
| view3d.rotate | 23.8 s | 12.8 s | 0.54 | 200 ms | 183 ms | 181 / 150 | 0 / 0 | 0 / 0 |
| view3d.zoom | 3.92 s | 1.95 s | 0.50 | 200 ms | 100 ms | 28 / 27 | 0 / 0 | 0 / 0 |
| view3d.zone | 1.95 s | 1.80 s | 0.92 | 683 ms | 650 ms | 9 / 12 | 2 / 2 | 0 / 0 |
| view3d.dockOpen | 1.15 s | 280 ms | 0.24 | 233 ms | 83 ms | 7 / 3 | 2 / 2 | 0 / 0 |
| view3d.brush | 4.94 s | 2.79 s | 0.56 | 1.12 s | 683 ms | 4 / 5 | 11 / 9 | 6 / 1 |
| **gridqc** (open) | 76.5 s | 74.1 s | 0.97 | 750 ms | 650 ms | 4 / 3 | 13 / 13 | 0 / 0 |
| gridqc.zone | 32.6 s | 33.0 s | 1.01 | 383 ms | 267 ms | 3 / 2 | 12 / 12 | 0 / 0 |
| gridqc.scroll | 564 ms | 574 ms | 1.02 | 33 ms | 33 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| **modeling** (open) | 264.5 s | 247.9 s | 0.94 | 12.1 s | 167 ms | 5 / 2 | 8 / 8 | 0 / 0 |
| **simready** (open) | 20.3 s | 17.3 s | 0.85 | 17 ms | 17 ms | 0 / 0 | 9 / 9 | 0 / 0 |

JS heap after view switches: 30.5 -> 43.1 MB

