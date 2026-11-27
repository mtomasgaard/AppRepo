---
name: spatial-analysis
description: Spatial continuity and trends of a property in a zone - vertical and horizontal variograms, anisotropy, lateral and vertical trends, declustering, well spacing - ahead of modelling.
---
# Spatial analysis

## When to use
"What variogram range should I use", "is there a trend", "does declustering matter",
"how far apart are the wells".

## Tools, in order
1. `variogram_summary` direction 'vertical' for the curve and zone (vertical range, nugget).
2. `variogram_summary` direction 'horizontal' for the same zone (major range; few wells make it
   weak - check the pair counts).
3. `api_call` `well_spacing` with the zone - nearest-neighbour distances: a horizontal range
   below the typical well spacing cannot be resolved by the data.
4. `api_call` `declustering` with curve and zone - naive vs declustered mean.
5. `api_call` `lateral_trend` (variable 'mean', zone, curve) - trend surface and Moran's I.
6. Optionally `navigate` to 'spatial' and `view_state` so the user sees the same thing.

## What to check
- pair counts per lag (fewer than ~30 pairs: unreliable);
- horizontal range vs well spacing; vertical range vs layer thickness of the grid;
- declustered mean vs naive mean: a difference above a few percent means clustered wells sit in
  better (or worse) rock;
- trend significance (Moran's I of residuals).

## How to present
One table of the fitted numbers (ranges in metres, nugget as a fraction of the sill), one line per
check, and a recommendation for the modelling parameters marked as a suggestion. Say the zone and
the filter.
