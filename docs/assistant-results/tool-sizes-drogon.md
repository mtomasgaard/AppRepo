# Assistant read tools on Drogon (synthetic)

9 wells, 14,164 samples, 3 zones, 14 curves; opened in 0.9 s. Caps: resultBytes 12000, tableRows 40. Logs only (no grid).

First = right after opening the project, nothing warm (in the app the views have usually computed part of it already). Again = the same call a second time. Cut = what the model did not get: rows (shown of total) and / or bytes.

| Tool | Arguments | Status | Seconds first | Seconds again | Bytes to the model | Cut |
|---|---|---|---|---|---|---|
| app_state | `{}` | ok | 0.03 | 0.0 | 1,914 | no |
| data_summary | `{}` | ok | 0.01 | 0.0 | 1,644 | no |
| data_summary | `{"zones": ["Valysar"]}` | ok | 0.01 | 0.0 | 1,609 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "zone"}` | ok | 0.0 | 0.0 | 720 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "well"}` | ok | 0.01 | 0.0 | 1,509 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "well", "sortBy": "mean", "top": 10}` | ok | 0.01 | 0.0 | 1,519 | no |
| zone_table | `{"curves": ["PHIT"]}` | ok | 0.03 | 0.0 | 3,271 | no |
| well_info | `{"well": "55_33-1"}` | ok | 0.02 | 0.0 | 1,177 | no |
| compare | `{"curve": "PHIT", "by": "zone", "items": ["Valysar", "Therys"]}` | ok | 0.0 | 0.0 | 394 | no |
| compare | `{"curve": "PHIT", "by": "well", "items": ["55_33-1", "55_33-2", "55_33` | ok | 0.0 | 0.0 | 879 | no |
| variogram_summary | `{"curve": "PHIT", "zone": "Valysar", "direction": "vertical"}` | ok | 0.06 | 0.0 | 2,401 | no |
| variogram_summary | `{"curve": "PHIT", "zone": "Valysar", "direction": "horizontal"}` | ok | 0.06 | 0.0 | 1,723 | no |
| api_call | `{"method": "well_spacing", "params": {"zone": "Valysar"}}` | ok | 0.02 | 0.0 | 1,151 | no |
| api_call | `{"method": "trajectories", "params": {}}` | ok | 0.01 | 0.0 | 7,111 | no |
| api_call | `{"method": "well_logs", "params": {"well": "55_33-1", "curves": ["PHIT` | ok | 0.0 | 0.0 | 1,581 | no |
| show_chart | `{"spec": {"kind": "box", "curve": "PHIT", "groupBy": "zone"}}` | ok | 0.0 | 0.0 | 544 | no |
| show_chart | `{"spec": {"kind": "bar", "curve": "PHIT", "groupBy": "well"}}` | ok | 0.0 | 0.0 | 517 | no |
| show_chart | `{"spec": {"kind": "map", "curve": "PHIT"}}` | ok | 0.0 | 0.0 | 291 | no |

Sum of the results: 29,955 bytes (about 7,488 tokens at 4 bytes per token).
Peak memory of the process: 0.2 GB.
