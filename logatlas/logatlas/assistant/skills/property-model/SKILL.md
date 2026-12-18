---
name: property-model
description: Build or tune a property model (facies, porosity, permeability, N/G) for a zone with the app's modelling engine and see the volumes move through the live model chain.
---
# Build or tune a property model

## When to use
"Model porosity in Valysar", "use a longer range", "what happens to the volumes if...".

## Tools, in order
1. `app_state` - a grid must be loaded (else propose `api_change` grid_load - the user approves).
2. `model_status` - what the chain already holds (facies before porosity when porosity is
   modelled per facies; permeability after porosity when co-simulated).
3. `api_call` `modeling_defaults` with curve and zone - the app's proposal (variogram, transform,
   distribution) and its diagnostics (laterals, declustering).
4. Tell the user what you will run and why the parameters differ from the proposal, then
   `run_model` (curve, zone, name, the ranges you change) - THE USER APPROVES IT.
5. `model_status` - downstream steps now stale or updated; if stale and the user wants it,
   `update_model` (approval).
6. `volumes_summary` - PV / HCPV / STOIIP after the change; compare with the chain's previous
   headline numbers.

## What to check
- conditioning: the cells with wells must reproduce the blocked values (maxAbsError near 0);
- the model mean vs the declustered data mean of the zone;
- a range shorter than the well spacing gives a noisy model; longer than the field gives a smooth one.

## How to present
Before the run: one sentence of what will change. After: the property mean and the volumes before
-> after with the percentage change, the state of the chain, and one chart if useful (box of the
curve by zone, or the modelling preview the user can open in the Modelling view).
