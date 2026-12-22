# DashAtlas

Interactive dashboards for subsurface data: a blank canvas you fill with plots, text, key figures, tables and filters. 58 plot types
drawn the way the discipline draws them (composite logs, Pickett, decline, RFT, tornado, maps), shared filters and marking between tiles, and
visuals taken straight from other apps. **No local server, no port**, and nothing needs a GPU.

![Field overview](docs/img/overview.png)

![Petrophysics, dark theme](docs/img/petrophysics.png)

The same page runs on two engines that give the same answers:

| | Python | C# |
|---|---|---|
| For | a desktop app, or inside a Python sub-app | a control in a Windows (WPF) app |
| Page to engine | pywebview's JS bridge | WebView2 messages and shared buffers |
| Start | `python -m dashatlas` | `dotnet run --project csharp/DashAtlas.Demo` |
| Read | below | [docs/CSHARP.md](docs/CSHARP.md) |

## Run (Python)

```sh
pip install -e ".[desktop,excel]"
python -m dashatlas                              # not from the repository root: the folder there hides the package
python -m dashatlas --dashboard field-overview   # also petrophysics, uncertainty, subsurface, from-apps
```

## What you can do

- **Fill the canvas**: drag plots, text, images and sections from the palette; move, resize, align, stack; free, packed or layered layout; several pages.
- **Bring in data**: CSV, Excel, Parquet (in C# through a reader the host adds), or datasets and ready-made visuals of LogAtlas and SimAtlas projects. Only their data and
  visuals come in, never their windows.
- **Explore**: filters across tiles, marking in one tile seen in the others, calculated columns, live values in text.
- **Colour**: palettes, colour maps per tile, fixed colours per category; fluids and lithology keep their usual colours.
- **Let an agent build it**: every operation is open to agents. They reuse a visual of an app first, else take a library plot, else make a new one.

![Plot library](docs/img/library.png)

## For agents and scripts

```sh
dashatlas canvas review.json new "Field review"
dashatlas canvas review.json find "oil rate per well over time"
dashatlas canvas review.json render review.png
```

The guide is the skill [`dashatlas-canvas`](dashatlas/ai/skills/dashatlas-canvas/SKILL.md). The Assistant panel in the app uses the same operations through
the Copilot SDK (`pip install -e ".[assistant]"`, then `python -m copilot download-runtime`, and `DASHATLAS_AI=copilot`), and
the vendor can be swapped in one file.

## Docs

| File | What |
|---|---|
| [HANDOFF.md](docs/HANDOFF.md) | state of the work, commands, what is next |
| [PORTING.md](docs/PORTING.md) | the layers, contracts and seams, for fitting it into another app |
| [CSHARP.md](docs/CSHARP.md) | the Windows version |
| [INTEGRATION.md](docs/INTEGRATION.md) | how an app offers data and visuals |
