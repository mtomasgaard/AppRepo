---
name: method-research
description: Explain a method the app uses (variograms, kriging, declustering, GRFS / SGS, truncated Gaussian facies, J-function, volumetrics, blocking) from the app's methods notes, and how it is set in the app.
---
# Method research

## When to use
"How does the app compute ...", "what is declustering", "which J-function", "is this like Petrel".

## Tools, in order
1. `app_guide` with words of the method (e.g. "declustering", "J-function", "co-simulation") -
   returns the best methods section and the other matching sections.
2. `app_guide` with one of `alsoMatching` if the first is not the right one.
3. Only if the web setting is on and the user asks for outside sources: the web tool (each fetch is
   approved by the user). Never send project data, well names or numbers to the web.

## How to present
The method in plain terms (a few lines), how the app implements it and where it is set in the UI,
and its limits as the notes state them. Quote the notes' own numbers only with their context.
Say when the notes do not cover the question.
