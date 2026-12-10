# Seismic forward modelling - where the work stands

Working note for whoever (person or agent) continues this on branch `claude/great-darwin-lg3mx7`.
Read this, then `git log --oneline -- docs/seismic logatlas/seismic tests/test_seismic_*`.

## What the user asked for (2026-12-10, their words)

"I want to look into seismic modeling. The starting point will be a simulation model, probably
converted to a more easily injested format like 4d array or similar. I will also have a rock physocs
model to convert to acoustic properties. What i want you to implement is the workflow of sesimic
modeling from acoustic grid properties to seismic traces. Performance is key, as i want yo run this
quickly with multiple realizations. But even more important is accuracy and theoretical soundness,
so make sure of correct implementation. I want to look into different ways of modeling, maybe 1d and
psf as options? Do it properly with one parallel agent at the time and careful when running out of
session limits that we dont loose anythin."
Then: "I also want you to have full web access for proper research" (the cloud environment's network
was set to unrestricted).

Rules that follow: ONE subagent at a time (Opus, not Fable, unless the user names Fable); commit and
push at every stable point; keep this file current.

## Documents

* `docs/seismic/research.md` - literature and open-source review (equations, conventions, sources).
* `docs/seismic/design.md` - the design the implementation follows; section 12 records deviations.

## Plan and state

| # | Step | Who | State |
|---|------|-----|-------|
| 1 | Research (`research.md`) | Opus agent | done (commit 48a2556) |
| 2 | Design (`design.md`) reconciled with the research | lead session | done (draft 2) |
| 3 | Core: wavelets, reflectivity, geometry -> times, method 1d, angle stacks, batch, 4D outputs, tests, methods note | Opus agent | running |
| 4 | Method psf (vertical-time resolution function), depth output, tests | Opus agent | not started |
| 5 | Adapters (xtgeo / zcorn, refinement), SEG-Y / npz, a 4D demo on a sample grid, benchmarks | Opus agent | not started |
| 6 | Independent theory review, then fixes | Opus reviewer | not started |

Assumptions not confirmed by the user: engine in this repo as `logatlas/seismic/`, usable from
Python with numpy arrays, no UI; input arrays `(..., ni, nj, nk)` with batch dims in front.

Environment notes: the research agent installed bruges 0.5.4, pylops 2.9.0 and `setuptools<80` into
`.venv` for cross-checks (dev only, not dependencies; tests must skip when they are missing).
