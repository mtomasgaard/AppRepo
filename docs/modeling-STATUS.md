# Modelling engine - status (Phase A)

Branch `worktree-agent-a78057f3fc787770e`, last merged with `claude/admiring-gauss-mhtdnd`
(main) at the "raincloud endpoint" commit. Full suite after that merge: `241 passed in 53.72s`
(63 of them `tests/test_modeling_*.py`). Nothing is known to fail.

## Implemented and verified by tests

| Piece | File | Verified by |
|---|---|---|
| Simbox per zone / K range (cropped, dx/dy/dz, axis directions) | `logatlas/modeling/simbox.py` | `test_modeling_pipeline.py` (describe, rotated grid) |
| 3D variogram: spherical / exponential / gaussian, nugget, nested, azimuth, dip; practical ranges, sill 1 | `variogram.py` | `test_modeling_core.py` |
| FFT moving-average unconditional simulation, position-hashed noise, circulant padding | `gaussian.py` | variogram + histogram reproduction, noise whiteness, range continuity |
| Conditioning by dual simple kriging (unique neighbourhood, FFT convolution), SK / OK estimate, exact and Monte-Carlo kriging variance | `gaussian.py` | equality with the dense solution, E[sim] = kriging, Var = kriging variance |
| Moving-average (IDW) interpolator | `gaussian.py` | exactness, bounds, anisotropy |
| Sequential Gaussian simulation, reference (<= 150k cells) | `sgs.py` | agreement with the FFT method |
| Scale-up: 7 averaging methods + most-of, length / equal weights, min samples / coverage, facies bias, zone match; samples only via `Project.samples(curves, Filter)` | `scaleup.py` | `test_modeling_data.py`, filter / exclusion / zone-match tests |
| Cell declustering weights per layer | `scaleup.py` | lateral down-weighting tests |
| Transform sequence: truncation, log10, vertical trend (data / linear / user), lateral polynomial trend, normal score with target distribution (blocked / declustered / logs / normal / lognormal), back-transform | `transform.py` | `test_modeling_data.py` |
| Collocated co-simulation / co-kriging with a secondary property | `engine.py` | correlation and variance tests, Drogon / Volve |
| Per-facies modelling against a discrete property (overrides per code) | `engine.py` | synthetic + Drogon vs geogrid PHIT |
| Facies: truncated Gaussian, vertical proportion curves, ordered and hierarchical rules, Gibbs conditioning | `facies.py`, `engine.py` | `test_modeling_facies.py` |
| N/G: from facies codes, from a net flag log, from cutoffs | `engine.py` | chain test |
| Realisation sets: mean / std / P10 / P50 / P90, facies probabilities + mode, kept members, `meta.set`, coupled chains | `engine.py`, `properties.py` | realisation and chain tests |
| Preview = exact slice of the full run; caches per stage | `engine.py` | bit-identity test, timing tests |
| Defaults proposed from data, description of what can be modelled | `defaults.py` | describe / defaults tests |
| QC: conditioning, histograms, variograms (result, model, data), vertical profile, facies fractions | `qc.py` | pipeline tests |
| Results as grid properties via `GridModel.add_property` / `remove_property` / `export_property`; rename, remove, export of results and sets | `properties.py` | zone-by-zone, export round trip |
| 12 endpoints (`mutates=True` on the five that change the grid) | `logatlas/api/endpoints_modeling.py` | all tests go through `Api.invoke`; tried over `--stdio` |
| Wire types | `frontend/src/lib/api/types.modeling.ts` | compiles with `tsc --strict`; key sets asserted in `test_sgs_through_the_api_and_result_keys` |
| Methods note | `docs/modeling.md` | numbers in it come from the test and sample runs |

## Endpoints (final names)

`modeling_describe()`, `modeling_defaults(curve?, netCutoffs?, zone?, kRange?, filter?, kind?, scaleUp?, perFacies?)`,
`modeling_data(params)`, `modeling_preview(params, axis?, index?, realization?)`,
`modeling_run(params, name, realization?)`, `modeling_realizations(params, name, n?, keep?)`,
`modeling_net_to_gross(facies, netCodes, name?)`, `modeling_qc(property, interval?)`,
`modeling_properties()`, `modeling_rename(name, newName)`, `modeling_remove(name)`,
`modeling_export(names, directory, format?)`.

`params` (ModelingParams): `curve | netCutoffs`, `kind`, `zone | kRange`, `filter`, `scaleUp`,
`transform`, `variogram`, `algorithm` (grfs | kriging | movingAverage | sgs), `kriging`,
`movingAverage`, `sgs`, `secondary`, `perFacies`, `seed`, `truncation`, `proportions`.

## Design decisions

1. Work per zone in an index-space simbox; geographic azimuth through the mean I / J directions.
2. FFT moving average + conditioning by kriging in dual form with all data; the dual sum is an
   FFT convolution because blocked data sit on lattice nodes. No search neighbourhood.
3. Noise hashed from (seed, cell position): changing a range deforms the same picture.
4. One normal-score table, built from the chosen target distribution, used both ways: wells are
   exact for every choice.
5. Co-simulation as `Y1 = rho Y2 + sqrt(1 - rho^2) R`: exact, no variance inflation.
6. Facies by truncated Gaussian fields (not SIS: a per-cell loop is too slow in numpy).
7. Random streams include the variable name, interval and facies so that properties modelled
   with one seed are independent.
8. Preview computes the whole field and returns a slice: identical to the run.

## Still to do

* Phase B: the Modelling view (not started; proposal in the Phase A report).
* Nothing else is open in Phase A. An edge-case sweep of 40 parameter combinations on Drogon
  (model types, nested structures, dip, single-layer and cross-zone K ranges, one well, trends,
  every distribution and scale-up option, facies rules in all three zones) ran without a crash;
  it exposed one defect, since fixed and tested: ranges longer than the box lost 3 - 8 % of
  their variance to an invalid periodic covariance (the lattice is now two reaches long).

## Requests outside my files

* `pyproject.toml`: add `threadpoolctl` as an optional dependency (installed in the venv). The
  engine uses it, when present, to cap BLAS threads; without it dense solves can be 100 times
  slower on a busy machine.
* `logatlas/api/core.py`: a public `Api.generation` would replace my `getattr(api, "_generation", 0)`.
* No file under `logatlas/grid/` was changed.
