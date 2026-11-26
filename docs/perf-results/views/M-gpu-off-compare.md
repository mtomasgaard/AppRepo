Comparing docs/perf-results/views/M-gpu-off-before.json (a) with docs/perf-results/views/M-gpu-off-after.json (b)

### GPU off: M -> M

| view / interaction | settled a | settled b | b/a | worst frame a | worst frame b | frames > 50 ms a / b | calls a / b | superseded a / b |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) | 27 ms | 40 ms | 1.48 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| overview.scroll | 422 ms | 400 ms | 0.95 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| **map** (open) | 4.28 s | 3.11 s | 0.73 | 433 ms | 150 ms | 6 / 3 | 9 / 9 | 0 / 0 |
| map.zone | 934 ms | 461 ms | 0.49 | 333 ms | 50 ms | 4 / 0 | 6 / 6 | 0 / 0 |
| map.rule | 1.28 s | 543 ms | 0.43 | 450 ms | 67 ms | 4 / 1 | 7 / 7 | 0 / 0 |
| map.wellToggle | 1.50 s | 813 ms | 0.54 | 417 ms | 200 ms | 4 / 2 | 6 / 6 | 0 / 0 |
| map.curve | 2.25 s | 828 ms | 0.37 | 433 ms | 250 ms | 6 / 3 | 3 / 3 | 0 / 0 |
| map.pan | 12.8 s | 1.13 s | 0.09 | 317 ms | 33 ms | 46 / 0 | 0 / 0 | 0 / 0 |
| map.zoom | 2.01 s | 597 ms | 0.30 | 267 ms | 17 ms | 9 / 0 | 0 / 0 | 0 / 0 |
| map.hover | 10.5 s | 715 ms | 0.07 | 317 ms | 17 ms | 40 / 0 | 0 / 0 | 0 / 0 |
| map.lasso | 682 ms | 626 ms | 0.92 | 233 ms | 50 ms | 1 / 0 | 0 / 1 | 0 / 0 |
| map.dockOpen | 396 ms | 148 ms | 0.37 | 300 ms | 33 ms | 1 / 0 | 2 / 2 | 0 / 0 |
| map.brush | 8.07 s | 952 ms | 0.12 | 400 ms | 67 ms | 31 / 1 | 60 / 11 | 58 / 4 |
| **logs** (open) | 264 ms | 280 ms | 1.06 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.switchWell | 341 ms | 340 ms | 1.00 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.wellList | 642 ms | 642 ms | 1.00 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.search | 471 ms | 472 ms | 1.00 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.pan | 800 ms | 785 ms | 0.98 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.zoom | 543 ms | 657 ms | 1.21 | 17 ms | 17 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| logs.zone | 175 ms | 189 ms | 1.08 | 17 ms | 17 ms | 0 / 0 | 2 / 2 | 0 / 0 |
| logs.correlation | 245 ms | 229 ms | 0.93 | 33 ms | 17 ms | 0 / 0 | 8 / 8 | 0 / 0 |
| **statistics** (open) | 781 ms | 628 ms | 0.80 | 100 ms | 117 ms | 2 / 1 | 7 / 7 | 0 / 0 |
| statistics.zone | 651 ms | 731 ms | 1.12 | 133 ms | 167 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.curve | 326 ms | 327 ms | 1.00 | 33 ms | 17 ms | 0 / 0 | 4 / 4 | 0 / 0 |
| statistics.rule | 428 ms | 496 ms | 1.16 | 67 ms | 100 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.wellToggle | 714 ms | 596 ms | 0.83 | 67 ms | 67 ms | 1 / 1 | 8 / 8 | 0 / 0 |
| statistics.scroll | 568 ms | 566 ms | 1.00 | 33 ms | 33 ms | 0 / 0 | 0 / 0 | 0 / 0 |
| **spatial** (open) | 647 ms | 747 ms | 1.15 | 17 ms | 17 ms | 0 / 0 | 4 / 4 | 0 / 0 |
| spatial.zone | 456 ms | 455 ms | 1.00 | 17 ms | 17 ms | 0 / 0 | 5 / 5 | 0 / 0 |
| spatial.curve | 1.16 s | 946 ms | 0.82 | 17 ms | 17 ms | 0 / 0 | 4 / 4 | 0 / 0 |
| **view3d** (open) | 1.41 s | 1.36 s | 0.96 | 267 ms | 250 ms | 6 / 4 | 5 / 5 | 0 / 0 |
| view3d.rotate | 10.5 s | 5.04 s | 0.48 | 333 ms | 317 ms | 77 / 2 | 0 / 0 | 0 / 0 |
| view3d.zoom | 1.70 s | 1.08 s | 0.63 | 83 ms | 50 ms | 19 / 1 | 0 / 0 | 0 / 0 |
| view3d.zone | 1.07 s | 869 ms | 0.81 | 450 ms | 367 ms | 6 / 2 | 2 / 2 | 0 / 0 |
| view3d.dockOpen | 272 ms | 97 ms | 0.36 | 67 ms | 33 ms | 2 / 0 | 2 / 2 | 0 / 0 |
| view3d.brush | 1.89 s | 2.24 s | 1.19 | 483 ms | 400 ms | 4 / 6 | 12 / 14 | 4 / 5 |
| **gridqc** (open) | 6.83 s | 7.73 s | 1.13 | 117 ms | 83 ms | 2 / 1 | 13 / 13 | 0 / 0 |
| gridqc.zone | 3.75 s | 3.72 s | 0.99 | 83 ms | 67 ms | 2 / 1 | 12 / 12 | 0 / 0 |
| gridqc.scroll | 558 ms | 556 ms | 1.00 | 17 ms | 17 ms | 0 / 0 | 6 / 10 | 0 / 0 |
| **modeling** (open) | 7.15 s | 6.35 s | 0.89 | 550 ms | 50 ms | 2 / 0 | 8 / 8 | 0 / 0 |
| **simready** (open) | 1.50 s | 1.38 s | 0.92 | 17 ms | 17 ms | 0 / 0 | 9 / 9 | 0 / 0 |

JS heap after view switches: 18.1 -> 23 MB

