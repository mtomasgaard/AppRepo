/**
 * `use:resize` - a Svelte action calling back with the element's content-box size
 * (CSS px, rounded) whenever it changes, including the first layout.
 *
 *   <div class="chart" use:resize={(s) => (size = s)}>...</div>
 *
 * For simple cases `bind:clientWidth` / `bind:clientHeight` work too.
 */
import type { Action } from 'svelte/action';

export interface Size {
  width: number;
  height: number;
}

export const resize: Action<HTMLElement, (size: Size) => void> = (node, cb) => {
  let callback = cb;
  let last = '';
  const ro = new ResizeObserver((entries) => {
    const r = entries[0].contentRect;
    const size = { width: Math.round(r.width), height: Math.round(r.height) };
    const k = `${size.width}x${size.height}`;
    if (k !== last) {
      last = k;
      callback(size);
    }
  });
  ro.observe(node);
  return {
    update(next) {
      callback = next;
    },
    destroy() {
      ro.disconnect();
    },
  };
};
