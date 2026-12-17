import { app } from './app.svelte';

/** Set the time bar to the report step at (or just before) a time picked in a chart. */
export function pickStep(ms: number): void {
  const r = app.run;
  if (!r) return;
  let s = 0;
  r.dates.forEach((d, i) => {
    if (Date.parse(d + 'T00:00:00Z') <= ms + 43_200_000) s = i;
  });
  app.playing = false;
  app.step = s;
}
