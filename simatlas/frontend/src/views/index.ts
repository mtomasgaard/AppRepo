import type { Component } from 'svelte';
import type { IconName } from '$lib/ui/Icon.svelte';
import type { ViewId } from '$lib/state/app.svelte';
import OverviewView from './overview/OverviewView.svelte';
import MapView from './map/MapView.svelte';
import SeriesView from './series/SeriesView.svelte';
import WellsView from './wells/WellsView.svelte';
import SectionView from './section/SectionView.svelte';
import View3D from './view3d/View3D.svelte';
import CompareView from './compare/CompareView.svelte';
import ScenariosView from './scenarios/ScenariosView.svelte';

export interface ViewDef {
  id: ViewId;
  label: string;
  icon: IconName;
  component: Component;
  /** which global controls the top bar shows */
  controls: { prop?: boolean; layers?: boolean; compare?: boolean; time?: boolean; ens?: boolean; ensStat?: boolean };
}

export const VIEWS: ViewDef[] = [
  { id: 'overview', label: 'Overview', icon: 'overview', component: OverviewView, controls: {} },
  { id: 'map', label: 'Map', icon: 'map', component: MapView, controls: { prop: true, layers: true, compare: true, time: true, ens: true, ensStat: true } },
  { id: 'view3d', label: '3D', icon: 'view3d', component: View3D, controls: { prop: true, layers: true, compare: true, time: true } },
  { id: 'section', label: 'Cross section', icon: 'section', component: SectionView, controls: { prop: true, layers: true, compare: true, time: true } },
  { id: 'series', label: 'Time series', icon: 'series', component: SeriesView, controls: { time: true, ens: true } },
  { id: 'wells', label: 'Wells', icon: 'wells', component: WellsView, controls: { time: true } },
  { id: 'compare', label: 'Compare runs', icon: 'compare', component: CompareView, controls: { time: true, ens: true } },
  { id: 'scenarios', label: 'Scenarios', icon: 'scenarios', component: ScenariosView, controls: {} },
];
