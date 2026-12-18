# Volve sample project - data notice

**Volve field data © Equinor and former Volve licence partners (Equinor Open Data Licence).**

The Volve data set was released by Equinor and the former Volve licence partners
(ExxonMobil E&P Norway AS, Bayerngas Norge AS) under the *Equinor Open Data
Licence* (https://www.equinor.com/energy/volve-data-sharing). Use of the data
requires this attribution. The files in this folder are derived from public
mirrors of that release; they are a modified subset and not the original data.

## Sources

| What | Repository (commit) | Files |
|---|---|---|
| Composite logs F-1 A/B/C, F-11 A/B, 15/9-19 SR; F-4 logs (CSV); F-12 survey; 15/9-19 A core | https://github.com/andymcdgeo/petrophysics-python-series (b6bcfb17f026e8b612cf64ed24d408bb69290d4e) | `Data/Volve/*.LAS`, `Data/VolveWells.csv`, `Data/Volve/15_9-F-12_Survey_Data.csv`, `Data/15_9-19A-CORE.csv` |
| Official well picks (NPD/Equinor) | https://github.com/yohanesnuwara/volve-machine-learning (3b089e0e50fc69207b84616c6cb364b5c5ca2960) | `Volve_well_picks_modified.csv` |
| Equinor CPI (interpreted) log, 15/9-19 SR | https://github.com/yohanesnuwara/formation-evaluation (30fe15c909f7d683c5ea4c64f401402838386ac9) | `data/volve/15_9-19_SR_CPI.las` |
| Eclipse simulation grid and properties | https://github.com/dabiged/Volve2OPM (8c724cfca4ec44c0a95ed880d7473eefae0a531a) | `Includes/GRID_postF1B_Nov2013_locupd_12112013.grdecl`, `ACTNUM_2013`, `PHIF_NW`, `KLOGH_NW`, `SWIRR_NW` |

The Volve2OPM repository states its own content (the OPM adaptation) is under
CC BY-NC-SA 4.0; the grid files used here are unchanged Equinor Volve deck
includes, converted to ROFF.

Rebuild everything with `python scripts/prepare_samples.py --fetch --only volve`.

## Modifications

* **Well names** normalised to `15/9-F-11 A` style across picks, LAS headers and CSV
  (country prefix `NO ` dropped, underscores to spaces).
* **Picks** (`tops.csv`): the "pilot" stub 15/9-F-12 pilot (three shallow picks only) is
  dropped; exact duplicate rows removed; the Volve-local qualifier "VOLVE" removed from
  pick names (`Hugin Fm. VOLVE Top` -> `Hugin Fm. Top`, `Heather Fm. Sand VOLVE Top` ->
  `Heather Fm. Sand Top`); TVDSS sign flipped to positive-down. Other columns
  (OBS, QLF, TWT, DIP, AZI, INTRP) are not carried over.
* **Wellheads** (`wellheads.csv`): x, y = coordinates of the shallowest pick of each
  wellbore (the top hole is vertical); KB = median(TVD - TVDSS) of its picks.
* **Trajectories**: only 15/9-F-12 has a public deviation survey (`trajectories/15_9-F-12.csv`,
  unchanged); LogAtlas computes it by minimum curvature. Every other wellbore's path is
  *approximated* by straight segments between its pick coordinates (flagged in the app).
  Check of the F-12 survey against its picks: {'max |dTVDSS| m': 15.4, 'max horizontal miss m': 28.5, 'picks compared': 15}.
* **Logs**: wells with logs: 15/9-F-1 A, 15/9-F-1 B, 15/9-F-1 C, 15/9-F-11 A, 15/9-F-11 B, 15/9-19 SR, 15/9-F-4. Each is trimmed to 150 m MD above the
  shallowest Draupne/Heather/Hugin pick down to the last valid sample, keeping the native
  sampling and a curated curve set (GR, density, neutron, sonic, deep/medium resistivity,
  caliper, PEF where present); rewritten as LAS 2.0 with 5 significant digits. The 15/9-19 SR
  composite neutron is converted from percent to v/v. 15/9-F-7 (logs above 1100 m only) is
  kept as a picks-only well. All other wellbores are picks-only (no public logs).
* **Quick-look petrophysics** (curves VSH, PHIT, PHIE, SW, KLOGH, NET; *LogAtlas quick-look,
  not Equinor's interpretation*), computed per sample:
  * VSH = (GR - GRclean)/(GRshale - GRclean), clipped to 0-1; GRclean = P5 of GR in the
    trimmed interval; GRshale = the larger of P95 of GR excluding the radioactive Draupne
    shale and the median GR of the Heather Fm. shale (per well; values in each LAS header
    ~Other section).
  * PHIT = (rho_ma - RHOB)/(rho_ma - rho_fl), rho_ma = 2.65, rho_fl = 1.0 g/cm3, clipped
    0-0.45; set missing where |DRHO| > 0.15 g/cm3 or caliper exceeds bit size by > 2 in.
    The neutron is not used (mixed LWD/wireline tools and units; light-oil effects).
  * PHIE = PHIT - VSH * PHIT_shale, PHIT_shale = median PHIT where VSH > 0.8 in that well.
  * SW = (a Rw / (PHIT^m Rt))^(1/n), Archie with a = 1.0, m = 2.0, n = 2.0,
    Rw = 0.035 ohm.m (consistent with the lowest apparent water resistivity in clean water-bearing
    Hugin sand), Rt = deep resistivity; clipped 0-1. No shale correction.
  * KLOGH = 10^(0.1743 * PHIE[%] -1.5561) mD, clipped 0.01-20000: least-squares fit
    of log10 horizontal gas permeability against porosity of the 557 public 15/9-19 A core plugs.
  * NET = 1 where VSH <= 0.5 and PHIE >= 0.1, else 0.
  * 15/9-19 SR: Equinor's CPI curves replace the quick-look where available: PHIF (mapped to
    PHIE by LogAtlas), SW, KLOGH, SAND_FLAG (mapped to NET). VSH and PHIT stay quick-look.
* **Grid** (`grid/`, optional): Eclipse corner-point geometry with the 2013 ACTNUM, and the
  PORO (PHIF_NW), PERMX (KLOGH_NW) and SWL (SWIRR_NW) properties converted unchanged to ROFF
  with xtgeo. Rebuild with `python scripts/fetch_sample_grids.py`.

## Caveats for saturation-height fitting and volumes

The quick-look curves are good enough to exercise the workflow, not to book volumes:

* **SW is on a total-porosity basis.** It is Archie on PHIT with no shale term, so it is a fraction of
  the *total* pore volume: pair it with PHIT (LogAtlas does so by default), never with PHIE. Above
  3200 m TVDSS the log hydrocarbon pore thickness is 9 % lower with PHIE x (1 - SW) than with
  PHIT x (1 - SW) (mean VSH 0.27). The shipped grid porosity PHIF is *effective*: grid volumes on
  PHIF need an effective-porosity Sw (Simandoux, Indonesia or Waxman-Smits converted to the effective
  basis), or a total-porosity grid property; LogAtlas warns when a total-basis function is applied with
  PHIF. On 15/9-19 SR SW is Equinor's CPI curve and PHIE is CPI PHIF, so the basis of that well may differ.
* **Fluid density 1.0 g/cm3 in the oil leg.** PHIT from density assumes water-filled pores; light oil
  in the flushed zone makes the true porosity somewhat lower than PHIT in the oil leg (no hydrocarbon
  correction was made).
* **KLOGH is a gas-permeability transform.** It is fitted on horizontal core *gas* permeability
  (CKHG, not Klinkenberg-corrected) against *core* porosity, but applied to log PHIE: two porosity
  definitions are mixed, and liquid permeability is overstated, most at low permeability where the
  Klinkenberg correction is largest.
* **Rw** comes from the lowest apparent water resistivity, which assumes clean, fully water-bearing
  sand was logged.
