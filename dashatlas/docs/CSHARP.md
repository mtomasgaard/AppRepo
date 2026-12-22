# DashAtlas in a Windows (WPF) host

The same dashboard page as the Python version, on a C# engine. .NET 8, no port, no Python needed.
Everything is in `csharp/`.

| Project | What it is | Runs on |
|---|---|---|
| `DashAtlas.Core` | The engine: datasets, dashboards, table import, sources, the canvas operations for agents, the message bridge. No package dependencies. | anything with .NET 8 |
| `DashAtlas.Wpf` | `DashboardControl` (a control) and `DashHost.Attach` (your own WebView2). One package: `Microsoft.Web.WebView2`. | Windows |
| `DashAtlas.Copilot` | The Copilot SDK behind the Assistant panel. Leave it out and nothing of it ships. One package: `Microsoft.Copilot.SDK`. | anything |
| `DashAtlas.Demo` | A small host app with a sub-app in code. Start here. | Windows |
| `DashAtlas.Stdio` | The engine over stdin / stdout and the `canvas` command line, for tests, scripts and agents. | anything |
| `DashAtlas.Tests` | xunit tests of the engine and the bridge. | anything |

**What has been run.** The engine, the bridge and the page are tested on Linux with a stand-in for the web
view that carries the same messages (tests below). `DashAtlas.Wpf` and `DashAtlas.Demo` compile there, but
have **not been run**: they need Windows. Use the checklist at the end the first time.

## Try it

```
cd dashatlas\csharp
dotnet run --project DashAtlas.Demo
```

To see LogAtlas and SimAtlas projects as well, point it at a Python environment that has the packages:
`set DASHATLAS_PYTHON=C:\path\to\.venv\Scripts\python.exe`.

## Put it in your app

```xml
<Window xmlns:dash="clr-namespace:DashAtlas.Wpf;assembly=DashAtlas.Wpf" ...>
  <dash:DashboardControl x:Name="Dash" Theme="Light" />
```

```csharp
var options = new DashOptions { Samples = false };          // no sample field in your own app
options.Sources.Add(new InProcessSource("pvt", "PVT", OpenPvt));
Dash.Api = new DashApi(options);                             // before the control is shown
Dash.WebViewEnvironment = myEnvironment;                     // if your app already has a WebView2 environment
```

- `Dash.Theme` and `Dash.Dashboard` can be set or bound at any time. `Dash.Host.Show("data")` changes the view.
- `Dash.Api.DashboardSaved` tells you when the user saved one.
- Dashboards are JSON files in `%LOCALAPPDATA%\DashAtlas\dashboards` (`DashOptions.Home`), the folder the Python
  version uses too: a dashboard made in one opens in the other.
- `DashApi.Register("name", args, run)` adds a method of your own to the page's API.
- If your host makes its own WebView2 controls, use `DashHost.Attach(webView.CoreWebView2, api, new DashStart { ... })` and
  leave the control out.
- The output folder gets a `DashAtlas` folder with the page, the samples and `plots.json`. Ship it with the DLLs.
- WebView2 draws over WPF content (menus and pop-ups of the host that overlap it are hidden behind it unless they are
  windows of their own). Keep overlays outside the control's area.

## Let sub-apps feed it

A sub-app gives datasets and ready-made visuals (`INTEGRATION.md` has the fields). Its own window or page is not used.
Pick by where the data lives:

| The data is | Use |
|---|---|
| in C# in this process | `InProcessSource`; copy `ReservoirApp.cs`, it is a complete example |
| in the sub-app's web page (Svelte) | `WebViewSource.Create(id, name, () => view.CoreWebView2)`, and `subapp/dashSource.js` in the page |
| behind calls the host already has to the sub-app | `CallSource`: you pass a function `(method, paramsJson) => envelope` |
| in another process | `ProcessChannel` and `ProcessSource.Create`: JSON lines over stdin / stdout |
| in files | `FolderSource`: dataset folders written by either engine |
| a LogAtlas or SimAtlas project | `ProcessSource.PythonApps(ProcessSource.Python(pythonExe))` |

Rules that hold for all of them:

- **Ids are shared.** Start dataset ids with the app's name and the project (`pvt_fieldA_table`). A clash is refused with a message.
- **Values are asked for column by column**, when a tile needs them, and are not kept by the host. So a sub-app with
  a hundred million values costs nothing until some are drawn.
- **New data**: call `api.RefreshSourceAsync("pvt")`. What is open of that app is read again and its tiles redraw. For a single
  table of the host itself, `api.PutDataset(dataset)`.
- **A sub-app that fails or hangs** only affects its own tiles; they say why (`DashOptions.SourceTimeout`, 2 minutes).
- Sources are called on worker threads. Go through your dispatcher if the data belongs to the UI thread.

## Let an agent build dashboards

Everything an agent can do in the Python version it can do here, with the same names, arguments, checks and messages:
find a visual of a sub-app (reuse), else take a library plot (template), else make a new one from a spec; tiles, pages,
filters, layout, colours. `agent.json` and `plots.json` hold the texts and tables; both engines read them.

Three ways in:

1. **The Assistant panel.** Its button is not there until the host sets `options.Assistant`:

   ```csharp
   options.Assistant = new CopilotAssistant(options);   // DashAtlas.Copilot; settings from the environment
   ```

   | Variable | What |
   |---|---|
   | `DASHATLAS_COPILOT_CLI` | the runtime, when it is not beside the app or on PATH |
   | `DASHATLAS_AI_MODEL` | model id; none takes the default |
   | `DASHATLAS_AI_BYOK_URL`, `_TYPE`, `_KEY_ENV`, `_AZURE_VERSION` | a company model endpoint in place of GitHub Copilot. `_KEY_ENV` is the NAME of the variable with the key |
   | `DASHATLAS_AI_TIMEOUT` | seconds one request may take (300) |

   Or pass a `CopilotSettings`. A normal build does not fetch the runtime:
   `dotnet build -p:CopilotSkipCliDownload=false` downloads it (140 MB) and puts it beside the app. It runs as a child process over stdin / stdout, gets
   only our operations (no shell, no files), and each request is one undo step.
   **Another vendor**: write one class that implements `IAssistant`; nothing else changes. `ScriptedAssistant` is a stand-in
   without a model (`DASHATLAS_AI=scripted` in the demo).

2. **From your own code**, for an agent your app already has:

   ```csharp
   var canvas = await api.CanvasForAsync(doc);            // doc: the dashboard as JSON, or null for a new one
   foreach (var tool in canvas.Tools) { ... }             // Name, Description, Parameters (JSON schema): give these to your model
   var reply = await canvas.CallAsync(name, args);        // reply.Ok, reply.Json: what the model gets back
   api.Dashboards.Save(canvas.Doc, "field-review");
   ```

   `api.AgentTools.System` is the instruction text. `CallAsync` never throws for a wrong call; `RunAsync` does.

3. **From a shell**: `DashAtlas.Stdio canvas FILE OP 'JSON'`, the command the skill describes (`render` is only in Python).

## How the page and the host talk

`client.ts` in the page, `PageBridge.cs` in Core, `DashHost.cs` in Wpf.

- The page is served from its folder under `https://dashatlas.example/`, a name that exists only inside this web view
  (`SetVirtualHostNameToFolderMapping`): no server, no DNS, no port.
- Page to host: `{id, method, params}`. Host to page: `{id, body}` with the envelope as text.
- Arrays of 16 KB or more do not go through JSON. They come in one shared buffer beside the message
  (`PostSharedBufferToScript`), and `$nd` has `at` (byte offset, a multiple of 8) in place of `b64`. The page copies them
  out and releases the buffer. With an old WebView2 runtime the host falls back to base64.
- The host on its own account: `{event: "dashboard" | "theme" | "view" | "datasets", ...}`.
- Messages count only when they come from the page's own address. Links in text tiles open in the user's browser; the
  view itself never leaves the page.

## Tests

```
export PATH=/root/.dotnet:$PATH DOTNET_ROOT=/root/.dotnet        # in this container
dotnet test csharp/DashAtlas.Tests                               # the Copilot tests are skipped without its runtime
dotnet build -c Release csharp/DashAtlas.Stdio                   # the next ones use this build
../.venv/bin/python -m pytest -q tests/test_csharp_parity.py     # both engines, same questions, same answers
node tests/e2e/csharp.mjs                                        # sub-apps, host events, shared buffers, no port
DASHATLAS_BACKEND=dotnet DASHATLAS_BRIDGE=webview2 node tests/e2e/workflow.mjs     # also canvas.mjs, assistant.mjs
node tests/e2e/smoke.mjs --backend dotnet --bridge webview2
```

With `--backend dotnet --bridge webview2` the page's messages go to the real `PageBridge`, and what it would hand to
WebView2 comes back to the page. Only `DashHost` and `DashboardControl` (about 300 lines) are left out.

When you change an endpoint, change both engines and let the parity test compare them. Table import has one set of
rules in two copies: `dashatlas/tabletext.py` and `csharp/DashAtlas.Core/Import/`. The canvas operations are in
`dashatlas/ai/canvas.py` and `csharp/DashAtlas.Core/Agent/`; their texts and tables only in Python, from where
`python -m dashatlas.ai.export` writes `agent.json`. The parity test runs every plot, `find`, specs, filters and a few thousand random
edits through both.

`CopilotTests` runs the real SDK and runtime against a scripted stand-in for the model. **A real model through a real
sign-in has not been tried here.**

## First run on Windows: check these

1. `dotnet run --project DashAtlas.Demo` shows the field overview without a white flash.
2. "Reservoir demo" opens three tiles; "New rates from the sub-app" changes the lines.
3. Light / dark follows the button.
4. Data > Import file opens the Windows dialog; a CSV and an .xlsx come in.
5. Save a dashboard, close, start again, open it.
6. Drag tiles from the palette, resize them, Ctrl + wheel over a map zooms the map and not the page.
7. In the developer tools (F12, the demo allows them), `performance.memory` stays level when you switch between dashboards.
   That shows the shared buffers are released.
8. With the Copilot runtime installed and signed in: `set DASHATLAS_AI=copilot`, start the demo, open the Assistant panel and ask
   for "oil rate per well over time". The tile appears; Ctrl + Z takes it away.
9. `netstat -ano | findstr <pid>` lists no listening port.

If the page stays empty: is the `DashAtlas\web\index.html` file beside the DLLs, and does `Dash.Failed` report something?
