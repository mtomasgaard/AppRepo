---
name: explain-view
description: Explain what the view the user is looking at shows, how to read it and what to do with it, using the app context and the manual.
---
# Explain this view

## When to use
"What am I looking at", "what does this view do", "how do I use this", "explain this plot".

## Tools, in order
1. Read the view id from the app context block of the message (view: ...).
2. `app_guide` with `view:<id>` - purpose, controls, use it for.
3. If the question is about a method behind the view (variogram, declustering, kriging,
   J-function...), `app_guide` with words of the method to find its methods section.
4. Optionally one data tool to make it concrete for this project (e.g. `curve_statistics` for
   Statistics, `variogram_summary` for Spatial analysis) - under the user's filter.

## How to present
Three to six short lines: what the view shows, how to read the main display, one thing worth
looking at in THIS project (with its number), and where to go next. No long prose. Never invent a
control the manual does not describe; say when you do not know.
