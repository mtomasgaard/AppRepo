/**
 * The horizontal variogram model currently set in the Spatial analysis view, for reuse by
 * other views (e.g. the Map view's kriging: `interpolate_map({ algorithm: 'kriging', model })`).
 *
 *   import { horizontalModel } from '$views/spatial/horizontalModel.svelte';
 *   horizontalModel.current          // ExportedHorizontalModel | null (reactive)
 *   horizontalModel.forKriging()     // VariogramModelSpec in data units, or null
 *
 * `current` is null until the view has shown a horizontal variogram with a model, and is
 * cleared when a project is opened. The model describes the PSEUDO-BLOCK variogram the view
 * computes (per proportional layer); it is a sensible starting model for kriging zone averages,
 * but those have a larger support, so expect a smaller sill / larger nugget-free range there.
 */
import type { Transform, VariogramModelSpec } from '$lib/api/types.spatial';
import { project } from '$lib/state/project.svelte';

export interface ExportedHorizontalModel {
  curve: string;
  zone: string | null;
  transform: Transform;
  /** true: nugget/sill are in units of the data variance (sill ~ 1) */
  standardize: boolean;
  /** variance of the analysed data (after transform, before standardising) */
  variance: number;
  /** the model as shown in the view (standardised units when `standardize`), with azimuth/ratio
   *  set from the anisotropy ellipse when the user chose to include it (else 0 / 1) */
  model: Omit<Required<VariogramModelSpec>, 'units'>;
  source: 'fitted' | 'manual';
}

class HorizontalModelStore {
  current = $state.raw<ExportedHorizontalModel | null>(null);

  /** Model in the data's own units (standardised nugget/sill scaled back by the variance);
   *  null when nothing is set or when a transform was applied (the model then describes the
   *  transformed variable, not the raw one). */
  forKriging(): Omit<Required<VariogramModelSpec>, 'units'> | null {
    const c = this.current;
    if (!c || c.transform !== 'none') return null;
    if (!c.standardize) return c.model;
    return { ...c.model, nugget: c.model.nugget * c.variance, sill: c.model.sill * c.variance };
  }
}

export const horizontalModel = new HorizontalModelStore();
project.onLoad(() => (horizontalModel.current = null));
