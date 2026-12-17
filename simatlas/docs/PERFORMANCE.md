# SimAtlas performance

Measured with `python scripts/bench.py --tiers S,M,L --steps 24 --md docs/PERFORMANCE.md`
in a Linux cloud container. **cold** = first call (memory-mapped reads,
derived arrays); **warm** = the engine's response cache cleared, the store's own caches kept (what a
view pays when it comes back to a state). MB = encoded response size sent over the JS bridge.

- **S**: 60x80x20, 67,940 active cells, 24 wells, 40 steps, 3 runs
- **M**: 150x200x40, 877,224 active cells, 119 wells, 120 steps, 2 runs
- **L**: 220x280x50, 2,236,230 active cells, 399 wells, 24 steps, 1 runs

| Call | S cold | S warm | S MB | M cold | M warm | M MB | L cold | L warm | L MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| map_geometry | 0.7 | 0.6 | 0.05 | 3.2 | 2.6 | 0.32 | 5.4 | 5.0 | 0.66 |
| map_values SOIL all layers | 2.6 | 1.8 | 0.03 | 21.2 | 16.3 | 0.16 | 52.0 | 41.0 | 0.33 |
| map_values PRESSURE layer | 0.8 | 0.4 | 0.03 | 1.8 | 1.3 | 0.16 | 2.9 | 2.5 | 0.33 |
| map_range | 8.4 | 8.0 | 0.00 | 83.0 | 78.8 | 0.00 | 208.7 | 201.5 | 0.00 |
| wells | 0.7 | 0.7 | 0.02 | 4.3 | 3.9 | 0.14 | 15.0 | 13.8 | 0.41 |
| section_geometry row | 3.2 | 2.4 | 0.03 | 29.3 | 24.2 | 0.14 | 142.6 | 127.4 | 0.25 |
| section_values row | 0.7 | 0.3 | 0.01 | 1.0 | 0.5 | 0.03 | 1.3 | 0.7 | 0.06 |
| section_geometry wells | 16.1 | 1.4 | 0.04 | 30.8 | 5.9 | 0.16 | 53.8 | 15.7 | 0.37 |
| grid3d_geometry shell | 28.7 | 7.6 | 0.72 | 194.2 | 47.8 | 4.20 | 425.0 | 92.7 | 8.21 |
| grid3d_values step | 1.7 | 1.3 | 0.10 | 6.5 | 6.8 | 0.58 | 13.4 | 12.1 | 1.13 |
| grid3d_geometry threshold | 22.7 | 7.0 | 0.67 | 166.2 | 49.9 | 4.18 | 364.0 | 91.8 | 8.53 |
| series 6 field vectors | 2.1 | 0.7 | 0.03 | 4.1 | 1.1 | 0.02 | 6.7 | 1.4 | 0.00 |
| hm_misfit | 3.7 | 2.7 | 0.00 | 17.1 | 14.3 | 0.01 | 47.0 | 35.6 | 0.02 |
| run_kpis | 10.3 | 8.5 | 0.00 | 32.9 | 29.5 | 0.00 | 37.1 | 37.3 | 0.00 |
| region_inplace ZONE (cells) | 26.5 | 26.5 | 0.00 | 409.0 | 368.5 | 0.00 | 667.5 | 624.0 | 0.00 |
| dca field | 2.8 | 2.5 | 0.00 | 3.6 | 3.1 | 0.00 | 4.3 | 3.8 | 0.00 |
| crm_fit | 143.6 | 0.2 | 0.00 | 505.2 | 0.4 | 0.02 | 1425.7 | 1.7 | 0.18 |

Per-step calls (map, section and 3D values) are what playing through time costs; the map also
prefetches the next step while playing. Large tiers are built with fewer report steps (`--steps`):
per-step costs do not depend on the number of steps.

Frontend: the 3D CPU renderer draws about 108 k faces in ~25 ms (M) and 14 k in ~10 ms (Reek) per
frame, at half resolution while dragging. 3D geometry is sent as 16-bit quantised corners.

Heavier calls: `region_inplace` for a cell-based region property (pore volume x saturation at up to
48 steps) and `crm_fit` (once per run, cached).
