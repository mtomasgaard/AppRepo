### L kernels on - GPU off (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver), software), 1480x940 @1x, chromium 158.0.8127.36

Machine: Linux 6.18.44-fc-v880 (linux x64), 4 cores, 16.9 GB; commit 134f110; bundle 2.09 MB. ✓ / ✗: the scenario's budget (JSON `scenarios`).

Open project: 29.3 s; 600 wells, 11.97 M samples, 30 zones, grid 10.00 M cells.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **map** (open) ✗ | 12.3 s | 9 | 10.1 MB | 0 | 4 / 697 | 317 ms | 53148 | 148.3 MB |
| map.wellPicker: type 3 chars / toggle a well | 208 ms / 2.04 s | 6 | | | 0 | 17 ms | | |
| map.wellPicker ✓ | 129 ms | 0 | 0 KB | 0 | 0 / 22 | 33 ms | 8766 | |
| map.zone ✗ | 1.28 s | 6 | 2.4 MB | 0 | 4 / 70 | 117 ms | 3754 | |
| map.rule ✗ | 1.31 s | 7 | 3.2 MB | 0 | 3 / 68 | 167 ms | 3798 | |
| map.wellToggle ✗ | 2.06 s | 6 | 8.3 MB | 0 | 4 / 93 | 383 ms | 3955 | |
| map.curve ✗ | 1.86 s | 3 | 8.4 MB | 0 | 4 / 66 | 367 ms | 4055 | |
| map.pan ✓ | 797 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 63 | 33 ms | 4005 | |
| map.zoom ✓ | 584 ms (1 ms after the input) | 0 | 0 KB | 0 | 0 / 107 | 17 ms | 4005 | |
| map.hover ✓ | 686 ms (11 ms after the input) | 0 | 0 KB | 0 | 0 / 176 | 17 ms | 3956 | |
| map.lasso ✗ | 1.42 s (861 ms after the input) | 1 | 0.1 MB | 0 | 2 / 81 | 133 ms | 3984 | |
| map.dockOpen ✓ | 281 ms | 2 | 0.2 MB | 0 | 0 / 30 | 33 ms | 4221 | |
| map.brush ✗ | 2.81 s (1.74 s after the input) | 11 | 1.1 MB | 7 | 5 / 143 | 200 ms | 4251 | |
| **statistics** (open) ✗ | 1.65 s | 7 | 2.0 MB | 0 | 3 / 93 | 433 ms | 44332 | 242.5 MB |
| statistics.zone ✗ | 1.13 s | 8 | 1.9 MB | 0 | 1 / 55 | 417 ms | 14333 | |
| statistics.curve ✗ | 658 ms | 4 | 0.1 MB | 0 | 0 / 56 | 17 ms | 14318 | |
| statistics.rule ✗ | 749 ms | 8 | 1.9 MB | 0 | 1 / 54 | 133 ms | 14203 | |
| statistics.wellToggle ✗ | 1.31 s | 8 | 2.0 MB | 0 | 1 / 84 | 200 ms | 14303 | |
| statistics.scroll ✓ | 554 ms (24 ms after the input) | 0 | 0 KB | 0 | 0 / 49 | 17 ms | 14299 | |
| **spatial** (open) ✗ | 1.66 s | 4 | 0.4 MB | 0 | 0 / 127 | 33 ms | 132752 | 391.3 MB |
| spatial.zone ✗ | 1.18 s | 5 | 0.4 MB | 0 | 0 / 175 | 33 ms | 1607 | |
| spatial.curve ✗ | 2.33 s | 4 | 0.5 MB | 0 | 0 / 156 | 17 ms | 1723 | |
| **gridqc** (open) ✗ | 29.6 s | 13 | 14.8 MB | 0 | 2 / 1759 | 533 ms | 28568 | 326.7 MB |
| gridqc.zone ✗ | 24.4 s (24.0 s after the input) | 12 | 3.4 MB | 0 | 2 / 2899 | 350 ms | 11215 | |
| gridqc.scroll ✓ | 575 ms (29 ms after the input) | 0 | 0 KB | 0 | 0 / 50 | 33 ms | 16108 | |
| **modeling** (open) ✗ | 14.1 s | 8 | 3.4 MB | 0 | 2 / 859 | 117 ms | 31132 | 335.6 MB |
| **simready** (open) ✗ | 2.15 s | 9 | 25 KB | 0 | 0 / 157 | 17 ms | 32569 | 336.9 MB |

JS heap over 20 view switches (map, statistics, spatial; after GC): 14 -> 56.5 MB; DOM nodes 4583 -> 45418.
