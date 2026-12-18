---
name: parameter-sensitivity
description: A few what-if runs of one modelling parameter (e.g. the variogram range) and a table of how the property and the volumes respond.
---
# Parameter sensitivity

## When to use
"How sensitive are the volumes to the range", "try 800, 1500 and 3000 m", "what if the porosity target is higher".

## Tools, in order
1. `model_status` - the step to vary (its id) and what is downstream.
2. Tell the user how many runs and roughly how long (a Drogon zone takes seconds; a large field
   longer). Ask with `ask_user` if the values are not given.
3. For each value: `api_change` `workflow_whatif` with the step id and the edited params - runs the
   step and its dependants on temporary copies, nothing stored (THE USER APPROVES; "allow for this
   conversation" covers the series). Use `run_model` instead only if the user wants the result kept.
4. `show_chart` kind 'line' or 'bar' with data from the results (value -> STOIIP or PV).
5. A table: parameter value, property mean, PV, STOIIP, change vs base in %.

## What to check
- seeds are the same in every run (the chain keeps them), so the differences are the parameter's;
- one realisation is not an uncertainty range: say so, and offer realisations if it matters.

## How to present
The chart, the table, one line of interpretation. Nothing is stored unless the user asks.
