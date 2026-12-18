### M - GPU off (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)), 1480x940

Open project: 5.39 s; 150 wells, 20 zones, grid.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) | 27 ms | 0 | 0 KB | 0 | 0 / 30 | 17 ms | 10603 | 15.2 MB |
| overview.scroll | 422 ms | 0 | 0 KB | 0 | 0 / 41 | 17 ms | 6639 | |
| **map** (open) | 4.28 s | 9 | 3.0 MB | 0 | 6 / 144 | 433 ms | 14869 | 32.5 MB |
| map.zone | 934 ms | 6 | 0.6 MB | 0 | 4 / 57 | 333 ms | 1340 | |
| map.rule | 1.28 s | 7 | 1.3 MB | 0 | 4 / 13 | 450 ms | 1383 | |
| map.wellToggle | 1.50 s | 6 | 2.6 MB | 0 | 4 / 16 | 417 ms | 1409 | |
| map.curve | 2.25 s | 3 | 2.7 MB | 0 | 6 / 17 | 433 ms | 1434 | |
| map.pan | 12.8 s | 0 | 0 KB | 0 | 46 / 118 | 317 ms | 1419 | |
| map.zoom | 2.01 s | 0 | 0 KB | 0 | 9 / 44 | 267 ms | 1419 | |
| map.hover | 10.5 s | 0 | 0 KB | 0 | 40 / 59 | 317 ms | 1406 | |
| map.lasso | 682 ms | 0 | 0 KB | 0 | 1 / 43 | 233 ms | 1406 | |
| map.dockOpen | 396 ms | 2 | 0.2 MB | 0 | 1 / 19 | 300 ms | 1641 | |
| map.brush | 8.07 s | 60 | 4.5 MB | 58 | 31 / 67 | 400 ms | 1698 | |
| **logs** (open) | 264 ms | 2 | 0.2 MB | 0 | 0 / 44 | 17 ms | 9450 | 81.7 MB |
| logs.switchWell | 341 ms (worst 351 ms) | 2 | 0.4 MB | 0 | 0 / 79 | 17 ms | 1118 | |
| logs.wellList | 642 ms | 0 | 0 KB | 0 | 0 / 54 | 17 ms | 1094 | |
| logs.search | 471 ms | 0 | 0 KB | 0 | 0 / 45 | 17 ms | 573 | |
| logs.pan | 800 ms | 0 | 0 KB | 0 | 0 / 65 | 17 ms | 1161 | |
| logs.zoom | 543 ms | 0 | 0 KB | 0 | 0 / 48 | 17 ms | 1161 | |
| logs.zone | 175 ms | 2 | 37 KB | 0 | 0 / 57 | 17 ms | 1089 | |
| logs.correlation | 245 ms | 8 | 1.0 MB | 0 | 0 / 28 | 33 ms | 379 | |
| **statistics** (open) | 781 ms | 7 | 0.7 MB | 0 | 2 / 65 | 100 ms | 20810 | 89.9 MB |
| statistics.zone | 651 ms | 8 | 0.7 MB | 0 | 1 / 99 | 133 ms | 6364 | |
| statistics.curve | 326 ms | 4 | 85 KB | 0 | 0 / 34 | 33 ms | 6368 | |
| statistics.rule | 428 ms | 8 | 0.7 MB | 0 | 1 / 36 | 67 ms | 6313 | |
| statistics.wellToggle | 714 ms | 8 | 0.7 MB | 0 | 1 / 57 | 67 ms | 6321 | |
| statistics.scroll | 568 ms | 0 | 0 KB | 0 | 0 / 50 | 33 ms | 6356 | |
| **spatial** (open) | 647 ms | 4 | 0.1 MB | 0 | 0 / 68 | 17 ms | 58650 | 143 MB |
| spatial.zone | 456 ms | 5 | 0.2 MB | 0 | 0 / 91 | 17 ms | 1270 | |
| spatial.curve | 1.16 s | 4 | 0.1 MB | 0 | 0 / 86 | 17 ms | 1310 | |
| **view3d** (open) | 1.41 s | 5 | 12.0 MB | 0 | 6 / 47 | 267 ms | 3985 | 136 MB |
| view3d.rotate | 10.5 s | 0 | 0 KB | 0 | 77 / 189 | 333 ms | 449 | |
| view3d.zoom | 1.70 s | 0 | 0 KB | 0 | 19 / 33 | 83 ms | 470 | |
| view3d.zone | 1.07 s | 2 | 2.6 MB | 0 | 6 / 6 | 450 ms | 470 | |
| view3d.dockOpen | 272 ms | 2 | 0.2 MB | 0 | 2 / 24 | 67 ms | 695 | |
| view3d.brush | 1.89 s | 12 | 0.8 MB | 4 | 4 / 40 | 483 ms | 722 | |
| **gridqc** (open) | 6.83 s | 13 | 2.1 MB | 0 | 2 / 426 | 117 ms | 10462 | 136.7 MB |
| gridqc.zone | 3.75 s | 12 | 0.7 MB | 0 | 2 / 473 | 83 ms | 3260 | |
| gridqc.scroll | 558 ms | 6 | 94 KB | 0 | 0 / 49 | 17 ms | 4016 | |
| **modeling** (open) | 7.15 s | 8 | 0.7 MB | 0 | 2 / 393 | 550 ms | 13110 | 148 MB |
| **simready** (open) | 1.50 s | 9 | 17 KB | 0 | 0 / 118 | 17 ms | 5244 | 132 MB |

JS heap over 20 view switches (overview, map, logs, statistics, spatial, view3d; after GC): 14 -> 18.1 MB; DOM nodes 5022 -> 7734.
