/**
 * `use:keepInViewport` - nudges an absolutely positioned popover left so it never
 * overflows the right edge of the window (filter bar popovers near the edge).
 */
import type { Action } from 'svelte/action';

export const keepInViewport: Action<HTMLElement> = (node) => {
  const fit = () => {
    node.style.translate = '';
    const r = node.getBoundingClientRect();
    const over = r.right - (window.innerWidth - 12);
    if (over > 0) node.style.translate = `${-Math.min(over, Math.max(0, r.left - 12))}px 0`;
  };
  fit();
  window.addEventListener('resize', fit);
  return { destroy: () => window.removeEventListener('resize', fit) };
};
