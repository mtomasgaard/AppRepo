---
name: custom-chart
description: Draw a custom chart (histogram, box, bar, depth profile, crossplot, per-well map, or a line / bar of values from earlier results) in the chat.
---
# Custom chart

## When to use
"Plot ...", "show me a histogram of", "crossplot X against Y", "chart the sensitivity".

## Tools, in order
1. Exact curve / zone names from `app_state` if unsure.
2. `show_chart` with a spec:
   - distribution: {kind:'histogram', curve, groupBy:'zone'|'none'|'FACIES', bins}
   - spread per group: {kind:'box', curve, groupBy}
   - means per group: {kind:'bar', curve, groupBy}
   - against depth: {kind:'depth', curve}
   - relation: {kind:'scatter', x, y} (coloured by zone; log axes follow the curves)
   - in plan view: {kind:'map', curve} (per-well means)
   - values you computed with tools (a sensitivity table): {kind:'bar'|'line', data:{...}}
   Restrict with zones / wells, or leave the user's filter.
3. If the user wants it interactive in the app, use `navigate` / `view_state` / `dock` instead.

## How to present
The chart is shown in the chat. Add at most two lines: what to notice, with a number (and the
sample count) from the tool result.
