---
name: compare-wells-zones
description: Compare a log property between zones or between wells (statistics side by side, differences, a chart) under the user's filter.
---
# Compare wells or zones

## When to use
"Is Valysar better than Volon", "compare porosity in these wells", "which well is the outlier".

## Tools, in order
1. `app_state` if the curve or names are unclear (exact zone / well / curve names).
2. `compare` with `curve`, `by` ('zone' or 'well') and `items` (the names; all when omitted).
3. `show_chart` kind 'box' with the same curve and groupBy - the distributions, not only means.
4. Optionally `curve_statistics` with groupBy 'FACIES' (or another discrete curve) when the
   difference may come from facies proportions rather than rock quality.

## What to check
- sample counts: a mean of 30 samples against one of 3,000 is weak; say so;
- the weighting and whether a lateral dominates one group (data_summary's heaviestWell);
- whether the difference is larger than the spread (p10 - p90).

## How to present
The chart first, then two or three lines: the difference in means with units, the counts, and
what it means geologically if it is clear. State the filter.
