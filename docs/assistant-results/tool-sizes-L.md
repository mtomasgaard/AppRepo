# Assistant read tools on Synthetic mature field (L)

600 wells, 11,968,614 samples, 30 zones, 26 curves; opened in 12.3 s. Caps: resultBytes 12000, tableRows 40. Logs only (no grid).

| Tool | Arguments | Status | Seconds | Bytes to the model | Cut |
|---|---|---|---|---|---|
| app_state | `{}` | ok | 52.73 | 4,285 | no |
| data_summary | `{}` | ok | 13.28 | 3,375 | no |
| data_summary | `{"zones": ["Alder"]}` | ok | 0.48 | 3,269 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "zone"}` | ok | 1.57 | 4,401 | no |
| curve_statistics | `{"curves": ["PHIT"], "groupBy": "well"}` | ok | 1.45 | 5,730 | no |
| zone_table | `{"curves": ["PHIT"]}` | ok | 7.95 | 4,826 | no |
| well_info | `{"well": "NX7-1"}` | ok | 0.48 | 7,805 | no |
| compare | `{"curve": "PHIT", "by": "zone", "items": ["Alder", "Birch"]}` | ok | 0.1 | 402 | no |
| compare | `{"curve": "PHIT", "by": "well", "items": ["NX7-1", "NX7-10", "NX7-11",` | ok | 0.05 | 570 | no |
| variogram_summary | `{"curve": "PHIT", "zone": "Alder", "direction": "vertical"}` | ok | 0.39 | 2,165 | no |
| variogram_summary | `{"curve": "PHIT", "zone": "Alder", "direction": "horizontal"}` | ok | 1.49 | 1,736 | no |
| api_call | `{"method": "well_spacing", "params": {"zone": "Alder"}}` | ok | 0.26 | 3,390 | no |
| api_call | `{"method": "trajectories", "params": {}}` | ok | 2.12 | 8,091 | yes |
| api_call | `{"method": "well_logs", "params": {"well": "NX7-1", "curves": ["PHIT"]` | ok | 0.01 | 6,160 | no |
| show_chart | `{"spec": {"kind": "box", "curve": "PHIT", "groupBy": "zone"}}` | ok | 1.12 | 2,797 | no |
| show_chart | `{"spec": {"kind": "bar", "curve": "PHIT", "groupBy": "well"}}` | ok | 1.01 | 939 | no |
| show_chart | `{"spec": {"kind": "map", "curve": "PHIT"}}` | ok | 0.32 | 297 | no |

Sum of the results: 60,238 bytes (about 15,059 tokens at 4 bytes per token).
Peak memory of the process: 6.4 GB.
