# Review: saturation height, volumetrics and simulation hand-over

Reviewer: independent (petrophysics / reservoir engineering). Scope: `logatlas/saturation/*`,
`logatlas/simready/*`, `logatlas/api/endpoints_saturation.py`, `endpoints_simready.py`, the wire types
(`types.saturation.ts`, `types.simready.ts`), `docs/saturation-STATUS.md`, the tests, and (secondary) the
Volve quick-look petrophysics in `scripts/prepare_samples.py` / `data/volve/NOTICE.md`.

Check scripts (all independent of the code under review unless stated):
`/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad/review_saturation/`
(`c1_physics_grid.py` ... `c11_box_opm.py`). The samples were copied there before any endpoint that
writes a sidecar was called; nothing in the repository was changed apart from this report.
Simulator behaviour was checked against the OPM source, not by running Flow. Installing OPM was refused
in this session, and the repository's OPM deck-parse test is skipped. The OPM files read were
`opm-common/.../EclEpsScalingPoints.cpp` (JFUNC), `EclMaterialLawManager.cpp::applySwatinit`,
`opm-simulators/.../equil/InitStateEquil_impl.hpp` (equilibration with SWATINIT) and the keyword
definitions `EQUIL` and `JFUNC` in `opm-common/opm/input/eclipse/share/keywords/000_Eclipse100/`, all from the master branch.

## Verdict

The physics core is sound and standard: unit constants, buoyancy Pc, the Leverett J definition, the
function family, the default non-linear fit, the cell-average integration, corner-point bulk volumes and
the volumetric definitions. I verified each of these independently. The volumetrics avoid counting the
above-contact fraction twice, provided the Sw property still carries its provenance.

The weak part is the hand-over to the simulator. The tool's volumes are not what Eclipse or OPM will
initialise from the exported `SWATINIT`:
- In cells cut by the FWL whose centre lies below it, the simulator ignores SWATINIT. Drogon loses 0.66 % of HCPV; a 10 m-layer box loses 1.7 %.
- The readiness checklist passes these cells, and its advice ("use a cell average") is what causes the loss.
- The EQUIL records are not paste-ready.

The default gas-cap option produces a non-physical upward jump in Sw at the GOC.

Use the tool for log-based saturation-height fitting and in-place volumes now. Treat its exported
SWATINIT deck as a starting point that a reservoir engineer must reconcile against the simulator's
reported initial in-place volumes until the findings below are fixed.

## Findings (most severe first)

### F1 - error - Exported cell-average SWATINIT is not what the simulator initialises; checklist says it is fine
*Where:* `logatlas/simready/checks.py:311-354` (`_contact_checks`), `logatlas/simready/export.py:142-166,327-333`,
`logatlas/saturation/gridapply.py:14-30` (cell average is the default and is recommended for SWATINIT).

*What the code does:* `sat_grid_apply` writes the pore-volume average Sw of the whole cell, including the
part below the FWL, and the export writes it as `SWATINIT`. The checklist only fails cells lying *wholly*
below the FWL (`top >= fwl`). For cells cut by the FWL it prints the info item "Their Sw should be a cell
average".

*What is correct:* OPM honours SWATINIT once per cell, at the cell-centre depth
(`InitStateEquil_impl.hpp`: "Honour SWATINIT once per cell, at the cell centre"). Where Pcow at that depth
is <= 0, i.e. the centre is at or below the EQUIL contact (the FWL), `applySwatinit` returns
`newSwatInit = true`: SWATINIT is ignored and Sw is read from the input curve, which gives Sw = 1
(`EclMaterialLawManager.cpp`, `if (pcow <= 0.0) return {Sw, true}`). ECLIPSE documents the same rule.
So the hydrocarbon in the upper part of every FWL-cut cell whose centre is below the FWL is lost. In the
cells whose centre is above, the whole cell's PV gets the cell-average Sw. The simulator's in-place
volume therefore differs from `simready_volumetrics`.

*Demonstration:*
- Drogon (`c3_drogon.py`, `c4_export.py`, `c10_opm_like.py`): per-facies J model fitted on the logs and applied with `integration="cell"`.
  - Tool HCPV (cellAverage, partial): 5.9308e7 rm3.
  - OPM-equivalent with block-centre init: 5.8919e7 (-0.66 %; 2 989 cells, 3.9e5 rm3 lost). With OPM's default EQUIL item 9 = -5: 5.8908e7 (-0.67 %).
  - The checklist reports `hc-below-fwl: pass`.
- Box grid, 74 m oil column, J model, FWL at 2104 m (`c11_box_opm.py`):

  | Layer thickness | SWATINIT = cell average, OPM init vs exact HCPV | SWATINIT = centre Sw, OPM init vs exact HCPV |
  |---|---|---|
  | 1 m | 0.00 % | +0.03 % |
  | 5 m | 0.00 % | -0.20 % |
  | 10 m | **-1.68 %** | -1.35 % |

  For the centre-Sw property the tool itself reports -0.47 % at 5 m, so the tool and the simulator also disagree there.
- The loss scales with the cell thickness at the contact and with the hydrocarbon held in those cells. Simulation grids are typically 2-10 m thick.

*Smallest acceptable fix:*
1. Add a check that sums PV x (1 - SWATINIT) over active cells whose *centre* is at or below the FWL of their EQUIL region, and warn or fail on its share of HCPV with the existing `hcBelowFwlFailShare`.
2. Replace the "should be a cell average" advice with an explanation of this trade-off.
3. Add a "simulator-equivalent" HCPV to the volumetrics or to the checklist: centre above contact -> PV x (1 - SWATINIT), else 0.
4. Optionally offer a SWATINIT variant that moves the cut cell's hydrocarbon into its centre-above neighbour, or that uses the centre value in cut cells, and say which one the user got.

### F2 - misleading - EQUIL records are not usable as written and leave item 9 to an unsuitable default
*Where:* `logatlas/simready/export.py:142-166`; `frontend/src/lib/api/types.simready.ts:360` ("paste-ready ... EQUIL records").

*What the code does:* It writes `1* 1* <FWL> 0.0 <GOC or 1*> 0.0 /`, i.e. datum depth and datum pressure
defaulted, and items 7-9 omitted.

*What is correct:* In OPM's EQUIL definition, item 2 (DATUM_PRESSURE) has no default, so the record does
not load. The datum is noted only in the GOC case ("datum depth and pressure to be filled in"); the
no-gas-cap note mentions only the GOC. Item 9 defaults to -5 in OPM, which equilibrates on 10 horizontal
sub-layers per cell. With SWATINIT, OPM scales the curve at the centre and then *re-integrates* the scaled
curve over the sub-layers (`InitStateEquil_impl.hpp`, ~line 2152), so a cell-average SWATINIT is averaged
over the cell a second time. For SWATINIT hand-over, item 9 = 0 (block centre) is the setting that
reproduces the SWATINIT values.

Item 5 = `1*` defaults to depth 0 in OPM, which is above the model, so the "set the GOC above the top"
note is harmless.

*Fix:*
- Write the datum as an explicit placeholder that fails loudly (for example a commented `<DATUM_P>`), or require the user to enter it.
- Write item 9 explicitly (0) with a comment explaining why.
- Remove "paste-ready" from the wire documentation.

### F3 - misleading - Default `gasCapSw = "gasWater"` makes Sw jump *up* at the GOC; height functions ignore the gas cap
*Where:* `logatlas/saturation/contacts.py:35-50,376-384`; default at `:181,198`; wire doc `types.saturation.ts:74-78`.

*What the code does:* Above the GOC it keeps Pc continuous but switches sigma cos(theta) from the
oil-water value (26) to the gas-water value (50), so J roughly halves at the GOC.

*Demonstration (`c1_physics_grid.py`):* J model a = 0.3, b = -0.45, k = 100 mD, phi = 0.2, FWL 2100 m,
GOC 2050 m.

| Depth (m) | Sw with "gasWater" (default) | Sw with "oilWater" |
|---|---|---|
| 2050.001 (just below GOC) | 0.216 | 0.216 |
| 2049.999 (just above GOC) | **0.273** | 0.216 |
| 2040 | 0.229 | 0.203 |

With the default, water saturation increases upward across the GOC and stays above the oil-leg value 10 m
into the gas cap.

*Reference:* Leverett (1941) and the three-phase equilibrium used by ECLIPSE / OPM: in a water-wet rock
with oil spreading, water saturation is governed by Pcow even in the gas cap. That is why the simulator
continues the oil gradient, which is the "oilWater" option here. A gas-water J with sigma_gw is only
appropriate when the whole column is gas-water (no oil leg).

Height predictors (`sw_height`, `cuddy`, `skelt_harrison`) use `FWL - z` only, so neither option has any
effect on them. A function fitted on the oil leg is applied unchanged in the gas cap unless
`splitByFluid` is on (`model.py:151-158`).

*Fix:*
- Make "oilWater" the default for oil systems with a GOC, or document the discontinuity.
- Keep "gasWater" for `hydrocarbon = "gas"` columns.
- Warn when a height-based model without a gas-leg group is applied above a GOC.

### F4 - misleading - Log-log regressions: "fit Swirr" silently returns 0 with noisy data; strong direction bias
*Where:* `logatlas/saturation/functions.py:259-291` (`_starts`), `:247-257` (`_loglog`); claim in `docs/saturation-STATUS.md` ("within noise at 0.03 s.u.").

*What the code does:* The Swirr profile is searched only on `[0, min(Sw) - 1e-3]`. As soon as one sample
has Sw <= 0.001 (any noisy log clipped at 0), the only candidate is 0. In `sw_on_x` / `x_on_sw` / `rma`
modes this becomes the reported Swirr, with no message.

*Demonstration (`c6_fit.py`):* Sw-height law with a = 0.9, b = -0.5, Swirr = 0.1, 4 000 samples, h = 0.2-80 m.

| Noise (s.u.) | Regression | Swirr option | Fitted a | Fitted b | Fitted Swirr | HC volume error |
|---|---|---|---|---|---|---|
| 0.03 | all four log-log | fit | | | **0.000** (truth 0.1) | |
| 0.06 | `x_on_sw` | fixed at the true 0.1 | 10.1 | -1.25 | 0.1 | **-5.8 %** |
| 0.06 | `rma` | fixed | | | | -1.7 % |
| 0.06 | `sw_on_x` | fixed | | | | +1.7 % |
| 0.06 | nonlinear (default) | fixed or fit | | | | <= 0.07 % |

Without noise all four regressions are exact, which is what the tests check. Restricting `sw_on_x` to
`Sw < swMax` truncates on the response variable, which adds a further bias.

*Fix:*
- Bound the Swirr profile with a low quantile of Sw (for example P1), not the minimum.
- Report when Swirr hits a bound.
- In the regression help, state that log-log fits are biased under Sw noise and say in which direction.
- Correct the STATUS claim so that it refers to the non-linear fit only.

### F5 - misleading - Default fixed Swirr = 0 and the J tables' first row create an SWL / SWATINIT conflict
*Where:* `functions.py:71` (`swirr: 0.0` default); `export.py:169-198` (`j_tables`: Sw* from 0.05 to 1);
`checks.py:270-276` (checks SWATINIT only against an SWL *property*).

*What the code does:* With Swirr = 0, Sw tends to 0 high in the column. The fitted Drogon Channel group
reaches 0.032 on the grid. The exported J tables start at Sw = Swirr + 0.05 (1 - Swirr) = 0.05, which
becomes the table connate saturation. OPM sets Sw = SWL wherever SWATINIT <= SWL
(`applySwatinit`: `if (Sw <= Swl) Sw = Swl`).

*Demonstration (`c5_jtable_swl.py`):* On Drogon, 7 620 cells have SWATINIT below 0.05. Resetting them
removes 7.9e4 rm3 (0.13 % of HCPV); the checklist does not see this.

*Fix:*
- Start the table at Swirr, or at the minimum SWATINIT of that SATNUM, with a large finite J.
- Add a check of SWATINIT against the first Sw of the exported table when no SWL property is given.
- Reconsider fitting Swirr by default, or at least flag fits whose minimum Sw on the grid is below 0.05.

### F6 - misleading - Poro-perm transform defaults to RMA with no correlation guard
*Where:* `logatlas/simready/derive.py:305-354` (`method="rma"` default; docstring "reproduces the spread of permeability better").

*What is correct:* The RMA slope is sign(r) x s_y / s_x whatever |r| is. With weak correlation it is
arbitrary in magnitude, and its sign is decided by noise. RMA is not a predictor of log K. The docstring's
"linear ... biased low at high porosity" is also loose: OLS is the unbiased predictor of E[log K | phi].

*Demonstration (Drogon logs, PHIT vs KLOGH by facies):*

| Facies | r2 | RMA b | OLS b | RMA K at phi 0.05 / 0.25 (mD) |
|---|---|---|---|---|
| Lowershoreface | 0.00 | 16.8 | 0.71 | 0.0095 / 22 |
| Floodplain | 0.21 | -86 | -40 | 1 000 / 6e-15 |

The STATUS note reports the Drogon "model Sw vs log Sw RMSE 0.25" with permeability "derived by a
per-facies poro-perm transform". Part of that misfit is attributable to this choice.

*Fix:*
- Default to OLS for prediction, or refuse / flag RMA below an r2 threshold (for example 0.3).
- Report r2 next to every row that feeds `poroperm`.

### F7 - misleading - Volve default curve pairing mixes total-porosity Sw with effective porosity
*Where:* `endpoints_saturation.py` `default_curves` (porosity linked to the grid first, which is PHIE on Volve);
`data/volve/NOTICE.md` (SW = Archie on PHIT, "No shale correction").

*Demonstration:* `sat_setup` on Volve defaults to SW + PHIE + KLOGH. Above 3 200 m with Sw < 0.95 the log
hydrocarbon pore thickness is 291.5 with PHIE x (1 - SW) against 321.7 with PHIT x (1 - SW): **-9.4 %**
(mean Vsh 0.27). SW is a fraction of total pore volume, so it must be paired with PHIT. Alternatively use
an effective-porosity Sw model (Simandoux / Indonesia / Waxman-Smits).

*Fix:* For Volve, default to PHIT when the Sw curve's metadata says it is total-porosity Archie. Also add a
note in NOTICE.md and in the curve description that SW must be paired with PHIT, and that grid volumes on
PHIF need an effective-porosity Sw.

### F8 - misleading - `swKind="auto"` depends on property metadata; stale contacts are not detected
*Where:* `logatlas/simready/volumetrics.py:266,291-294`.

*What the code does:* A cell-average Sw that lost its `meta` (for example copied through `derive linear`,
re-imported from ROFF, or a realisation from elsewhere) is treated as `aboveContact`, and the
above-contact fraction is then applied a second time. Drogon `SW_CELL` read that way gives HCPV
5.8748e7 instead of 5.9308e7 (-0.94 %). If the contacts are edited after `sat_grid_apply`, the
volumetrics use the new contact against an Sw computed with the old one. The meta stores the contacts, but
they are not compared.

*Fix:*
- Report `swKind` prominently and warn when `auto` falls back to `aboveContact` for a property with 0 < Sw < 1 in cut cells.
- Compare `meta.contacts` with the current contacts and warn on a mismatch.

### F9 - gap - JFUNC / SWL hand-over is incomplete
*Where:* `export.py:169-198,339-349`.

- In OPM's keyword definition, JFUNC `requires ENDSCALE`, and so does a per-cell SWL. The index does not mention ENDSCALE in RUNSPEC.
- The J tables are written as comments only. They hold the oil-leg function only (gas-leg groups are dropped) and must be merged by hand into the Pc column of SWOF / SWFN with relative permeabilities.
- The JFUNC record itself (`WATER sigma 1* 0.5 0.5 XY`) is correct. So is the constant, which matches OPM's `Uconst = 0.318316` with permeability converted by 1.01325e15 m2 -> mD (`EclEpsScalingPoints.cpp`).

*Fix:* Add `ENDSCALE` to the index text, label the tables "to be merged into SWOF / SWFN", and list the gas-leg groups that are not represented.

### F10 - minor - Geometric approximations (documented, quantified here)
- `fraction_above` (`geometry.py:85-119`) and the cell-average lines (`gridapply.py:151-185`) weight vertical lines by thickness in parametric (i, j) space, i.e. they assume vertical, parallel pillars. A 100 x 100 x 20 m cell whose bottom corners are offset 10 m / 30 m relative to the top (diverging pillars) returns fraction 0.500 against an exact 0.487 / 0.467 (Monte Carlo over the trilinear map, `c9_frac.py`). This is documented as an approximation; the effect is confined to cut cells.
- The cell-average quadrature does split at FWL / OWC / GOC, but not at the *entry height* (the `min(1, ...)` kink) or at Thomeer's Pd. Error is at most 0.0011 s.u. for a cell straddling the entry height (`c2_kink.py`), negligible, but the docstring's "the kinks never fall inside a quadrature interval" is not literally true.
- Without an Sg property the gas share of a cut cell is the *volume* share above the GOC, not the hydrocarbon share (`volumetrics.py:274-276`). Use the `sg` output for gas caps.

### F11 - minor - Other points
- `sw_stats` forms `hcpvRatio`, `hcLog` and `hcPredicted` with the along-hole `DMD`, while the fit uses `W` = DMD |cos(INCL)| (true vertical thickness) (`analysis.py:146-171,349`). In deviated or horizontal wells the HC ratio weights high-angle samples differently from the fit.
- The three-population QC (`gridwells.py`) compares a whole-cell average (`swGrid`) with the log average over the part of the cell the well actually samples. Near contacts in deviated wells these are different volumes.
- The Thomeer parameters are in reservoir Pc (bar). MICP-derived Pd needs `lab_to_reservoir_pc`, which is not exposed in the fitting workflow. G is unit-invariant.
- `docs/saturation-STATUS.md` says derive / checks / export have "no tests yet". `tests/test_simready_handover.py` now covers them, but the OPM deck-parse test (`test_exported_includes_parse_as_an_opm_deck`) is skipped because `opm` is absent, so no simulator-side verification exists.
- Volve quick-look (`scripts/prepare_samples.py:196-226`, NOTICE.md). The formulas are standard and implemented exactly as documented (recomputed from the shipped LAS: PHIT and SW identical, KLOGH within 0.1 %). Caveats not stated in NOTICE.md:
  - rho_fl = 1.0 ignores light-hydrocarbon effects on density porosity in the oil leg.
  - The core transform uses Klinkenberg-uncorrected horizontal *gas* permeability (CKHG) against core porosity, but is applied to log PHIE. This is a mismatch of porosity definitions and overstates liquid permeability at low k.
  - Rw from the minimum apparent Rw (Rwa) assumes that clean, fully water-bearing sand was logged.
  - SW is on a total-porosity basis (see F7).

## Confirmed correct (and how)

- **Unit constants** (`physics.py`), recomputed from first principles (`c1_physics_grid.py`):
  - J = 3.1415335 Pc[bar] sqrt(k[mD]/phi) / sigma cos(theta)[mN/m].
  - Inverses 0.318316 (METRIC), 4.61678 (FIELD, psi) and 0.314153 (LAB, atm) equal the JFUNC constants. OPM uses 0.318316 with the same mD convention.
  - The textbook 0.21645 is -0.070 % from the exact FIELD constant.
  - `pc_from_j` inverts `leverett_j` exactly. 0.433 psi/ft -> 998.8 kg/m3.
  - Lab sigma cos(theta) table: 480 cos 140 = 367.7 and 30 cos 30 = 26 are consistent.
- **Buoyancy Pc and heights:** Pc = (rho_w - rho_hc) g h / 1e5, h = FWL - TVDSS (positive down). For deviated wells the height uses each sample's own TVDSS, and fit weights use true vertical thickness (`model.py:391`).
- **Contacts logic:** FWL as the Pc = 0 reference; OWC <= FWL forces Sw = 1 below it, and volumes are counted from it; GOC validation; gas column above the GOC with continuous Pc in both modes (`c1`).
- **Function forms** are the standard ones:
  - Leverett J power law with normalised Sw*.
  - Brooks-Corey Se = (Pe/Pc)^lambda; the "lambda" spelling is equivalent.
  - Cuddy FOIL BVW = a h^b.
  - Skelt-Harrison Sw = 1 - A exp(-(B/(h+D))^C).
  - Thomeer with Shc/(1 - Swirr) = exp(-G / log10(Pc/Pd)), i.e. Bv/Bv_inf in pore-volume terms.
  - The inverse spelling J = a' Sw*^b' with a' = a^(-1/b), b' = 1/b, and the RMS "simplified J" conversion (kappa) were checked algebraically.
- **Regression algebra** (`_line`): y-on-x, x-on-y inverted (slope s_yy/s_xy) and RMA are correct.
- **Non-linear fit:** weighted residuals sqrt(w / mean w); with soft-L1 it recovers parameters within 0.1 % of HC volume at 0.03-0.06 s.u. noise, with Swirr fixed or fitted (`c6_fit.py`).
- **FWL scan:** synthetic five wells, 0.03 s.u. noise, true FWL 2100 m (`c7_fwlscan.py`). The fixed-model scan finds 2100 m (per well 2099-2100); the refit scan finds 2099 m (per well 2098-2100).
- **Cell-centre and cell-average grid Sw:** agree with brute-force integration to <= 3e-4 s.u. away from the entry kink (`c2_kink.py`). The cell-average Sw x bulk x phi gives HCPV independent of layer thickness, which also holds in `c11_box_opm.py` (1, 5 and 10 m layers within 0.1 %).
- **Bulk volume of corner-point cells:** the divergence-theorem formula equals the integral of det(J) of the trilinear map to 1e-11 on 200 randomly distorted cells with map-scale coordinates (`c8_geom.py`). The only differences, up to 2 %, occur in folded cells where det(J) changes sign; there `abs()` of the signed volume is returned.
- **Volumetric definitions:** GRV, NRV = GRV x NTG, PV = NRV x phi, HCPV, STOIIP = HCPV_oil / Bo, GIIP = HCPV_gas / Bg, solution gas = STOIIP x Rs, condensate = GIIP_free x Rv; units rm3 / Sm3; stb and scf factors exact.
- **No double counting:** the cellAverage branch applies (f_above > 0) rather than f_above. HCPV <= PV above contact holds algebraically for cut cells. On Drogon, cellAverage + partial gives 5.9308e7 rm3 against 5.9285e7 for centre Sw with the centre rule (consistent).
- **Exported keyword arrays:**
  - Natural order (I fastest, `ravel(order="F")`) is byte-identical to xtgeo's own GRDECL property writer on Drogon (899 944 values).
  - ACTNUM in xtgeo's GRID.grdecl matches the grid's active mask.
  - Re-reading GRID + PORO with xtgeo reproduces the property.
  - Keyword sections are right: PORO / PERM / NTG / ACTNUM in GRID; SWATINIT / SWL in PROPS; SATNUM / EQLNUM / FIPNUM in REGIONS.
  - Inactive cells are filled with 0 (1 for regions); export is refused for undefined values in active cells.
  - The checklist's statements about SWATINIT = 1 above the contact and SWATINIT < SWL agree with OPM `applySwatinit`.
- **Quick-look formulas** (Vsh linear GR index, density porosity, PHIE = PHIT - Vsh PHIT_sh, Archie, core transform) are applied as documented (recomputed on six Volve LAS files).

## Not reviewed

- No OPM Flow / ECLIPSE run. Simulator behaviour was taken from the OPM source (master); ECLIPSE may differ in detail. I did not confirm the ECLIPSE default for EQUIL item 9 or its SWATINIT < SWL rule (OPM resets Sw to SWL).
- Region handling on real grids with a segment property (Drogon has none). PERMZ / Kv/Kh, cutoff / MINPV and region recipes were only read, not exercised numerically.
- `filter_effect`, `_position_effect` (TVDUNC), `bin_medians`, and the Cuddy / Skelt-Harrison / Thomeer fits on real data.
- Realisation statistics (read only; the percentile labelling is correct).
- ROFF export round trip (relied on the code's own verification).
- Frontend rendering of these results.

## Resolution

Fixed on branch `worktree-agent-ab20a56ea09bc5396`. Every number below was reproduced with the reviewer's
scripts or the new tests (`tests/test_simready_simulator.py` and the updated saturation / simready tests).

- **F1 - fixed** (8c75671, 34621ab).
  - New `logatlas/simready/simulator.py` models the OPM / ECLIPSE rule: SWATINIT is honoured at the cell
    centre above the FWL and raised to SWL; it is ignored (Sw = 1) where the centre is at or below the FWL.
  - `simready_volumetrics` reports `hcpvSimulator` / `stoiipSimulator` / `giipSimulator` and a per-region
    comparison next to the tool's numbers. It reproduces the review: Drogon -0.66 %; box with 10 m layers
    -1.68 % (cell average) and -1.35 % (centre).
  - Export `swatinitMode`:
    - `conserve` (default): moves the hydrocarbon of centre-below-FWL cells into the cell(s) above, so the
      simulator's HCPV equals the tool's. Box 0.00 %; Drogon -0.66 % becomes -0.05 %, with the unplaceable
      rest reported.
    - `cellAverage`: the property unchanged.
    - `centre`: Sw re-evaluated at the cell centre.
    - Why the default differs from the lead's two options: neither of them reproduces the tool's
      cell-average volumes (both lose 1.4-1.7 % at 10 m layers). The index file states the mode and why it
      is the default.
  - Checks:
    - `hc-below-fwl` now counts cells by their *centre*; it cannot pass while such cells hold hydrocarbon.
    - New `simulator-hcpv`, `swatinit-export` and `swatinit-provenance`.
    - The "should be a cell average" advice is replaced by the trade-off.
- **F2 - fixed** (8c75671).
  - EQUIL records: `<depth> <pressure> FWL 0.0 GOC 0.0 1* 1* 0 /`, written to `eclipse/EQUIL.inc`.
  - Datum depth and pressure come from `equilDatum`; otherwise they are `<DATUM_DEPTH>` /
    `<DATUM_PRESSURE>` placeholders that fail loudly (`complete: false`).
  - No gas cap: the GOC is written explicitly 10 m above the model.
  - Item 9 = 0, explained in the file, the index and the methods note.
  - "paste-ready" removed from the wire docs.
- **F3 - fixed** (e26d37b).
  - The default is `oilWater`; `gasWater` stays as an option.
  - `gas_cap_notes` warns about the Sw jump (reviewer's example reproduced in a test: 0.216 -> 0.273) and
    about height-based models without a gas-leg function used where there is a gas cap.
- **F4 - fixed** (75a2517).
  - A fitted Swirr is always estimated by the non-linear fit and held fixed for log-log lines. A P1
    search bound alone was tried and did not help: the r2 profile prefers 0 under any noise.
  - Bound hits are reported.
  - Bias directions are documented in the types and docs: `sw_on_x` +0.6 / +1.7 %, `x_on_sw` -1.3 / -5.7 %,
    `rma` -0.3 / -1.7 %, non-linear < 0.1 %.
  - The STATUS claim is gone with the file; docs/saturation.md restricts it to the non-linear fit.
- **F5 - fixed** (8c75671).
  - J tables start at Swirr (J at Sw* = 0.001 as a finite first value).
  - New check `sw-below-table-swl` against the table's Swirr when no SWL property is given.
  - The grid endpoints warn when Sw < 0.05 with Swirr = 0.
  - Deferred: the default fixed Swirr stays 0, because changing the default fit is a modelling choice
    for the user. It is flagged instead.
- **F6 - fixed** (c519500).
  - OLS is the default; RMA is an option.
  - Guard, r2 threshold 0.3:
    - a slope <= 0 takes the pooled fit;
    - a weak RMA fit takes the group's OLS fit;
    - a weak OLS fit is kept with a note.
    - The lead's "pooled fallback" is not used for weak groups: on Drogon it would give Channel the pooled
      slope 32 instead of its own 2.7.
  - r2, the group's own fit and a note appear on every row; `warnings` asks for input when the pooled fit
    fails the guard too.
- **F7 - fixed** (5a70056).
  - The default porosity follows the Sw curve's basis, read from names and descriptions. Volve with its
    grid now defaults to SW + PHIT.
  - Basis mismatch warnings in `sat_fit`, `sat_setup` and the grid endpoints (also for the grid PHIF).
  - Caveats added to `data/volve/NOTICE.md`.
- **F8 - fixed** (8c75671).
  - `sw_provenance` decides the Sw kind from the record, else from the values. A metadata-less copy of
    Drogon's cell-average Sw is now read as one (HCPV identical instead of -0.94 %).
  - Stale detection: `sat_set_contacts` / `sat_set_model` mark `meta.stale`; it shows in
    `sat_setup.gridSaturation`, the `swatinit-provenance` check and the volumetrics notes.
- **F9 - fixed** (8c75671).
  - The index has a RUNSPEC section with ENDSCALE (and EQLDIMS / TABDIMS sizes).
  - `eclipse/JFUNC.inc` is a real include.
  - The J tables go to `eclipse/JTABLES.txt` as data, not an include, with the reason stated: SWOF / SWFN
    need relperm columns the model does not have.
  - Gas-leg groups that are not written are listed.
- **F10 - partly fixed** (c38d2ac).
  - The docstring about kinks is corrected, and the vertical-pillar approximation and the gas *volume*
    share are documented in the methods notes.
  - Deferred: exact geometry in diverging-pillar cells (the effect is confined to contact-cut cells and was
    quantified by the reviewer).
- **F11 - partly fixed.**
  - The STATUS note is removed; the methods notes replace it.
  - The `lab_to_reservoir_pc` limitation, the `swGrid` vs log-volume difference and the DMD vs TVT weighting
    of `hcpvRatio` are documented as limitations.
  - Deferred, `hcpvRatio` weighting: changing it to TVT would change the meaning of the published
    `hcLog` / `hcPredicted`.
  - Deferred, OPM deck-parse test: still skipped (`opm` could not be installed).
  - The Volve caveats went into NOTICE.md (see F7).
- **Not reviewed** items are unchanged; docs/simulation-ready.md section 7 lists them.
