# Simulation hand-over: methods

From a populated geogrid to a set of Eclipse / OPM Flow include files: the property set, derived
properties, in-place volumes, the readiness checklist, and what the simulator will initialise from the
exported files. Code: `logatlas/simready/`. Endpoints `simready_*` (`logatlas/api/endpoints_simready.py`).
Wire types: `frontend/src/lib/api/types.simready.ts`. Saturation-height theory:
[saturation.md](saturation.md).

Units are METRIC throughout: m, mD, fractions, bar; volumes in m3 (rock), rm3 (reservoir) and Sm3
(surface).

## 1. The property set

A property set maps simulator roles to grid properties:

| Role | Section | Meaning | If unassigned |
|---|---|---|---|
| PORO | GRID | porosity | fail |
| PERMX | GRID | permeability, I direction, mD | fail |
| PERMY | GRID | permeability, J direction | exported as a copy of PERMX |
| PERMZ | GRID | vertical permeability | warn |
| NTG | GRID | net-to-gross (a property or a constant) | N/G = 1 (porosity and permeability are net) |
| ACTNUM | GRID | active-cell mask (non-zero = active) | the grid's own active cells |
| SWATINIT | PROPS | initial water saturation to honour | info: the simulator equilibrates from its own Pc curves |
| SWL | PROPS | connate water saturation for end-point scaling | the table's first Sw |
| SATNUM, EQLNUM, FIPNUM | REGIONS | saturation-function / equilibration / fluid-in-place regions | - |

## 2. Derived properties (`simready_derive`)

`simready_derive` is a fixed list of documented recipes. There is no expression language.

* `linear` - copy, rescale, clip.
* `poroperm` - `log10 K[mD] = a + b phi` per rock type; K = 0 where phi <= 0.
* `kvkh` - PERMZ = Kv/Kh x PERMX, one ratio or one per zone / code.
* `lookup` - a value per zone or code (N/G by facies...).
* `cutoff` - a net flag, or with `minPoreVolume` an ACTNUM-style mask (MINPV).
* `regions` - integer regions from zones, the fluid-contact regions (EQLNUM), the saturation model's
  rock types (SATNUM, numbered like the exported J tables), IJK boxes, polygons, or the cross of two
  discrete properties.

### 2.1 Poro-perm transforms from the logs (`simready_poroperm_fit`)

The transform is used to **predict** permeability from a modelled porosity. Two regressions are offered:

* `linear` (**default**) - ordinary least squares of log10 K on porosity. This is the unbiased estimate of
  E[log K | phi]. Its slope is `r s_logK / s_phi`: with a weak correlation it flattens toward the mean
  log K, which is the right prediction when porosity says little.
* `rma` - reduced major axis, with slope `sign(r) s_logK / s_phi` whatever |r| is. It keeps the spread of
  log K but is not a predictor: with weak correlation its magnitude is arbitrary and its sign is set by
  noise.

A correlation guard applies, with `minR2` defaulting to **0.3**:

| Group fit | What is used |
|---|---|
| slope <= 0 (either method) | the pooled fit over all samples (`fallback: "pooled"`) |
| RMA with r2 < minR2 | the group's own OLS fit (`fallback: "ols"`) |
| OLS with r2 < minR2, slope > 0 | the group's own fit, with a note (it stays close to the group's mean log K) |
| otherwise | the group's own fit |

The group's own coefficients stay visible (`fitA`, `fitB`, `r2`). If the pooled fit fails the guard as
well, `default` is null, those rows have no coefficients, and `warnings` asks for coefficients to be
entered. The rule borrows the pooled fit only when the group's own trend is inverted. For a merely weak
group, the steeper pooled slope would invent a within-group trend the data do not show.

Example, Drogon PHIT vs KLOGH by facies. Floodplain has r2 = 0.21: OLS b = -40 and RMA b = -86, both
inverted, so it takes the pooled fit (OLS b = 32, r2 = 0.81). Lowershoreface has r2 = 0.00: RMA b = 17 is
replaced by its OLS b = 0.7.

A deterministic transform carries no scatter. It understates permeability heterogeneity compared with a
modelled (simulated) permeability.

## 3. In-place volumes (`simready_volumetrics`)

### 3.1 Definitions

| Quantity | Definition | Unit |
|---|---|---|
| GRV | bulk volume above the contact | m3 |
| NRV | GRV x N/G | m3 |
| PV | NRV x porosity | rm3 |
| HCPV | hydrocarbon pore volume (below) | rm3 |
| HCPV oil / gas | below / above the GOC | rm3 |
| STOIIP | HCPV oil / Bo | Sm3 |
| GIIP free | HCPV gas / Bg | Sm3 |
| GIIP solution | STOIIP x Rs | Sm3 |
| GIIP | free + solution | Sm3 |
| Condensate | GIIP free x Rv | Sm3 |

The conversions are exact: `stbPerSm3` = 1 / 0.158987294928 and `scfPerSm3` = 35.3147. "The contact" is
the OWC / GWC of the fluid region when given, else the FWL. Bulk volumes are exact for corner-point cells
with bilinear faces (divergence theorem, corners relative to the cell centre). They agree with xtgeo's
bulk volumes to 1e-6 on the sample grids.

`contactRule`:

* `partial` (default) - GRV, NRV and PV use the geometric fraction of each cell above the contact, from
  12 x 12 vertical lines in cut cells.
* `centre` - a cell counts in full when its centre is above the contact.

What Sw means in a contact-cut cell (`swKind`):

* `aboveContact` - the Sw of the part above the contact: `HCPV = PV above contact x (1 - Sw)`.
* `cellAverage` - the whole-cell average, water leg included, as `sat_grid_apply` writes it with
  integration `cell`: `HCPV = bulk x N/G x phi x (1 - Sw)` for every cell reaching above the contact.
  Applying the above-contact fraction again would count the water leg twice.
* `auto` (default) - decided in three steps, reported in `swKindBasis`:
  1. **provenance**: the property's record says `sat_grid_apply` made it;
  2. **data**: no record, but the values decide it. In contact-cut cells whose *centre* is below the
     contact, a centre-evaluated Sw is exactly 1, while a cell average is below 1 wherever the upper part
     holds hydrocarbon. If at least 10 % of those cells hold hydrocarbon, and at least 99 % of the cells
     wholly below the contact are water, it is read as a cell average;
  3. **default**: otherwise `aboveContact`, with a note.

  Metadata is lost when a property is copied, re-imported (ROFF / GRDECL) or comes from another tool. On
  Drogon a metadata-less copy of a cell-average Sw used to be read as `aboveContact`, which lost 0.94 % of
  HCPV; it is now recognised from the data.

The gas share is the Sg property when given (a cell average), else the share of the above-contact part of
the cell that lies above the GOC. That is a *volume* share, not a hydrocarbon share; use the Sg output of
`sat_grid_apply` for gas caps.

`swModel` computes Sw and Sg on the fly from the saturation-height model and the contacts of the call,
without registering a property. It is meant for a live loop while a contact is dragged.

### 3.2 Simulator-equivalent volumes

Every result also carries `hcpvSimulator`, `stoiipSimulator` and `giipSimulator`, plus a `simulator`
comparison per fluid region and in total: what Eclipse / OPM will initialise if this Sw property is
exported **unchanged** as SWATINIT (section 5). A note appears when it differs from the tool's HCPV by more
than 0.1 %.

## 4. Readiness checklist (`simready_check`)

Statuses:

* **fail** - a simulator would reject the data or silently run something else;
* **warn** - legal, but usually a mistake;
* **info** - a number worth reading;
* **pass**.

"Cells" are active cells, minus those the ACTNUM mask switches off. Thresholds are parameters:

| Threshold | Default | Used by |
|---|---|---|
| `porosityMax` | 0.5 | `poro-range` fails above |
| `permeabilityMax` | 1e5 mD | `permx/permy/permz-range` warn above |
| `kvkhMax` | 1 | `kvkh` warns above |
| `minPoreVolume` | 1 m3 | `min-pore-volume` (MINPV candidates) |
| `poroPermOutlierDecades` | 3 | `poro-perm`: \|log K - OLS trend\| beyond this is an outlier |
| `poroPermOutlierFraction` | 0.01 | `poro-perm` warns above this outlier share (or a slope <= 0) |
| `swTolerance` | 1e-4 | saturations this close to a bound count as on it |
| `hcBelowFwlFailShare` | 0.001 | `hc-below-fwl` fails above this share of HCPV; `swatinit-export` warns when more is unplaceable |
| `simulatorHcpvWarnShare` | 0.001 | `simulator-hcpv` warns above this relative difference |
| `isolatedWarnFraction` | 0.001 | `isolated` warns above this share of cells |

Items:

* **Presence and definition**: `missing-*`, `permy`, `ntg`, `undefined-<ROLE>` (fail).
* **Ranges**: `poro-range`, `poro-zero`, `permx-range`... `ntg-range`, `sw-range`, `swl-range`.
* **Consistency**: `perm-without-poro`, `poro-without-perm`, `poro-perm`, `kvkh`.
* **Geometry**: `zero-bulk`, `pore-volume`, `min-pore-volume`.
* **Connectivity**: `isolated`, `bodies`. Only logical neighbours are used; NNCs across faults are not
  considered.
* **Regions**: `satnum/eqlnum/fipnum-values` (positive integers) and `eqlnum-contacts` (one set of
  contacts per EQLNUM, else fail). `missing-EQLNUM` warns when there are several fluid regions.
* **Connate saturation**:
  * `sw-below-swl` - SWATINIT below the SWL property (fail).
  * `sw-below-table-swl` - without an SWL property and with a J model, SWATINIT below the first Sw of the
    exported J table, i.e. the rock type's Swirr (fail). The simulator raises Sw to SWL there; the value
    reports the hydrocarbon removed.
* **Hand-over** (with contacts and SWATINIT):
  * `hc-below-fwl` - hydrocarbon in cells whose **centre** is at or below the FWL, where the simulator
    ignores SWATINIT. Cells wholly below the FWL with Sw < 1 mean the Sw does not follow the contacts:
    warn, or fail above `hcBelowFwlFailShare`. Contact-cut cells whose centre is below the FWL (a cell
    average does this) fail / warn with `swatinitMode = "cellAverage"`. With the other modes they are
    `info`, because the export handles them. The item never passes while such cells exist.
  * `swatinit-provenance` - cell average or not, decided as in section 3.1. Warns when the Sw is
    **stale**, i.e. the contacts or model changed after it was made.
  * `swatinit-export` - what the chosen mode does to the array: cells adjusted, hydrocarbon moved or
    unplaceable.
  * `simulator-hcpv` - simulator-equivalent HCPV of the array the export writes against the tool's HCPV,
    per fluid region and in total.
  * `water-above-fwl` (info) and `contact-cells` (info, with the trade-off of section 5).

`simready_export` runs the checklist first and refuses on any fail unless `force` is set. Undefined values
in active cells can never be written.

## 5. How the simulator initialises from the files

With EQUIL equilibration and a SWATINIT array, Eclipse and OPM honour SWATINIT **once per cell, at the cell
centre**, by scaling that cell's water-oil Pc curve. This is the logic of OPM's `InitStateEquil_impl.hpp`
and `EclMaterialLawManager::applySwatinit`; ECLIPSE documents the same rule.

| Cell centre | Simulator Sw |
|---|---|
| at or below the EQUIL water contact (written as the FWL; Pcow <= 0) | SWATINIT **ignored**: unscaled curve, Sw = 1 |
| above it, SWATINIT <= SWL | SWL |
| above it, otherwise | SWATINIT |

The whole cell's pore volume gets that saturation; a simulator has no partial cells. With EQUIL item 9 = 0
(block centre, as written) that is all. OPM's default item 9 (-5) re-integrates the SWATINIT-scaled curve
over ten sub-layers per cell, which changes the honoured value again. Not modelled: PPCWMAX, and a table
whose Pc at the honoured Sw is zero. In that case the simulator uses the unscaled curve; LogAtlas' J tables
have Pc > 0 at every Sw.

**Consequence for a cell-average Sw.** In an FWL-cut cell whose centre is below the FWL, the hydrocarbon in
its upper part is lost. In a cut cell whose centre is above, the whole cell gets the cell average, which is
what the tool counts. The loss scales with cell thickness at the contact:

| Box, 74 m oil column, J model | 1 m layers | 5 m layers | 10 m layers |
|---|---|---|---|
| cell average exported unchanged | 0.00 % | 0.00 % | -1.68 % |
| centre Sw | +0.03 % | -0.20 % | -1.35 % |
| `conserve` (default) | 0.00 % | 0.00 % | 0.00 % |

On Drogon, with a per-facies J model applied as a cell average, the cell average exported unchanged loses
0.66 % of HCPV (2 993 cells). `conserve` leaves -0.05 %: hydrocarbon in columns with no room above stays
unplaced, and the export reports it.

### 5.1 SWATINIT modes (`swatinitMode` of check and export)

* **`conserve`** (default) - the assigned Sw, except that the hydrocarbon LogAtlas counts in cells whose
  centre is at or below the FWL is moved into the nearest active cell(s) above in the same column and fluid
  region whose centre is above the FWL. Those receiving cells are made drier, never below their SWL (the
  SWL property, else the J table's Swirr, else 0). The donor cells are written as 1. With a cell-average Sw
  the simulator's initial HCPV then equals the tool's, per column and hence per region and in total. The
  price is receiving cells drier than capillary equilibrium, with more extreme Pc scaling there. It is the
  default because it is the mode whose simulated volumes match the volumes the tool reports. The index file
  says so.
* **`cellAverage`** - the property unchanged.
* **`centre`** - Sw at the cell centre, recomputed from the model and contacts recorded with the property
  (it must come from `sat_grid_apply`). The simulator reproduces it exactly, so its volumes equal the tool's
  cell-centre volumes (`contactRule = "centre"`), not the cell-average ones.

Whatever the mode, compare the tool's numbers with the initial fluid in place the simulator reports in the
PRT file.

## 6. Export (`simready_export`)

| File | Content |
|---|---|
| `eclipse/<KW>.grdecl` | one keyword per file, natural order (I fastest), run-length compressed; inactive / undefined cells 0 (regions 1); read back and verified |
| `eclipse/GRID.grdecl` | SPECGRID, COORD, ZCORN, ACTNUM (xtgeo), when `geometry` |
| `eclipse/EQUIL.inc` | the EQUIL keyword (SOLUTION) |
| `eclipse/JFUNC.inc` | the JFUNC keyword (GRID), J models only |
| `eclipse/JTABLES.txt` | J(Sw) tables per rock type, J models only; **data, not an include** |
| `roff/<KW>.roff`, `roff/GRID.roff` | the same as ROFF for RMS / Petrel |
| `INCLUDES.txt` | the index: files, INCLUDE statements per section, RUNSPEC context, SWATINIT mode and the simulator-equivalent HCPV per region, EQUIL, J tables |

The result returns `indexText` and `texts` (EQUIL / JFUNC / J-table files) exactly as written.

### 6.1 EQUIL

There is one record per fluid region; the EQLNUM value is the region number, Default first, as derived by
the `regions` recipe with `contactRegions`.

    <datum depth> <datum pressure> <FWL> 0.0 <GOC> 0.0 1* 1* 0 /

| Item | Value |
|---|---|
| 1, 2 | datum depth and pressure, from `equilDatum` |
| 3 | the FWL, with item 4 Pcow = 0, so Pc = 0 exactly where the saturation-height function has zero height |
| 5 | GOC, with item 6 Pcgo = 0. No gas cap: 10 m above the top of the model. Gas-water system: the FWL |
| 7, 8 | defaulted |
| 9 | 0: block-centre initialisation (section 5) |

`equilDatum` is `{depth, pressure}` for all regions, or a list in EQLNUM order. LogAtlas has no pressure
data. Without `equilDatum` the record holds `<DATUM_DEPTH>` / `<DATUM_PRESSURE>` placeholders, so the
deck will not load until they are replaced, and `equil[].complete` is false. OPM's DATUM_PRESSURE has no
default. A region without an FWL gets `<NO_FREE_WATER_LEVEL>`.

### 6.2 JFUNC and the J tables

The JFUNC record is `JFUNC / WATER <sigma cos theta> 1* 0.5 0.5 XY /`. It uses the fitted sigma cos(theta),
so `Pc[bar] = J ST sqrt(PORO/PERM[mD]) 0.318316` reproduces the model.

JTABLES.txt holds one table per rock type, numbered like the `rockTypes` SATNUM recipe. Each table starts
at Sw = **Swirr**, which becomes the table's connate saturation (and SWL without an SWL array). The first
row uses J at Sw* = 0.001, a large finite stand-in for the infinite J at Swirr. The rows that follow are
Sw* = 0.05 ... 1, and J at Sw = 1 is the entry value. A SWATINIT from the same model is never below Swirr.

The tables are not an include because SWOF / SWFN rows need relative-permeability columns, which a
saturation-height model does not define. Merge the two columns into your own tables: Sw into column 1,
and J into the Pc column (SWOF column 4, SWFN column 3). Gas-leg functions of a model split by fluid are
not represented, because JFUNC WATER scales the water-oil curve only; they are listed.

### 6.3 RUNSPEC context

* `ENDSCALE` - required by JFUNC and by a per-cell SWL array (OPM keyword definitions). SWATINIT also
  works by scaling each cell's Pc curve, so keep ENDSCALE whenever these files are used.
* `EQLDIMS` item 1 >= the number of EQUIL records.
* `TABDIMS` NTSFUN >= the number of J tables.

## 7. Limitations

* The simulator behaviour is taken from the OPM source (master). No Flow or ECLIPSE run is part of the
  tests, and the OPM deck-parse test is skipped when `opm` is not installed. ECLIPSE may differ in detail;
  in particular, ECLIPSE's default for EQUIL item 9 and its SWATINIT < SWL rule were not checked.
* PPCWMAX is not exported or modelled.
* Connectivity checks ignore NNCs.
* Region handling on grids with a segment property is tested on box grids only.
* `conserve` moves hydrocarbon only within a column and fluid region. Hydrocarbon with no room above stays
  unplaced and is reported.
