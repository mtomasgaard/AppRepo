/**
 * Grid shell loading for the 3D view: one `grid_mesh` request per contiguous K block
 * (several grid zones selected through the zone filter), merged into one GridMesh.
 * Same contract as createQuery: latest request wins, previous data is kept while loading,
 * rapid changes are debounced, the backend's user errors (e.g. the triangle cap) surface
 * as `error`.
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type { GridMesh, GridMeshParams } from '$lib/api/types.grid';
import { project } from '$lib/state/project.svelte';

export interface MeshLoader {
  readonly data: GridMesh | undefined;
  readonly loading: boolean;
  readonly error: ApiCallError | null;
}

/** `spec` returns the requests to merge; [] = nothing to show, null = pause. */
export function createMeshLoader(spec: () => GridMeshParams[] | null, debounceMs = 250): MeshLoader {
  let data = $state.raw<GridMesh | undefined>(undefined);
  let loading = $state(false);
  let error = $state.raw<ApiCallError | null>(null);
  let seq = 0;
  let lastKey = '';
  let first = true;

  $effect(() => {
    const reqs = spec();
    if (!reqs) {
      seq++;
      lastKey = '';
      loading = false;
      return;
    }
    const key = project.generation + '|' + JSON.stringify(reqs);
    if (key === lastKey) return;
    lastKey = key;
    const id = ++seq;
    const params = JSON.parse(JSON.stringify(reqs)) as GridMeshParams[];
    loading = true;
    let started = false;
    const timer = setTimeout(
      async () => {
        started = true;
        try {
          const parts = await Promise.all(params.map((p) => call<GridMesh>('grid_mesh', p)));
          if (id !== seq) return;
          data = mergeMeshes(parts);
          error = null;
        } catch (e) {
          if (id !== seq) return;
          error = toApiError(e, 'grid_mesh');
        } finally {
          if (id === seq) loading = false;
        }
      },
      first ? 0 : debounceMs,
    );
    first = false;
    return () => {
      if (!started) {
        clearTimeout(timer);
        if (lastKey === key) lastKey = '';
      }
    };
  });

  return {
    get data() {
      return data;
    },
    get loading() {
      return loading;
    },
    get error() {
      return error;
    },
  };
}

/** An empty mesh (selection that matches no grid zone). */
function emptyMesh(): GridMesh {
  return {
    property: null,
    origin: [0, 0],
    kRange: [0, 0],
    iRange: [0, 0],
    jRange: [0, 0],
    nCells: 0,
    nFaces: 0,
    nTriangles: 0,
    vertices: new Float32Array(0),
    indices: new Uint32Array(0),
    values: null,
    faceCell: new Uint32Array(0),
    faceKind: new Uint8Array(0),
    kind: 'continuous',
    codes: [],
    valueRange: [null, null],
  };
}

/**
 * Concatenate shells of disjoint K blocks (faces own their vertices, so indices only
 * shift). Faces where two blocks touch stay: each block is a closed shell of its own.
 */
export function mergeMeshes(parts: GridMesh[]): GridMesh {
  if (!parts.length) return emptyMesh();
  if (parts.length === 1) return parts[0];
  const nFaces = parts.reduce((a, m) => a + m.nFaces, 0);
  const vertices = new Float32Array(nFaces * 12);
  const indices = new Uint32Array(nFaces * 6);
  const faceCell = new Uint32Array(nFaces);
  const faceKind = new Uint8Array(nFaces);
  const values = parts[0].values ? new Float32Array(nFaces) : null;
  let f = 0;
  let lo: number | null = null, hi: number | null = null;
  for (const m of parts) {
    vertices.set(m.vertices, f * 12);
    for (let i = 0; i < m.indices.length; i++) indices[f * 6 + i] = m.indices[i] + f * 4;
    faceCell.set(m.faceCell, f);
    faceKind.set(m.faceKind, f);
    if (values && m.values) values.set(m.values, f);
    const [a, b] = m.valueRange;
    if (a !== null) lo = lo === null ? a : Math.min(lo, a);
    if (b !== null) hi = hi === null ? b : Math.max(hi, b);
    f += m.nFaces;
  }
  const k = parts.map((m) => m.kRange);
  return {
    ...parts[0],
    kRange: [Math.min(...k.map((r) => r[0])), Math.max(...k.map((r) => r[1]))],
    nCells: parts.reduce((a, m) => a + m.nCells, 0),
    nFaces,
    nTriangles: parts.reduce((a, m) => a + m.nTriangles, 0),
    vertices,
    indices,
    values,
    faceCell,
    faceKind,
    valueRange: [lo, hi],
  };
}
