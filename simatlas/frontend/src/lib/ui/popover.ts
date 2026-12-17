/**
 * `use:keepInViewport` - nudges an absolutely positioned popover left so it never
 * overflows the right edge of the window (filter bar popovers near the edge), and caps its
 * height at the room below it (give the popover `overflow-y: auto`).
 */
import type { Action } from 'svelte/action';

export const keepInViewport: Action<HTMLElement> = (node) => {
  const fit = () => {
    node.style.translate = '';
    const r = node.getBoundingClientRect();
    const over = r.right - (window.innerWidth - 12);
    if (over > 0) node.style.translate = `${-Math.min(over, Math.max(0, r.left - 12))}px 0`;
    // never taller than the window below it (UX-19): the popover's own scroll takes the rest
    node.style.maxHeight = '';
    const room = window.innerHeight - node.getBoundingClientRect().top - 12;
    if (node.getBoundingClientRect().height > room) node.style.maxHeight = `${Math.max(160, room)}px`;
  };
  fit();
  window.addEventListener('resize', fit);
  return { destroy: () => window.removeEventListener('resize', fit) };
};
