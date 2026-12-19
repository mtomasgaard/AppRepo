/** App-level state: bridge, theme, current view, engine info. */
import { bridgeReady, bridgeKind, call } from '$lib/api/client';
import { resetTheme } from '$lib/charts/colors';

export type ViewId = 'dashboard' | 'library' | 'data';

export interface EmbeddableApp {
  id: 'simatlas' | 'logatlas';
  name: string;
  description: string;
  available: boolean;
  samples: { id: string; name: string }[];
}

export interface AppInfo {
  name: string;
  version: string;
  backend: 'python' | 'dotnet';
  desktop: boolean;
  home: string;
  apps: EmbeddableApp[];
}

const THEME_KEY = 'dashatlas.theme';

function initialTheme(): 'light' | 'dark' {
  try {
    const t = localStorage.getItem(THEME_KEY);
    if (t === 'light' || t === 'dark') return t;
  } catch {
    /* file:// storage may be unavailable */
  }
  return 'light';
}

class AppState {
  bridge = $state<'waiting' | 'ready' | 'missing'>('waiting');
  host = $state<'pywebview' | 'webview2' | null>(null);
  view = $state<ViewId>('dashboard');
  theme = $state<'light' | 'dark'>(initialTheme());
  /** neutral tint of the open dashboard's palette (warm, cool, neutral); charts re-read colours when it changes */
  tint = $state<'warm' | 'cool' | 'neutral'>('warm');
  /** bumps when the dataset catalog changes (queries re-send) */
  generation = $state(0);
  info = $state.raw<AppInfo | null>(null);

  constructor() {
    if (typeof document !== "undefined") {
      document.documentElement.dataset.theme = this.theme;
      document.documentElement.dataset.tint = this.tint; // the default palette's (Basin) neutrals until a dashboard sets its own
    }
  }

  setTheme(t: 'light' | 'dark') {
    document.documentElement.dataset.theme = t; // before charts read the custom properties
    resetTheme();
    this.theme = t;
    try {
      localStorage.setItem(THEME_KEY, t);
    } catch {
      /* ignore */
    }
  }

  async init(): Promise<void> {
    const timer = setTimeout(() => {
      if (this.bridge === 'waiting') this.bridge = 'missing';
    }, 4000);
    await bridgeReady();
    clearTimeout(timer);
    this.host = bridgeKind();
    this.bridge = 'ready';
    this.info = await call<AppInfo>('app_info');
  }
}

export const app = new AppState();
