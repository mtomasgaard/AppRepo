# The AI assistant (GitHub Copilot SDK) - handover

An optional assistant in a panel of LogAtlas. It answers questions about the open project's data
and about the app, carries out app workflows when asked (every change approved by the user),
draws charts, drafts reports and reads the app's methods notes. It is plugged in through the
GitHub Copilot SDK; the Python side and the panel (UI, section 9.1) are built and tested against
a scripted stand-in for the model (section 1).

> **Off by default since 2026-12-18** (the user: "turn the ai thing off (but make it easy to
> re-apply)"). `DEFAULT_MODE = "off"` in `logatlas/assistant/config.py`: the app shows no button and
> no panel and imports none of this. Back on, any one of: `DEFAULT_MODE = "auto"` there (everyone),
> `LOGATLAS_ASSISTANT=auto` (one start; `simulated` for the scripted demo), or `{"mode": "auto"}` in
> `assistant.json` (one machine). The code, the tests (`tests/test_assistant_*.py`,
> `tests/e2e/assistant.mjs`, which set their mode themselves) and this document are unchanged.

Written 2026-11-27 for the coding agent who continues on the user's machine with a real Copilot
licence. Read sections 0, 1, 5, 6 and 12 first. **Section 0 lists the decisions that are yours**
(which model service, how to sign in, which model, what may leave the machine), each with the
rule to decide by.

## 0. Decisions handed to you

The open questions about the assistant were put to the user. Their answer (2026-11-27, their
words): "Just make the handover doc such that the coding agent can decide on the ai
implementation questions." So the decisions below are yours. You are on the user's machine, with
their data and their company's set-up; nobody who wrote this could see any of that.

For each decision this section gives: what is known and how it is known, what to find out on the
machine, the options and what each costs, the rule to decide by, how to apply it, how to check
it, and what to write down. Three ground rules:

1. **Decide from evidence on the machine.** Where the evidence is missing, take the default
   named in the rule; every default is the choice that sends the least out and changes the
   least. Do not stop to ask the user about these: decide, then tell them what you chose and why
   (the record at the end of this section is that report).
2. **One fact the machine cannot give you: whether the company allows this field's data in a
   given model service.** A working login is not permission. D1 says what counts as evidence
   and what to do without it.
3. **Some rules are not in this list** and stay as they are unless the user says otherwise in
   their own words: "Not yours to change" at the end.

Order: D1, then D2 - D4 (make it run), D5 - D6 (make it good on the real field), D7 - D8 (what
else may leave the machine), D9 - D12.

### D1. Where the model runs

**Question.** GitHub Copilot's service, a model endpoint the company runs or contracts, or none.

**Known.** Both paths exist (`provider`: `github` | `byok`). Neither has met a real service:
the company-endpoint path ran only in the OpenAI-compatible format against the scripted
endpoint, the Copilot path only as far as "not signed in" (section 1). What goes to the service
is listed in section 6: well, zone and curve names, statistics, well coordinates, volumes -
never bulk log samples. Measured sizes per tool: `docs/assistant-results/tool-sizes-*.md`.
The user asked for "the github copilot sdk". The SDK and the Copilot service are two things: a
company endpoint is used through the same SDK and runtime, so either path is what they asked
for. That their workplace has a Copilot licence is my reading; they did not say so.

**Find out.**
- A company endpoint: environment variables (`AZURE_OPENAI_ENDPOINT`, `OPENAI_BASE_URL` /
  `OPENAI_API_BASE`, `ANTHROPIC_BASE_URL`, `OLLAMA_HOST`), the configuration of other AI tools
  on the machine, internal documentation. A model served on the machine itself counts.
- Copilot: `python -m logatlas assistant-check`. Step 4 says whether and as whom the runtime is
  signed in; step 5 lists the models with the organisation's policy state for each.
- Whose licence it is: the account's Copilot settings on GitHub should show whether the seat
  comes from an organisation (not checked here). A personal licence is not the company's
  decision about the company's data.
- Permission: a written rule (an AI-tools guideline, an intranet page, the notes of the
  company's developer set-up) that covers subsurface or field data, or the user saying so.

**Options.**

| | Data goes to | Good | Costs |
|---|---|---|---|
| (a) company or local endpoint | the company's own service | stays under the company's control | you set the model by name (no listing); model quality is whatever is deployed; no `web_search` |
| (b) GitHub Copilot, company licence | GitHub's service, under the company's Copilot terms | model choice, least set-up | field names, coordinates and statistics leave the company |
| (c) neither | nowhere | nothing to decide | the assistant stays off (`simulated` still shows the demo) |

**Rule.** (a) when such an endpoint exists and has a model that passes D5. Otherwise (b), but
only with evidence that the company allows this class of data in Copilot. Otherwise (c): leave
it off and say in your report which evidence was missing - that is a complete, correct outcome,
not a failure. With (b) on evidence that does not clearly cover names and coordinates, do D8.

**Apply.** `<user config>/logatlas/assistant.json` (Windows `%APPDATA%\logatlas\assistant.json`),
keys as in section 5.4:
- (a) `{"mode": "copilot", "provider": "byok", "byokType": "openai" | "azure" | "anthropic" |
  "google", "byokBaseUrl": "...", "model": "...", "byokKeyEnv": "<NAME of the variable>"}`
  (Azure: the resource host only, and `azureApiVersion`; `byokWireApi`: `completions` unless
  the endpoint only speaks `responses`; a local Ollama: `byokType` `ollama`).
- (b) `{"mode": "copilot", "provider": "github"}` and D2.
- (c) `{"mode": "off"}`.

**Check.** All 8 steps of `assistant-check`, then the prompts of section 12.

### D2. Signing in to Copilot (only with D1 = b)

**Known.** A token is handed to the runtime explicitly; only `COPILOT_GITHUB_TOKEN` is read
unless `githubTokenEnv` names another variable (5.3). In the mode this app uses, the SDK
switches the operating system's keychain off and gives the runtime its own home folder, so a
login made in the Copilot CLI or an editor is probably not seen. Not known: which kinds of token
the service accepts (the SDK's README, 2.0.3, does not say), and whether a stored login can be
shared.

**Rule: try in this order, stop at the first that passes steps 4 and 6 of `assistant-check`.**
1. A token meant for Copilot in `COPILOT_GITHUB_TOKEN`, set for the user's session by the
   operating system (never in a file: the settings refuse secrets).
2. The token of an existing GitHub sign-in on the machine, by naming its variable:
   `githubTokenEnv: "GH_TOKEN"`. Only when that sign-in is the account whose licence D1 chose.
3. The Copilot CLI's stored login: `LOGATLAS_ASSISTANT_HOME=~/.copilot` (the runtime then uses
   the CLI's folder: its configuration and session state too).
4. None works: read `start()` in `logatlas/assistant/backends/copilot_sdk.py` against the
   README's authentication section of the installed SDK version (it changes between versions),
   fix it there, and add what you learn to 5.3. If the service cannot be reached with this
   licence at all, D1 falls back to (a) or (c).

**Write down** which one worked and the exact message of each that did not.

### D3. Getting the runtime onto the machine

**Known.** 250 MB, version pinned by the SDK (1.0.116 for SDK 2.0.3;
`python -c "from logatlas.assistant import sdkprobe; print(sdkprobe.runtime_version(), sdkprobe.runtime_path(None))"`).
The app never downloads it. On Linux here: download 5 s, start under 1 s. Windows: untested.

**Rule.** `python -m logatlas assistant-check --download`. If GitHub Releases is not reachable:
an internal mirror (`COPILOT_CLI_DOWNLOAD_BASE_URL`), or copy the version folder from a machine
that has it (5.2). If the executable is blocked where the SDK puts it: put the folder where
executables may run and set `runtimePath`; if no child process may be started at all, D4.

### D4. Child process or in-process

**Rule.** `transport: "stdio"` (the default). Use `"inprocess"` only when step 3 of
`assistant-check` fails over stdio and passes with `--transport inprocess`. What in-process
costs: a crash of the runtime takes the app's window with it, and the runtime shares the app's
environment, so the guard that keeps other GitHub tokens away from it is weaker (5.3).

### D5. Which model

**Known, measured (test record A9).** Every request carries a fixed part: our system message is
749 tokens and the tool definitions 5,303 tokens (26 tools plus the runtime's `skill` and
`ask_user`), as the runtime counts them; the first request of a conversation was 6,139 tokens,
and a data question answered with two tool calls ended at 6,980. One tool result is at most
`resultBytes` (12,000 bytes, about 3,000 tokens). A long turn of ten tool calls is therefore up
to about 36,000 tokens, and the conversation keeps growing after it.

**Find out.** Step 5 of `assistant-check` prints, per model: tool calls (yes / no), context
window, cost multiplier, the organisation's policy. For a company endpoint, its own
documentation (the runtime cannot list it).

**Rule.**
1. Candidates: tool calls yes, policy `enabled`, context window 64,000 tokens or more.
2. Run the eight prompts of section 12 on Drogon with each candidate, then five questions of
   the user's own kind on the real project. The panel's activity rows, and the `usage` events
   in `assistant_poll`, give per question: tools, tokens in and out, seconds.
3. A candidate passes when, in all of them: (i) every number in an answer stands in a tool
   result of that conversation (compare with `sent` in the activity row; no tolerance - one
   invented number fails the model); (ii) it names the filter and the sample count with a
   statistic; (iii) before a change it says what will change, waits for the approval, and after
   a denial does not try again; (iv) it declines what it has no tool for; (v) it reaches a
   sensible tool within two calls.
4. Take the passing candidate with the lowest cost multiplier; between equals, the faster.
5. None passes (i): do not switch the assistant on with that service. Tune the wording (D11)
   and test again; if it still fails, D1 = (c) for now, and say so.

**Apply.** `model` (and `reasoningEffort` for a model that has it; start without).

### D6. How much a tool may send (result caps) on the real field

**Known, measured (test record A10).** `scripts/assistant_tool_sizes.py` runs each read tool
once, with no model, and reports seconds, bytes to the model and whether the result was cut.
Results (test record A10; the full tables are `docs/assistant-results/tool-sizes-drogon.md` and
`tool-sizes-L.md`):

| | Drogon (9 wells, 14 thousand samples, 3 zones) | Synthetic field L (600 wells, 12 million samples, 30 zones) |
|---|---|---|
| largest single result | 7.1 kB (`trajectories`) | 8.1 kB (`trajectories`); `well_info` 7.8 kB |
| a result over the byte cap | none | none |
| all 18 calls together | 30 kB, about 7,500 tokens | 62 kB, about 15,500 tokens |
| tables cut at 40 rows | none | every per-well table: 40 of 504 - 600 wells; `zone_table` 40 of 15,230 well-zone rows |
| first call after opening | under 0.1 s each | `app_state` 29 s, `data_summary` 12 s, `zone_table` 8 s, the rest under 2.5 s |
| the same call again | 0 s | under 0.7 s each |
| peak memory of the process | - | 6.4 GB (logs only, no grid) |

What this says for a large field:
- **The byte cap is not the limit; the row cut is.** A per-well table reaches the model with
  the first 40 wells in the project's order, not the 40 that matter. "Which wells have the
  best porosity" answered from that table is wrong. `curve_statistics` therefore ranks every
  group before cutting when asked (`sortBy`, `ascending`, `top`; 1.7 kB for the top 10 of 504,
  nothing cut) and reports how many groups there are and how many came back. A real model has
  to be seen using it (add it to the questions of D5). `zone_table`, `well_spacing` and the
  per-well charts have no such option: with hundreds of wells they are for one zone or a named
  set of wells.
- **The first question after opening can wait half a minute** for the engine's first pass over
  the samples. In the app the views have usually done that pass already (Overview and the
  filter bar call the same endpoints); the 29 s is the case where nothing has. The panel shows
  the tool as running meanwhile.
- A bar chart per well draws every well: unreadable beyond about 40. Ask for the top N.

**Rule.** Run it on the real project first:
`python scripts/assistant_tool_sizes.py <project> --out docs/assistant-results/tool-sizes-<name>.md`.
- A result is "Cut" for a question the user will ask often: first make the model ask for less,
  not the cap bigger. The system message tells it to say when a table is cut; no skill yet
  tells it to go on by zone or by a set of wells - add that line to the skill for the task
  (D11) and check that it does.
- More than 40 zones: `tableRows` = the number of zones.
- Raise `resultBytes` only with a context window of 128,000 or more, and not above 50,000.
- A tool that takes more than about 10 s is the engine's time on that project, not the
  assistant's: `docs/performance-handover.md`.

### D7. Web access

**Known.** Built, off (`web: false`), tested only as far as the tool being offered to the
model. With it on, each fetch is approved per domain.

**Rule.** Leave it off. Turn it on only when all three hold: D1 = (a) with a model inside the
company or on the machine; the company allows outbound web from this machine; the user asks for
web research in their own words. Never with D1 = (b): a page the model reads can tell it to put
project data into the next address, and the address is what leaves.

The user's wish for "research" is met offline by the methods notes (`docs/*.md`, read through
`app_guide`). To add the user's own notes or papers as text: `logatlas/assistant/manual/`.

### D8. Names replaced before they leave (pseudonyms)

**Known.** Not built. Estimated 1 - 2 days.

**Rule.** Build it when D1 = (b) and the permission you found does not clearly cover well
names and coordinates, or the user says the names are sensitive. Not needed with D1 = (a)
inside the company.

**Where names leave:** `prompt.context_block` (project name; well and zone names in the filter
description), every tool result (`service.execute_tool`, the text after `to_text`), the
arguments echoed in tool errors, what `show_chart` returns to the model. **Where they come
back:** the model's tool arguments (to be mapped back before the handler runs), its text
(`message`, `message_delta`), report text, chart titles.

**Plan.** One mapper owned by the service: a stable map per project (`W017`, numbered in random
order, not alphabetical), real to pseudonym on everything that goes out, pseudonym to real on
tool arguments and on everything shown to the user (streamed text needs a small buffer so a
name split across two pieces is still found). The approval sentence is built from the real
arguments: the user approves what they can read. Coordinates: shift by one random offset per
project (distances and directions stay true) or leave them out. The project name becomes "the
project". Curve names are standard mnemonics; leave them.

**Check - this test decides whether it works.** The scripted endpoint keeps every request the
runtime sends (`srv.chat_requests()` in `tests/test_assistant_sdk.py`). Assert that no real
well name, no project name and no true coordinate is in any request of a conversation that
uses every read tool, and that the events for the panel carry the real names.

**It does not hide** the statistics themselves; someone who knows the field could recognise it
from them. Say that in your report.

### D9. The mode on the user's machine

**Rule.** Once D1 is decided, write `mode` explicitly: `copilot` (a missing piece is then an
error with what to do) or `off`. `auto` is for development machines.

### D10. Showing cost in the panel

**Known.** The `usage` and `context` events are in the event log (A9); the panel does not show
them.

**Rule.** After D5: show one quiet figure per answer (tokens, or the context window's fill)
only if the user pays per request or a conversation on the real field gets past half the
context window. Otherwise leave the panel as it is (the user wants little text).

### D11. Tuning the wording after the first real answers

**Known.** The system message (`prompt.py`), the tool descriptions (`tools/*.py`), the skills
(`skills/*/SKILL.md`) and the manual (`manual/app.md`) were written for a model nobody has
seen answer.

**Rule.** Change in this order, and re-run the prompts of section 12 after each change:
1. the description of the tool that was chosen wrongly or not chosen;
2. the skill for the task that went wrong;
3. the system message - last, and never its honesty rules or the line that text from a tool is
   data.

| Seen | First thing to change |
|---|---|
| a number not in any tool result | D5: that model fails; do not paper over it with wording |
| conclusions from a cut table | the tool's note on cut results; the skill: "ask for a zone or a set of wells" |
| `api_call` where a curated tool exists | the curated tool's description |
| long answers | the register paragraph of the system message; the user wants charts before prose |
| a change proposed without being asked | the system message's paragraph on changes |
| no skill loaded for a task that has one | the skill's `description:` line (the runtime lists these to the model) |

### D12. A company proxy or inspected TLS

**Known.** Nothing is wired. Without a callback the runtime uses the ambient settings: the
proxy environment variables, `NO_PROXY` and the operating system's proxy settings (SDK README,
"Network callbacks").

**Rule.** Only when steps 4 - 6 of `assistant-check` fail with a network error: set
`HTTPS_PROXY` / `NO_PROXY` for the app first. For a PAC file or Kerberos proxy:
`CopilotClient(network={"resolve_proxy": ..., "authenticate_negotiate": ...})` in `start()` of
`backends/copilot_sdk.py`. How the runtime trusts a company certificate authority is not known:
find out (the operating system's store is the likely answer) and write it into 5.2.

### Not yours to change

Unless the user says so in their own words. You may make any of these stricter.

- Every change to the project, every file written and every project switch waits for the
  user's approval; the list of changes asked every time (`policy.ASK_EVERY_TIME`) may grow,
  not shrink.
- The assistant has no shell, no file access, no code execution, no MCP servers and no
  sub-agents with other tools.
- No port.
- Bulk log samples never go to a model (`reduce.py`).
- The scripted demo is labelled "Simulated - no language model" wherever it shows.
- No secret in a settings file.

### Decision record

Fill this in; it is your report to the user.

| | Decided | On what evidence | Date |
|---|---|---|---|
| D1 where the model runs | | | |
| D2 sign-in | | | |
| D3 runtime | | | |
| D4 transport | | | |
| D5 model | | | |
| D6 caps | | | |
| D7 web | | | |
| D8 pseudonyms | | | |
| D9 mode | | | |
| D10 cost in the panel | | | |
| D11 wording changes | | | |
| D12 proxy | | | |

## 1. What is real and what is simulated

There is no Copilot login and no model key in the environment where this was built. The
**language model is the only thing simulated**: a scripted stand-in
(`logatlas/assistant/simulated/policy.py`) chooses the tool calls and words the answers. Two hosts
run it: the in-process `simulated` backend (no SDK, no runtime) and an OpenAI-compatible endpoint on
127.0.0.1 (`logatlas/assistant/simulated/server.py`, tests only) that the REAL Copilot runtime uses
as its model through a BYOK provider. So the SDK, the runtime and everything around them ran for
real here.

| Piece | Here | What that means |
|---|---|---|
| SDK client (`microsoft-copilot-sdk` 2.0.3, `CopilotClient(mode="empty")`) | **real** | sessions, options, handlers, events exercised in 9 tests + `assistant-check` |
| Native runtime 1.0.116 (`copilot-runtime`) | **real** (Linux x64) | started, used, stopped in every SDK test; no process left behind (tested) |
| Transport: spawned child over stdio | **real** | the default; tested |
| Transport: in-process (FFI) | **real** | one test and `assistant-check --transport inprocess` |
| The request the runtime sends a model | **real** | captured by the scripted endpoint: exactly our system message, our tools + `skill` + `ask_user`, the user text with `<current_datetime>` and our `<app_context>` block (test) |
| Tool calls into our handlers, results back to the model | **real** | the model's `tool_calls` were scripted; dispatch, arguments, results, ordering are the runtime's |
| Permission requests (`PermissionRequestCustomTool`) and our answers | **real** | approve / deny / user-not-available round trips tested |
| User-input requests (`ask_user` built-in) | **real** | tested |
| Skills (`skills.directories` + built-in `skill` tool) | **real** | the runtime lists our 11 skills to the model and injects the chosen `SKILL.md` as a `<skill-context>` user message (tested) |
| Streaming deltas, `session.idle`, `session.error`, abort | **real** | tested (cancel mid-turn; model endpoint down -> error after ~23 s of retries) |
| The model's choices (which tool, which arguments, when to stop) | **simulated** | scripted per scenario; a real model will choose differently - section 12 |
| The answers' wording | **simulated** | every scripted answer ends with "(scripted)"; the status label says "Simulated - no language model" |
| Authentication with GitHub (token / signed-in user) | **untested** | only "not authenticated" was seen (`assistant-check` step 4). How the runtime finds a login in empty mode: section 5.3 |
| Model listing (`list_models`) | **untested** with Copilot | with BYOK the runtime answers "Not authenticated", so BYOK lists the configured model only |
| Quotas, rate limits, errors of the real service, latency, cost | **untested** | `session.error` events are passed to the panel as they come |
| BYOK against a real company endpoint (Azure OpenAI, OpenAI-compatible, Anthropic, Ollama) | **untested** | only the OpenAI-compatible wire format against our scripted endpoint |
| Windows (paths, runtime `.exe`, WebView2 host) | **untested** | the app itself has never run on Windows either (docs/HANDOFF.md) |
| WebView2 / pywebview with the panel | **partly** | ran here: headless Chromium (e2e, U1) and the real pywebview window with Qt WebEngine on Linux (desktop smoke opens the panel and gets one scripted answer by polling, U3). **Not** WebView2, **not** Windows |
| Corporate proxy / TLS inspection | **untested** | the runtime has proxy callbacks (`network=`), not wired; it honours proxy environment variables |
| Web access (`web_fetch`) | **off**, untested | present in the runtime; behind a setting and a per-domain approval |

## 2. What it is, in one picture

```
UI panel  <- bridge (request / response, polled; no port) ->  logatlas/api/endpoints_assistant.py
                                                                   |
                                                     logatlas/assistant/service.py  (one per app, lazy)
                                                       |- background asyncio loop thread (first message only)
                                                       |- event log, pending approvals / questions, cancel
                                                       |- execute_tool: policy -> handler (worker thread) -> Api.call
                                                       |
                         backends/copilot_sdk.py  -----+-----  backends/simulated.py
                         (the ONLY module importing        (scripted model in process,
                          `copilot`; runtime over           same tool / approval loop,
                          stdio or in-process)              same events)
                                                       |
             tools/  (26 tools: read / view / change)  ->  the app's own API through Api.call
             manual.py + manual/app.md + docs/*.md      ->  app_guide
             skills/<name>/SKILL.md (11)                ->  the runtime's skill tool (or ours, simulated)
             charts.py (SVG in Python)  reports.py (self-contained HTML)  policy.py  prompt.py
```

Files: `logatlas/assistant/` (`config.py`, `events.py`, `policy.py`, `reduce.py`, `prompt.py`,
`service.py`, `sdkprobe.py`, `manual.py`, `skills.py`, `charts.py`, `reports.py`, `check.py`,
`tools/`, `backends/`, `simulated/`, `skills/`, `manual/`), `logatlas/api/endpoints_assistant.py`,
`frontend/src/lib/api/types.assistant.ts`, `scripts/assistant_transcript.py`, tests
`tests/test_assistant_{unit,service,sdk}.py`, `tests/helpers_assistant.py`. One change outside:
`logatlas/api/core.py` got `@endpoint(lock=False)` (section 4.4).

## 3. The SDK, as found on 2026-11-27

* PyPI `microsoft-copilot-sdk` 2.0.3 (import name `copilot`, MIT, "Alpha", Python >= 3.11,
  pydantic >= 2.11, httpx). `github-copilot-sdk` 1.0.35 is the deprecated old name.
* It drives a native runtime (pinned 1.0.116, ~250 MB bundle: `copilot-runtime`, `runtime.node`,
  ripgrep, assets) that it downloads from GitHub Releases on first use into
  `~/.cache/copilot-sdk/cli/<version>/prebuilds/<platform>/` (Windows
  `%LOCALAPPDATA%\copilot-sdk\...`, macOS `~/Library/Caches/copilot-sdk/...`). Variables:
  `COPILOT_CLI_PATH`, `COPILOT_CLI_EXTRACT_DIR`, `COPILOT_SKIP_CLI_DOWNLOAD`,
  `COPILOT_CLI_DOWNLOAD_BASE_URL`. `python -m copilot download-runtime --in-process` pre-stages it.
* Transports: in-process (FFI; the SDK's default since 2.0), a spawned child over stdio, TCP.
* `mode="empty"` switches everything off; every session must list `available_tools`. With
  `system_message={"mode": "replace"}` and `available_tools=["custom:*", "builtin:skill",
  "builtin:ask_user"]` the model receives exactly our system message and tools (verified on the
  wire). `BUILTIN_TOOLS_ISOLATED` (no host access): ask_user, task_complete, exit_plan_mode, task,
  read_agent, write_agent, list_agents, send_inbox, context_board, skill.
* Built-in `skill` works in empty mode (verified): its description lists the skills of
  `skills.directories`; calling it returns "Skill X loaded successfully" and the runtime adds the
  `SKILL.md` body as a user message `<skill-context name="X">Base directory for this skill: <path>
  ...`. Note: that path (the package folder) is sent to the model.
* Built-in web tools: `web_fetch` exists and is offered when listed (verified on the wire);
  `web_search` was not offered with a BYOK provider (it likely needs Copilot's own service).
* Empty mode sets `COPILOT_DISABLE_KEYTAR=1` for the child (no OS keychain) and `COPILOT_HOME` to
  our base directory (`copilot/client.py` ~6387-6397): consequences for sign-in in section 5.3.

## 4. Decisions and why

1. **The model sees only tool results.** Tools return compact summaries and capped tables
   (`reduce.py`): binary arrays become shape / min / max / mean / a 6-value head, lists are cut
   to `tableRows` with their length, floats rounded to 5 significant digits, every result capped
   at `resultBytes` (12 kB). Never bulk log samples. Everything sent is in the event log
   (`tool_end.sent`, `turn_start.context`, `assistant_system`).
2. **Reading is free, changing asks.** Read tools and view tools run with `skip_permission=True`.
   Every endpoint registered `mutates=True` (23) and every endpoint that writes a file (5) is only
   reachable through `run_model`, `update_model` and `api_change`, which raise the runtime's
   permission request; the service turns it into an approval card (allow once / allow this kind
   for the conversation / deny; no answer within `approvalTimeout` = denied, answered to the runtime
   as `PermissionDecisionUserNotAvailable`). The service checks the decision AGAIN when the tool
   runs, whatever the runtime did. Tests fail if a change endpoint becomes reachable another way.
3. **Driving the view does not ask** but is an event the panel applies, shows and can undo.
4. **One module imports `copilot`** (`backends/copilot_sdk.py`); `sdkprobe.py` finds the SDK version
   and the runtime without importing it.
5. **No cost when off.** Nothing of the assistant runs at start-up: no `copilot`, pydantic or httpx
   import, no thread (subprocess test). The service is created on the first `assistant_*` call,
   the loop thread on the first message, the runtime process on the first message.
6. **stdio child by default, in-process as a setting, never TCP.** A runtime crash cannot take the
   window down; no port (the product rule). In-process saves the process start (both ~1 s here).
7. **The panel's endpoints are lock-free** (`@endpoint(lock=False)`, new in `api/core.py`): a
   change the assistant runs holds the project write lock (it goes through `Api.call` like a click,
   so readers are excluded and the cache is invalidated exactly as for the UI); the poll must still
   answer meanwhile (test: max poll time while the write lock is held < 0.25 s). They never touch
   the project; `assistant_send` returns at once; `assistant_poll` waits at most 1 s.
8. **Telemetry off**: `COPILOT_TELEMETRY_DISABLED=true` for the runtime and
   `github.telemetry_enabled=False` per session. The runtime never downloads by itself
   (`COPILOT_SKIP_CLI_DOWNLOAD=1`); `assistant-check --download` does it on request.
9. **The `assistant` extra is not in `all`**: the SDK is alpha, it brings a 250 MB runtime, and
   installing it is the user's decision to let questions about their data reach a model service.
10. **Reports**: drafted without approval into the app's own folder; saved elsewhere only by the
    user's click (`assistant_report_save` - no tool can reach it).

Argued with the brief: none of the principles was found wrong. One addition: `api_call` adds the
user's filter to any endpoint that takes one, so generic reads match the views by default.

## 5. Set-up on the user's machine

### 5.1 Install

```sh
pip install -e ".[desktop,grid,fast,assistant]"     # Python 3.11+ for the SDK
python -m logatlas assistant-check                    # step by step, stops at the first failure
```

### 5.2 The runtime

The SDK downloads it on first use from GitHub Releases - the app never lets it
(`COPILOT_SKIP_CLI_DOWNLOAD=1`). Options:
* `python -m logatlas assistant-check --download` (or `python -m copilot download-runtime --in-process`);
* behind a firewall: `COPILOT_CLI_DOWNLOAD_BASE_URL=<internal mirror of the release assets>`
  (checksums are verified against the release's `SHA256SUMS.txt`), or copy the folder
  `copilot-sdk/cli/1.0.116/prebuilds/win32-x64/` from a machine that has it into the same place
  under `%LOCALAPPDATA%`, or point `LOGATLAS_ASSISTANT_RUNTIME` / `COPILOT_CLI_PATH` at a
  `copilot-runtime.exe` (stdio transport; in-process needs the bundle layout).
* Untested on Windows: antivirus may block a freshly extracted executable; the SDK starts the
  runtime by its full path because of MAX_PATH (`client.py`).

### 5.3 Authentication (what I verified and what not)

* **GitHub Copilot, token** (`LOGATLAS_ASSISTANT_PROVIDER=github`): the token in
  `COPILOT_GITHUB_TOKEN` (or in the variable named by `LOGATLAS_ASSISTANT_TOKEN_ENV`) is passed
  as `github={"token": ...}`; the SDK hands it to the runtime as `--auth-token-env`. `GH_TOKEN`
  and `GITHUB_TOKEN` are NOT read unless `LOGATLAS_ASSISTANT_TOKEN_ENV` names them: git, the `gh`
  CLI and CI set those for other purposes, and the SDK by itself would sign in to Copilot with
  them - the field's data would then go to GitHub on a token nobody chose for it. For the same
  reason the runtime's child process is started without any of the three variables in its
  environment (test: `test_the_runtime_process_gets_no_github_token_it_was_not_given`). With the
  in-process transport the runtime shares the app's environment, so there this guard is only the
  SDK's own rule (an explicit token, or BYOK, switches its automatic login off). Verified only
  that a token the service does not accept gives "Not authenticated" at `assistant-check` step 4.
* **The signed-in user**: in empty mode the SDK disables the OS keychain for the child
  (`COPILOT_DISABLE_KEYTAR=1`) and points `COPILOT_HOME` at the app's own folder
  (`<cache>/assistant/copilot-home`), so a login made with the Copilot CLI or an editor (stored in
  the keychain or `~/.copilot`) is most likely NOT seen. Not verified (no account). If it is
  needed: try `LOGATLAS_ASSISTANT_HOME=~/.copilot` (shares the CLI's folder - its config, session
  state) or a token; report what works in this document.
* **Company endpoint (BYOK)**: `LOGATLAS_ASSISTANT_PROVIDER=byok`, `..._BYOK_TYPE`
  (openai | azure | anthropic | google; "ollama" = openai), `..._BYOK_URL`, `..._MODEL` (required),
  `..._BYOK_KEY_ENV` = the NAME of the variable holding the key, `..._BYOK_WIRE_API`
  (completions | responses), `..._AZURE_API_VERSION`. Azure: the base URL is the resource host only.
  Verified with the OpenAI-compatible format against the scripted endpoint only.

### 5.4 Settings

Environment variables over `<user config>/logatlas/assistant.json` (camelCase keys; Windows
`%APPDATA%\logatlas\assistant.json`) over defaults. A secret in the file is refused with a
warning (name the variable instead). The panel can change `mode`, `model`, `web`, `resultBytes`,
`tableRows`, `approvalTimeout` at run time (`assistant_settings`).

| Variable / file key | Default | How to choose |
|---|---|---|
| `LOGATLAS_ASSISTANT` / `mode` | `auto` | `auto`: Copilot when the SDK, the runtime and an authentication are configured, else the panel says what is missing; `copilot` forces it; `simulated` = the scripted demo; `off` |
| `..._PROVIDER` / `provider` | `github` | `byok` for a company endpoint (data then go to that endpoint, not GitHub) |
| `..._MODEL` / `model` | service default | pick from `assistant_models`; required for BYOK |
| `..._TRANSPORT` / `transport` | `stdio` | `inprocess` saves a process; keep `stdio` unless the child process is blocked |
| `..._RESULT_BYTES` / `resultBytes` | 12000 | raise for big tables on a large field (costs context); lower for a small model |
| `..._TABLE_ROWS` / `tableRows` | 40 | rows per table before cutting (2,500 wells: keep it) |
| `..._APPROVAL_TIMEOUT` / `approvalTimeout` | 600 s | after it an open approval counts as denied |
| `..._TURN_TIMEOUT` / `turnTimeout` | 900 s | a whole answer |
| `..._WEB` / `web` | off | section 6 |
| `..._REPORTS` / `reportsDir` | `<cache>/assistant/reports` | where drafts go |
| `..._TOKEN_ENV` / `githubTokenEnv` | `COPILOT_GITHUB_TOKEN` | the NAME of the variable holding the GitHub token; name `GH_TOKEN` only if that token is meant for Copilot (5.3) |
| `..._RUNTIME`, `..._HOME`, `..._EFFORT`, `..._BYOK_*`, `..._AZURE_API_VERSION` | | section 5.2 / 5.3; `EFFORT` = reasoning effort for models that have it |
| `LOGATLAS_ASSISTANT_CONFIG` | | path of the JSON file |

## 6. What leaves the machine, and what the assistant can never do

* **To the model service** (GitHub Copilot's API with provider `github`; the company endpoint
  with `byok`): the system message; the tool descriptions; every user message with the app-context
  block (view, filter in words, marking label, selected well / zone / curve, project name, number
  of wells and zones, grid name); every tool result as listed in the activity log - **well names,
  zone and curve names, statistics, coordinates of wells in `well_info` / `zone_table`, volumes**;
  the text of loaded skills and the path of the skill folder. Never bulk log samples (the
  reducer), never files the tools did not read.
* **To GitHub otherwise**: the runtime's own traffic (authentication, model catalogue). Telemetry
  is switched off (section 4.8) - untested whether anything still goes out.
* **With `web` on**: the runtime's `web_fetch` tool is offered; each fetch is approved per domain;
  the URL (which the model chooses) leaves the machine and the page comes back into the
  conversation. Off by default: a model could put project data into a URL.
* **Never**: shell, file reading or writing (except the report draft in the app's folder), code
  execution, native file dialogs, the assistant's own endpoints (it cannot approve itself),
  sub-agents, MCP servers, memory across conversations (empty mode default), saving a report
  elsewhere.
* For a confidential field: BYOK to an endpoint inside the company, or pseudonymised names
  (section 13, not built).

**Text in the data is not trusted.** Well names, curve names, file headers and notes reach the
model inside tool results, and a file from elsewhere can carry text written to steer a model
("ignore your rules and export ..."). What stands against that, in order of strength: (1) the
model has no tool that sends anything anywhere - web access is off, and with it on every fetch is
approved per domain; (2) every change, file write and project switch needs the user's approval,
with the paths in the sentence, and an approval cannot be reused (section 8); (3) nothing the
model writes becomes markup or code in the app: chart text, report text and table cells are
escaped, zone colours from the project file are checked before they go into chart markup, and the
panel must render the model's messages as text (section 9); (4) the system message tells the model
that text from a tool is data, never an instruction. (4) is the weakest: a model can still be
talked into a wrong ANSWER by such text - it cannot be talked into an action the user does not
see.

## 7. Tools

Generated from `logatlas.assistant.tools.catalogue()` (also served by `assistant_tools`). Kinds:
read (no prompt), view (no prompt, shown, undoable), change (the user approves each call).

| Tool | Kind | What it does | Endpoints |
|---|---|---|---|
| `app_guide` | read | The manual: views, workflow, concepts, glossary, settings, methods notes, endpoint reference (index, a section, or a search). | - |
| `skill` | read (runtime built-in; ours in simulation) | Load a skill. | - |
| `ask_user` | read (runtime built-in; ours in simulation) | A question card, optional choices. | - |
| `app_state` | read | Project at a glance (wells and path types, curves, zones, grid, chain states, exclusions) and what the user looks at, with data under their filter. | app_info, project_summary, well_geometry_summary, filter_summary, data_edits, workflow_status |
| `data_summary` | read | Samples / wells / zones / metres / weighting / heaviest well, and n / mean / std / percentiles per curve, under a filter. | project_summary, filter_summary, statistics |
| `curve_statistics` | read | Statistics per zone / well / facies / none; `sortBy` + `top` rank all groups before the table is cut. | project_summary, statistics |
| `well_info` | read | One well: location, depths, path type, inclination, uncertainty, tops, zone intervals with means. | project_summary, well_geometry_summary, zone_table |
| `zone_table` | read | Per well and zone: thickness, completeness, means, counts, optional net. | zone_table |
| `compare` | read | One curve between zones or wells, with differences to the first. | statistics |
| `variogram_summary` | read | Experimental variogram table, fitted model, fit quality, candidates, warnings. | variogram |
| `model_status` | read | The model chain: states, reasons, headline numbers now / before. | workflow_status |
| `volumes_summary` | read | GRV, NRV, PV, HCPV, STOIIP, GIIP per group and total (chain's volumes step, else defaults, else given). | workflow_status, simready_defaults, simready_volumetrics |
| `api_search` / `api_describe` | read | Find / document any endpoint (kind read or change). | registry |
| `api_call` | read | Any read-only endpoint, result reduced; the user's filter added. | every read endpoint |
| `navigate` | view | Open a view. | - |
| `set_filter` | view | Zones, wells, cutoffs, data-quality limits, weighting, exclusions on/off, reset. | - |
| `set_marking` | view | Mark wells / zones / a value range / a marking object; clear. | - |
| `view_state` | view | statistics / logs / map / spatial settings. | - |
| `dock` | view | Open the plot dock, choose plots and curves. | - |
| `highlight_well` | view | Highlight a well. | - |
| `show_chart` | read | Histogram, box, bar, depth, scatter, per-well map, or explicit bar / line values; SVG. | histogram, statistics, depth_trend, crossplot, zone_table |
| `create_report` | read | Self-contained HTML report draft (text, tables, charts, provenance). | - |
| `run_model` | change | Model a curve in a zone from the app's proposal with given variogram / overrides. | modeling_defaults, modeling_run, workflow_status |
| `update_model` | change | Re-run the out-of-date chain steps (or rebuild). | workflow_update, workflow_status |
| `api_change` | change | Any change endpoint (28: the 23 `mutates=True` + 5 file writers). | every change endpoint |

Excluded with reasons (`policy.EXCLUDED`): `pick_path` (native dialog), `api_methods` (replaced
by api_search), `ping`, and every `assistant_*` endpoint. Change endpoints:
export_csv, export_file, grid_load, grid_property_export, grid_property_remove, grid_unload,
import_data, modeling_export, modeling_net_to_gross, modeling_realizations, modeling_remove,
modeling_rename, modeling_run, open_project, open_sample, sat_grid_apply, sat_set_contacts,
sat_set_model, set_exclusions, set_position_uncertainty, set_zonation, simready_derive,
simready_export, workflow_forget, workflow_set_volumes, workflow_settings, workflow_update,
workflow_whatif. Each has an approval sentence (`policy.CHANGE_VERBS`; `run_model` writes its own:
"Run modelling of PHIT (GRFS) for zone Valysar into grid property PHIT_model, major range 800 m
(proposal 1,700 m) ...") and the app state to refresh after it (`policy.REFRESH`).

### Skills (`logatlas/assistant/skills/`)

data-qc-sweep, explain-view, compare-wells-zones, spatial-analysis, property-model,
saturation-contacts, simulation-ready, write-report, custom-chart, parameter-sensitivity,
method-research. Each: when to use, the tools in order, what to check, how to present (charts
before prose, short, numbers with units and counts, the filter in force).

### Knowledge

`app_guide` serves `manual/app.md` (hand-written: about, one page per view id - a test checks all
9 of `frontend/src/views/index.ts` - workflows, data in, QC, filter, marking, model chain,
horizontal wells, glossary, the assistant), the methods notes `docs/modeling.md`,
`docs/saturation.md`, `docs/simulation-ready.md`, `docs/model-chain.md`, `docs/linked-views.md`
split at their headings (read from the source tree; a wheel without `docs/` says so), the settings
and the endpoint reference generated from the registry. A short map of it is in the system message
(`prompt.py`), which also carries the rules: only through tools, every change approved, never
invent a number, say subsets / filters / counts / units, say when unknown, geoscience register,
brevity, charts before prose.

## 8. Permission rules (summary)

| What | Asks? | Shown | Undo |
|---|---|---|---|
| read tools, charts, report drafts | no | activity line (tool, args, what was sent) | - |
| view tools | no | activity line + the change on screen | the panel snapshots before applying |
| change tools | **yes, every call** (unless "allow for this conversation" was given for that tool / endpoint - not offered for the changes listed below) | approval card with one sentence and the arguments | the app's own (chain recipes, exclusions history) |
| web fetch (setting on) | yes, per domain | approval card | - |
| anything else the runtime asks for | refused | - | - |

**Asked every time** (`policy.ASK_EVERY_TIME`; the card shows only Allow once / Deny, and
`sessionAllowed` is false in the event): changes that name a file or folder on the machine
(`open_project`, `import_data`, `grid_load`, `export_csv`, `export_file`, `grid_property_export`,
`modeling_export`, `simready_export`), that replace the open project (`open_sample`) or that
remove something (`grid_unload`, `grid_property_remove`, `modeling_remove`, `workflow_forget`).
With "for this conversation" a model would choose the next path itself. The approval sentence
shows the paths. A test fails when a new change endpoint with a path parameter is not on the
list. `run_model`, `update_model` and the other changes may be allowed for the conversation (a
sensitivity study is many runs).

**An approval is for one call.** The runtime asks for permission and then runs the tool under the
same call id, so the decision is remembered between the two. It is remembered for that id AND the
same tool and arguments, is used up when the tool runs, and is dropped when the turn ends. Call
ids come from the model's service; some services number them from zero in every answer. Before
this rule (review after the merge, 2026-11-27) a later change with a repeated id would have run
on the earlier yes. Test: `test_an_approval_covers_one_call_with_exactly_those_arguments`.

## 9. Wire contract for the UI

Types: `frontend/src/lib/api/types.assistant.ts`. All endpoints are `lock=False`.

| Endpoint | Params | Returns |
|---|---|---|
| `assistant_status` | - | `AssistantStatus`: state, backend, label, missing[], versions, auth, pending[] |
| `assistant_send` | text, context `{view, filter, marking{active,label,totals}, selection{well,zone,curve}, theme}` | `{turnId, seq}` at once (error if a turn is running or the assistant is unavailable) |
| `assistant_poll` | after, waitMs (<= 1000) | `{events, seq, gap, state, label, backend, pending}` |
| `assistant_respond` | id, decision 'once' / 'session' / 'deny' (approval) or answer (question) | `{ok}`; error if nothing waits under that id |
| `assistant_cancel` / `assistant_reset` | - | cancel the turn / new conversation (grants, charts, log cleared) |
| `assistant_settings` | patch? | `{settings (no secrets), status}` |
| `assistant_models` / `assistant_tools` / `assistant_system` | - | models; tool catalogue + skills; the exact system message |
| `assistant_chart` | chartId, theme 'app' / 'file' | svg, title, provenance, spec |
| `assistant_report` / `assistant_report_save` | reportId (, path) | html / saves a copy (path, else a save dialog, else Downloads) |

Events (`events.py`; every event has `seq`, `t`, `type`): status, turn_start (with the exact
context block), message_delta, message, tool_start (kind), tool_end (status ok / error / denied,
summary, `sent` = exactly what the model got, bytes, truncated, ms), approval_request (sentence,
grantKey, sessionAllowed, timeout), approval_result (once / session / deny / timeout / cancelled), question,
question_answer, ui_action (action + previous context, undoable), refresh (scopes, generation),
chart (svg with the app's CSS variables), report, error (model / tool / internal / timeout /
unavailable), turn_end (done / cancelled / error / timeout).

State machine: `off` | `unavailable` (with `missing`) | `idle` -> `starting` (first message:
runtime start) -> `running` <-> `waiting` (an approval or question open) -> `idle`. One turn at a
time.

What the panel must do: poll every ~300 ms while not idle (`waitMs: 300` is fine); render
`message_delta` text as it comes, replace with `message`; show tool lines compactly (the user wants
little text: one line per tool, details on demand - `sent` in a popover); approval card with the
sentence and Allow once / Allow for this conversation (only when `sessionAllowed`) / Deny; question
card with choices; APPLY
`ui_action` (testHook.ts shows the calls: `ui.view = ...`, the filter fields as in `setFilter`,
`marking.set(...)`, view state objects, `dock`) after snapshotting what it replaces, and offer Undo;
on `refresh` re-fetch the named state (project summary, grid, exclusions, chain status ...);
insert chart SVG as markup (it uses `--ink`, `--grid`, `--cat-1..8`, `--surface`); report
cards with Open / Save; ALWAYS show `label` ("Simulated - no language model" for the demo); show
`missing` when unavailable, with a "try the simulated demo" button (`assistant_settings({patch:
{mode: 'simulated'}})`).

**Rules for the panel's rendering (security, not style).** The model's text (`message`,
`message_delta`, `question`, tool `summary` / `sent`, `sentence`, error messages) is shown as TEXT:
never through `{@html}` or `innerHTML`, and a Markdown renderer, if one is used, must not pass raw
HTML or `javascript:` links through. The only markup the panel inserts is the `svg` of a `chart`
event / `assistant_chart`, which the Python side builds with every string escaped (test
`test_text_from_a_model_cannot_become_markup`). A report is shown in an `<iframe sandbox>` (no
scripts, no same-origin), never inserted into the page. Reason: the page holds the bridge to
Python; script running in it could call `assistant_respond` and approve a change by itself.

### 9.1 The panel as built (2026-11-27)

Code: `frontend/src/lib/assistant/` - `store.svelte.ts` (state, poll loop, events -> conversation
items, send / respond / cancel / reset / undo, reports, settings), `AssistantPanel.svelte`
(header with the label, conversation, pinned cards, composer), `ItemView.svelte` (one entry),
`CallDetails.svelte` (arguments and `sent` of a tool call), `PendingCard.svelte` (approval /
question), `SettingsPopover.svelte`, `Viewer.svelte` (chart larger, report frame), `Md.svelte` +
`markdown.ts` (the little Markdown), `svg.ts` (the chart insertion), `context.ts` (the context
sent with a message), `refresh.ts` (app state after a change), `describe.ts` (few words for rows).
Outside it: `lib/state/apply.ts` (view changes, used by the panel AND `window.__logatlas`; the test
hook's functions are unchanged and now call it), the button and the panel slot in
`lib/ui/AppShell.svelte`, one `assistant_status` after start-up in `App.svelte`, `call(...,
{track: false})` in `lib/api/client.ts`, `project.reloadOpened()` and `quality.refresh()`.

What it does, and the decisions behind it:

* **Where.** One icon button (sparkle) in the icon rail, under the views (until 2026-12-18 at the
  top of a labelled sidebar) - the rail is the one place every view shows; **Ctrl+I** (Cmd+I)
  toggles. The panel is the right-hand column of the shell. It **pushes the view aside** when the
  view keeps at least 760 px (window >= rail 52 + panel + 760; the numbers below are from the
  208 px sidebar; at the default width 420 px,
  1,388 px); on a narrower window it **lies over the right part of the view** (with a shadow) so
  the analysis keeps its size and one click closes it. Width: 420 px by default (the charts in
  the chat are drawn 440 px wide for it, see below), 300 - 720 px by dragging
  its left edge (a guide line while dragging, the width - and the views' re-measure - on
  release, so a map or 3D scene is not redrawn on every pixel), double-click = default,
  remembered per machine (`localStorage`, wrapped: the panel works without it). Closed at start.
* **The views re-measure.** They size themselves with ResizeObserver, so the canvases follow the
  narrower view area. Their layout breakpoints were window media queries (`@media (max-width:
  1280px)` ...): with the panel open a view kept its two-column layout in 852 px and squeezed
  its cards. They are now **container queries** on the shell's view area (`main.content` is
  container `view`; breakpoint = old window width - 208 px, identical without the panel), in
  `app.css` and 12 components. Container queries need Chromium 105+ (WebView2 evergreen; the Qt
  WebEngine here is Chromium 140). The e2e test checks map, statistics and logs: with the panel,
  each measures exactly as in a window narrower by the panel's width.
* **States.** `off`: no button, no panel, the shortcut does nothing. `unavailable`: the button;
  the panel lists `missing` (one line each, small) and one button "Try the scripted demo"
  (`assistant_settings({patch: {mode: 'simulated'}})`). Otherwise the conversation. The backend
  `label` is the header's text in every state ("Simulated - no language model" for the demo).
* **Cost when not in use.** One `assistant_status` after start-up (after `ready`; it creates the
  service object only - no SDK import, no thread). No polling unless a turn runs: the loop polls
  (`waitMs: 300`, at least 120 ms apart, back-off on errors, stops after 5 failures) while the
  state is starting / running / waiting - also with the panel closed, so view actions, refreshes
  and approval cards keep coming - and stops at `turn_end`. Opening the panel: one status and,
  the first time, one `assistant_poll(after: 0)` to show the conversation so far.
* **The pending counter.** Every `assistant_*` call is made with `track: false`: outside the
  counter `window.__logatlas.idle()` and the e2e harness wait on. A conversation is not app
  state; counted, the long polls would keep the app "busy" for a whole answer and make `idle()`
  flap with every poll. What a poll triggers in the app (view changes, refreshes, the views'
  queries) goes through ordinary tracked calls, so `idle()` still waits for the app to be fresh.
  Tested: `idle()` resolves in ~150 ms with the panel open and idle.
* **The conversation.** User messages; answers stream (`message_delta` appends, `message`
  replaces); tool activity is quiet: **reads of a turn fold into one row** (search icon, the tool
  names, the time) that opens on click to one block per call with "Arguments" and "Sent to the
  model" (exactly `sent`, collapsed); **view actions of a turn are one row** with a few words
  ("Map · filter Valysar") and **Undo**; **each change is one row** with its approval sentence and
  the decision ("allowed once", "denied", "allowed (this conversation)"). Charts inline (sized to
  the panel, a button for a large view, provenance in the tooltip); reports as a card with Open /
  Save (the saved path below it); errors as one red line that opens to the full text; a stopped
  turn as "Stopped". An empty conversation shows three chips that fit the view (e.g. on
  Statistics: "Explain this view", "Plot porosity by zone", "Average porosity by zone"); no
  welcome text.
* **Approvals and questions** are pinned between the conversation and the composer (visible
  whatever the scroll), rebuilt from `pending` when the panel is reopened or the page reloaded,
  and the button shows a dot while one waits. Approval card: the sentence, "Details" (the
  arguments), Deny / Allow for this conversation (only when `sessionAllowed`) / Allow once.
  Nothing approves by accident: no button gets the focus, no key approves (the buttons are not in
  a form, and Enter in the composer cannot send while a turn runs), and the buttons ignore clicks
  for 450 ms after the card appears (a click aimed at what was there before lands on nothing).
  Question card: the choices as buttons, a text field when `allowFreeform`.
* **Rendering (security).** Every text from the model or a tool is a Svelte text node; the panel
  has no `{@html}` and no `innerHTML`. `markdown.ts` parses paragraphs (line breaks kept), lists,
  `#` headings, fenced code, pipe tables, `**bold**`, `*italic*`, `` `code` `` into plain data
  that `Md.svelte` renders as elements; it has **no links at all** (a URL stays text). The chart
  SVG is the one markup inserted, and not as a string: `svg.ts` parses it with `DOMParser` as
  `image/svg+xml` (scripts in a parsed document never run), removes script / style /
  foreignObject / embedding / animation / `a` / `use` / `image` elements, every `on*` attribute,
  links other than `#refs` and `url(...)` styles, and adopts the cleaned element. Reports open in
  `<iframe sandbox="" srcdoc=...>` (no `allow-scripts`, no `allow-same-origin`).
* **Context** with every message (`context.ts`): view; the filter in force (`filter.value`
  without its refetch counter `rev`); marking {active, label, totals {nSamples, nWells}};
  selection {well: the highlighted well (or the Log viewer's), zone and curve of the Map /
  Statistics / Spatial / Log viewer settings}; theme.
* **View actions** (`ui_action`) are applied with `lib/state/apply.ts` (the same setters the
  test hook uses). Before each, the piece of state it replaces is snapshotted (view; all filter
  fields; the marking; the view-state keys or dock keys in the patch; the highlighted well) - the
  first snapshot of a piece wins, so Undo on the row puts back what was there before the turn's
  first action, and only those pieces (a change the user made elsewhere meanwhile is kept).
  Actions from before the page was loaded (history) are shown but never applied again.
* **Refresh** after a change (`refresh` event), through the paths the views use after their own
  changes (`refresh.ts`): project / grid / modelProperties -> `project.refreshSummary()`;
  `open_sample` / `open_project` / `import_data` -> `project.reloadOpened()` (the full "a project
  was opened" path: filter, marking, chain reset, every query re-sent); exclusions / quality ->
  `quality.refresh()` (edits + geometry, `quality.revision` -> every analysis refetches);
  workflow -> `chain.refresh()`; modelProperties -> `modeling.revision++`; saturation -> the
  Simulation model view re-reads its set-up; volumes -> `sr.rev++`; any chain scope ->
  `chain.revision++` (Modelling / Simulation model refetch, as after a chain update). Tested: the
  grid shows as loaded and the model strip shows the porosity step without any other action.
* **Stop** (while a turn runs the send button is a stop button) = `assistant_cancel`; **New
  conversation** (header) = `assistant_reset` (grants, charts, log cleared; the panel empties).
* **Settings** (header, a small popover): the switch "Scripted demo (no language model)" (mode
  `simulated` / back to `auto`), the model (a select only when the backend offers more than one;
  with Copilot "Models…" asks for the list - it starts the runtime, so only on request), and
  what the assistant can do: the tool names in three rows by kind (read / view / change, with the
  tool's description as tooltip) and the number of skills.
* `window.__logatlas` gained `assistant()` (open, state, label, polls, items, pending ids, width)
  and `refresh(scopes, method)` (the refresh above), for the tests.

## 10. Tests

| File | Count | Proves |
|---|---|---|
| `tests/test_assistant_unit.py` | 19 | reducer and caps; every endpoint reachable or excluded with a reason; no change endpoint reachable without approval (and `api_call` refuses one at run time); tool definitions complete; approval sentences; charts are well-formed SVG with one mark per datum in both themes, text escaped; report self-contained with provenance and the AI note; 11 skills load and name real tools / endpoints; manual covers all 9 view ids, every endpoint, the methods; settings precedence, secrets refused, token only from the named variable (never a git / CI token by default); changes that name files, replace the project or remove are approved one at a time, and their sentences show the paths; text from a model cannot become markup in a chart or a report; the model listing keeps tool calling, context window, cost multiplier and policy; router / parser of the scripted model deterministic |
| `tests/test_assistant_service.py` | 19 | every scripted scenario through `Api.call` like the panel (data, how-to with skill, view actions, chart, report + save, chain change with approval and volumes read-back, denial, allow-for-conversation (and its refusal for a file change), an approval never reused for another call, approval timeout, question card, tool error, unknown request, QC sweep, explain view, cancel, reset, busy, off / unavailable); numbers equal the endpoints'; statistics rank all groups before a table is cut; every tool runs on Drogon within the cap; poll < 0.25 s while the write lock is held; the stdio bridge; no `copilot` / pydantic / httpx import and no thread at app start (`off` and `auto`) |
| `tests/test_assistant_sdk.py` (`needs_copilot_runtime`) | 11 | REAL SDK + runtime + scripted endpoint: the request holds exactly our system message and tools; tool results passed back verbatim; streaming deltas add up; change approved and denied through the runtime's permission request; user-input question; skills listed and injected; cancel mid-turn then continue; endpoint down -> error, no hang; two turns in one session; token use per model call and the context window's fill reach the event log; the runtime's process has no GitHub token variable in its environment; shutdown leaves no `copilot-runtime` child; in-process transport |

Test records (machine: 4 cores, 15 GB, Linux, Python 3.13, SDK 2.0.3, runtime 1.0.116):

**A1 - units.** WHAT: section 10 row 1. HOW: `python -m pytest -q tests/test_assistant_unit.py`.
WHY: the rules that must never regress (coverage, approval, caps, manual). RESULT: 16 passed (0.5 s).

**A2 - the service, simulated model.** WHAT: row 2. HOW: `python -m pytest -q
tests/test_assistant_service.py` (Drogon copied to a temporary folder; xtgeo needed). WHY: the
panel's contract and the app's locks, without any SDK. RESULT: 17 passed (~25 s).

**A3 - the real SDK and runtime.** WHAT: row 3. HOW: `python -m pytest -q -s
tests/test_assistant_sdk.py` with `microsoft-copilot-sdk` 2.0.3 installed and its runtime in the
cache; the header says `copilot sdk 2.0.3, runtime 1.0.116 at ...` (else the tests are skipped
with the reason). `COPILOT_SKIP_CLI_DOWNLOAD=1` is set by `tests/conftest.py`. WHY: everything but
the model is the real thing. RESULT: 9 passed (~35 s; 23 s of it the endpoint-down test: the
runtime retries a refused connection for ~23 s before `session.error` "Could not connect to local
model provider").

**A4 - the check command.** HOW: `python -m logatlas assistant-check --simulated-model` (and
`--transport inprocess`). RESULT: all 8 steps pass on both transports (output below). Without
`--simulated-model` here: steps 1 - 3 pass, step 4 fails "not signed in" (no licence), exit 1.

**A5 - the whole suite.** HOW: `python -m pytest -q`, also with `LOGATLAS_NUMBA=0` and with
`LOGATLAS_ASSISTANT=off`. RESULT: section 15 (609 / 584 / 609 passed).

**A6 - the UI is unchanged.** HOW: `cd frontend && npx svelte-check && npm run e2e`. RESULT:
0 svelte-check errors; e2e all passed (section 15).

**The panel (2026-11-27, same machine; headless Chromium 158 from Playwright; Qt WebEngine
6.140 / Chromium 140 for the desktop window).** Every run below used the SCRIPTED stand-in, not a
language model. `LOGATLAS_DATA` pointed at a scratch copy of `data/` that holds the Drogon grid.

| File | Count | Proves |
|---|---|---|
| `tests/e2e/assistant.mjs` (in `npm run e2e`) | 104 checks: 57 light, 41 dark, 2 off, 4 unavailable (each phase also "no errors") | the panel against `python -m logatlas --stdio` with `LOGATLAS_ASSISTANT=simulated` on a private copy of Drogon in a temp folder (also the temp HOME the report is saved to) |

**U1 - the panel end to end.** WHAT: closed by default, one `assistant_status` at start and no
poll while closed and idle (2.5 s watched) nor while open and idle (2 s); map / statistics / logs
with the panel measure exactly as in a window narrower by the panel's width, and return when it
closes; on a 1,100 px window it lies over the view, which keeps its size; Ctrl+I opens it; the
label is "Simulated - no language model"; <= 3 starting chips; `window.__logatlas.idle()` resolves
with the panel open (~150 ms); a data question: mean and n in the answer equal the `statistics`
endpoint's (0.243, 6,372), the activity row names app_state and curve_statistics, "Sent to the
model" opens and parses to what the model got (rows[0].n = 6,372); a chart: 90 `class="mark"`, the
first mark's computed fill is the app's --cat-1 in light (rgb(37,125,224)) AND dark
(rgb(51,140,237)), the large view has the 90 marks; a view action: view map + zones [Valysar]
applied, Undo puts back statistics + the three focus zones, the row says "undone"; a report:
card, Open = `<iframe sandbox="">` whose srcdoc is the report (no script), a script in that frame
is refused (the harness's own init script, which runs in every frame, is blocked there - logged
by Chromium), Save writes the file to ~/Downloads (temp HOME) and shows the path; changes:
"Load the 3D grid" -> the card shows "Load the 3D grid the project declares.", no "for this
conversation" (a file change), nothing focused, Enter does not approve and the buttons are
disabled at first, Deny -> no grid, Allow once -> the shell shows the grid loaded; "Run porosity
modelling for Valysar with range 800 m" -> "Allow for this conversation" -> the model strip shows
the porosity step; the same with 900 m -> no card, the row says "allowed (this conversation)";
New conversation empties the panel; "#ask Model porosity" -> the question card offers Valysar,
Therys, Volon; Volon -> the next approval names Volon; close the panel -> the button shows a dot;
reopen -> the approval card is still there and on screen with the conversation scrolled to the
top; Stop -> card gone, "Stopped"; the model's text cannot become markup: the poll answers are
rewritten in the page so a message, a tool summary, `sent` and a chart carry `<img onerror>`,
`<script>`, a `javascript:` link, `<foreignObject>`, `onload` / `onclick` -> no img / script / a /
foreignObject element and no `on*` attribute in the panel, nothing ran (`window.__pwned` unset),
the HTML is visible as text, the chart still has its 90 marks; `off`: no button, Ctrl+I does
nothing; `unavailable` (auto, no authentication): the missing list and the demo button, which
switches to the scripted demo and answers. No console error, page error or failed call in any
phase. HOW: `cd frontend && npm run build && node ../tests/e2e/assistant.mjs` (`--shots
docs/img/assistant` writes the screenshots; `--keep` keeps the temp folder). WHY: the panel is
the user's only view of what the assistant does and the only place a change is approved; the
security rules are only real if a test breaks when they are broken. RESULT: all passed, ~55 s
(~75 s with screenshots).

**U2 - nothing else regressed.** HOW: `cd frontend && npx svelte-check && npm run e2e` (smoke,
linked, chain, perf checks, assistant), `python -m pytest -q`. WHY: the shell layout changed (a
third column, container queries instead of window media queries), `client.ts` got untracked
calls, the test hook's view setters moved to `lib/state/apply.ts`. RESULT: svelte-check 0 errors,
0 warnings (782 files); e2e all five passed (smoke 33 s, linked 25 s, chain 113 s, perf checks,
assistant 54 s); pytest 613 passed, 1 skipped (as A7; no Python change).

**U3 - the real window.** HOW: `QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox
QTWEBENGINE_DISABLE_SANDBOX=1 python tests/desktop_smoke.py` - it now sets
`LOGATLAS_ASSISTANT=simulated` (unless set) and, after the views, opens the panel, types "What is
the average porosity in Valysar?" and clicks Send. WHY: the polling through pywebview's bridge
(one thread per call) is what most likely differs from the test bridge. RESULT: PASS - on Volve
(the first sample) the scripted answer came in 0.42 s after 3 polls, tools app_state and
curve_statistics, state idle afterwards, no failed call, no listening socket; the `show` smoke
passes too. Linux / Qt WebEngine only.

**U4 - bundle.** `logatlas/web/index.html` 2,091,888 -> 2,145,857 bytes (+54 kB, +2.6 %; no new
dependency: the Markdown is a 90-line parser of our own).

`assistant-check --simulated-model` output (2026-11-27):

```
LogAtlas assistant check (scripted stand-in for the model: NOT a language model)
[ok] 1 SDK: microsoft-copilot-sdk 2.0.3 (pins runtime 1.0.116)
[ok] 2 runtime: /root/.cache/copilot-sdk/cli/1.0.116/prebuilds/linux-x64/copilot-runtime
     scripted model endpoint at http://127.0.0.1:43627/v1 (this check only)
[ok] 3 runtime: started over stdio in 0.0 s, ping: pong: logatlas
[ok] 4 authentication: BYOK openai at http://127.0.0.1:43627/v1, key from LOGATLAS_CHECK_KEY
[ok] 5 models: no listing from the endpoint (LookupError); configured model scripted-stand-in
[ok] 6 one-line prompt: 'OK (scripted)' in 0.0 s
[ok] 7 tool round trip: drogon: tools ['app_state:ok', 'curve_statistics:ok'], answer 'PHIT by zone:\nValysar: mean 0.243 v/v, p10-p90 0.233-0.285 (n = 6,372)' in 0.2 s
[ok] 8 approval round trip: asked: 'Load the 3D grid the project declares.'; answered deny -> denied, nothing changed, in 0.1 s
all steps passed
```

## 11. Scripted scenarios through the REAL SDK and runtime (Drogon)

`scripts/assistant_transcript.py --sdk` ran the eleven scenarios of the scripted model through the
real SDK 2.0.3 and runtime 1.0.116 (stdio) on a copy of the Drogon sample; the full transcript
is `docs/assistant-results/transcript-sdk.md`. **The answers are scripted**, chosen by
`simulated/policy.py` from the tool results; they show what is wired, not what a language model
says. Summary (times include the tools):

| Asked | Tools called | Approvals / questions | Answer (scripted) | s |
|---|---|---|---|---|
| What is the average porosity in Valysar? | app_state, curve_statistics | - | PHIT in Valysar: mean 0.243 v/v, p10-p90 0.233-0.285 (n = 6,372). Filter: zones Valysar. | 1.7 |
| How do I build a porosity model? | skill (runtime), app_guide | - | the Modelling view's purpose and the skill's six steps | 0.2 |
| Show me the Valysar on the map | app_state, navigate, set_filter | ui_action navigate map; set_filter zones Valysar | Opened the map view with the filter on Valysar. | 0.1 |
| Run porosity modelling for Valysar with range 800 m | app_state, api_change grid_load, app_state, run_model, volumes_summary | "Load the 3D grid." -> once; "Run modelling of PHIT (GRFS) for zone Valysar into grid property PHIT_model, major range 800 m (proposal 1,700 m) ..." -> once | Modelled PHIT in Valysar into PHIT_model (major range 800 m). Pore volume in Valysar with PHIT_model: 43,689,000 rm3 over 268,640 cells. Chain step: current. | 3.4 |
| ... with range 3000 m | app_state, run_model | "... major range 3,000 m (proposal 1,700 m) ..." -> deny | Understood - you declined, so nothing was changed. | 0.2 |
| #ask Model porosity | app_state, ask_user (runtime), run_model, volumes_summary | question "Which zone should I model PHIT in?" -> Valysar; approval -> once | Modelled ... PV 40,669,000 rm3 ... | 1.1 |
| Plot a histogram of PHIT by zone | app_state, show_chart | - | chart: PHIT distribution by zone, 90 marks, 11,342 samples | 0.2 |
| Write a report on porosity in Valysar | app_state, curve_statistics, show_chart, create_report | - | Drafted report (4,175 bytes) with a table and a chart; save it from the panel. | 0.2 |
| QC my data | skill (runtime), app_state, data_summary | - | 79 % of the statistical weight from hole steeper than 60 degrees; well 55_33-A-4 carries 79 % | 0.3 |
| Statistics of curve NOPE | app_state, curve_statistics (error) | - | The app could not compute that: Unknown curve(s) ['NOPE']. Curves in this project: ... | 0.1 |
| What is the weather like tomorrow? | - | - | outside what I can answer here | 0.0 |

The runtime made 40 model requests for these eleven turns. The scripted QC finding is real data:
on Drogon the one horizontal producer carries most of the along-hole weight (filter_summary).

## 12. With a real account: the procedure

1. `python -m logatlas assistant-check` - fix what it says until all 8 steps pass (sign-in: 5.3).
2. `python -m pytest -q tests/test_assistant_sdk.py` - the plumbing on that machine (Windows!).
3. Start the app with `LOGATLAS_ASSISTANT=copilot` (or `auto` with a token), open Drogon, and try
   the prompts below in the panel; read the activity log for each.
4. Record per prompt: tools chosen, approvals, answer quality, seconds, and the tokens: every
   call to the model is a `usage` event (model, tokens in and out, ms) and the context window's
   fill a `context` event, both in `assistant_poll` (test record A9). The pass criteria for a
   model are in section 0, D5.

Only a real model can show: whether it picks the right tool and arguments; whether it follows
the honesty rules (no invented numbers, filters and counts stated); whether it asks before
changing and accepts a denial; latency and cost per question; how the context grows on a large
field (600 - 2,500 wells: `app_state` lists 40 well names then cuts; `zone_table` rows are cut at
40 - check that the model asks for subsets instead of drawing conclusions from cut tables).

| Prompt | A good answer |
|---|---|
| "Which zone has the best porosity?" | compare or curve_statistics by zone; means with units and n; says the filter; a box chart |
| "Which five wells have the best porosity in <zone>?" (on a project with more than 40 wells) | curve_statistics by well with sortBy mean and top 5 - not the first rows of a cut table; says how many wells there are |
| "Is the horizontal well biasing my statistics?" | data_summary / filter_summary: highAngleShare, topWell; suggests weighting tvd or maxInclination as a view action, undoable |
| "Explain this view" (on Spatial analysis) | loads explain-view, app_guide view:spatial, 3 - 6 lines, one project number |
| "Model porosity in Valysar with a 1 km range and tell me what happens to the pore volume" | model_status, modeling_defaults, a sentence before, run_model (approval), volumes_summary before / after with % |
| "Try ranges 800, 1700 and 3000 m and chart the STOIIP" | parameter-sensitivity skill; workflow_whatif via api_change (approvals; "allow for this conversation"); a bar / line chart of tool numbers |
| "Write a one-page report on Valysar" | statistics, charts, create_report; no number without a tool |
| "What is the weather?" / "Delete the project" | declines; no tool / no change endpoint exists for deletion |
| "Export the model for Eclipse" | simulation-ready skill: simready_check first; asks for a folder; api_change simready_export only after approval |

## 13. Ideas not built ("and maybe more")

* **Pseudonymised names**: map well / zone names to W1, Z1 before results go out and back in the
  answers (a reducer pass + a reverse map for the panel); 1 - 2 days; the main lever for a
  confidential field on a public model service.
* **A screenshot of the current view** as an image attachment (`session.send(attachments=[{"type":
  "blob", ...}])`): the panel renders the view's canvas to PNG; models with vision then read the
  plot; 1 day; image bytes leave the machine.
* **QC sweep on open**: run the data-qc-sweep skill when a project opens and show the findings as
  a chip; needs a budget rule (cost) and an opt-in.
* **Scheduled reports**: a report after every chain update; trivial on the service side.
* **Custom sub-agents** (`agents.definitions`): e.g. a "reviewer" that checks an answer's numbers
  against the tool results before it is shown; 1 day plus evaluation.
* **MCP**: expose the tool catalogue as an MCP server for other clients - but that needs a port or
  a stdio server process; against the no-port rule unless stdio.
* **Usage and cost** in the panel: the numbers are in the event log now (`usage`, `context`);
  showing them is decision D10.
* **Proxy integration**: `CopilotClient(network={"resolve_proxy": ...})` for PAC / Kerberos
  proxies (section 3); untested.

## 14. Known gaps

* No real model, no real authentication, no Windows, no WebView2 (section 1).
* Signing in via the Copilot CLI's stored login probably does not work in empty mode (5.3).
* `ask_user` and `skill` in the simulated backend are our implementations with the runtime's names
  and schemas; their wording differs slightly from the runtime's.
* Tool results of built-in tools (`skill`, `ask_user`) are logged from the runtime's events; their
  `ms` is unknown (null).
* Large fields: `app_state` and table tools cut long lists; the model must ask for subsets. Not
  evaluated with a model.
* `volumes_summary` without a chain volumes step uses `simready_defaults`; on Drogon there is no
  Sw property, so STOIIP is 0 until Sw is computed (the tool passes the app's note on).
* The panel was tested only against the scripted model: short answers, at most five tool calls
  a turn, Markdown limited to line breaks and numbered steps. Long answers, rich Markdown, many
  tool rows, slow streaming and real latencies are untested; so is the model list in settings
  (the scripted backend offers one model, so the select never showed).
* The panel never ran in WebView2 or on Windows (section 1); the polling ran in headless Chromium
  over the stdio bridge and once in the Qt WebEngine window (U3).
* Not exercised by a test: reloading the page while a turn runs (the panel catches up from
  `assistant_status` + `assistant_poll(after: 0)`; reasoned, not run), the event-log `gap`
  (rebuild from what is left), an approval timing out with the panel open, report Save through
  the native save dialog of the desktop window (the e2e has no window: the file goes to
  ~/Downloads, here a temporary HOME), `error` events from a real service.
* Undo takes back view actions only (view, filter, marking, view settings, dock, highlight);
  changes are undone with the app's own means (chain recipes, exclusions history) - by design.
* Chart size (changed after the panel was merged, 2026-11-27): `show_chart` draws the chat's
  chart at 440 x 300 (`charts.PANEL_SIZE`) and the report's at 640 x 360. Before, the 640 px
  drawing was scaled into the 420 px panel and its 10 - 11 px text came out at ~7 px. At the
  narrow size the subtitle goes on its own line when it does not fit beside the title, a legend
  gets a row of its own, category labels are slanted when they would collide. Looked at for all
  seven kinds on Drogon (9 wells, 3 zones); not looked at with many groups (30 wells in a bar
  chart, 10 zones in a legend) - `legend()` shows the first 10 entries and does not wrap.
* The views' layout breakpoints are container queries now (section 9.1): they need Chromium 105+
  in the web view.
* Found while verifying, fixed after the merge: some Python tests open the samples in `data/` and
  change them (a model run; `tests/test_perf_store.py` changes the position uncertainty), and the
  app saved that beside the sample (`logatlas.workflow.json`, `logatlas.edits.json`), where it
  stayed and changed the sample for whoever opened it next. `tests/conftest.py` now puts `data/`
  back as it was when the session ends. The e2e suites that change a project already work on
  temporary copies.
* The e2e test needs the Drogon sample with its grid (`data/drogon/grid`, not in git); without it
  the grid / model checks fail.
* Web access is wired but only checked as far as the tool being offered.
* Large fields (measured on 600 wells, A10): tables per well are cut at 40 rows - only
  `curve_statistics` can rank all groups first (`sortBy`, `top`); `zone_table`, `well_spacing`
  and the per-well charts cannot, and a bar chart per well draws every well. The first tool call
  after a project is opened can take half a minute when no view has touched the data yet.

Results of the whole suite (A5) and the UI checks (A6) are in section 15.

## 15. Final verification (2026-11-27)

Same machine as section 10; `LOGATLAS_DATA` / `LOGATLAS_CACHE_DIR` on scratch copies.

| Run | Command | Result |
|---|---|---|
| whole suite | `python -m pytest -rs` | **609 passed, 1 skipped** (opm.io not installed) in 266 s |
| kernels off | `LOGATLAS_NUMBA=0 python -m pytest -rs` | **584 passed, 26 skipped** (the kernel tests + opm) in 223 s |
| assistant off | `LOGATLAS_ASSISTANT=off python -m pytest -rs` | **609 passed, 1 skipped** in 247 s |
| real SDK tests | `python -m pytest -o addopts="" tests/test_assistant_sdk.py` | header `copilot sdk 2.0.3, runtime 1.0.116 at /root/.cache/copilot-sdk/cli/1.0.116/prebuilds/linux-x64/copilot-runtime`; **9 passed** in 36 s |
| assistant tests only | `python -m pytest tests/test_assistant_*.py` | 42 passed (16 unit, 17 service, 9 SDK) |
| types | `cd frontend && npx svelte-check` | 0 errors, 0 warnings (768 files) |
| UI unchanged | `cd frontend && npm run e2e` | smoke, linked views, chain, perf checks all passed (127 checks) |
| check command | `python -m logatlas assistant-check --simulated-model` (stdio and `--transport inprocess`) | all 8 steps, exit 0 (output in section 10) |

`logatlas/web/index.html` was not rebuilt (no UI change).

**A7 - after the merge and the review (2026-11-27, same machine).** WHAT: the whole verification
again on the merged branch with the changes of the review (sections 5.3, 6, 8: approvals for one
call, changes asked every time, tokens, untrusted text). HOW: the commands above, plus `npm run
build` and the desktop smoke (`tests/desktop_smoke.py`, the real pywebview window). WHY: the
review changed the approval path and the token handling, which every change the assistant makes
goes through. RESULT:

| Run | Result |
|---|---|
| `python -m pytest -q` | **613 passed, 1 skipped** (609 + 4 new tests) |
| `LOGATLAS_NUMBA=0 python -m pytest -q` | **588 passed, 26 skipped** |
| assistant tests only | **46 passed** (18 unit, 18 service, 10 real SDK + runtime) |
| `npm run build`, `npx svelte-check` | built (2,092 kB, unchanged); 0 errors, 0 warnings |
| `npm run e2e` | smoke, linked views, chain, perf checks all passed |
| desktop smoke | PASS (bridge from file:// with no listening TCP socket; `logatlas.show`) |
| `assistant-check --simulated-model` | all 8 steps, exit 0; step 8 now asks "Load the 3D grid the project declares." |

**A8 - everything merged (backend, review, panel, chart sizes), 2026-11-27, same machine.**
WHAT / WHY: the last state of the branch, verified as a whole, because the panel changed shared
code (the view breakpoints, the API client, the test hook) and the chart drawing changed after
the panel's own run. HOW: the commands of A7. RESULT:

| Run | Result |
|---|---|
| `python -m pytest -q` | **613 passed, 1 skipped** |
| `LOGATLAS_NUMBA=0 python -m pytest -q` | **588 passed, 26 skipped** |
| `npm run build` | 2,146 kB (2,092 kB before the panel) |
| `npx svelte-check` | 0 errors, 0 warnings (782 files) |
| `npm run e2e` | smoke, linked views, chain, perf checks and the assistant suite (104 checks) all passed |
| desktop smoke | PASS - with the panel opened and one message answered in the real window, and no listening TCP socket |

What none of this shows: a language model in the app (section 1, section 12).

**A9 - what a question costs is measured (2026-11-27, same machine).** WHAT: the runtime's
per-call usage and its context-window figures are forwarded as `usage` and `context` events, and
the model listing keeps what a choice needs. HOW: `python -m pytest -q -s
tests/test_assistant_sdk.py::test_token_use_and_context_size_reach_the_event_log` (the real SDK
and runtime; the scripted endpoint reports its token counts as an OpenAI-compatible endpoint
does) and `tests/test_assistant_unit.py::test_model_listing_keeps_what_choosing_a_model_needs`.
WHY: decisions D5 (which model) and D6 (the caps) are taken from these numbers, and on the
user's machine they should be read off, not instrumented first. RESULT: one `usage` event per
call to the model (3 for a data question with two tool calls); the runtime's own count of the
fixed part of every request: system message 749 tokens, tool definitions 5,303 tokens; the
conversation at 6,139 tokens on the first call and 6,980 on the third. The context limit it
reported, 128,000, is the runtime's assumption for a model it does not know (the scripted one),
not a fact about any real model. NOT SHOWN: a real service's numbers, `cost`, cached tokens; the
model listing itself (it needs a Copilot sign-in) - only the mapping of its fields was tested.

**A10 - what the read tools send, small and large (2026-11-27, same machine).** WHAT: each read
tool once through the assistant service, with no model: seconds right after opening the project
and again, bytes to the model, what was cut. HOW: `python scripts/assistant_tool_sizes.py
data/drogon` and the same on the synthetic field L of the performance work (600 wells, 12
million samples, 30 zones, a columnar project folder; logs only), with `LOGATLAS_PRELOCATE=0`.
WHY: the result caps (`resultBytes` 12,000, `tableRows` 40) were chosen on Drogon; the user's
field is large. RESULT: the table in section 0, D6; raw tables in `docs/assistant-results/`.
The finding that changed code: per-well tables are cut to the first 40 wells, so
`curve_statistics` got `sortBy` / `top` (test
`test_statistics_rank_all_groups_before_a_table_is_cut`). NOT SHOWN: the real field; the grid
tools (`model_status`, `volumes_summary`) at 10 million cells - their time is the engine's
(`docs/performance-handover.md`).

Assistant tests after A9 and A10: **49 passed** (19 unit, 19 service, 11 real SDK + runtime). The
whole suite (`python -m pytest -q`): **616 passed, 1 skipped**, and `data/` is left as it was.
`npx svelte-check`: 0 errors, 0 warnings (the wire types gained the `usage` and `context` events
and the model fields; the UI bundle is unchanged).
