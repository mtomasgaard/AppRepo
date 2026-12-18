/**
 * UI state shared by every view: active view, theme, cross-view well highlight.
 *
 *   import { ui } from '$lib/state/ui.svelte';
 *   ui.view = 'logs';             // navigate
 *   ui.highlightedWell = 'A-1';   // emphasise one well everywhere (null = none)
 *   ui.theme                      // 'light' | 'dark' (resolved; reactive)
 */
import type { ViewId } from '$views/index';

export type ThemePref = 'system' | 'light' | 'dark';
const THEME_KEY = 'logatlas.theme';

function readPref(): ThemePref {
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === 'light' || v === 'dark' || v === 'system') return v;
  } catch {
    /* storage unavailable (file:// in some webviews) - fall back to the OS */
  }
  return 'system';
}

const media = typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: dark)') : null;

class UiState {
  /** id of the visible view (see src/views/index.ts) */
  view = $state<ViewId>('overview');
  /** a well emphasised across views (map, logs, charts, 3D); null = none */
  highlightedWell = $state<string | null>(null);
  /** user's theme choice */
  themePref = $state<ThemePref>(readPref());
  #osDark = $state(media?.matches ?? false);
  /** resolved theme; charts re-render when it changes */
  theme = $derived<'light' | 'dark'>(
    this.themePref === 'system' ? (this.#osDark ? 'dark' : 'light') : this.themePref,
  );

  constructor() {
    media?.addEventListener('change', (e) => (this.#osDark = e.matches));
    applyThemeAttr(this.themePref);
  }

  setTheme(pref: ThemePref) {
    // Apply the attribute synchronously so colour reads (getComputedStyle) made by
    // charts reacting to `theme` already see the new values.
    applyThemeAttr(pref);
    this.themePref = pref;
    try {
      localStorage.setItem(THEME_KEY, pref);
    } catch {
      /* not persisted - fine */
    }
  }

  toggleTheme() {
    this.setTheme(this.theme === 'dark' ? 'light' : 'dark');
  }
}

function applyThemeAttr(pref: ThemePref) {
  const root = document.documentElement;
  if (pref === 'system') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', pref);
}

export const ui = new UiState();
