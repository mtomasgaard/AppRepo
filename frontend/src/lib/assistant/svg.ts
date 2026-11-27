/**
 * `use:svgChart={svg}` - puts the SVG of an assistant `chart` event into the element. This is the
 * ONE place the panel inserts markup that came from the assistant (docs/assistant.md section 9).
 *
 * The Python side builds the SVG with every string escaped (charts.py). As a second line of
 * defence it is parsed as an XML document of its own (scripts in a parsed document never run),
 * everything that can carry script or load something is removed - script / style / foreignObject /
 * embedding elements, `on*` attributes, links other than in-document `#refs`, `style` that
 * loads a URL - and only then adopted into the page. No innerHTML.
 */
import type { Action } from 'svelte/action';

const DROP = new Set(['script', 'style', 'foreignobject', 'iframe', 'object', 'embed', 'audio', 'video', 'image', 'use', 'a', 'animate', 'set', 'animatemotion', 'animatetransform', 'handler', 'listener']);

function clean(el: Element) {
  for (const child of [...el.children]) {
    if (DROP.has(child.localName.toLowerCase())) child.remove();
    else clean(child);
  }
  for (const a of [...el.attributes]) {
    const n = a.name.toLowerCase();
    const v = a.value.trim().toLowerCase();
    if (n.startsWith('on') || ((n === 'href' || n.endsWith(':href')) && !v.startsWith('#')) || (n === 'style' && /url\s*\(|expression|@import/.test(v)) || /^\s*(javascript|data|vbscript):/.test(v)) {
      el.removeAttribute(a.name);
    }
  }
}

/** The chart as a clean element, or null when the text is not an SVG document. */
export function chartElement(svg: string): SVGSVGElement | null {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml');
  const root = doc.documentElement;
  if (!root || root.localName !== 'svg' || doc.getElementsByTagName('parsererror').length) return null;
  clean(root);
  root.removeAttribute('width');
  root.removeAttribute('height');
  return document.importNode(root, true) as unknown as SVGSVGElement;
}

export const svgChart: Action<HTMLElement, string> = (node, svg) => {
  const put = (s: string) => {
    const el = chartElement(s);
    node.replaceChildren(...(el ? [el] : []));
  };
  put(svg);
  return { update: put };
};
