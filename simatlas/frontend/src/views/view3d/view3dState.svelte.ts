/** 3D view settings (module level, so they survive switching views). */
import type { Camera } from './raster';

class View3DState {
  gridKey = $state('');
  i = $state<[number, number]>([1, 1]); // 1-based, inclusive
  j = $state<[number, number]>([1, 1]);
  filter = $state(false);
  range = $state<[number, number] | null>(null);
  rangeFor = $state('');
  vex = $state(5);
  edges = $state(true);
  wells = $state(true);
  names = $state(true);
  cam = $state<Camera | null>(null);
}

export const v3 = new View3DState();

if (typeof window !== 'undefined') (window as unknown as { __simatlas3d: View3DState }).__simatlas3d = v3;
