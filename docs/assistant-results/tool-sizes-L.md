# Assistant read tools on Synthetic mature field (L)

600 wells, 11,968,614 samples, 30 zones, 26 curves; opened in 2.0 s. Caps: resultBytes 12000, tableRows 40. Logs only (no grid).

First = right after opening the project, nothing warm (in the app the views have usually computed part of it already). Again = the same call a second time. Cut = what the model did not get: rows (shown of total) and / or bytes.

| Tool | Arguments | Status | Seconds first | Seconds again | Bytes to the model | Cut |
|---|---|---|---|---|---|---|
| app_state | `{}` | ok | 29.46 | 0.67 | 4,285 | rows: 40 of 600 |
| data_summary | `{}` | ok | 12.38 | 0.32 | 3,375 | no |
| data_summary | `{"zones": ["Alder"]}` | ok | 0.5 | 0.37 | 3,269 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "zone"}` | ok | 1.46 | 0.32 | 4,462 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "well"}` | ok | 1.31 | 0.41 | 5,793 | rows: 40 of 504 |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "well", "sortBy": "mean", "top": 10}` | ok | 0.37 | 0.3 | 1,736 | no |
| zone_table | `{"curves": ["PHIT"]}` | ok | 8.25 | 0.48 | 4,826 | rows: 40 of 15230 |
| well_info | `{"well": "NX7-1"}` | ok | 0.39 | 0.32 | 7,805 | no |
| compare | `{"curve": "PHIT", "by": "zone", "items": ["Alder", "Birch"]}` | ok | 0.1 | 0.0 | 402 | no |
| compare | `{"curve": "PHIT", "by": "well", "items": ["NX7-1", "NX7-10", "NX7-11",` | ok | 0.05 | 0.0 | 570 | no |
| variogram_summary | `{"curve": "PHIT", "zone": "Alder", "direction": "vertical"}` | ok | 0.45 | 0.0 | 2,165 | no |
| variogram_summary | `{"curve": "PHIT", "zone": "Alder", "direction": "horizontal"}` | ok | 1.7 | 0.0 | 1,736 | no |
| api_call | `{"method": "well_spacing", "params": {"zone": "Alder"}}` | ok | 0.31 | 0.0 | 3,390 | rows: 40 of 565 |
| api_call | `{"method": "trajectories", "params": {}}` | ok | 2.34 | 0.02 | 8,091 | rows: 10 of 600 |
| api_call | `{"method": "well_logs", "params": {"well": "NX7-1", "curves": ["PHIT"]` | ok | 0.01 | 0.0 | 6,160 | no |
| show_chart | `{"spec": {"kind": "box", "curve": "PHIT", "groupBy": "zone"}}` | ok | 1.24 | 0.0 | 2,797 | no |
| show_chart | `{"spec": {"kind": "bar", "curve": "PHIT", "groupBy": "well"}}` | ok | 1.06 | 0.01 | 939 | rows: 40 of 503 |
| show_chart | `{"spec": {"kind": "map", "curve": "PHIT"}}` | ok | 0.39 | 0.4 | 297 | no |

Sum of the results: 62,098 bytes (about 15,524 tokens at 4 bytes per token).
Peak memory of the process: 6.4 GB.
