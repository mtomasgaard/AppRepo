### L - GPU on (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver), software), 1480x940 @1x, chromium 158.0.8127.36

Machine: Linux 6.18.44-fc-v880 (linux x64), 4 cores, 16.9 GB; commit d11e08d + local changes; bundle 2.08 MB. ✓ / ✗: the scenario's budget (JSON `scenarios`).

Open project: 46.7 s; 600 wells, 11.97 M samples, 30 zones, grid 10.00 M cells.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) ✓ | 41 ms | 0 | 0 KB | 0 | 0 / 30 | 17 ms | 65361 | 76.4 MB |
| overview.scroll ✓ | 455 ms | 0 | 0 KB | 0 | 0 / 41 | 33 ms | 29033 | |
| **map** (open) ✗ | 15.0 s | 9 | 10.1 MB | 0 | 7 / 479 | 1.20 s | 76153 | 153.7 MB |
| map.wellPicker: type 3 chars / toggle a well | 225 ms / 5.75 s | 6 | | | 0 | 17 ms | | |
| map.wellPicker ✓ | 149 ms | 0 | 0 KB | 0 | 1 / 22 | 67 ms | 8766 | |
| map.zone ✗ | 4.43 s | 6 | 2.4 MB | 0 | 5 / 56 | 1.10 s | 3754 | |
| map.rule ✗ | 3.61 s | 7 | 3.2 MB | 0 | 6 / 31 | 1.02 s | 3798 | |
| map.wellToggle ✗ | 5.98 s | 6 | 8.3 MB | 0 | 5 / 55 | 1.53 s | 3955 | |
| map.curve ✗ | 6.46 s | 3 | 8.4 MB | 0 | 4 / 67 | 1.48 s | 4055 | |
| map.pan ✗ | 38.2 s | 0 | 0 KB | 0 | 46 / 127 | 983 ms | 3956 | |
| map.zoom ✗ | 5.67 s | 0 | 0 KB | 0 | 9 / 44 | 817 ms | 4005 | |
| map.hover ✗ | 23.7 s | 0 | 0 KB | 0 | 29 / 59 | 1.10 s | 3956 | |
| map.lasso ✗ | 1.50 s | 0 | 0 KB | 0 | 1 / 46 | 1.03 s | 3956 | |
| map.dockOpen ✗ | 1.01 s | 2 | 0.2 MB | 0 | 1 / 20 | 933 ms | 4221 | |
| map.brush ✗ | 26.3 s | 60 | 11.2 MB | 58 | 31 / 81 | 1.22 s | 4251 | |
| **logs** (open) ✓ | 330 ms | 2 | 0.2 MB | 0 | 0 / 45 | 17 ms | 22805 | 282.5 MB |
| logs.switchWell ✗ | 340 ms (worst 365 ms) | 2 | 0.4 MB | 0 | 0 / 79 | 17 ms | 2891 | |
| logs.wellList ✓ | 651 ms | 0 | 0 KB | 0 | 0 / 55 | 17 ms | 2877 | |
| logs.search ✓ | 490 ms | 0 | 0 KB | 0 | 0 / 45 | 17 ms | 629 | |
| logs.pan ✓ | 899 ms | 0 | 0 KB | 0 | 0 / 72 | 17 ms | 2954 | |
| logs.zoom ✓ | 647 ms | 0 | 0 KB | 0 | 0 / 55 | 17 ms | 2954 | |
| logs.zone ✓ | 180 ms | 2 | 33 KB | 0 | 0 / 57 | 17 ms | 2958 | |
| logs.correlation ✓ | 276 ms | 8 | 1.0 MB | 0 | 0 / 31 | 33 ms | 439 | |
| **statistics** (open) ✗ | 3.56 s | 7 | 2.0 MB | 0 | 2 / 212 | 467 ms | 44148 | 262.7 MB |
| statistics.zone ✗ | 2.22 s | 8 | 1.9 MB | 0 | 1 / 233 | 517 ms | 14333 | |
| statistics.curve ✗ | 942 ms | 4 | 0.1 MB | 0 | 0 / 70 | 33 ms | 14318 | |
| statistics.rule ✗ | 1.31 s | 8 | 1.9 MB | 0 | 1 / 83 | 217 ms | 14203 | |
| statistics.wellToggle ✗ | 2.78 s | 8 | 2.0 MB | 0 | 1 / 173 | 167 ms | 14303 | |
| statistics.scroll ✗ | 695 ms | 0 | 0 KB | 0 | 1 / 48 | 117 ms | 14299 | |
| **view3d** (open) ✗ | 6.33 s | 5 | 49.6 MB | 0 | 6 / 241 | 733 ms | 127989 | 521.7 MB |
| view3d.rotate ✗ | 24.2 s | 0 | 0 KB | 0 | 183 / 186 | 200 ms | 526 | |
| view3d.zoom ✗ | 4.17 s | 0 | 0 KB | 0 | 29 / 29 | 217 ms | 546 | |
| view3d.zone ✗ | 2.11 s | 2 | 11.9 MB | 0 | 10 / 10 | 683 ms | 546 | |
| view3d.dockOpen ✗ | 1.02 s | 2 | 0.2 MB | 0 | 8 / 8 | 233 ms | 767 | |
| view3d.brush ✗ | 6.87 s | 18 | 3.4 MB | 5 | 9 / 54 | 1.30 s | 771 | |

