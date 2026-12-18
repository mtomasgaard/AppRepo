/**
 * Scene3D: the three.js renderer, camera, orbit controls and lights for the 3D view.
 *
 * - Renders ON DEMAND (control change, camera move, damping, camera tweens), never in
 *   a permanent loop.
 * - Content lives in named layers (`setLayer('wells', group)`); replacing a layer
 *   disposes the previous GPU resources.
 * - Z is up; camera presets look at the current content box.
 * - `preserveDrawingBuffer` keeps the last frame readable for PNG export and headless
 *   screenshots (the e2e harness captures the canvas after idle) - with hardware WebGL only;
 *   under software rendering the copy costs too much and readers call `renderNow()` first.
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { disposeTree } from './geometry';
import { PERF } from '$lib/perf';

/**
 * What WebGL this window gets: 'hardware', 'software' (SwiftShader, llvmpipe, Microsoft Basic
 * Render Driver - the GPU is off or unusable) or 'none'. Probed once on a throwaway canvas.
 */
export type GlKind = 'hardware' | 'software' | 'none';
let probed: { kind: GlKind; renderer: string } | null = null;
export function probeWebGL(): { kind: GlKind; renderer: string } {
  if (probed) return probed;
  try {
    const c = document.createElement('canvas');
    const gl = (c.getContext('webgl2') || c.getContext('webgl')) as WebGLRenderingContext | null;
    if (!gl) return (probed = { kind: 'none', renderer: 'none' });
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    const renderer = String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    probed = { kind: /swiftshader|llvmpipe|softpipe|software|basic render/i.test(renderer) ? 'software' : 'hardware', renderer };
  } catch {
    probed = { kind: 'none', renderer: 'none' };
  }
  return probed;
}
const reducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

export type CameraPreset = 'home' | 'top' | 'south' | 'east' | 'fit';

export interface SceneCallbacks {
  /** called after every rendered frame (overlay labels follow the camera) */
  afterRender?: () => void;
  /** WebGL context lost (true) / restored (false) */
  contextLost?: (lost: boolean) => void;
}

const FOV = 32;

export class Scene3D {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera: THREE.PerspectiveCamera;
  readonly controls: OrbitControls;
  readonly canvas: HTMLCanvasElement;
  #layers = new Map<string, THREE.Object3D>();
  #raf = 0;
  #tween: { t0: number; dur: number; p0: THREE.Vector3; p1: THREE.Vector3; c0: THREE.Vector3; c1: THREE.Vector3 } | null =
    null;
  /** content box (scene coordinates): zoom limits and the 'fit' preset */
  #box = new THREE.Box3(new THREE.Vector3(-1, -1, -1), new THREE.Vector3(1, 1, 1));
  /** the part worth framing by default (reservoir section), used by the other presets */
  #core = this.#box.clone();
  #cb: SceneCallbacks;
  #width = 1;
  #height = 1;
  #disposed = false;
  /** WebGL runs on the CPU: no MSAA, pixel ratio 1, a coarser frame while the camera moves */
  readonly software: boolean;
  readonly glRenderer: string;
  #restRatio = 1;
  #moving = false;
  #restTimer: ReturnType<typeof setTimeout> | undefined;

  /** Throws when WebGL is unavailable; the caller shows a message. */
  constructor(canvas: HTMLCanvasElement, cb: SceneCallbacks = {}) {
    this.canvas = canvas;
    this.#cb = cb;
    const gl = probeWebGL();
    this.software = gl.kind === 'software';
    this.glRenderer = gl.renderer;
    this.renderer = new THREE.WebGLRenderer({
      canvas,
      // multisampling on the CPU costs about as much as the rest of the frame
      antialias: !this.software,
      // keeping the last frame readable costs a full-frame copy per frame on the CPU; under
      // software rendering it is off and a PNG export renders synchronously first (renderNow)
      preserveDrawingBuffer: !this.software,
      powerPreference: 'default',
    });
    this.#restRatio = this.software ? PERF.view3dSoftwarePixelRatio : Math.min(window.devicePixelRatio || 1, 2);
    this.renderer.setPixelRatio(this.#restRatio);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;

    this.camera = new THREE.PerspectiveCamera(FOV, 1, 1, 1e6);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(-1000, -1500, 800);

    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.14;
    this.controls.screenSpacePanning = true;
    this.controls.zoomToCursor = true;
    this.controls.maxPolarAngle = Math.PI * 0.98;
    this.controls.addEventListener('change', () => this.requestRender());
    // a coarser frame while the camera is being moved (software rendering), the full one at rest
    this.controls.addEventListener('start', () => {
      this.userMoves++;
      this.#setMoving(true);
    });
    this.controls.addEventListener('end', () => this.#setMoving(false));

    // calm lighting: soft sky/ground fill plus one key light from the upper south-west
    const hemi = new THREE.HemisphereLight(0xffffff, 0xb8b8b8, 2.3);
    hemi.position.set(0, 0, 1);
    const key = new THREE.DirectionalLight(0xffffff, 1.0);
    key.position.set(-0.45, -0.6, 1);
    this.scene.add(hemi, key);

    canvas.addEventListener('webglcontextlost', this.#onLost, false);
    canvas.addEventListener('webglcontextrestored', this.#onRestored, false);
  }

  /** how often the user has started moving the camera (orbit, pan, zoom) - a later automatic fit must not undo that */
  userMoves = 0;

  #onLost = (e: Event) => {
    e.preventDefault(); // allow restoration
    cancelAnimationFrame(this.#raf);
    this.#raf = 0;
    this.#cb.contextLost?.(true);
  };
  #onRestored = () => {
    this.#cb.contextLost?.(false);
    this.requestRender();
  };

  #setMoving(on: boolean) {
    clearTimeout(this.#restTimer);
    if (!this.software || PERF.view3dMotionPixelRatio >= this.#restRatio) return;
    if (on) {
      if (this.#moving) return;
      this.#moving = true;
      this.renderer.setPixelRatio(PERF.view3dMotionPixelRatio);
      this.requestRender();
    } else {
      // damping keeps the camera moving a little after the pointer is released
      this.#restTimer = setTimeout(() => {
        this.#moving = false;
        this.renderer.setPixelRatio(this.#restRatio);
        this.requestRender();
      }, PERF.view3dMotionRestMs);
    }
  }

  setBackground(css: string) {
    this.scene.background = new THREE.Color().setStyle(css);
    this.requestRender();
  }

  resize(width: number, height: number) {
    if (width < 1 || height < 1) return;
    this.#width = width;
    this.#height = height;
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.requestRender();
  }

  get size() {
    return { width: this.#width, height: this.#height };
  }

  /** Replace a named layer (null removes it). The old one is disposed. */
  setLayer(name: string, obj: THREE.Object3D | null) {
    const old = this.#layers.get(name);
    if (old === obj) return;
    disposeTree(old);
    if (obj) {
      this.scene.add(obj);
      this.#layers.set(name, obj);
    } else this.#layers.delete(name);
    this.requestRender();
  }

  layer(name: string) {
    return this.#layers.get(name) ?? null;
  }

  setBox(box: THREE.Box3, core: THREE.Box3 = box) {
    this.#box = box.clone();
    this.#core = core.clone();
    const r = this.#radius(this.#box);
    this.controls.minDistance = r * 0.02;
    this.controls.maxDistance = r * 8;
    this.camera.near = Math.max(0.5, r * 0.002);
    this.camera.far = r * 40;
    this.camera.updateProjectionMatrix();
  }

  #radius(box: THREE.Box3) {
    return Math.max(1, box.getBoundingSphere(new THREE.Sphere()).radius);
  }

  /**
   * Distance from the box centre, along `dir`, at which all 8 box corners fit the
   * view (tighter than fitting the bounding sphere for flat, wide boxes).
   */
  #fitDistance(box: THREE.Box3, dir: THREE.Vector3) {
    const vfov = (FOV * Math.PI) / 180;
    const tanV = Math.tan(vfov / 2);
    const tanH = tanV * this.camera.aspect;
    const basis = new THREE.Matrix4().lookAt(dir, new THREE.Vector3(), this.camera.up);
    const right = new THREE.Vector3(), up = new THREE.Vector3(), back = new THREE.Vector3();
    basis.extractBasis(right, up, back);
    const c = box.getCenter(new THREE.Vector3());
    const v = new THREE.Vector3();
    let d = 0;
    for (let i = 0; i < 8; i++) {
      v.set(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).sub(c);
      const x = Math.abs(v.dot(right)), y = Math.abs(v.dot(up)), z = v.dot(back);
      d = Math.max(d, z + x / tanH, z + y / tanV);
    }
    return Math.max(d * 1.06, this.#radius(box) * 0.5);
  }

  /** Move the camera to a preset (animated unless `instant`). */
  preset(p: CameraPreset, instant = false) {
    const box = p === 'fit' ? this.#box : this.#core;
    const c = box.getCenter(new THREE.Vector3());
    let dir: THREE.Vector3;
    if (p === 'fit') dir = this.camera.position.clone().sub(this.controls.target).normalize();
    else if (p === 'top') dir = new THREE.Vector3(0, -0.001, 1);
    else if (p === 'south') dir = new THREE.Vector3(0, -1, 0.06);
    else if (p === 'east') dir = new THREE.Vector3(1, 0, 0.06);
    else dir = new THREE.Vector3(-0.55, -0.85, 0.62); // home: from the south-west, above
    dir.normalize();
    const dist = this.#fitDistance(box, dir);
    const pos = c.clone().addScaledVector(dir, dist);
    if (instant || reducedMotion()) {
      this.#tween = null;
      this.camera.position.copy(pos);
      this.controls.target.copy(c);
      this.controls.update();
      this.requestRender();
      return;
    }
    this.#tween = {
      t0: performance.now(),
      dur: 450,
      p0: this.camera.position.clone(),
      p1: pos,
      c0: this.controls.target.clone(),
      c1: c,
    };
    this.requestRender();
  }

  /** Fit a box (scene coordinates) from the current viewing direction, without animation. */
  frame(box: THREE.Box3) {
    const c = box.getCenter(new THREE.Vector3());
    const dir = this.camera.position.clone().sub(this.controls.target).normalize();
    this.#tween = null;
    this.camera.position.copy(c).addScaledVector(dir, this.#fitDistance(box, dir));
    this.controls.target.copy(c);
    this.controls.update();
    this.requestRender();
  }

  /**
   * Look along a well stretch from behind its start (heel) toward its end (toe), slightly
   * above it: how one inspects a lateral against zone tops and grid layers.
   */
  lookAlong(from: THREE.Vector3, to: THREE.Vector3) {
    const dir = to.clone().sub(from);
    dir.z = 0;
    const len = Math.max(dir.length(), 100);
    if (dir.lengthSq() < 1e-6) dir.set(0, 1, 0);
    dir.normalize();
    // behind the heel, a little to the side and above, so a vertical band along the
    // well (uncertainty ribbon, grid layers) is seen obliquely rather than edge-on
    const side = new THREE.Vector3(-dir.y, dir.x, 0);
    const target = from.clone().lerp(to, 0.55);
    const pos = from.clone().addScaledVector(dir, -0.7 * len).addScaledVector(side, 0.35 * len);
    pos.z = Math.max(from.z, to.z) + 0.3 * len;
    if (reducedMotion()) {
      this.camera.position.copy(pos);
      this.controls.target.copy(target);
      this.controls.update();
      this.requestRender();
      return;
    }
    this.#tween = {
      t0: performance.now(),
      dur: 600,
      p0: this.camera.position.clone(),
      p1: pos,
      c0: this.controls.target.clone(),
      c1: target,
    };
    this.requestRender();
  }

  /**
   * Keep the camera's view when the vertical exaggeration changes: scale the target
   * and camera heights by the same ratio.
   */
  rescaleZ(ratio: number) {
    if (!Number.isFinite(ratio) || ratio === 1) return;
    this.controls.target.z *= ratio;
    this.camera.position.z *= ratio;
    this.controls.update();
    this.requestRender();
  }

  requestRender() {
    if (this.#disposed || this.#raf) return;
    this.#raf = requestAnimationFrame(this.#frame);
  }

  /** Render synchronously (before reading pixels). */
  renderNow() {
    this.renderer.render(this.scene, this.camera);
  }

  #frame = () => {
    this.#raf = 0;
    if (this.#disposed) return;
    let more = false;
    if (this.#tween) {
      const tw = this.#tween;
      const t = Math.min(1, (performance.now() - tw.t0) / tw.dur);
      const e = t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
      this.camera.position.lerpVectors(tw.p0, tw.p1, e);
      this.controls.target.lerpVectors(tw.c0, tw.c1, e);
      if (t >= 1) this.#tween = null;
      else more = true;
    }
    // update() applies damping; it fires 'change' (-> requestRender) while still moving
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
    this.#cb.afterRender?.();
    if (more) this.requestRender();
  };

  /** Project a scene point to CSS pixels; null when behind the camera. */
  project(v: THREE.Vector3, out = new THREE.Vector3()): { x: number; y: number } | null {
    out.copy(v).project(this.camera);
    if (out.z > 1 || out.z < -1) return null;
    return { x: (out.x * 0.5 + 0.5) * this.#width, y: (-out.y * 0.5 + 0.5) * this.#height };
  }

  dispose() {
    this.#disposed = true;
    cancelAnimationFrame(this.#raf);
    clearTimeout(this.#restTimer);
    for (const name of [...this.#layers.keys()]) this.setLayer(name, null);
    this.controls.dispose();
    this.canvas.removeEventListener('webglcontextlost', this.#onLost);
    this.canvas.removeEventListener('webglcontextrestored', this.#onRestored);
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}
