/**
 * View registry. Order here = order in the sidebar.
 *
 * To plug in a view, replace `src/views/<id>/<Name>View.svelte` - nothing else.
 * The component takes no props; it reads shared state from $lib/state/* and fills the
 * content area (which scrolls; use `.view-page` for a padded column of cards, or
 * `height: 100%` for a full-bleed canvas view).
 *
 *   needsProject  the shell shows "open a project first" instead of the view when none is open
 *   usesFilter    the shell shows the global filter bar above the view
 *   linked        the view takes part in linked selection (docs/linked-views.md): the shell shows
 *                 the marking bar under it - 'dock' with the collapsible plot dock under the view
 *                 (views that show wells in space or depth), 'dock-right' with the plots beside the
 *                 view (its own content is tall: log tracks), 'bar' without plots (the view has
 *                 them itself). A linked view shows `marking` (lib/state/marking.svelte.ts) in its
 *                 own displays.
 */
import type { Component } from 'svelte';
import type { IconName } from '$lib/ui/Icon.svelte';
import OverviewView from './overview/OverviewView.svelte';
import MapView from './map/MapView.svelte';
import LogsView from './logs/LogsView.svelte';
import StatisticsView from './statistics/StatisticsView.svelte';
import SpatialView from './spatial/SpatialView.svelte';
import View3dView from './view3d/View3dView.svelte';
import GridqcView from './gridqc/GridqcView.svelte';
import ModelingView from './modeling/ModelingView.svelte';
import SimreadyView from './simready/SimreadyView.svelte';

export interface ViewDef {
  id: string;
  label: string;
  icon: IconName;
  component: Component;
  /** one line shown in tooltips and the "no project" state */
  description: string;
  needsProject: boolean;
  usesFilter: boolean;
  linked?: 'dock' | 'dock-right' | 'bar';
}

export const VIEWS = [
  { id: 'overview', label: 'Overview', icon: 'overview', component: OverviewView, needsProject: false, usesFilter: false,
    description: 'Project contents: wells, curves, zones and load warnings.' },
  { id: 'map', label: 'Map', icon: 'map', component: MapView, needsProject: true, usesFilter: true, linked: 'dock',
    description: 'Well locations, trajectories and zone-averaged property maps.' },
  { id: 'logs', label: 'Log viewer', icon: 'logs', component: LogsView, needsProject: true, usesFilter: true, linked: 'dock-right',
    description: 'Log tracks per well with zones, tops and cutoffs.' },
  { id: 'statistics', label: 'Statistics', icon: 'statistics', component: StatisticsView, needsProject: true, usesFilter: true, linked: 'bar',
    description: 'Per-zone statistics, histograms, crossplots and trends.' },
  { id: 'spatial', label: 'Spatial analysis', icon: 'spatial', component: SpatialView, needsProject: true, usesFilter: true, linked: 'dock',
    description: 'Lateral trends, variograms and kriged maps.' },
  { id: 'view3d', label: '3D view', icon: 'view3d', component: View3dView, needsProject: true, usesFilter: true, linked: 'dock',
    description: 'Wells, zones and the 3D grid in three dimensions.' },
  { id: 'gridqc', label: 'Grid QC', icon: 'gridqc', component: GridqcView, needsProject: true, usesFilter: true,
    description: 'Upscaled logs against grid properties, cell by cell.' },
  { id: 'modeling', label: 'Modelling', icon: 'modeling', component: ModelingView, needsProject: true, usesFilter: true,
    description: 'Populate the grid from the wells: facies, porosity, permeability and N/G, with a live preview.' },
  { id: 'simready', label: 'Simulation model', icon: 'simready', component: SimreadyView, needsProject: true, usesFilter: true,
    description: 'Contacts and saturation height (J-function), volumes, readiness checks and simulator export.' },
] as const satisfies readonly ViewDef[];

export type ViewId = (typeof VIEWS)[number]['id'];

export function viewById(id: string): ViewDef | undefined {
  return VIEWS.find((v) => v.id === id);
}
