# The live model chain

A model in LogAtlas is a chain of jobs, as in Petrel's workflow editor or an RMS workflow:
facies -> porosity -> permeability -> N/G -> Sw -> derived properties -> volumes. Every computed grid
property keeps the **recipe** it was made with and what it depends on, so going back to one step,
changing a parameter and running it brings everything after it up to date, and the volumes move
while the user is still looking at the step they edited. Code: `logatlas/workflow/`; endpoints
`workflow_*` (`logatlas/api/endpoints_workflow.py`); wire types
`frontend/src/lib/api/types.workflow.ts`; UI: `frontend/src/lib/workflow/` (the model strip and its
store), used by the Modelling and Simulation model views.

## Steps, recipes and inputs

A **step** is one result: a modelling property (`modeling_run`, one call per zone it was run in), a
realisation set (`modeling_realizations`), N/G from facies (`modeling_net_to_gross`), the Sw property
with its companions (`sat_grid_apply`), a derived property (`simready_derive`) or the model's volumes
(`workflow_set_volumes`). The recipe of a call is **the exact parameters of that endpoint**, recorded
by the endpoint itself when it succeeds; re-running it is calling the same endpoint again, so nothing
about the engines is re-implemented and the seeds are the same: an upstream change shows up as a
change of the model, not as a new random draw.

A call's inputs are

| Input | Fingerprint | Used by |
|---|---|---|
| grid property (made by another step, or imported) | hash of its values (of the call's layers for a modelling job) | facies for per-facies modelling, the co-simulation secondary, porosity / permeability / rock type of Sw, the properties of the volumes and derived properties |
| realisation set | hashes of all its members | a modelling job conditioned to a set; volumes over a set |
| data filter | the filter of the job (zone selection excluded) against the UI's current filter | modelling jobs (the scale-up) |
| manual exclusions, position-uncertainty settings | their saved values | modelling jobs |
| saved contacts / saturation-height model | what changes Sw (for Sw, region properties); everything incl. volume factors (for volumes) | Sw, volumes, contact / rock-type regions |

A call made with a working (unsaved) contact set-up or saturation model keeps a copy in its recipe
and says so; once those are saved, the recipe refers to the saved set-up instead.

## States

* **current** - the recipe, every input and every output are unchanged since the step ran, and every
  step upstream is current;
* **stale** - something changed; the reasons are listed in the user's words ("PHIT_model changed
  (porosity was re-run)", "the data filter changed (no filter -> INCL <= 60)", "waits for KLOGH_model
  (out of date)", "SW_SHF is not in the grid: ... rebuild it"). Its numbers are those of the last run;
* **failed** - the last re-run raised (the message is the first reason); what depends on it waits;
* **never** - a recipe without a run.

Because the inputs are fingerprinted by value, a step re-run with identical results leaves its
dependants current: after "Rebuild model" the volumes need no re-run when the rebuilt properties are
bit-identical (they are, on both samples).

## Updating

`workflow_update` re-runs the out-of-date steps in dependency order (ties broken by the chain order
above) with their recipes and the current data filter, and returns per step the headline numbers
before and after: mean per zone of a property (or of a set's `_mean`), PV, HCPV, STOIIP and GIIP of
the volumes. The UI calls it one step at a time to show progress. With **Update downstream** on (the
default, kept with the recipes) every run of a step in the views is followed by an update of what
depends on it; off, the dependants are marked out of date and one click updates them. A change of
the data filter or of the saved contacts never starts an update by itself: it marks the steps out of
date and the strip offers the update.

Realisation sets flow through: naming a set as the facies or the secondary of a modelling job couples
realisation r to realisation r (the engine's rule), and volumes over a porosity set recompute Sw for
every member from the saturation-height model with that member's porosity (and the member of a
permeability set co-simulated with it), reporting the spread with the number of realisations.

## Persistence

Recipes are saved in `logatlas.workflow.json` beside `logatlas.edits.json` (project folder, or
`~/.logatlas` when it is read-only); source data are never written. Computed properties are not
saved: after reopening a project every step whose property is missing is out of date and **Rebuild
model** regenerates them from their recipes (Drogon: 5 steps in about 5 s; Volve: 4 steps in about
2 s).

## The model strip

Both views show the same strip: the chain as chips coloured by state (hover for reasons, run time and
engine notes; click to open the step), the headline numbers with the change since the previous run
("STOIIP 22.76 MSm³ from 22.16 +2.7 %"), the Update downstream switch, Update / Rebuild buttons, and a
line saying what the last update re-ran, what it did not and why. A number whose step is not current
is faded and tagged "out of date" or "updating"; a realisation-dependent number says over how many
realisations it was taken. In the Modelling view, opening a step that was run restores the exact
parameters of its recipe, and a line compares the edited parameters with the stored ones ("Changed
since the stored run of PHIT_model in Valysar: majorRange: 1700 -> 3000 ...", with "Revert to stored"
and "What-if downstream", whose result is marked "what-if · not stored").

## Limits

* "What-if downstream" (`workflow_whatif`) runs an edited step and its dependants on temporary copies
  and shows the effect before anything is stored (the stored run then gives exactly those numbers:
  same recipes, same seeds). It is a button, not live while dragging: on Drogon the co-simulated
  permeability takes 2.5 - 3 s of a 4 - 5 s chain. Realisation sets downstream are left out of it.
* Volumes over a realisation set use the stored members (`keep`), at most 100.
* Sw per realisation is recomputed only for porosity sets (and the permeability set coupled to them);
  an N/G or Sw set replaces its property and leaves the rest as stored. A facies set reaches the
  volumes through the porosity modelled per facies of it, not directly.
* A property changed in place by other code without replacing its array is still detected (values are
  hashed every evaluation), but its step can only report "changed outside the model chain".
