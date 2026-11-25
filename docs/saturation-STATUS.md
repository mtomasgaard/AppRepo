# Saturation-height / volumetrics / simulation-readiness backend - status

Work-in-progress note for the lead (Phase A). Branch: `worktree-agent-a18a98902bbb7deba`.
The methods notes for the user (`docs/saturation.md`, `docs/simulation-ready.md`) are not written yet;
until they are, the module docstrings carry the theory and conventions.

## Implemented (code committed)

| Area | Module | State |
|---|---|---|
| Units, Pc from buoyancy, Leverett J constants | `logatlas/saturation/physics.py` | done, tested |
| Contacts, fluids, regions (all / zone / grid property / per-well) | `logatlas/saturation/contacts.py` | done, tested |
| Function family + fitting | `logatlas/saturation/functions.py` | done, tested |
| Saturation model (rock typing, per-rock-type parameters) | `logatlas/saturation/model.py` | done, tested |
| Log-based analysis, filter effect, per-well profile, FWL scan | `logatlas/saturation/analysis.py` | done, tested |
| Grid application (cell-centre / cell-average), sections | `logatlas/saturation/gridapply.py` | done, tested |
| Log vs function vs model Sw in blocked cells | `logatlas/saturation/gridwells.py` | done, tested on a box grid |
| Persistence (sidecar) + sample suggestions | `logatlas/saturation/store.py` | done, tested |
| Bulk volumes, fraction above contact | `logatlas/simready/geometry.py` | done, tested (incl. vs xtgeo) |
| Property calculator | `logatlas/simready/derive.py` | done, run by hand on both samples, **no tests yet** |
| Volumetrics (+ realisations) | `logatlas/simready/volumetrics.py` | done, tested |
| Readiness checklist | `logatlas/simready/checks.py` | done, run by hand on both samples, **no tests yet** |
| Export (GRDECL + ROFF + index) | `logatlas/simready/export.py` | done, run by hand on both samples, **no tests yet** |
| Endpoints | `logatlas/api/endpoints_saturation.py`, `endpoints_simready.py` | done |

Functions implemented: `leverett_j` (Sw* = a J^b), `brooks_corey` (same power law in Pc; the "lambda"
function is the same curve), `sw_height` (power law in h), `cuddy` (FOIL: BVW = a h^b),
`skelt_harrison`, `thomeer`. Regressions: non-linear least squares on Sw with soft-L1 loss (default),
log-log Sw-on-x, x-on-Sw, RMA; Swirr fixed or fitted; optional fit to bin medians.

## Verified so far

Test files and what they prove (all passing at the time of writing: 69 tests in
`tests/test_saturation_physics.py`, `test_saturation_contacts.py`, `test_saturation_fit.py`,
`test_saturation_grid.py`, `test_simready_volumes.py`; shared synthetic truth in `tests/helpers_saturation.py`):

* J constant: 3.141534 (bar, mD, mN/m) and 0.216601 (psi) from first principles; their inverses equal the
  Eclipse `JFUNC` constants 0.318316 / 4.61678 / 0.314153; the textbook 0.21645 is a 0.07 % rounding.
* Gas-oil-water column: Pc continuous at the GOC, water-gas gradient above it; Eclipse-style option.
* Parameter recovery on synthetic wells: exact without noise for all four regressions; within noise at
  0.03 s.u.; per-facies fits; robust loss; alternative functions (Cuddy, Skelt-Harrison, Thomeer,
  Brooks-Corey) recover their parameters.
* Geometry filter: a lateral reading 0.12 s.u. too wet is removed by `INCL <= 60` and its bias is reported.
* FWL scan recovers the contact (and a well in a block with a different contact).
* Grid: cell-centre value exact; cell average equals the analytic integral (2e-5 away from contacts,
  about 1e-3 in the cell holding the FWL); OWC clamp; gas cap; dipping cell; regions; rock types;
  hydrocarbon volume independent of cell thickness with cell averaging (centre rule > 5 % off for 20 m cells).
* Volumes: hexahedron closed forms; totals equal xtgeo `get_bulk_volume(precision=4)` to 1e-6 on Drogon
  and Volve; contact cutting cells (partial / centre); gas cap split; regions; polygon; realisations.

Numbers from running the chain by hand on the samples (not yet asserted in tests):

* Drogon, fit per facies and fluid leg from the wells: Sw RMSE 0.0007 - 0.0016, hydrocarbon pore
  thickness ratio 1.000. FWL scan per well: 1676 - 1678 m (model input 1677 m).
* Drogon blocked cells (434): function vs log Sw (both upscaled pore-volume weighted) RMSE 0.0008;
  model Sw (grid PHIT, grid FACIES, permeability derived by a per-facies poro-perm transform) vs log
  RMSE 0.25, bias +0.03, hydrocarbon ratio 0.95 - this is the property model, not the function: grid
  facies agree with the blocked logs in 92 % of the cells and the shipped geogrid has no permeability.
* Timings on Drogon (92 x 146 x 67): layer or section preview 0.01 - 0.02 s; full grid Sw 0.7 s
  (cell average), 0.35 s (centre); volumetrics 1.5 s first call (bulk volumes), 0.2 - 0.5 s after;
  checklist 0.5 s; export 12 s with geometry in both formats (xtgeo's GRDECL geometry is 132 MB).

## Still to do

1. Tests for `derive.py`, `checks.py`, `export.py` (round trip through xtgeo; opm deck parse, skipped
   when `opm` is absent), a Drogon recovery test with asserted numbers, timing assertions.
2. `frontend/src/lib/api/types.saturation.ts`, `types.simready.ts`.
3. `docs/saturation.md`, `docs/simulation-ready.md`.
4. Re-check the Drogon / Volve hand runs after the latest change to the cell integration.
5. Not started and probably out of scope for Phase A: fitting from core Pc tables (the lab-to-reservoir
   conversion exists in `physics.py`), fine-to-coarse upscaling.

## Known failing tests

None in my files. Other agents' tests were not run.

## Design decisions so far

* Heights and Pc are always measured from the **FWL**; an optional OWC forces Sw = 1 below it and is
  the depth volumes "above contact" are counted from. A GOC switches buoyancy to the water-gas contrast
  and the tension to gas-water (`gasCapSw = "gasWater"`, default); `"oilWater"` reproduces the Eclipse
  EQUIL convention (oil gradient through the gas cap).
* J is the true dimensionless Leverett J with the exact metric constant, so exported J tables mean the
  same thing under `JFUNC`. The RMS-style "simplified J" coefficients (`h sqrt(k/phi)`) and the
  `J = a Sw^b` spelling are reported alongside as conversions.
* Default fit is non-linear least squares on Sw (what volumes depend on), not log-log; log-log
  regressions are selectable and their direction is explicit.
* One model object is evaluated on logs and on cells, so nothing is re-interpreted between the two.
* Grid Sw is a cell average by default (integration along vertical lines sampled across the cell,
  split exactly at FWL / OWC / GOC); volumetrics recognises such a property and does not apply the
  above-contact fraction to it twice (`swKind`).
* Blocked Sw for QC is pore-volume weighted; three values per cell (log, function on log samples,
  function on grid properties) separate function misfit from property-model misfit.
* Analysis endpoints are pure and accept `contacts` / `model` overrides (interactive loop without
  saving); only `sat_set_contacts`, `sat_set_model`, `sat_grid_apply`, `simready_derive` change state.
* The set-up is persisted in `logatlas.saturation.json` beside `logatlas.edits.json`.
* The property calculator is a fixed list of recipes, no expression evaluation.

## Contacts chosen for the samples (suggestions, user-editable; reasoning is returned by `sat_setup`)

* **Drogon**: FWL 1677 m TVDSS (central segments); region "North Horst" FWL 1660 m, GOC 1640 m, tied
  to well 55_33-2. Densities 970 / 680 / 267 kg/m3, Bo 1.434 (1.628 North Horst), Bg 0.0043, Rs 140.8
  (195.9), Rv 0.000153. Source: Equinor's Drogon model inputs, `equinor/fmu-drogon`
  `fmuconfig/input/global_master_config.yml`; confirmed by inverting the Sw logs (1676 - 1678 m in every
  oil well; 55_33-2 lies wholly in the gas cap). The shipped geogrid has no segment property, so on the
  grid the central contact applies everywhere until the user makes a region property.
* **Volve**: FWL 3200 m TVDSS, the WOC (Pc = 0) of the main-structure equilibration regions in
  Equinor's public Eclipse deck (`dabiged/Volve2OPM`, `VOLVE_2020.DATA`, EQUIL). The logs agree only
  loosely (15/9-F-11 B: oil to about 3170 m, scan minimum about 3155 m, quick-look Sw, approximated
  well path). Densities and Bo are generic North Sea values, flagged as such.

## Endpoints (final names unless the lead objects)

Saturation: `sat_setup`, `sat_set_contacts` (mutates), `sat_set_model` (mutates), `sat_fit`,
`sat_well_profile`, `sat_fwl_scan`, `sat_grid_preview`, `sat_grid_apply` (mutates), `sat_grid_wells`.

Hand-over: `simready_defaults`, `simready_derive` (mutates), `simready_poroperm_fit`,
`simready_volumetrics`, `simready_check`, `simready_export`.

## Requests outside my files (so far)

* `.gitignore`: add `data/*/logatlas.saturation.json` beside the existing `data/*/logatlas.edits.json`.
* `opm` (opm-common Python bindings) could not be installed: the install into the shared venv was
  refused by the session's permission layer. The deck-parse test will skip until someone installs it.
* `tests/helpers_saturation.py` is a new helper module (same convention as `helpers_stats.py`).
