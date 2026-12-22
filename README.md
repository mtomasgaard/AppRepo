# apprepo

Desktop apps for subsurface work. Each one is its own folder with its own Python package,
frontend, tests and docs. They all follow the same rules: a Svelte UI in a native window, a Python
engine behind it, **no network port**, and no view that depends on a working GPU.

| Folder | What it is | Start here |
|--------|------------|------------|
| [`logatlas/`](logatlas/) | **LogAtlas**: geospatial analysis of well logs ahead of reservoir modelling (map, log viewer, statistics, variograms, 3D, grid QC, property modelling, simulation-ready model). It includes the **seismic forward-modelling engine** (`logatlas.seismic`: elastic grid properties to angle-stack traces, 1D and PSF) | [README](logatlas/README.md), [handoff](logatlas/docs/HANDOFF.md), seismic: [README](logatlas/docs/seismic/README.md), [handoff](logatlas/docs/seismic/HANDOFF.md) |
| [`simatlas/`](simatlas/) | **SimAtlas**: reservoir simulation results (map, 3D, cross sections, time series, wells with RFT / PLT, run and ensemble comparison, quick scenarios) | [README](simatlas/README.md), [handoff](simatlas/docs/HANDOFF.md) |
| [`dashatlas/`](dashatlas/) | **DashAtlas**: interactive dashboards on a blank canvas (58 plot types, filters, linked marking) with data and visuals from the other apps; a Python version and a C# / WPF version | [README](dashatlas/README.md), [handoff](dashatlas/docs/HANDOFF.md), [porting](dashatlas/docs/PORTING.md) |

## One environment for all

```sh
python -m venv .venv                                  # in the repository root, shared by the apps
.venv/bin/pip install -e "logatlas[desktop,grid,fast]" -e "simatlas[desktop,eclipse]" -e "dashatlas[desktop,excel]"
.venv/bin/python -m logatlas --sample drogon          # or: .venv/bin/python -m simatlas --sample synthetic
```

Run each app's tests from its own folder:

```sh
cd logatlas && ../.venv/bin/python -m pytest          # LogAtlas + the seismic engine
cd simatlas && ../.venv/bin/python -m pytest          # SimAtlas
cd dashatlas && ../.venv/bin/python -m pytest         # DashAtlas
```

Each app's frontend lives in `<app>/frontend` (`npm ci && npm run check && npm run build`). The built
single-file bundle is committed (`logatlas/logatlas/web/index.html`, `simatlas/simatlas/web/index.html`,
`dashatlas/dashatlas/web/index.html`),
so Node is only needed to change the UI.

## History

Until 2026-12-18 each project lived on its own branch: LogAtlas on `claude/admiring-gauss-mhtdnd`
(at the repository root), the seismic engine on `claude/great-darwin-lg3mx7` (inside LogAtlas) and
SimAtlas on `claude/wizardly-cori-3mkmwk` (in `simatlas/`). They were merged on `main` with
LogAtlas moved into `logatlas/`; `git log --follow` traces a file across the move.
