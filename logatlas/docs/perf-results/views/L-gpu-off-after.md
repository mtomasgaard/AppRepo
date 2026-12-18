### L - GPU off (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver), software), 1480x940 @1x, chromium 158.0.8127.36

Machine: Linux 6.18.44-fc-v880 (linux x64), 4 cores, 16.9 GB; commit 8c619a1 + local changes; bundle 2.09 MB. ✓ / ✗: the scenario's budget (JSON `scenarios`).

Open project: 42.9 s; 600 wells, 11.97 M samples, 30 zones, grid 10.00 M cells.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) ✓ | 38 ms | 0 | 0 KB | 0 | 0 / 30 | 17 ms | 65361 | 76.5 MB |
| overview.scroll ✓ | 424 ms (19 ms after the input) | 0 | 0 KB | 0 | 0 / 41 | 33 ms | 29033 | |
| **map** (open) ✗ | 12.8 s | 9 | 10.1 MB | 0 | 5 / 724 | 500 ms | 76167 | 164.4 MB |
| map.wellPicker: type 3 chars / toggle a well | 218 ms / 2.17 s | 6 | | | 0 | 17 ms | | |
| map.wellPicker ✓ | 154 ms | 0 | 0 KB | 0 | 1 / 22 | 67 ms | 8766 | |
| map.zone ✗ | 1.53 s | 6 | 2.4 MB | 0 | 4 / 70 | 233 ms | 3754 | |
| map.rule ✗ | 1.48 s | 7 | 3.2 MB | 0 | 4 / 71 | 167 ms | 3798 | |
| map.wellToggle ✗ | 2.26 s | 6 | 8.3 MB | 0 | 3 / 97 | 417 ms | 3955 | |
| map.curve ✗ | 2.00 s | 3 | 8.4 MB | 0 | 4 / 72 | 450 ms | 4055 | |
| map.pan ✓ | 809 ms (26 ms after the input) | 0 | 0 KB | 0 | 0 / 63 | 33 ms | 4005 | |
| map.zoom ✓ | 626 ms (33 ms after the input) | 0 | 0 KB | 0 | 0 / 53 | 33 ms | 4005 | |
| map.hover ✓ | 714 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 58 | 17 ms | 3956 | |
| map.lasso ✗ | 1.49 s (858 ms after the input) | 1 | 0.1 MB | 0 | 2 / 78 | 200 ms | 3984 | |
| map.dockOpen ✓ | 464 ms | 2 | 0.2 MB | 0 | 0 / 41 | 33 ms | 4221 | |
| map.brush ✗ | 2.21 s (1.13 s after the input) | 10 | 0.6 MB | 6 | 4 / 100 | 234 ms | 4251 | |
| **logs** (open) ✓ | 313 ms | 2 | 0.2 MB | 0 | 0 / 45 | 17 ms | 25657 | 443.3 MB |
| logs.switchWell ✗ | 357 ms (worst 369 ms) | 2 | 0.2 MB | 0 | 0 / 39 | 17 ms | 2867 | |
| logs.wellList ✓ | 645 ms (25 ms after the input) | 0 | 0 KB | 0 | 0 / 54 | 17 ms | 2877 | |
| logs.search ✓ | 487 ms (23 ms after the input) | 0 | 0 KB | 0 | 1 / 42 | 83 ms | 629 | |
| logs.pan ✓ | 820 ms (22 ms after the input) | 0 | 0 KB | 0 | 0 / 65 | 17 ms | 2954 | |
| logs.zoom ✓ | 686 ms (33 ms after the input) | 0 | 0 KB | 0 | 0 / 57 | 17 ms | 2954 | |
| logs.zone ✓ | 174 ms | 2 | 33 KB | 0 | 0 / 57 | 17 ms | 2958 | |
| logs.correlation ✓ | 230 ms | 8 | 1.0 MB | 0 | 0 / 30 | 17 ms | 439 | |
| **statistics** (open) ✗ | 2.14 s | 7 | 2.0 MB | 0 | 2 / 123 | 417 ms | 63616 | 249.4 MB |
| statistics.zone ✗ | 1.33 s | 8 | 1.9 MB | 0 | 2 / 62 | 433 ms | 14333 | |
| statistics.curve ✗ | 582 ms | 4 | 0.1 MB | 0 | 1 / 41 | 167 ms | 14318 | |
| statistics.rule ✗ | 861 ms | 8 | 1.9 MB | 0 | 1 / 54 | 150 ms | 14203 | |
| statistics.wellToggle ✗ | 1.62 s | 8 | 2.0 MB | 0 | 1 / 105 | 150 ms | 14303 | |
| statistics.scroll ✓ | 580 ms (24 ms after the input) | 0 | 0 KB | 0 | 0 / 48 | 50 ms | 14299 | |
| **spatial** (open) ✗ | 6.28 s | 4 | 0.4 MB | 0 | 0 / 402 | 50 ms | 152038 | 394.3 MB |
| spatial.zone ✗ | 1.59 s | 5 | 0.4 MB | 0 | 0 / 112 | 17 ms | 1607 | |
| spatial.curve ✗ | 7.48 s | 4 | 0.5 MB | 0 | 0 / 465 | 17 ms | 1723 | |
| **view3d** (open) ✗ | 5.00 s | 5 | 32.4 MB | 0 | 5 / 204 | 700 ms | 4247 | 320.8 MB |
| view3d.rotate ✗ | 12.8 s (121 ms after the input) | 0 | 0 KB | 0 | 150 / 188 | 183 ms | 527 | |
| view3d.zoom ✓ | 1.95 s (92 ms after the input) | 0 | 0 KB | 0 | 27 / 31 | 100 ms | 547 | |
| view3d.zone ✗ | 1.80 s (1.44 s after the input) | 2 | 11.9 MB | 0 | 12 / 25 | 650 ms | 547 | |
| view3d.dockOpen ✓ | 280 ms | 2 | 0.2 MB | 0 | 3 / 23 | 83 ms | 768 | |
| view3d.brush ✗ | 2.79 s (859 ms after the input) | 9 | 0.8 MB | 1 | 5 / 50 | 683 ms | 772 | |
| **gridqc** (open) ✗ | 74.1 s | 13 | 14.8 MB | 0 | 3 / 4415 | 650 ms | 29116 | 413 MB |
| gridqc.zone ✗ | 33.0 s (32.5 s after the input) | 12 | 3.4 MB | 0 | 2 / 1954 | 267 ms | 11215 | |
| gridqc.scroll ✓ | 574 ms (30 ms after the input) | 0 | 0 KB | 0 | 0 / 49 | 33 ms | 16108 | |
| **modeling** (open) ✗ | 247.9 s | 8 | 3.4 MB | 0 | 2 / 14879 | 167 ms | 5258 | 148.6 MB |
| **simready** (open) ✗ | 17.3 s | 9 | 20 KB | 0 | 0 / 1068 | 17 ms | 6587 | 150.2 MB |

JS heap over 20 view switches (overview, map, logs, statistics, spatial, view3d; after GC): 15.8 -> 43.1 MB; DOM nodes 5080 -> 14265.
