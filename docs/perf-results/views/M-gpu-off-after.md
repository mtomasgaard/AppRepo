### M - GPU off (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver), software), 1480x940 @1x, chromium 158.0.8127.36

Machine: Linux 6.18.44-fc-v880 (linux x64), 4 cores, 16.9 GB; commit ead0e4d + local changes; bundle 2.09 MB. ✓ / ✗: the scenario's budget (JSON `scenarios`).

Open project: 4.70 s; 150 wells, 1.98 M samples, 20 zones, grid 1.00 M cells.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) ✓ | 40 ms | 0 | 0 KB | 0 | 0 / 30 | 17 ms | 10603 | 15.2 MB |
| overview.scroll ✓ | 400 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 41 | 17 ms | 6639 | |
| **map** (open) ✗ | 3.11 s | 9 | 3.0 MB | 0 | 3 / 186 | 150 ms | 14883 | 43.3 MB |
| map.wellPicker: type 3 chars / toggle a well | 208 ms / 898 ms | 6 | | | 0 | 17 ms | | |
| map.wellPicker ✓ | 90 ms | 0 | 0 KB | 0 | 0 / 22 | 17 ms | 2616 | |
| map.zone ✗ | 461 ms | 6 | 0.6 MB | 0 | 0 / 39 | 50 ms | 1340 | |
| map.rule ✗ | 543 ms | 7 | 1.3 MB | 0 | 1 / 40 | 67 ms | 1383 | |
| map.wellToggle ✗ | 813 ms | 6 | 2.6 MB | 0 | 2 / 44 | 200 ms | 1409 | |
| map.curve ✗ | 828 ms | 3 | 2.7 MB | 0 | 3 / 32 | 250 ms | 1434 | |
| map.pan ✓ | 1.13 s (30 ms after the input) | 0 | 0 KB | 0 | 0 / 83 | 33 ms | 1454 | |
| map.zoom ✓ | 597 ms (17 ms after the input) | 0 | 0 KB | 0 | 0 / 52 | 17 ms | 1419 | |
| map.hover ✓ | 715 ms (30 ms after the input) | 0 | 0 KB | 0 | 0 / 58 | 17 ms | 1406 | |
| map.lasso ✓ | 626 ms (142 ms after the input) | 1 | 26 KB | 0 | 0 / 48 | 50 ms | 1434 | |
| map.dockOpen ✓ | 148 ms | 2 | 0.2 MB | 0 | 0 / 23 | 33 ms | 1641 | |
| map.brush ✓ | 952 ms (254 ms after the input) | 11 | 0.7 MB | 4 | 1 / 65 | 67 ms | 1698 | |
| **logs** (open) ✓ | 280 ms | 2 | 0.2 MB | 0 | 0 / 45 | 17 ms | 11671 | 121.4 MB |
| logs.switchWell ✗ | 340 ms (worst 350 ms) | 2 | 0.4 MB | 0 | 0 / 79 | 17 ms | 1118 | |
| logs.wellList ✓ | 642 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 54 | 17 ms | 1094 | |
| logs.search ✓ | 472 ms (19 ms after the input) | 0 | 0 KB | 0 | 0 / 45 | 17 ms | 573 | |
| logs.pan ✓ | 785 ms (25 ms after the input) | 0 | 0 KB | 0 | 0 / 63 | 17 ms | 1161 | |
| logs.zoom ✓ | 657 ms (32 ms after the input) | 0 | 0 KB | 0 | 0 / 55 | 17 ms | 1161 | |
| logs.zone ✓ | 189 ms | 2 | 37 KB | 0 | 0 / 57 | 17 ms | 1089 | |
| logs.correlation ✓ | 229 ms | 8 | 1.0 MB | 0 | 0 / 29 | 17 ms | 379 | |
| **statistics** (open) ✓ | 628 ms | 7 | 0.7 MB | 0 | 1 / 58 | 117 ms | 29259 | 99.7 MB |
| statistics.zone ✗ | 731 ms | 8 | 0.7 MB | 0 | 1 / 49 | 167 ms | 6364 | |
| statistics.curve ✗ | 327 ms | 4 | 85 KB | 0 | 0 / 36 | 17 ms | 6368 | |
| statistics.rule ✗ | 496 ms | 8 | 0.7 MB | 0 | 1 / 39 | 100 ms | 6313 | |
| statistics.wellToggle ✗ | 596 ms | 8 | 0.7 MB | 0 | 1 / 49 | 67 ms | 6321 | |
| statistics.scroll ✓ | 566 ms (24 ms after the input) | 0 | 0 KB | 0 | 0 / 49 | 33 ms | 6356 | |
| **spatial** (open) ✓ | 747 ms | 4 | 0.1 MB | 0 | 0 / 73 | 17 ms | 67111 | 149 MB |
| spatial.zone ✗ | 455 ms | 5 | 0.2 MB | 0 | 0 / 91 | 17 ms | 1270 | |
| spatial.curve ✗ | 946 ms | 4 | 0.1 MB | 0 | 0 / 72 | 17 ms | 1310 | |
| **view3d** (open) ✗ | 1.36 s | 5 | 12.0 MB | 0 | 4 / 59 | 250 ms | 4056 | 114.9 MB |
| view3d.rotate ✗ | 5.04 s (64 ms after the input) | 0 | 0 KB | 0 | 2 / 192 | 317 ms | 450 | |
| view3d.zoom ✓ | 1.08 s (56 ms after the input) | 0 | 0 KB | 0 | 1 / 43 | 50 ms | 471 | |
| view3d.zone ✗ | 869 ms (571 ms after the input) | 2 | 2.6 MB | 0 | 2 / 8 | 367 ms | 471 | |
| view3d.dockOpen ✓ | 97 ms | 2 | 0.2 MB | 0 | 0 / 17 | 33 ms | 696 | |
| view3d.brush ✗ | 2.24 s (536 ms after the input) | 14 | 0.9 MB | 5 | 6 / 50 | 400 ms | 723 | |
| **gridqc** (open) ✗ | 7.73 s | 13 | 2.1 MB | 0 | 1 / 485 | 83 ms | 13176 | 217.1 MB |
| gridqc.zone ✗ | 3.72 s | 12 | 0.7 MB | 0 | 1 / 475 | 67 ms | 3260 | |
| gridqc.scroll ✓ | 556 ms (30 ms after the input) | 10 | 0.1 MB | 0 | 0 / 49 | 17 ms | 4016 | |
| **modeling** (open) ✗ | 6.35 s | 8 | 0.7 MB | 0 | 0 / 404 | 50 ms | 5221 | 135.9 MB |
| **simready** (open) ✗ | 1.38 s | 9 | 17 KB | 0 | 0 / 112 | 17 ms | 6520 | 136.6 MB |

JS heap over 20 view switches (overview, map, logs, statistics, spatial, view3d; after GC): 14.2 -> 23 MB; DOM nodes 5080 -> 7788.

