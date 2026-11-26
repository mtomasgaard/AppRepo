### L - GPU off (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)), 1480x940

Open project: 62.8 s; 600 wells, 30 zones, grid.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) | 31 ms | 0 | 0 KB | 0 | 0 / 30 | 17 ms | 65361 | 76.6 MB |
| overview.scroll | 459 ms | 0 | 0 KB | 0 | 0 / 41 | 33 ms | 29033 | |
| **map** (open) | 14.9 s | 9 | 10.1 MB | 0 | 7 / 460 | 1.63 s | 75742 | 96.9 MB |
| map.wellPicker: type 3 chars / toggle a well | 229 ms / 4.94 s | 6 | | | 0 | 17 ms | | |
| map.wellPicker | 135 ms | 0 | 0 KB | 0 | 0 / 23 | 33 ms | 8766 | |
| map.zone | 4.28 s | 6 | 2.4 MB | 0 | 5 / 115 | 867 ms | 3754 | |
| map.rule | 3.33 s | 7 | 3.2 MB | 0 | 5 / 19 | 1.13 s | 3798 | |
| map.wellToggle | 5.21 s | 6 | 8.3 MB | 0 | 4 / 64 | 1.32 s | 3955 | |
| map.curve | 5.79 s | 3 | 8.4 MB | 0 | 4 / 84 | 1.37 s | 4055 | |
| map.pan | 36.8 s | 0 | 0 KB | 0 | 46 / 121 | 967 ms | 3956 | |
| map.zoom | 5.48 s | 0 | 0 KB | 0 | 9 / 44 | 817 ms | 4005 | |
| map.hover | 23.1 s | 0 | 0 KB | 0 | 29 / 121 | 883 ms | 3956 | |
| map.lasso | 1.20 s | 0 | 0 KB | 0 | 1 / 43 | 733 ms | 3956 | |
| map.dockOpen | 897 ms | 2 | 0.2 MB | 0 | 1 / 19 | 800 ms | 4221 | |
| map.brush | 25.1 s | 60 | 11.2 MB | 58 | 32 / 70 | 1.18 s | 4251 | |
| **logs** (open) | 314 ms | 2 | 0.2 MB | 0 | 0 / 45 | 33 ms | 21893 | 246.6 MB |
| logs.switchWell | 352 ms (worst 365 ms) | 2 | 0.2 MB | 0 | 0 / 37 | 17 ms | 2874 | |
| logs.wellList | 619 ms | 0 | 0 KB | 0 | 0 / 164 | 17 ms | 2877 | |
| logs.search | 489 ms | 0 | 0 KB | 0 | 0 / 45 | 17 ms | 629 | |
| logs.pan | 813 ms | 0 | 0 KB | 0 | 0 / 65 | 17 ms | 2954 | |
| logs.zoom | 455 ms | 0 | 0 KB | 0 | 0 / 44 | 17 ms | 2954 | |
| logs.zone | 176 ms | 2 | 33 KB | 0 | 0 / 57 | 17 ms | 2958 | |
| logs.correlation | 242 ms | 8 | 1.0 MB | 0 | 0 / 29 | 33 ms | 439 | |
| **statistics** (open) | 2.37 s | 7 | 2.0 MB | 0 | 1 / 148 | 383 ms | 44148 | 262.9 MB |
| statistics.zone | 1.28 s | 8 | 1.9 MB | 0 | 1 / 67 | 417 ms | 14333 | |
| statistics.curve | 665 ms | 4 | 0.1 MB | 0 | 0 / 54 | 33 ms | 14318 | |
| statistics.rule | 1.01 s | 8 | 1.9 MB | 0 | 1 / 65 | 150 ms | 14203 | |
| statistics.wellToggle | 1.69 s | 8 | 2.0 MB | 0 | 1 / 110 | 150 ms | 14303 | |
| statistics.scroll | 562 ms | 0 | 0 KB | 0 | 0 / 51 | 17 ms | 14299 | |
| **spatial** (open) | 5.83 s | 4 | 0.4 MB | 0 | 0 / 373 | 33 ms | 132554 | 393.6 MB |
| spatial.zone | 1.59 s | 5 | 0.4 MB | 0 | 0 / 111 | 33 ms | 1607 | |
| spatial.curve | 6.86 s | 4 | 0.5 MB | 0 | 2 / 420 | 83 ms | 1723 | |
| **view3d** (open) | 7.50 s | 5 | 49.6 MB | 0 | 7 / 304 | 783 ms | 4245 | 366.1 MB |
| view3d.rotate | 23.8 s | 0 | 0 KB | 0 | 181 / 183 | 200 ms | 526 | |
| view3d.zoom | 3.92 s | 0 | 0 KB | 0 | 28 / 28 | 200 ms | 546 | |
| view3d.zone | 1.95 s | 2 | 11.9 MB | 0 | 9 / 9 | 683 ms | 546 | |
| view3d.dockOpen | 1.15 s | 2 | 0.2 MB | 0 | 7 / 7 | 233 ms | 767 | |
| view3d.brush | 4.94 s | 11 | 1.5 MB | 6 | 4 / 134 | 1.12 s | 771 | |
| **gridqc** (open) | 76.5 s | 13 | 14.8 MB | 0 | 4 / 4547 | 750 ms | 29106 | 296.8 MB |
| gridqc.zone | 32.6 s | 12 | 3.4 MB | 0 | 3 / 1931 | 383 ms | 11215 | |
| gridqc.scroll | 564 ms | 0 | 0 KB | 0 | 0 / 49 | 33 ms | 16108 | |
| **modeling** (open) | 264.5 s | 8 | 3.4 MB | 0 | 5 / 15116 | 12.1 s | 31582 | 141.4 MB |
| **simready** (open) | 20.3 s | 9 | 20 KB | 0 | 0 / 1250 | 17 ms | 6563 | 143 MB |

JS heap over 20 view switches (overview, map, logs, statistics, spatial, view3d; after GC): 15.7 -> 30.5 MB; DOM nodes 5067 -> 14251.
