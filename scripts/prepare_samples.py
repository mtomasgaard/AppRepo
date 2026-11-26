#!/usr/bin/env python
"""Build the bundled sample projects data/volve and data/drogon from public raw data.

    python scripts/prepare_samples.py                 # use data/_raw as it is
    python scripts/prepare_samples.py --fetch         # first clone the public sources (needs network once)
    python scripts/prepare_samples.py --only volve --no-grid

Raw layout (``--raw``, default ``data/_raw``, git-ignored): one folder per
public GitHub repository, ``<raw>/<owner>/<repo>`` (see ``SOURCES``). ``--fetch``
creates them as blob-less clones and checks out only the files used here.

Re-running overwrites the generated files in the sample folders. Every
modification of the source data is listed in the generated NOTICE.md files.
Grids need the optional ``xtgeo`` package; everything else needs only the core
dependencies plus lasio.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from logatlas.io.rmswell import read_rms_well, write_rms_well  # noqa: E402
from logatlas.io.trajectory import minimum_curvature, simplify_path  # noqa: E402

# repository -> (url, files used)
SOURCES: dict[str, tuple[str, list[str]]] = {
    "andymcdgeo/petrophysics-python-series": (
        "https://github.com/andymcdgeo/petrophysics-python-series",
        [
            "Data/Volve/15_9-F-1A.LAS", "Data/Volve/15_9-F-1B.LAS", "Data/Volve/15_9-F-1C.LAS",
            "Data/Volve/15_9-F-11A.LAS", "Data/Volve/15_9-F-11B.LAS", "Data/Volve/15-9-19_SR_COMP.las",
            "Data/VolveWells.csv", "Data/Volve/15_9-F-12_Survey_Data.csv", "Data/15_9-19A-CORE.csv", "LICENSE",
        ],
    ),
    "yohanesnuwara/volve-machine-learning": (
        "https://github.com/yohanesnuwara/volve-machine-learning", ["Volve_well_picks_modified.csv"],
    ),
    "yohanesnuwara/formation-evaluation": (
        "https://github.com/yohanesnuwara/formation-evaluation", ["data/volve/15_9-19_SR_CPI.las"],
    ),
    "dabiged/Volve2OPM": (
        "https://github.com/dabiged/Volve2OPM",
        [
            "VOLVE_2020.DATA", "LICENSE.md", "Includes/GRID_postF1B_Nov2013_locupd_12112013.grdecl",
            "Includes/ACTNUM_2013", "Includes/PHIF_NW", "Includes/KLOGH_NW", "Includes/SWIRR_NW",
        ],
    ),
    "equinor/xtgeo-testdata": (
        "https://github.com/equinor/xtgeo-testdata",
        [
            "LICENSE.md", "wells/drogon/1", "3dgrids/drogon/2/geogrid.roff", "3dgrids/drogon/2/geogrid--phit.roff",
            "3dgrids/drogon/2/geogrid--facies.roff", "polygons/drogon/1/outline.pol", "polygons/drogon/2/drogon_boundary.pol",
        ],
    ),
    "equinor/webviz-subsurface-testdata": (
        "https://github.com/equinor/webviz-subsurface-testdata", ["observed_data/drogon_well_picks/wellpicks.csv"],
    ),
}
GRID_REPOS = ("dabiged/Volve2OPM", "equinor/xtgeo-testdata")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ fetching
def _git(args: list[str], cwd: Path | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True)


def fetch(raw: Path, repos: tuple[str, ...] | None = None) -> None:
    """Blob-less clone of each source repo and checkout of only the files used.

    Uses anonymous HTTPS git (network needed once). Large files (the 68 MB
    Volve grid) can take minutes; a failed checkout is retried once after 5 s.
    """
    for repo, (url, paths) in SOURCES.items():
        if repos and repo not in repos:
            continue
        dest = raw / repo
        if not (dest / ".git").exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            log(f"cloning {url}")
            _git(["clone", "--filter=blob:none", "--no-checkout", url, str(dest)])
            _git(["config", "gc.auto", "0"], cwd=dest)
        for p in paths:
            if (dest / p).exists():
                continue
            for attempt in (1, 2):
                try:
                    log(f"  checkout {repo}/{p}")
                    _git(["checkout", "HEAD", "--", p], cwd=dest)
                    break
                except subprocess.CalledProcessError:
                    if attempt == 2:
                        raise
                    time.sleep(5)


def source_commit(raw: Path, repo: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(raw / repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def folder_size(path: Path, pattern: str = "**/*") -> int:
    return sum(f.stat().st_size for f in path.glob(pattern) if f.is_file())


def mb(n: int) -> str:
    return f"{n / 1e6:.2f} MB"


# ====================================================================== VOLVE
VOLVE_ATTRIBUTION = "Volve field data © Equinor and former Volve licence partners (Equinor Open Data Licence)"
VOLVE_RESERVOIR_PICKS = ("Draupne Fm.", "Heather Fm.", "Hugin Fm.")
VOLVE_FOCUS = ["Draupne Fm.", "Heather Fm.", "Heather Fm. Sand", "Hugin Fm.", "Sleipner Fm.", "Skagerrak Fm."]

# Quick-look petrophysics constants (documented in data/volve/NOTICE.md)
RHO_MA = 2.65  # g/cm3, quartz sandstone matrix
RHO_FL = 1.00  # g/cm3, pore fluid (water-based mud filtrate)
ARCHIE_A, ARCHIE_M, ARCHIE_N = 1.0, 2.0, 2.0
RW = 0.035  # ohm.m at reservoir temperature
VSH_NET_MAX, PHIE_NET_MIN = 0.5, 0.10
WINDOW_ABOVE = 150.0  # m MD above the shallowest of Draupne/Heather/Hugin


def volve_name(s: str) -> str:
    """'NO 15/9-F-11 A' / 'NO_15/9-19_SR' / '15/9-F-11 A' -> '15/9-F-11 A'."""
    s = str(s).replace("_", " ").strip()
    if s.upper().startswith("NO "):
        s = s[3:]
    return " ".join(s.split())


def volve_pick_name(s: str) -> str:
    """Drop the Volve-local 'VOLVE' qualifier: 'Hugin Fm. VOLVE Top' -> 'Hugin Fm. Top'."""
    return " ".join(str(s).replace(" VOLVE", "").split())


def read_volve_picks(raw: Path) -> pd.DataFrame:
    p = pd.read_csv(raw / "yohanesnuwara/volve-machine-learning/Volve_well_picks_modified.csv")
    p["well"] = p["WELL"].map(volve_name)
    p = p[~p["well"].str.contains("pilot", case=False)]
    p["pick"] = p["PICKS"].map(volve_pick_name)
    out = pd.DataFrame({
        "well": p["well"], "pick": p["pick"], "md": p["DEPTH"], "tvd": p["TVD"],
        "tvdss": -p["TVDSS"],  # source is elevation (negative down) -> positive down
        "x": p["EASTING"], "y": p["NORTHING"],
    }).dropna(subset=["md"])
    return out.drop_duplicates(subset=["well", "pick", "md"]).reset_index(drop=True)


def gr_endmembers(df: pd.DataFrame, picks: pd.DataFrame) -> tuple[float, float]:
    """Clean-sand and shale GR for one well.

    Clean: P5 of GR in the trimmed interval. Shale: the larger of (a) P95 of GR in the
    interval excluding the radioactive ("hot") Draupne shale and (b) the median GR of the
    Heather Fm. shale above the Hugin sand - (b) matters in horizontal wells whose
    interval is nearly all reservoir sand, where (a) would fall inside the sand range.
    """
    gr = df["GR"]
    md = df["MD"]
    first = picks.groupby("pick")["md"].min()

    def interval(top: str, bases: tuple[str, ...]) -> pd.Series:
        if top not in first.index:
            return pd.Series(False, index=df.index)
        t = first[top]
        below = [first[b] for b in bases if b in first.index and first[b] > t]
        return (md >= t) & (md < (min(below) if below else t))

    draupne = interval("Draupne Fm. Top", ("Heather Fm. Top", "Heather Fm. Sand Top", "Hugin Fm. Top"))
    heather = interval("Heather Fm. Top", ("Heather Fm. Sand Top", "Hugin Fm. Top"))
    gr_clean = float(np.nanpercentile(gr.dropna(), 5))
    gr_shale = float(np.nanpercentile(gr[~draupne].dropna(), 95))
    if gr[heather].notna().sum() >= 20:
        gr_shale = max(gr_shale, float(gr[heather].median()))
    return gr_clean, gr_shale


def quicklook(df: pd.DataFrame, gr_cl: float, gr_sh: float, kcoef: tuple[float, float]) -> dict[str, np.ndarray]:
    """Transparent quick-look evaluation (see NOTICE.md for the method)."""
    gr = df["GR"].to_numpy(float)
    vsh = np.clip((gr - gr_cl) / (gr_sh - gr_cl), 0, 1)
    rhob = df["RHOB"].to_numpy(float)
    phit = np.clip((RHO_MA - rhob) / (RHO_MA - RHO_FL), 0, 0.45)
    bad = np.zeros(len(df), dtype=bool)
    if "DRHO" in df:
        bad |= np.abs(df["DRHO"].to_numpy(float)) > 0.15
    if "CALI" in df and "BS" in df:
        bad |= (df["CALI"].to_numpy(float) - df["BS"].to_numpy(float)) > 2.0
    phit[bad] = np.nan
    shale = vsh > 0.8
    phi_sh = float(np.clip(np.nanmedian(phit[shale]), 0.0, 0.2)) if np.isfinite(phit[shale]).sum() > 20 else 0.12
    phie = np.clip(phit - vsh * phi_sh, 0, 0.45)
    rt = df["RDEP"].to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        sw = ((ARCHIE_A * RW) / (np.power(phit, ARCHIE_M) * rt)) ** (1 / ARCHIE_N)
    sw = np.where(phit > 0.02, np.clip(sw, 0, 1), np.nan)
    klogh = np.clip(10 ** (kcoef[0] * phie * 100 + kcoef[1]), 0.01, 20000)
    klogh[~np.isfinite(phie)] = np.nan
    net = np.where(np.isfinite(vsh) & np.isfinite(phie), ((vsh <= VSH_NET_MAX) & (phie >= PHIE_NET_MIN)).astype(float), np.nan)
    return {"VSH": vsh, "PHIT": phit, "PHIE": phie, "SW": sw, "KLOGH": klogh, "NET": net, "_phi_sh": phi_sh}


def core_poro_perm(raw: Path) -> tuple[float, float, int]:
    """log10(k_horizontal_gas) = a * CPOR[%] + b from the public 15/9-19 A core data."""
    c = pd.read_csv(raw / "andymcdgeo/petrophysics-python-series/Data/15_9-19A-CORE.csv")
    c = c[(c["CKHG"] > 0) & c["CPOR"].notna()]
    a, b = np.polyfit(c["CPOR"], np.log10(c["CKHG"]), 1)
    return float(a), float(b), len(c)


CURVE_DESCR = {
    "GR": "Gamma ray (raw composite)", "RHOB": "Bulk density (raw composite)", "DEN": "Bulk density (raw composite)",
    "NPHI": "Neutron porosity (raw composite)", "NEU": "Neutron porosity (raw composite)", "DT": "Compressional slowness",
    "AC": "Compressional slowness", "RD": "Deep resistivity", "RT": "Deep resistivity", "RDEP": "Deep resistivity",
    "RM": "Medium resistivity", "RMED": "Medium resistivity", "CALI": "Caliper", "PEF": "Photoelectric factor",
    "VSH": "LogAtlas quick-look, not Equinor's interpretation: linear GR index",
    "PHIT": "LogAtlas quick-look, not Equinor's interpretation: density porosity (rho_ma 2.65, rho_fl 1.0)",
    "PHIE": "LogAtlas quick-look, not Equinor's interpretation: PHIT - VSH*PHIT_shale",
    "SW": "LogAtlas quick-look, not Equinor's interpretation: Archie a=1 m=2 n=2 Rw=0.035",
    "KLOGH": "LogAtlas quick-look, not Equinor's interpretation: core poro-perm transform on PHIE",
    "NET": "LogAtlas quick-look, not Equinor's interpretation: VSH<=0.5 and PHIE>=0.10",
    "PHIF": "Equinor CPI final porosity", "CPI_SW": "Equinor CPI water saturation", "CPI_KLOGH": "Equinor CPI horizontal permeability",
    "CPI_VSH": "Equinor CPI shale volume", "SAND_FLAG": "Equinor CPI sand flag",
}
UNITS = {"GR": "API", "RHOB": "g/cm3", "DEN": "g/cm3", "NPHI": "v/v", "NEU": "v/v", "DT": "us/ft", "AC": "us/ft",
         "RD": "ohm.m", "RT": "ohm.m", "RDEP": "ohm.m", "RM": "ohm.m", "RMED": "ohm.m", "CALI": "in", "PEF": "b/e",
         "VSH": "v/v", "PHIT": "v/v", "PHIE": "v/v", "SW": "v/v", "KLOGH": "mD", "NET": "", "PHIF": "v/v",
         "SAND_FLAG": ""}


def write_las(path: Path, well: str, md: np.ndarray, curves: dict[str, np.ndarray], kb: float, comment: str) -> None:
    import lasio

    las = lasio.LASFile()
    las.well["WELL"].value = well
    las.well["FLD"].value = "VOLVE"
    las.well["COMP"].value = "Equinor (data); LogAtlas sample preparation"
    las.well["NULL"].value = -999.25
    las.well.append(lasio.HeaderItem("EKB", unit="M", value=round(kb, 2), descr="Depth reference elevation above MSL"))
    las.other = comment
    las.append_curve("DEPT", md, unit="M", descr="Measured depth")
    for name, v in curves.items():
        las.append_curve(name, np.where(np.isfinite(v), v, -999.25), unit=UNITS.get(name, ""), descr=CURVE_DESCR.get(name, ""))
    with open(path, "w") as fh:
        las.write(fh, version=2.0, wrap=False, fmt="%.5g", column_fmt={0: "%.4f"})


def build_volve(raw: Path, out: Path, with_grid: bool) -> dict:
    import lasio

    warnings.filterwarnings("ignore")
    report: dict = {}
    for sub in ("wells", "trajectories"):
        shutil.rmtree(out / sub, ignore_errors=True)
        (out / sub).mkdir(parents=True, exist_ok=True)
    picks = read_volve_picks(raw)
    picks[["well", "pick", "md", "tvd", "tvdss", "x", "y"]].to_csv(out / "tops.csv", index=False, float_format="%.2f")

    # wellheads: x, y of the shallowest pick (top hole is vertical), KB = TVD - TVDSS
    heads = []
    for w, g in picks.groupby("well", sort=False):
        g = g.sort_values("md")
        heads.append({"well": w, "x": g["x"].iloc[0], "y": g["y"].iloc[0], "kb": float(np.median(g["tvd"] - g["tvdss"]))})
    heads = pd.DataFrame(heads)
    heads.to_csv(out / "wellheads.csv", index=False, float_format="%.2f")
    kb_of = dict(zip(heads["well"], heads["kb"]))

    # F-12 deviation survey (only public survey) -> trajectories/
    sv = pd.read_csv(raw / "andymcdgeo/petrophysics-python-series/Data/Volve/15_9-F-12_Survey_Data.csv", encoding="utf-8-sig")
    sv.to_csv(out / "trajectories" / "15_9-F-12.csv", index=False)
    h = heads.set_index("well").loc["15/9-F-12"]
    t = minimum_curvature(sv["md"], sv["inc"], sv["azi"], h["x"], h["y"], h["kb"])
    pk = picks[picks["well"] == "15/9-F-12"]
    px, py, pz = t.interpolate(pk["md"].to_numpy())
    report["F-12 survey vs picks"] = {
        "max |dTVDSS| m": round(float(np.max(np.abs(pz - pk["tvdss"]))), 2),
        "max horizontal miss m": round(float(np.max(np.hypot(px - pk["x"], py - pk["y"]))), 2),
        "picks compared": len(pk),
    }

    # logs
    kcoef = core_poro_perm(raw)
    report["core poro-perm"] = f"log10(K) = {kcoef[0]:.5f}*PHI[%] {kcoef[1]:+.5f} (n={kcoef[2]} plugs, 15/9-19 A)"
    D = raw / "andymcdgeo/petrophysics-python-series/Data"
    las_sources = {
        "15/9-F-1 A": D / "Volve/15_9-F-1A.LAS", "15/9-F-1 B": D / "Volve/15_9-F-1B.LAS",
        "15/9-F-1 C": D / "Volve/15_9-F-1C.LAS", "15/9-F-11 A": D / "Volve/15_9-F-11A.LAS",
        "15/9-F-11 B": D / "Volve/15_9-F-11B.LAS", "15/9-19 SR": D / "Volve/15-9-19_SR_COMP.las",
    }
    frames: dict[str, pd.DataFrame] = {}
    for w, f in las_sources.items():
        d = lasio.read(str(f)).df().reset_index()
        d = d.rename(columns={d.columns[0]: "MD"})
        frames[w] = d
    vw = pd.read_csv(D / "VolveWells.csv")
    frames["15/9-F-4"] = vw[vw["WELL"] == "15/9-F-4"].drop(columns="WELL").rename(columns={"DEPTH": "MD"}).reset_index(drop=True)

    # 15/9-19 SR: Equinor CPI (interpreted) log, merged onto the composite's depth sampling
    cpi = lasio.read(str(raw / "yohanesnuwara/formation-evaluation/data/volve/15_9-19_SR_CPI.las")).df().reset_index()
    cpi = cpi.rename(columns={cpi.columns[0]: "MD"})

    summary = []
    for w, d in frames.items():
        d = d.rename(columns={"DEN": "RHOB", "NEU": "NPHI", "AC": "DT", "RD": "RDEP", "RM": "RMED", "ACS": "DTS"})
        if "RDEP" not in d and "RT" in d:
            d = d.rename(columns={"RT": "RDEP"})
        if d["NPHI"].max() > 2:  # 15/9-19 SR composite neutron is in percent
            d["NPHI"] = d["NPHI"] / 100
        p = picks[picks["well"] == w]
        res_tops = p[p["pick"].isin([f"{n} Top" for n in VOLVE_RESERVOIR_PICKS])]["md"]
        start = float(res_tops.min()) - WINDOW_ABOVE
        raw_curves = [c for c in ("GR", "RHOB", "NPHI", "DT", "RDEP", "RMED", "CALI", "PEF") if c in d]
        valid = d[raw_curves].notna().any(axis=1)
        td = float(d.loc[valid, "MD"].max())
        d = d[(d["MD"] >= start) & (d["MD"] <= td)].reset_index(drop=True)
        gr_cl, gr_sh = gr_endmembers(d, p)
        ql = quicklook(d, gr_cl, gr_sh, kcoef[:2])
        phi_sh = ql.pop("_phi_sh")
        curves = {c: d[c].to_numpy(float) for c in raw_curves}
        provenance = "VSH, PHIT, PHIE, SW, KLOGH, NET: LogAtlas quick-look"
        if w == "15/9-19 SR":
            j = np.searchsorted(cpi["MD"].to_numpy(), d["MD"].to_numpy())
            j = np.clip(j, 1, len(cpi) - 1)
            near = np.where(np.abs(cpi["MD"].to_numpy()[j - 1] - d["MD"].to_numpy()) <= np.abs(cpi["MD"].to_numpy()[j] - d["MD"].to_numpy()), j - 1, j)
            ok = np.abs(cpi["MD"].to_numpy()[near] - d["MD"].to_numpy()) < 0.05
            take = lambda c: np.where(ok, cpi[c].to_numpy(float)[near], np.nan)  # noqa: E731
            for k in ("VSH", "PHIT", "SW", "KLOGH", "NET"):
                curves[k] = ql[k]
            # Equinor's interpretation replaces the quick-look where it exists
            curves["PHIF"] = take("PHIF")
            curves["SW"] = take("SW")
            curves["KLOGH"] = take("KLOGH")
            curves["SAND_FLAG"] = take("SAND_FLAG")
            del curves["NET"]
            provenance = "PHIF (->PHIE), SW, KLOGH, SAND_FLAG (->NET): Equinor CPI; VSH, PHIT: LogAtlas quick-look"
            ql_used = {"VSH": ql["VSH"], "PHIE": take("PHIF")}
        else:
            curves.update(ql)
            ql_used = ql
        fname = out / "wells" / (w.replace("/", "_").replace(" ", "") + ".las")
        write_las(fname, w, d["MD"].to_numpy(), curves, kb_of.get(w, 0.0),
                  f"LogAtlas sample. Trimmed to {start:.1f}-{td:.1f} m MD. GR clean/shale {gr_cl:.1f}/{gr_sh:.1f} API, "
                  f"shale porosity {phi_sh:.3f}. {provenance}.")
        # sanity numbers in Hugin
        hp = p[p["pick"].isin(["Hugin Fm. Top", "Hugin Fm. Base", "Sleipner Fm. Top", "Skagerrak Fm. Top", "Heather Fm. Top", "Smith Bank Fm. Top"])]
        summary.append({"well": w, "from": round(start, 1), "to": round(td, 1), "rows": len(d), "GRcl": round(gr_cl, 1), "GRsh": round(gr_sh, 1),
                        "phi_sh": round(phi_sh, 3), "file_MB": round(fname.stat().st_size / 1e6, 2), "provenance": provenance})
    report["log wells"] = summary
    report["volve wells+tops size"] = mb(folder_size(out / "wells") + (out / "tops.csv").stat().st_size + (out / "wellheads.csv").stat().st_size + folder_size(out / "trajectories"))

    # manifest
    manifest = {
        "name": "Volve (North Sea)",
        "description": "Equinor's Volve oil field (Norwegian North Sea, block 15/9): 33 wellbores with official well picks, "
                       "7 with trimmed composite logs, quick-look petrophysics and the reservoir simulation grid.",
        "attribution": VOLVE_ATTRIBUTION,
        "crs": "ED50 / UTM zone 31N (EPSG:23031)",
        "zonation": {"source": "tops", "exclude": ["Seabed", "SHETLAND GP."]},
        "focusZones": VOLVE_FOCUS,
        "curves": {
            "PHIE": {"description": "Effective porosity. LogAtlas quick-look (not Equinor's interpretation) except 15/9-19 SR, where it is Equinor's CPI PHIF."},
            "SW": {"description": "Water saturation. LogAtlas quick-look Archie (not Equinor's interpretation) except 15/9-19 SR (Equinor CPI)."},
            "KLOGH": {"description": "Horizontal permeability. LogAtlas quick-look core poro-perm transform (not Equinor's interpretation) except 15/9-19 SR (Equinor CPI)."},
            "VSH": {"description": "Shale volume. LogAtlas quick-look linear GR index (not Equinor's interpretation)."},
            "PHIT": {"description": "Total porosity. LogAtlas quick-look density porosity (not Equinor's interpretation)."},
            "NET": {"description": "Net flag. LogAtlas quick-look VSH<=0.5 and PHIE>=0.10 (not Equinor's interpretation) except 15/9-19 SR (Equinor CPI sand flag)."},
        },
    }
    if with_grid:
        try:
            report["grid"] = build_volve_grid(raw, out, picks, manifest)
        except ImportError:
            log("xtgeo not installed: Volve grid skipped")
    elif (out / "project.json").exists():
        old = json.loads((out / "project.json").read_text())
        if "grid" in old:
            manifest["grid"] = old["grid"]
    (out / "project.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_volve_notice(raw, out, report, kcoef)
    return report


def build_volve_grid(raw: Path, out: Path, picks: pd.DataFrame, manifest: dict) -> dict:
    """Eclipse corner-point grid + ACTNUM + PHIF/KLOGH/SWIRR -> ROFF, with a coordinate/depth check."""
    import xtgeo

    src = raw / "dabiged/Volve2OPM/Includes"
    gdir = out / "grid"
    shutil.rmtree(gdir, ignore_errors=True)
    gdir.mkdir(parents=True)
    grid = xtgeo.grid_from_file(src / "GRID_postF1B_Nov2013_locupd_12112013.grdecl", fformat="grdecl")
    act = xtgeo.gridproperty_from_file(src / "ACTNUM_2013", fformat="grdecl", name="ACTNUM", grid=grid)
    grid.set_actnum(act)
    grid.to_file(gdir / "volve.roff", fformat="roff")
    props = []
    for kw, fname, curve in (("PORO", "PHIF_NW", "PHIE"), ("PERMX", "KLOGH_NW", "KLOGH"), ("SWL", "SWIRR_NW", None)):
        name = {"PHIF_NW": "PHIF", "KLOGH_NW": "KLOGH", "SWIRR_NW": "SWIRR"}[fname]
        prop = xtgeo.gridproperty_from_file(src / fname, fformat="grdecl", name=kw, grid=grid)
        prop.name = name
        prop.to_file(gdir / f"volve--{name.lower()}.roff", fformat="roff", name=name)
        props.append({"name": name, "file": f"grid/volve--{name.lower()}.roff", "curve": curve})

    # --- coordinate & depth check against the Hugin picks
    geo = grid.get_geometrics(return_dict=True)
    xyz = grid.get_xyz(asmasked=True)
    mask = np.ma.getmaskarray(xyz[0].values)
    cx, cy, cz = (np.ma.filled(a.values, np.nan) for a in xyz)
    dz = np.ma.filled(grid.get_dz(asmasked=True).values, np.nan)
    ctop, cbot = cz - dz / 2, cz + dz / 2
    ii, jj = np.nonzero(~mask.all(axis=2))  # columns with at least one active cell
    colx = np.nanmean(np.where(mask, np.nan, cx), axis=2)[ii, jj]
    coly = np.nanmean(np.where(mask, np.nan, cy), axis=2)[ii, jj]
    rows = []
    for w, g in picks.groupby("well"):
        first = lambda n: g[g["pick"] == n].sort_values("md").head(1)  # noqa: E731
        top, sand = first("Hugin Fm. Top"), first("Heather Fm. Sand Top")
        base = g[g["pick"] == "Hugin Fm. Base"].sort_values("md").head(1)
        if top.empty:
            continue
        t = top.iloc[0]
        d = np.hypot(colx - t["x"], coly - t["y"])
        c = int(np.argmin(d))
        if d[c] > 60:  # pick outside the active grid
            rows.append({"well": w, "inside": False})
            continue
        i, j = ii[c], jj[c]
        act = ~mask[i, j]
        r = {"well": w, "inside": True, "hugin_top": float(t["tvdss"]),
             "grid_top": float(np.nanmin(ctop[i, j][act])), "grid_base": float(np.nanmax(cbot[i, j][act]))}
        r["dtop"] = r["hugin_top"] - r["grid_top"]
        if not sand.empty:
            r["heather_sand_top"] = float(sand.iloc[0]["tvdss"])
        if not base.empty:
            r["hugin_base"] = float(base.iloc[0]["tvdss"])
            r["dbase"] = r["hugin_base"] - r["grid_base"]
        rows.append(r)
    chk = pd.DataFrame(rows)
    inside = chk[chk["inside"]]

    def stats(col):
        v = inside[col].dropna() if col in inside else pd.Series(dtype=float)
        return {"n": int(len(v)), "median": round(float(v.median()), 1), "P10": round(float(v.quantile(0.1)), 1),
                "P90": round(float(v.quantile(0.9)), 1)} if len(v) else None

    evidence = {
        "grid xy extent (active)": [round(geo["xmin"]), round(geo["xmax"]), round(geo["ymin"]), round(geo["ymax"])],
        "grid depth extent": [round(geo["zmin"], 1), round(geo["zmax"], 1)],
        "MAPAXES": "432156.531 6476477 / 432156.531 6481452 / 437531.531 6481452 (origin + north-aligned axes, applied by xtgeo)",
        "active cells": int((~mask).sum()),
        "Hugin top picks inside the active grid": f"{len(inside)}/{len(chk)}",
        "Hugin top - grid top in pick column (m)": stats("dtop"),
        "Hugin base - grid base in pick column (m)": stats("dbase"),
        "per well": inside.round(1).to_dict(orient="records"),
    }
    manifest["grid"] = {"geometry": "grid/volve.roff", "properties": props}
    # Map every layer to Hugin Fm. only when both the top and the base of the active grid
    # match the Hugin picks (median within 5 m); otherwise leave zones out.
    st, sb = evidence["Hugin top - grid top in pick column (m)"], evidence["Hugin base - grid base in pick column (m)"]
    evidence["zones"] = "not assigned: the deck carries no layer-to-zone table and the depth check does not tie the grid to Hugin alone"
    if st and sb and abs(st["median"]) <= 5 and abs(sb["median"]) <= 5:
        manifest["grid"]["zones"] = [{"zone": "Hugin Fm.", "k0": 1, "k1": int(grid.dimensions[2])}]
        evidence["zones"] = f"all {grid.dimensions[2]} layers mapped to Hugin Fm."
    evidence["grid folder size"] = mb(folder_size(gdir))
    evidence["files"] = {f.name: mb(f.stat().st_size) for f in sorted(gdir.iterdir())}
    return evidence


def write_volve_notice(raw: Path, out: Path, report: dict, kcoef: tuple[float, float, int]) -> None:
    commits = {r: source_commit(raw, r) for r in ("andymcdgeo/petrophysics-python-series", "yohanesnuwara/volve-machine-learning",
                                                  "yohanesnuwara/formation-evaluation", "dabiged/Volve2OPM")}
    wells_with_logs = ", ".join(s["well"] for s in report["log wells"])
    text = f"""# Volve sample project - data notice

**{VOLVE_ATTRIBUTION}.**

The Volve data set was released by Equinor and the former Volve licence partners
(ExxonMobil E&P Norway AS, Bayerngas Norge AS) under the *Equinor Open Data
Licence* (https://www.equinor.com/energy/volve-data-sharing). Use of the data
requires this attribution. The files in this folder are derived from public
mirrors of that release; they are a modified subset and not the original data.

## Sources

| What | Repository (commit) | Files |
|---|---|---|
| Composite logs F-1 A/B/C, F-11 A/B, 15/9-19 SR; F-4 logs (CSV); F-12 survey; 15/9-19 A core | https://github.com/andymcdgeo/petrophysics-python-series ({commits['andymcdgeo/petrophysics-python-series']}) | `Data/Volve/*.LAS`, `Data/VolveWells.csv`, `Data/Volve/15_9-F-12_Survey_Data.csv`, `Data/15_9-19A-CORE.csv` |
| Official well picks (NPD/Equinor) | https://github.com/yohanesnuwara/volve-machine-learning ({commits['yohanesnuwara/volve-machine-learning']}) | `Volve_well_picks_modified.csv` |
| Equinor CPI (interpreted) log, 15/9-19 SR | https://github.com/yohanesnuwara/formation-evaluation ({commits['yohanesnuwara/formation-evaluation']}) | `data/volve/15_9-19_SR_CPI.las` |
| Eclipse simulation grid and properties | https://github.com/dabiged/Volve2OPM ({commits['dabiged/Volve2OPM']}) | `Includes/GRID_postF1B_Nov2013_locupd_12112013.grdecl`, `ACTNUM_2013`, `PHIF_NW`, `KLOGH_NW`, `SWIRR_NW` |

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
  Check of the F-12 survey against its picks: {report['F-12 survey vs picks']}.
* **Logs**: wells with logs: {wells_with_logs}. Each is trimmed to {WINDOW_ABOVE:.0f} m MD above the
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
  * PHIT = (rho_ma - RHOB)/(rho_ma - rho_fl), rho_ma = {RHO_MA}, rho_fl = {RHO_FL} g/cm3, clipped
    0-0.45; set missing where |DRHO| > 0.15 g/cm3 or caliper exceeds bit size by > 2 in.
    The neutron is not used (mixed LWD/wireline tools and units; light-oil effects).
  * PHIE = PHIT - VSH * PHIT_shale, PHIT_shale = median PHIT where VSH > 0.8 in that well.
  * SW = (a Rw / (PHIT^m Rt))^(1/n), Archie with a = {ARCHIE_A}, m = {ARCHIE_M}, n = {ARCHIE_N},
    Rw = {RW} ohm.m (consistent with the lowest apparent water resistivity in clean water-bearing
    Hugin sand), Rt = deep resistivity; clipped 0-1. No shale correction.
  * KLOGH = 10^({kcoef[0]:.4f} * PHIE[%] {kcoef[1]:+.4f}) mD, clipped 0.01-20000: least-squares fit
    of log10 horizontal gas permeability against porosity of the {kcoef[2]} public 15/9-19 A core plugs.
  * NET = 1 where VSH <= {VSH_NET_MAX} and PHIE >= {PHIE_NET_MIN}, else 0.
  * 15/9-19 SR: Equinor's CPI curves replace the quick-look where available: PHIF (mapped to
    PHIE by LogAtlas), SW, KLOGH, SAND_FLAG (mapped to NET). VSH and PHIT stay quick-look.
* **Grid** (`grid/`, optional): Eclipse corner-point geometry with the 2013 ACTNUM, and the
  PORO (PHIF_NW), PERMX (KLOGH_NW) and SWL (SWIRR_NW) properties converted unchanged to ROFF
  with xtgeo. Rebuild with `python scripts/fetch_sample_grids.py`.
"""
    (out / "NOTICE.md").write_text(text, encoding="utf-8")


# ===================================================================== DROGON
DROGON_ATTRIBUTION = "Drogon synthetic field © Equinor ASA, from equinor/xtgeo-testdata (LGPL-3.0-or-later)"
DROGON_MARGIN = 25.0  # m MD of position-only rows kept above and below the logged interval
DROGON_LOGS = ["MDepth", "PHIT", "KLOGH", "Sw", "VSH", "VPHYL", "Zone", "Facies", "VP", "VS", "AI", "DENS", "VPVS"]


def build_drogon(raw: Path, out: Path, with_grid: bool) -> dict:
    report: dict = {}
    X = raw / "equinor/xtgeo-testdata"
    for sub in ("wells", "trajectories", "polylines"):
        shutil.rmtree(out / sub, ignore_errors=True)
        (out / sub).mkdir(parents=True, exist_ok=True)
    wells_report = []
    zone_depths = []
    for f in sorted((X / "wells/drogon/1").glob("*.rmswell")):
        rw = read_rms_well(f)
        # trajectory over the whole hole, simplified to 0.25 m tolerance
        keep = simplify_path(rw.pos_x, rw.pos_y, rw.pos_tvdss, 0.25)
        pd.DataFrame({"MD": rw.md[keep], "X": rw.pos_x[keep], "Y": rw.pos_y[keep], "TVDSS": rw.pos_tvdss[keep]}).to_csv(
            out / "trajectories" / f"{rw.name}.csv", index=False, float_format="%.3f")
        logged = np.zeros(rw.md.size, dtype=bool)
        for c in ("PHIT", "KLOGH", "Sw", "VSH", "Facies"):
            logged |= np.isfinite(rw.curves[c].values)
        i0, i1 = np.flatnonzero(logged)[[0, -1]]
        # keep position rows (logs missing, Zone = Above/Below) around the logged interval so the
        # top of the first zone and the base of the last are real boundaries, not data edges
        i0 = int(np.searchsorted(rw.md, rw.md[i0] - DROGON_MARGIN, side="left"))
        i1 = int(np.searchsorted(rw.md, rw.md[i1] + DROGON_MARGIN, side="right")) - 1
        sl = slice(i0, i1 + 1)
        logs = {"MDepth": (rw.md[sl], None)}
        for c in DROGON_LOGS[1:]:
            logs[c] = (rw.curves[c].values[sl], rw.curves[c].codes)
        write_rms_well(out / "wells" / f"{rw.name}.rmswell", rw.name, rw.x, rw.y, rw.kb or 0.0,
                       rw.pos_x[sl], rw.pos_y[sl], rw.pos_tvdss[sl], logs, well_type=_rms_type(f))
        wells_report.append({"well": rw.name, "md": [round(float(rw.md[i0]), 1), round(float(rw.md[i1]), 1)], "rows": int(i1 - i0 + 1)})
        z = rw.curves["Zone"].values[sl]
        zone_depths.append(pd.DataFrame({"well": rw.name, "x": rw.pos_x[sl], "y": rw.pos_y[sl], "z": rw.pos_tvdss[sl], "zone": z}))
    report["wells"] = wells_report

    picks = pd.read_csv(raw / "equinor/webviz-subsurface-testdata/observed_data/drogon_well_picks/wellpicks.csv")
    picks = picks[picks["HORIZON"] != "MSL"]
    picks.to_csv(out / "tops.csv", index=False)
    shutil.copy(X / "polygons/drogon/1/outline.pol", out / "polylines" / "outline.pol")
    shutil.copy(X / "polygons/drogon/2/drogon_boundary.pol", out / "polylines" / "drogon_boundary.pol")
    shutil.copy(X / "LICENSE.md", out / "LICENSE.md")
    report["wells+tops size"] = mb(folder_size(out / "wells") + folder_size(out / "trajectories") + (out / "tops.csv").stat().st_size)

    manifest = {
        "name": "Drogon (synthetic)",
        "description": "Equinor's synthetic Drogon field: 9 wells with porosity, permeability, saturation, facies and elastic logs, "
                       "a zone log (Valysar, Therys, Volon) and a 3D geogrid with porosity and facies.",
        "attribution": DROGON_ATTRIBUTION,
        "crs": None,
        "zonation": {"source": "curve", "curve": "Zone", "exclude": ["Above", "Below"]},
        "focusZones": ["Valysar", "Therys", "Volon"],
        "polylines": [{"file": "polylines/outline.pol", "name": "Field outline", "closed": True},
                      {"file": "polylines/drogon_boundary.pol", "name": "Model boundary", "closed": True}],
    }
    if with_grid:
        try:
            report["grid"] = build_drogon_grid(raw, out, pd.concat(zone_depths, ignore_index=True), manifest)
        except ImportError:
            log("xtgeo not installed: Drogon grid skipped")
    elif (out / "project.json").exists():
        old = json.loads((out / "project.json").read_text())
        if "grid" in old:
            manifest["grid"] = old["grid"]
    (out / "project.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_drogon_notice(raw, out)
    return report


def _rms_type(path: Path) -> str:
    with open(path) as fh:
        fh.readline()
        return fh.readline().strip() or "Unknown"


def build_drogon_grid(raw: Path, out: Path, zone_samples: pd.DataFrame, manifest: dict) -> dict:
    """Copy geogrid + PHIT + FACIES; derive zone layer ranges from the ROFF subgrids,
    named by checking which well zone-log labels fall in each subgrid."""
    import xtgeo

    G = raw / "equinor/xtgeo-testdata/3dgrids/drogon/2"
    gdir = out / "grid"
    shutil.rmtree(gdir, ignore_errors=True)
    gdir.mkdir(parents=True)
    for f in ("geogrid.roff", "geogrid--phit.roff", "geogrid--facies.roff"):
        shutil.copy(G / f, gdir / f)
    grid = xtgeo.grid_from_file(gdir / "geogrid.roff")
    subgrids = grid.subgrids
    s = zone_samples[zone_samples["zone"].isin([1, 2, 3])].iloc[::4]
    pts = xtgeo.Points(s[["x", "y", "z"]].to_numpy())
    ijk = grid.get_ijk_from_points(pts, activeonly=False, zerobased=False)
    k = ijk["KZ"].to_numpy() if "KZ" in ijk else ijk.iloc[:, 2].to_numpy()
    labels = {1: "Valysar", 2: "Therys", 3: "Volon"}
    zones = []
    agreement = {}
    ok = np.isfinite(k) & (k > 0)
    for i, (sg, rng) in enumerate(subgrids.items()):
        k0, k1 = min(rng), max(rng)
        in_sg = ok & (k >= k0) & (k <= k1)
        counts = pd.Series(s["zone"].to_numpy()[in_sg]).map(labels).value_counts()
        name = counts.index[0] if len(counts) else labels[i + 1]
        agreement[sg] = {"layers": [k0, k1], "assigned": name, "well zone-log samples": counts.to_dict()}
        zones.append({"zone": name, "k0": int(k0), "k1": int(k1)})
    manifest["grid"] = {
        "geometry": "grid/geogrid.roff",
        "properties": [{"name": "PHIT", "file": "grid/geogrid--phit.roff", "curve": "PHIT"},
                       {"name": "FACIES", "file": "grid/geogrid--facies.roff", "curve": "FACIES", "discrete": True}],
        "zones": zones,
    }
    return {"subgrid check": agreement, "grid folder size": mb(folder_size(gdir)),
            "files": {f.name: mb(f.stat().st_size) for f in sorted(gdir.iterdir())}}


def write_drogon_notice(raw: Path, out: Path) -> None:
    c1 = source_commit(raw, "equinor/xtgeo-testdata")
    c2 = source_commit(raw, "equinor/webviz-subsurface-testdata")
    text = f"""# Drogon sample project - data notice

**{DROGON_ATTRIBUTION}.**

Drogon is a fully synthetic field model published by Equinor as open test data.

## Sources and licence

| What | Repository (commit) | Licence |
|---|---|---|
| Wells (`wells/drogon/1/*.rmswell`), grid (`3dgrids/drogon/2/geogrid*.roff`), polygons (`polygons/drogon/*/*.pol`) | https://github.com/equinor/xtgeo-testdata ({c1}) | LGPL-3.0-or-later - full text in `LICENSE.md` next to this file |
| Well picks (`observed_data/drogon_well_picks/wellpicks.csv`) | https://github.com/equinor/webviz-subsurface-testdata ({c2}) | not stated in that repository (published by Equinor as open example data) |

Rebuild with `python scripts/prepare_samples.py --fetch --only drogon` (grid: `python scripts/fetch_sample_grids.py`).

## Modifications

* **Wells** (`wells/*.rmswell`, RMS ASCII well format): trimmed to the logged reservoir
  interval (first to last sample with any of PHIT, KLOGH, Sw, VSH, Facies) plus 25 m MD of
  the original rows above and below it (logs missing there, Zone = Above/Below), so the
  top and base of the zoned interval are real boundaries; log SI dropped;
  kept: MDepth, PHIT, KLOGH, Sw, VSH, VPHYL, Zone, Facies, VP, VS, AI, DENS, VPVS. Values
  rewritten with 5 significant digits (coordinates 3 decimals).
* **Trajectories** (`trajectories/*.csv`): the full well paths from the original files
  (surface to TD), simplified to a 0.25 m tolerance, columns MD, X, Y, TVDSS.
* **Picks** (`tops.csv`): the `MSL` rows removed; otherwise unchanged.
* **Polylines**: `outline.pol` and `drogon_boundary.pol` copied unchanged.
* **Grid** (`grid/`): `geogrid.roff`, `geogrid--phit.roff`, `geogrid--facies.roff` copied
  unchanged. The zone names of the three ROFF subgrids (stored as subgrid_0..2) are assigned
  in `project.json` from the wells' zone logs.
"""
    (out / "NOTICE.md").write_text(text, encoding="utf-8")


# ======================================================================= main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default=str(REPO / "data" / "_raw"), help="raw source folder (default data/_raw)")
    ap.add_argument("--out", default=str(REPO / "data"), help="output folder holding volve/ and drogon/")
    ap.add_argument("--fetch", action="store_true", help="clone the public source repositories first (network)")
    ap.add_argument("--only", choices=("volve", "drogon"), help="build one sample only")
    ap.add_argument("--no-grid", action="store_true", help="skip grids (keeps an existing grid section in project.json)")
    args = ap.parse_args(argv)
    raw, out = Path(args.raw), Path(args.out)
    if args.fetch:
        fetch(raw)
    reports = {}
    if args.only in (None, "volve"):
        reports["volve"] = build_volve(raw, out / "volve", not args.no_grid)
    if args.only in (None, "drogon"):
        reports["drogon"] = build_drogon(raw, out / "drogon", not args.no_grid)
    print(json.dumps(reports, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
