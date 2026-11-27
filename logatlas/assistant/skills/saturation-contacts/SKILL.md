---
name: saturation-contacts
description: Fluid contacts and the saturation-height model (J-function family) - check the contacts against the logs, fit Sw against height, and compute grid Sw.
---
# Saturation height and contacts

## When to use
"Are the contacts right", "fit a J-function", "why is Sw high in this well", "compute Sw on the grid".

## Tools, in order
1. `api_call` `sat_setup` - contacts per region (FWL, GOC, densities, Bo), the saved model, where
   they came from.
2. `api_call` `sat_fit` (swCurve, porosityCurve, permeabilityCurve as in the project) - the fit per
   rock type, its misfit, the sample counts.
3. `api_call` `sat_fwl_scan` - misfit against the FWL per region or well: does the data prefer
   another level?
4. `api_call` `sat_well_profile` for a well the user names - log Sw vs model Sw along the well.
5. Changes (THE USER APPROVES): `api_change` `sat_set_contacts`, `sat_set_model`,
   `sat_grid_apply`. Then `volumes_summary`.

## What to check
- the FWL scan minimum vs the given FWL (metres apart?);
- wells with Sw systematically above / below the model (perched water, a different region);
- the fit's sample counts per rock type.

## How to present
A table of contacts per region, the fit quality in one line, the wells that disagree, and the
proposed change as a sentence the user can approve. Say that the contacts are inputs the user owns.
