---
name: write-report
description: Draft a short self-contained HTML report (findings, tables, charts, provenance) from tool results of this conversation.
---
# Write a report

## When to use
"Write a report", "summarise this for my team", "make a one-pager on the Valysar".

## Tools, in order
1. Gather the numbers with data tools (`curve_statistics`, `compare`, `zone_table`,
   `volumes_summary`, `model_status` ...). Every number in the report must come from a tool
   result of this conversation.
2. Draw the charts with `show_chart` (one per key point; keep their chartIds).
3. `create_report` with a title and 2 - 5 sections: {heading, text (short paragraphs or "- "
   bullets), charts: [chartIds], table: {columns, rows}}.

## What to check
- each section has one message; the text states numbers with units and sample counts;
- the filter in force is stated (the report adds it, but say it in the text when it matters);
- nothing invented: no number that did not come from a tool.

## How to present
Tell the user the report is drafted, what it contains in one line, and that they save it from the
panel where they want. The report itself says an AI assistant drafted it.
