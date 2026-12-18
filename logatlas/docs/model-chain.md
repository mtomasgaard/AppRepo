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
model** regenerates them from their recipes. The time grows with the zones modelled: a modelling
step re-runs every zone it was run in. Measured on Drogon (2026-11-26, the e2e chain scenario,
shared machine): with one zone per step 5 steps take about 5 s; with all three zones (facies,
porosity, co-simulated permeability in Valysar, Therys and Volon, N/G, Sw) 12.8 s - facies 1.0 s,
porosity 2.1 s, permeability 8.9 s (about 3 s per zone), N/G 0.1 s, Sw 0.7 s. Volve: 4 steps in
about 2 s (one zone). The UX review's 16 s was the three-zone model on a busier machine; the
per-zone cost is unchanged, so there is no regression - the earlier figure was for one zone.

A project that declares a grid loads it by itself after opening (read in the background with
`grid_prefetch`, then attached), so a reopened model only waits for *Rebuild model*; before the
grid is in, the Modelling view says that a saved model with N steps is rebuilt after it loads.

## The model strip

Both views show the same strip: the chain as chips coloured by state (hover for reasons, run time and
engine notes; click to open the step), the headline numbers with the change since the previous run
("STOIIP 22.76 MSm³ from 22.16 +2.7 %"), the Update downstream switch, Update / Rebuild buttons, and a
report of what the last update re-ran, what it did not and why (a check / warning icon on the strip;
the text on hover; it disappears once a step it did not touch goes out of date, so it never
describes an older model). A number whose step is not current
is faded and tagged "out of date" or "updating"; a realisation-dependent number says over how many
realisations it was taken. "from" compares like with like: a zone's mean with the same zone's previous
mean, the all-zone mean only with a previous run over the same zones; otherwise the number says
"first run". In the Modelling view, opening a step that was run restores the exact
parameters of its recipe, and a line compares the edited parameters with the stored ones ("Changed
since the stored run of PHIT_model in Valysar: Major range: 1700 -> 3000 ...", in the parameter
panel's words, with how many steps downstream will update - all of them, not only the direct
dependants - "Revert to stored" and "What-if downstream", whose result is marked "what-if · not
stored"). "Run all zones" runs the zone shown with its parameters as edited, then every other grid
zone as it opens (its stored recipe, else the proposal from its data): one stored run per zone, one
update of the chain at the end.

## What Sw and the volumes read

The Simulation model's inputs default to the model the chain built: grid saturation's porosity,
permeability and rock type, and the volumes' porosity and N/G, are the chain's porosity,
permeability, facies and N/G properties once these are modelled over the grid (defined in at least
95 % of the active cells - a porosity run in one zone of three is not yet the model's porosity);
before that, the property linked to the fitted curve, else common names (`default_grid_properties`,
`logatlas/api/endpoints_saturation.py`; the hand-over roles PORO / PERMX / NTG likewise). An input
the user set by hand keeps their choice. `workflow_status` lists for every Sw and volumes step what
it reads (`reads`: role, property, the step that made it, and the chain's own property for that
role when the step reads another one); the strip shows those in the chip's details and tags a chip
"← PHIT" in amber when it reads an imported property while the model has its own.

Why this matters: with the imported PHIT as the volumes' porosity, editing the porosity model moved
the cell-mean porosity by +37 % and the STOIIP by -0.1 % (UX review). With the defaults now, the e2e
chain scenario edits the Valysar porosity target (declustered -> Normal 0.26 / 0.07, major range
3000 m): mean porosity +16.5 %, PV +2.2 %, STOIIP +1.8 %. The volumes move by less than the cell
mean because the edit lifts mostly the non-net facies (floodplain, coal: N/G 0) while the channels
already sit near 0.26 - a single target distribution applies to every facies when porosity is
modelled per facies (see the Resolution of docs/review/ux.md).

## Limits

* "What-if downstream" (`workflow_whatif`) runs an edited step and its dependants on temporary copies
  and shows the effect before anything is stored (the stored run then gives exactly those numbers:
  same recipes, same seeds). It is a button, not live while dragging: on Drogon the co-simulated
  permeability takes 2.5 - 3 s per zone (about 9 s for three zones of a ~10 s chain). Realisation
  sets downstream are left out of it.
* Volumes over a realisation set use the stored members (`keep`), at most 100.
* Sw per realisation is recomputed only for porosity sets (and the permeability set coupled to them);
  an N/G or Sw set replaces its property and leaves the rest as stored. A facies set reaches the
  volumes through the porosity modelled per facies of it, not directly.
* A property changed in place by other code without replacing its array is still detected (values are
  hashed every evaluation), but its step can only report "changed outside the model chain".
