# Saturation height: methods

How LogAtlas turns log water saturation into a saturation-height function and applies it to a 3D
grid. Code: `logatlas/saturation/`; endpoints `sat_*` (`logatlas/api/endpoints_saturation.py`); wire
types `frontend/src/lib/api/types.saturation.ts`. The hand-over to a simulator (SWATINIT, EQUIL, J
tables, volumes) is in [simulation-ready.md](simulation-ready.md).

## 1. Units and conventions

| Quantity | Unit | Convention |
|---|---|---|
| Depth | m TVDSS | positive **down**; "above" means a smaller number |
| Height above the FWL | m | `h = FWL - TVDSS`, positive above the FWL |
| Capillary pressure Pc | bar | water-hydrocarbon, > 0 above the FWL |
| Density | kg/m3 | reservoir conditions |
| Permeability | mD | |
| Porosity, saturation | fraction | |
| sigma cos(theta) | mN/m | numerically equal to dyne/cm |
| Gravity | 9.80665 m/s2 | |

Everything is metric. `physics.py` has helpers for psi / ft (`0.433 psi/ft` = 998.8 kg/m3).

## 2. Theory

### 2.1 Capillary pressure from buoyancy

At height `h` above the free-water level (FWL, the depth where Pc = 0):

    Pc [bar] = (rho_w - rho_hc) * g * h / 1e5

Heights and Pc are **always measured from the FWL**, never from an OWC. For a deviated well each sample
uses its own TVDSS.

### 2.2 Contacts

* **FWL** - Pc = 0. Required for anything above contact.
* **OWC / GWC** (optional) - the deepest hydrocarbon; it lies above the FWL by the rock's entry height.
  When given, Sw = 1 is forced below it and in-place volumes are counted from it. When left out, the
  entry height comes from the function itself (the `min(1, ...)` clip of the power laws, Pd of Thomeer)
  and volumes are counted from the FWL.
* **GOC** (optional) - gas above, oil between GOC and FWL.
* `hydrocarbon = "gas"` - a gas-water system with no oil leg (the GOC is then the FWL).

Contacts and fluid properties can differ per **region**: by zone, by the codes of a discrete grid property
(fault block / segment), or per well (for log-only studies). Region 0 is always the default system.

### 2.3 Gas cap (`gasCapSw`)

| Option | Above the GOC | Sw across the GOC |
|---|---|---|
| `oilWater` (**default**) | `Pc = (rho_w - rho_o) g (FWL - z)`, oil-water tension | continuous |
| `gasWater` | `Pc = (rho_w - rho_o) g (FWL - GOC) + (rho_w - rho_g) g (GOC - z)`, gas-water tension | **jumps up** |

`oilWater` is the three-phase Leverett (1941) picture for a water-wet rock with oil spreading between water
and gas: the water touches oil films, so its saturation is set by Pcow even in the gas cap. Eclipse and OPM
equilibrate this way, extrapolating the oil pressure upward. A SWATINIT made with `oilWater` is therefore
what the simulator would make itself.

With `gasWater`, Pc is continuous at the GOC but sigma cos(theta) switches from 26 to 50 mN/m, so J roughly
halves. Example: J model a = 0.3, b = -0.45, Swirr 0.05, k = 100 mD, phi = 0.2, FWL 2100 m, GOC 2050 m.
Sw is 0.216 just below the GOC and 0.273 just above it, and still 0.229 at 2040 m (the oil-leg value there
is 0.203). Use `gasWater` only when gas and water are in direct contact. `sat_setup.warnings` flags it.

Height-based functions (`sw_height`, `cuddy`, `skelt_harrison`) depend only on `FWL - z`, so the option
does not change them. A function fitted on oil-leg samples is applied unchanged in the gas cap unless the
model is fitted with `splitByFluid` and has a gas-leg function. `sat_setup` and the grid endpoints warn when
that applies.

### 2.4 The Leverett J-function

    J = Pc * sqrt(k / phi) / (sigma cos theta)                         (SI units)
    J = 3.141534 * Pc[bar] * sqrt(k[mD] / phi) / (sigma cos theta [mN/m])

The constant is `1e5 * sqrt(9.869233e-16) / 1e-3`. Its inverse, **0.318316**, is the METRIC constant of
the Eclipse / OPM `JFUNC` keyword. In FIELD units (psi) the constant is 0.216601, inverse 4.61678. The
textbook 0.21645 is a 0.07 % rounding; LogAtlas uses the exact value, so an exported J table means the same
thing to the simulator. Laboratory Pc converts to reservoir Pc with
`Pc_res = Pc_lab (sigma cos theta)_res / (sigma cos theta)_lab` (`physics.lab_to_reservoir_pc`; typical lab
values in `physics.LAB_SYSTEMS`). That conversion is not part of the fitting workflow (see section 7).

### 2.5 The function family

The normalised saturation is `Sw* = (Sw - Swirr) / (1 - Swirr)`, clipped at 1. Where a power law gives
Sw* > 1 the rock is below its entry pressure and fully water saturated. At and below the FWL every function
gives Sw = 1.

| id | Function | Predictor | Parameters |
|---|---|---|---|
| `leverett_j` | `Sw* = a J^b` (b < 0) | J | a, b, Swirr |
| `brooks_corey` | `Sw* = (Pe / Pc)^lambda = a Pc^b`, `Pe = a^(-1/b)` bar, `lambda = -b` | Pc | a, b, Swirr |
| `sw_height` | `Sw* = a h^b` | h | a, b, Swirr |
| `cuddy` | `BVW = phi Sw = a h^b` (Cuddy et al. 1993, FOIL) | h | a, b |
| `skelt_harrison` | `Sw = 1 - A exp(-(B / (h + D))^C)` | h | A, B, C, D (1 - A = Swirr) |
| `thomeer` | `Sw = 1 - (1 - Swirr) exp(-G / log10(Pc / Pd))` for Pc > Pd | Pc | Pd (bar), G, Swirr |

The "lambda" function `Sw = a Pc^-lambda + b` is Brooks-Corey with other symbols. The J power law has two
spellings that describe the same curve: `Sw* = a J^b` (log analysis) and `J = a' Sw*^b'` (core analysis,
RMS), with `b' = 1/b` and `a' = a^(-1/b)`. `a'` is the entry J. Both spellings are returned (`derived`).
RMS-style jobs use a "simplified J" `h sqrt(k/phi)` (m sqrt(mD)). It is the true J divided by
`kappa = 3.1415 (rho_w - rho_hc) g / 1e5 / (sigma cos theta)`, and the converted coefficients are returned
too (`simplifiedJ`).

## 3. Fitting on logs

### 3.1 Which samples calibrate a function

A sample calibrates its rock type when all of these hold:

* Sw, porosity (> 0) and, for a J-function, permeability (> 0) are valid;
* it lies more than `hMin` m above the depth where Sw is forced to 1 (OWC, else FWL);
* its rock type is known.

All app filters apply: wells, zones, cutoffs (including the geometry cutoffs on `INCL` / `TVDUNC`, whose
effect is reported in `filterEffect`), and manual exclusions. Weights are true vertical thickness,
`DMD x |cos(INCL)|`, or pore thickness (`weightBy = "poreVolume"`).

**Pair Sw with the porosity it was computed with.** An Sw is a fraction of the pore volume it was computed
with. Archie without a shale term is a total-porosity Sw; Simandoux and Indonesia are effective-porosity
Sw. `phi (1 - Sw)` is the hydrocarbon pore volume only when both are on the same basis. The default
porosity curve is the one whose name or description matches the basis of the default Sw curve.
`sat_setup.defaults.curves.porosityBasis` reports the basis, and `sat_fit.warnings` and the grid endpoints
warn about a mismatch (also with a grid porosity on another basis). The rule reads curve names and
descriptions (for example "total", PHIT, "Archie", "effective", PHIE / PHIF, "Simandoux"). When neither is
known, nothing is flagged.

### 3.2 Rock types

One function for all samples (`all`), one per zone, one per code of a discrete log such as facies (`curve`),
or one per permeability class (`permClass`, class bounds in mD). With `splitByFluid` the oil leg and the
gas leg get separate functions. A rock type without enough samples carries its mean log Sw as a constant.
The fit over all samples is kept as the `fallback` for codes without a function.

### 3.3 Regressions (`fit.regression`)

| Regression | What is minimised | Use it for |
|---|---|---|
| `nonlinear` (**default**) | weighted least squares on **Sw**, including the clip at 1, with a soft-L1 loss (residuals larger than `robustScale` = 0.05 s.u. count linearly) | volumes: it minimises the error in what volumes depend on |
| `sw_on_x` | line through (ln x, ln Sw*): error in Sw | comparison with other software |
| `x_on_sw` | line through (ln Sw*, ln x), inverted: error in the predictor | core Pc data (little Sw noise) |
| `rma` | reduced major axis | between the two |

Log-log lines use only samples with `Swirr < Sw < swMax` (default 0.999). Bins (`bins > 0`) replace the
samples by weighted medians in equal-width bins along ln(x), so a thick, densely sampled interval does not
outvote the rest of the column.

**Biases under Sw noise.** Without noise all four regressions return the true curve; the tests check this.
With noise in Sw they differ. Synthetic Sw-height law: a = 0.9, b = -0.5, Swirr = 0.1, 4 000 samples with
h from 0.2 to 80 m, Gaussian noise added to Sw. Hydrocarbon volume error against the truth, with Swirr
known or fitted:

| Regression | 0.03 s.u. noise | 0.06 s.u. noise | Direction |
|---|---|---|---|
| `nonlinear` | 0.0 % | -0.1 % | unbiased |
| `sw_on_x` | +0.6 % | +1.7 % | too much hydrocarbon; the swMax cut truncates the response variable |
| `x_on_sw` | -1.3 % | -5.7 % | too little hydrocarbon (slope too steep: b = -1.25 instead of -0.5 at 0.06) |
| `rma` | -0.3 % | -1.7 % | between the two |

On the synthetic wells of the tests (0.03 s.u.) the non-linear fit recovers b within 0.06, a within 15 %,
Swirr within 0.04 and the hydrocarbon pore thickness within 1 %, and its RMSE equals the noise. These
recovery claims hold for the non-linear fit only.

### 3.4 Irreducible saturation (`fit.swirr`)

Swirr is either fixed (default 0) or `"fit"`. A fitted Swirr always comes from the non-linear fit. A
log-log line cannot estimate it when Sw is noisy: `ln(Sw - Swirr)` explodes for samples near Swirr, so the
straightness (r2) of the log-log cloud is always best at Swirr = 0. Earlier versions searched Swirr below
the *minimum* Sw, so one sample read as 0 forced Swirr = 0. The log-log regressions now hold the
non-linear Swirr fixed and say so in the group's `message`. A fitted Swirr at its lower bound 0 is reported
in `message`. At its upper bound (0.98) the fit is rejected.

With Swirr = 0 a power law runs toward Sw = 0 high in the column. The grid endpoints warn when the grid Sw
falls below 0.05 with Swirr = 0. An exported J table starts at Swirr, which becomes the simulator's connate
saturation (see simulation-ready.md).

### 3.5 Goodness of fit

Reported in saturation units: bias (predicted - log), RMSE and MAE, weighted like the fit, overall, per rock
type, by height, by permeability and per well. `hcpvRatio` is the predicted over the log hydrocarbon pore
thickness, summed as `DMD x phi x (1 - Sw)` along hole. It is the number that carries through to volumes.
The r2 of the log-log line is given as well. A high r2 in log space says little about the saturation
error in good rock, where Sw is small and volumes are large.

### 3.6 FWL scan

`sat_fwl_scan` moves the FWL of one region or one well through a depth range and reports the Sw misfit
against it. With `fixedModel` the functions stay fixed; otherwise they are refitted at each step. The
minimum is the FWL the logs prefer. A flat curve means the logs do not constrain it.

## 4. Applying the model to the grid

The same model object is evaluated on log samples and on cells, so nothing is re-interpreted between the
two. Rock type on the grid comes from the grid zone, a discrete property with the same codes, or the
permeability class of the permeability property. Non-reservoir cells (porosity <= 0, or permeability <= 0
for a J-function) get Sw = 1. Undefined inputs give undefined Sw.

`integration`:

* **`cell`** (default): the pore-volume-weighted average Sw of the cell. Sw is integrated along vertical
  lines through the cell: a 2 x 2 Gauss pattern in the cell's plane, 4 x 4 in cells cut by a contact.
  Line tops and bases are interpolated bilinearly from the corners, and the lines are weighted by their
  thickness. The part of a line below the Sw = 1 depth contributes 1 exactly. The gas and the oil
  intervals above it are each integrated by Gauss-Legendre quadrature (3 nodes), split at FWL / OWC / GOC.
  The entry-height kink and Thomeer's Pd are not split at; the error there is at most about 0.001 s.u.
  Then `bulk x phi x (1 - Sw)` is the cell's exact hydrocarbon pore volume, independent of layer thickness
  (verified to 0.1 % for 1, 5 and 10 m layers).
* **`centre`**: Sw at the cell-centre depth. It is exact only where cells are thin compared with the
  transition zone, and is what a simulator honours from SWATINIT.

Lines are taken in the cell's own (i, j) coordinates, i.e. pillars are treated as vertical. For a
100 x 100 x 20 m cell whose base is offset 10 / 30 m relative to its top, the fraction above a contact is
0.500 against an exact 0.487 / 0.467. Only contact-cut cells are affected.

Companions written by `sat_grid_apply` (`outputs`): Sg, So, 1 - Sw, height above the FWL, Pc, and `swl`.
`swl` is the function `swlHeight` m above the FWL in the oil leg, never above the cell's own Sw: a
practical connate saturation for SWL. Every property records its method, model, contacts and inputs in
its provenance. When the saved contacts or model change afterwards, the property is marked **stale**
(`sat_setup.gridSaturation`, the `swatinit-provenance` check, the volumetrics notes). Only changes that
alter Sw count: contacts, densities, tensions, regions and gas-cap rule; function, rock typing and
parameters. Bo, Bg, Rs and Rv do not count.

### 4.1 QC at the wells (`sat_grid_wells`)

There are three saturations per penetrated cell:

* `swLog` - the log Sw upscaled pore-volume weighted;
* `swFunction` - the function on the log samples, upscaled the same way;
* `swGrid` - the function on the grid properties.

`swFunction - swLog` is the function's misfit at grid scale. `swGrid - swFunction` is what the property
model adds. `swGrid` is a whole-cell value, while the log average covers only the part of the cell the well
samples, so near contacts in deviated wells the two are different volumes.

## 5. Where each parameter goes in other tools

| LogAtlas | Petrel | RMS | Eclipse / OPM |
|---|---|---|---|
| FWL | free water level (contact set) | FWL in the saturation job | EQUIL item 3 (water contact) with item 4 Pcow = 0 |
| OWC | OWC contact | contact | not an EQUIL item; implied by the entry pressure / SWATINIT |
| GOC | GOC contact | contact | EQUIL item 5 |
| rhoWater, rhoOil, rhoGas | fluid densities / gradients | fluid densities | from PVT (DENSITY + PVT tables), not entered |
| sigmaCosOw | interfacial tension x cos(angle) | IFT x cos(angle) | JFUNC item 2 (ST) |
| `leverett_j` a, b | J-function coefficients (`Sw* = a J^b`) | `J = a' Sw*^b'`: a' = `derived.aInverse`, b' = `derived.bInverse`; simplified-J coefficients in `simplifiedJ` | J column of SWOF / SWFN (JTABLES.txt) with JFUNC |
| Swirr | Swirr / Swi | Swirr | first Sw of the table = connate Sw; SWL with ENDSCALE |
| Rock type | rock type / facies | facies / regions | SATNUM |
| Fluid region | contact set / segment | zones x segments | EQLNUM |
| Sw on the grid | Sw property | Sw parameter | SWATINIT |

## 6. Persistence

Contacts, fluids and the saved model live in `logatlas.saturation.json` beside `logatlas.edits.json`
(project folder, or `~/.logatlas` when read-only). The source files are never touched. Bundled samples get
suggested contacts with their reasoning (`sat_setup.notes`).

## 7. Limitations

* Drainage only: no imbibition, no hysteresis.
* No fitting from core Pc tables yet. Lab-to-reservoir Pc conversion exists in `physics.py` but is not in
  the fitting workflow; Thomeer Pd is in reservoir Pc (bar).
* `hcpvRatio`, `hcLog` and `hcPredicted` weight samples by along-hole thickness (DMD), while the fit uses
  true vertical thickness. In deviated wells the ratio weights high-angle samples differently from the fit.
* Total / effective porosity bases are read from curve names and descriptions; an undescribed curve is not
  checked.
* Grid cell geometry: vertical-pillar approximation in contact-cut cells (section 4).
* No upscaling from a fine to a coarse grid.
