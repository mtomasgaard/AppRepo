---
name: simulation-ready
description: Check that the property set is ready for a simulator (readiness checklist, derived properties, volumes vs simulator initialisation) and export Eclipse include / ROFF files.
---
# Simulation-ready checks and export

## When to use
"Is the model ready for simulation", "export to Eclipse", "why does the simulator get a different STOIIP".

## Tools, in order
1. `api_call` `simready_defaults` - the suggested role -> property mapping (PORO, PERMX, NTG, SWATINIT ...).
2. `api_call` `simready_check` with those properties - pass / info / warn / fail items with cell counts.
3. `volumes_summary` - and the simulator comparison when an Sw property is given.
4. Derived properties if missing (`api_change` `simready_derive`, e.g. PERMZ from kv/kh) - approval.
5. Export (`api_change` `simready_export` with a folder the user named) - approval; never choose
   a folder yourself.

## What to check
- every fail item first, with the number of cells;
- NTG and porosity bounds, permeability zero / negative, SWATINIT vs SWL;
- volumes from the model vs what the simulator initialises.

## How to present
The checklist as a short table (status, item, cells), the fails first, then what to fix and
which tool would do it. Ask before writing files.
