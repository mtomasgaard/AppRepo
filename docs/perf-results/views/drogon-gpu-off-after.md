### drogon - GPU off (ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver), software), 1480x940 @1x, chromium 158.0.8127.36

Machine: Linux 6.18.44-fc-v880 (linux x64), 4 cores, 16.9 GB; commit c788f28 + local changes; bundle 2.09 MB. ✓ / ✗: the scenario's budget (JSON `scenarios`).

Open project: 465 ms; 9 wells, 0.01 M samples, 3 zones.

| view / interaction | settled | calls | received | superseded | frames > 50 ms | worst frame | DOM nodes | JS heap |
|---|---|---|---|---|---|---|---|---|
| **overview** (open) ✗ | 1.27 s | 3 | 52 KB | 0 | 0 / 105 | 17 ms | 1991 | 7.5 MB |
| overview.scroll ✓ | 397 ms (31 ms after the input) | 0 | 0 KB | 0 | 0 / 40 | 17 ms | 574 | |
| **map** (open) ✓ | 347 ms | 9 | 0.2 MB | 0 | 1 / 42 | 67 ms | 4200 | 13.5 MB |
| map.wellPicker: type 3 chars / toggle a well | 206 ms / 371 ms | 6 | | | 0 | 17 ms | | |
| map.wellPicker ✓ | 85 ms | 0 | 0 KB | 0 | 0 / 21 | 17 ms | 711 | |
| map.zone ✓ | 231 ms | 3 | 0.1 MB | 0 | 0 / 29 | 33 ms | 630 | |
| map.rule ✗ | 314 ms | 7 | 0.1 MB | 0 | 0 / 31 | 50 ms | 637 | |
| map.wellToggle ✓ | 297 ms | 6 | 0.2 MB | 0 | 0 / 32 | 33 ms | 622 | |
| map.curve ✓ | 279 ms | 3 | 0.2 MB | 0 | 0 / 30 | 33 ms | 620 | |
| map.pan ✓ | 797 ms (24 ms after the input) | 0 | 0 KB | 0 | 0 / 63 | 17 ms | 642 | |
| map.zoom ✓ | 439 ms (17 ms after the input) | 0 | 0 KB | 0 | 0 / 43 | 17 ms | 642 | |
| map.hover ✓ | 701 ms (11 ms after the input) | 0 | 0 KB | 0 | 0 / 119 | 17 ms | 629 | |
| map.lasso ✓ | 475 ms (38 ms after the input) | 1 | 2 KB | 0 | 0 / 44 | 17 ms | 657 | |
| map.dockOpen ✓ | 131 ms | 2 | 0.2 MB | 0 | 1 / 21 | 67 ms | 851 | |
| map.brush ✓ | 687 ms (73 ms after the input) | 10 | 38 KB | 0 | 0 / 58 | 17 ms | 866 | |
| **logs** (open) ✓ | 63 ms | 1 | 67 KB | 0 | 0 / 33 | 17 ms | 5553 | 20.5 MB |
| logs.switchWell ✓ | 155 ms (worst 166 ms) | 1 | 67 KB | 0 | 0 / 25 | 17 ms | 428 | |
| logs.wellList ✓ | 442 ms (27 ms after the input) | 0 | 0 KB | 0 | 0 / 42 | 17 ms | 428 | |
| logs.search ✓ | 473 ms (22 ms after the input) | 0 | 0 KB | 0 | 0 / 45 | 17 ms | 400 | |
| logs.pan ✓ | 786 ms (24 ms after the input) | 0 | 0 KB | 0 | 0 / 64 | 17 ms | 471 | |
| logs.zoom ✓ | 466 ms (17 ms after the input) | 0 | 0 KB | 0 | 0 / 44 | 17 ms | 471 | |
| logs.zone ✓ | 142 ms | 1 | 0 KB | 0 | 0 / 51 | 17 ms | 433 | |
| logs.correlation ✓ | 212 ms | 8 | 0.3 MB | 0 | 0 / 29 | 17 ms | 273 | |
| **statistics** (open) ✓ | 148 ms | 7 | 0.4 MB | 0 | 0 / 37 | 17 ms | 6365 | 20.2 MB |
| statistics.zone ✓ | 247 ms | 8 | 0.3 MB | 0 | 0 / 30 | 33 ms | 962 | |
| statistics.curve ✓ | 212 ms | 4 | 59 KB | 0 | 0 / 28 | 17 ms | 1228 | |
| statistics.rule ✓ | 231 ms | 8 | 0.2 MB | 0 | 0 / 30 | 17 ms | 1239 | |
| statistics.wellToggle ✓ | 298 ms | 8 | 0.3 MB | 0 | 0 / 35 | 17 ms | 1307 | |
| statistics.scroll ✓ | 555 ms (31 ms after the input) | 0 | 0 KB | 0 | 0 / 49 | 17 ms | 1344 | |
| **spatial** (open) ✓ | 565 ms | 4 | 64 KB | 0 | 0 / 62 | 17 ms | 8755 | 27.7 MB |
| spatial.zone ✗ | 798 ms | 5 | 64 KB | 0 | 0 / 63 | 17 ms | 796 | |
| spatial.curve ✗ | 1.03 s | 4 | 62 KB | 0 | 0 / 78 | 17 ms | 797 | |
| **view3d** (open) ✗ | 1.03 s | 5 | 9.5 MB | 0 | 2 / 26 | 550 ms | 3734 | 43.3 MB |
| view3d.rotate ✓ | 5.60 s (42 ms after the input) | 0 | 0 KB | 0 | 2 / 195 | 50 ms | 346 | |
| view3d.zoom ✓ | 948 ms (44 ms after the input) | 0 | 0 KB | 0 | 2 / 41 | 50 ms | 346 | |
| view3d.zone ✗ | 787 ms (580 ms after the input) | 2 | 3.9 MB | 0 | 2 / 13 | 283 ms | 359 | |
| view3d.dockOpen ✓ | 715 ms | 3 | 9.3 MB | 0 | 2 / 28 | 417 ms | 591 | |
| view3d.brush ✗ | 1.64 s (186 ms after the input) | 18 | 69 KB | 0 | 10 / 60 | 117 ms | 605 | |
| **gridqc** (open) ✓ | 848 ms | 13 | 0.9 MB | 0 | 0 / 77 | 50 ms | 9445 | 84.7 MB |
| gridqc.zone ✗ | 418 ms | 4 | 15 KB | 0 | 0 / 40 | 17 ms | 835 | |
| gridqc.scroll ✓ | 539 ms (31 ms after the input) | 10 | 42 KB | 0 | 0 / 48 | 17 ms | 1257 | |
| **modeling** (open) ✗ | 1.47 s | 8 | 0.9 MB | 0 | 1 / 110 | 67 ms | 5696 | 76 MB |
| **simready** (open) ✗ | 1.86 s | 9 | 0.5 MB | 0 | 0 / 140 | 17 ms | 7537 | 78 MB |

