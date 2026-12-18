### L - GPU on (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver), software), 1480x940 @1x, chromium 158.0.8127.36

Machine: Linux 6.18.44-fc-v880 (linux x64), 4 cores, 16.9 GB; commit ead0e4d + local changes; bundle 2.09 MB. ✓ / ✗: the scenario's budget (JSON `scenarios`).

Open project: 42.1 s; 600 wells, 11.97 M samples, 30 zones, grid 10.00 M cells.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) ✓ | 47 ms | 0 | 0 KB | 0 | 0 / 29 | 17 ms | 65361 | 71.8 MB |
| overview.scroll ✓ | 421 ms (21 ms after the input) | 0 | 0 KB | 0 | 0 / 42 | 33 ms | 29033 | |
| **map** (open) ✗ | 12.2 s | 9 | 10.1 MB | 0 | 4 / 698 | 433 ms | 11239 | 111.1 MB |
| map.wellPicker: type 3 chars / toggle a well | 221 ms / 2.37 s | 6 | | | 0 | 33 ms | | |
| map.wellPicker ✓ | 125 ms | 0 | 0 KB | 0 | 0 / 22 | 33 ms | 8766 | |
| map.zone ✗ | 1.41 s | 6 | 2.4 MB | 0 | 4 / 64 | 183 ms | 3754 | |
| map.rule ✗ | 1.51 s | 7 | 3.2 MB | 0 | 3 / 73 | 150 ms | 3798 | |
| map.wellToggle ✗ | 2.14 s (1.93 s after the input) | 6 | 8.3 MB | 0 | 5 / 85 | 367 ms | 3955 | |
| map.curve ✗ | 1.95 s | 3 | 8.4 MB | 0 | 4 / 67 | 450 ms | 4055 | |
| map.pan ✓ | 785 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 63 | 33 ms | 4005 | |
| map.zoom ✓ | 612 ms (33 ms after the input) | 0 | 0 KB | 0 | 0 / 51 | 33 ms | 4005 | |
| map.hover ✓ | 709 ms (28 ms after the input) | 0 | 0 KB | 0 | 0 / 58 | 17 ms | 3956 | |
| map.lasso ✗ | 1.37 s (824 ms after the input) | 1 | 0.1 MB | 0 | 2 / 76 | 150 ms | 3984 | |
| map.dockOpen ✓ | 414 ms | 2 | 0.2 MB | 0 | 0 / 38 | 50 ms | 4221 | |
| map.brush ✗ | 2.83 s (1.68 s after the input) | 12 | 1.1 MB | 8 | 3 / 141 | 200 ms | 4251 | |
| **logs** (open) ✓ | 313 ms | 2 | 0.2 MB | 0 | 0 / 45 | 17 ms | 23164 | 283.2 MB |
| logs.switchWell ✗ | 354 ms (worst 382 ms) | 2 | 0.4 MB | 0 | 0 / 38 | 33 ms | 2891 | |
| logs.wellList ✓ | 633 ms (10 ms after the input) | 0 | 0 KB | 0 | 0 / 167 | 17 ms | 2877 | |
| logs.search ✓ | 488 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 45 | 17 ms | 629 | |
| logs.pan ✓ | 861 ms (22 ms after the input) | 0 | 0 KB | 0 | 0 / 69 | 17 ms | 2954 | |
| logs.zoom ✓ | 603 ms (16 ms after the input) | 0 | 0 KB | 0 | 0 / 107 | 17 ms | 2954 | |
| logs.zone ✓ | 175 ms | 2 | 33 KB | 0 | 0 / 86 | 17 ms | 2958 | |
| logs.correlation ✓ | 229 ms | 8 | 1.0 MB | 0 | 0 / 29 | 17 ms | 439 | |
| **statistics** (open) ✗ | 2.13 s | 7 | 2.0 MB | 0 | 1 / 130 | 450 ms | 44161 | 247.8 MB |
| statistics.zone ✗ | 1.29 s | 8 | 1.9 MB | 0 | 1 / 125 | 483 ms | 14333 | |
| statistics.curve ✗ | 625 ms | 4 | 0.1 MB | 0 | 0 / 50 | 33 ms | 14318 | |
| statistics.rule ✗ | 981 ms | 8 | 1.9 MB | 0 | 1 / 63 | 183 ms | 14203 | |
| statistics.wellToggle ✗ | 1.71 s | 8 | 2.0 MB | 0 | 2 / 104 | 217 ms | 14303 | |
| statistics.scroll ✓ | 558 ms (19 ms after the input) | 0 | 0 KB | 0 | 0 / 49 | 33 ms | 14299 | |
| **view3d** (open) ✗ | 7.01 s | 5 | 32.4 MB | 0 | 6 / 333 | 650 ms | 128021 | 453.4 MB |
| view3d.rotate ✗ | 13.9 s (54 ms after the input) | 0 | 0 KB | 0 | 163 / 377 | 167 ms | 527 | |
| view3d.zoom ✓ | 2.13 s (128 ms after the input) | 0 | 0 KB | 0 | 31 / 32 | 100 ms | 547 | |
| view3d.zone ✗ | 1.91 s (1.61 s after the input) | 2 | 11.9 MB | 0 | 13 / 13 | 683 ms | 547 | |
| view3d.dockOpen ✓ | 223 ms | 2 | 0.2 MB | 0 | 2 / 16 | 117 ms | 768 | |
| view3d.brush ✗ | 2.92 s (1.11 s after the input) | 9 | 0.8 MB | 2 | 4 / 60 | 717 ms | 772 | |

