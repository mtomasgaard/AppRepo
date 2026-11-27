---
name: data-qc-sweep
description: Sweep the open project for data problems (missing curves, unphysical values, wells without location, laterals dominating averages, thickness outliers) and say what to look at first.
---
# Data QC sweep

## When to use
The user asks "is my data OK", "QC the data", "what should I check", or opens a new project.

## Tools, in order
1. `app_state` - wells and path types, curves, zones, exclusions, load warnings count, data under the filter.
2. `data_summary` (no curves argument) - per curve n / min / max / percentiles under the user's filter.
3. `api_call` `well_geometry_summary` - laterals and position uncertainty per well.
4. `zone_table` with the main porosity curve - zone thickness per well (outliers, incomplete zones).
5. `show_chart` box of the porosity curve by zone, if a porosity curve exists.

## What to check
- curves logged in few wells (nWells much below the well count);
- values outside physical ranges: porosity < 0 or > 0.45, Sw outside 0 - 1, VSH outside 0 - 1,
  negative permeability, GR above 300 API;
- `highAngleShare` above 0.5 or `heaviestWell` share above 0.5: one lateral dominates pooled
  statistics - suggest weighting 'tvd' or a maximum inclination (a view action, undoable);
- zones that are incomplete (complete = false) or much thinner / thicker than in other wells;
- load warnings (the Overview lists them with fixes).

## How to present
A short list, most important first, each with the number that shows it (with units and sample
counts) and the view where the user sees it. One chart. Say which filter was in force. Offer the
fix as an action the user approves (e.g. a manual exclusion) rather than doing it.
