/**
 * View-local state of the Spatial analysis view. Module level, so the settings survive
 * navigating away and back (the view component is unmounted when hidden). Reset when a
 * different project is opened. Nothing here is persisted to disk.
 */
import type {
  AnisotropyResult,
  HorizontalVariogramResult,
  ModelType,
  Transform,
  VariogramModelSpec,
  VariogramResult,
  VerticalVariogramResult,
} from '$lib/api/types.spatial';
import { project } from '$lib/state/project.svelte';

export type Section = 'variograms' | 'trends' | 'data';

/** One model editor (vertical or horizontal variogram). */
export class ModelEditorState {
  /** false = follow the backend fit; true = the user edited a parameter */
  manual = $state(false);
  /** model type the "Auto-fit" button fits ('best' = lowest weighted SSE of the three) */
  fitType = $state<ModelType | 'best'>('best');
  /** the model shown when `manual` (also seeded from the fit when editing starts) */
  model = $state<VariogramModelSpec | null>(null);
  /** experimental settings */
  nLags = $state<number | null>(null);
  lag = $state<number | null>(null);

  /** The model in force: the user's edit, else the fit of the chosen type, else the best fit. */
  effective(res: VariogramResult | null | undefined): VariogramModelSpec | null {
    if (this.manual && this.model) return this.model;
    if (!res) return null;
    if (this.fitType !== 'best') {
      const c = res.candidates.find((m) => m.type === this.fitType);
      if (c) return { type: c.type, nugget: c.nugget, sill: c.sill, range: c.range };
    }
    return res.model;
  }

  reset() {
    this.manual = false;
    this.fitType = 'best';
    this.model = null;
    this.nLags = null;
    this.lag = null;
  }
}

class SpatialViewState {
  section = $state<Section>('variograms');
  /** curve analysed (null = first porosity-like continuous curve) */
  curve = $state<string | null>(null);
  /** the single zone analysed (null = first focus zone in scope) */
  zone = $state<string | null>(null);
  transform = $state<Transform>('none');
  standardize = $state(false);

  vertical = new ModelEditorState();
  horizontal = new ModelEditorState();
  /** vertical only */
  coordinate = $state<'tvdss' | 'stratigraphic'>('tvdss');
  showPerWell = $state(true);
  /** horizontal only */
  nLayers = $state(10);
  /** null = omnidirectional */
  azimuth = $state<number | null>(null);
  azimuthTolerance = $state(22.5);
  /** take the anisotropy ellipse (major azimuth, ratio) into the exported horizontal model */
  useAnisotropy = $state(false);

  /** last results shown (for the parameter summary, spacing bracket and the exported model) */
  vResult = $state.raw<VerticalVariogramResult | null>(null);
  hResult = $state.raw<HorizontalVariogramResult | null>(null);
  anisotropy = $state.raw<AnisotropyResult | null>(null);

  /** trends */
  vtReference = $state<'proportional' | 'top' | 'base'>('proportional');
  vtLayers = $state(20);
  lateralVariable = $state<string>('mean');

  reset() {
    this.section = 'variograms';
    this.curve = null;
    this.zone = null;
    this.transform = 'none';
    this.standardize = false;
    this.vertical.reset();
    this.horizontal.reset();
    this.coordinate = 'tvdss';
    this.nLayers = 10;
    this.azimuth = null;
    this.azimuthTolerance = 22.5;
    this.useAnisotropy = false;
    this.vtReference = 'proportional';
    this.vtLayers = 20;
    this.lateralVariable = 'mean';
    this.vResult = null;
    this.hResult = null;
    this.anisotropy = null;
  }
}

export const sv = new SpatialViewState();
project.onLoad(() => sv.reset());
