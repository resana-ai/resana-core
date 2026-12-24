import { deviceScene, type Device } from "./devices";
import { mountScene, renderScene } from "./engine";
import { Bot, FileText, KeyRound, LayoutGrid, Link2, Plug, Route } from "./lucide";
import { topicDevice, topicIcon } from "./topics";

/**
 * Signs and drawings for the handbook and API reference (static/reference/reference.js), which every product ships.
 * `sign` and `drawing` answer null when the words say nothing, so the page stays whole without them.
 */

const sections: Record<string, string> = { handbook: FileText, api: Plug, features: LayoutGrid, workflows: Route, tools: Bot, events: Link2, scopes: KeyRound };

function sign(paths: string | null): HTMLElement | null {
  if (!paths) return null;
  const box = document.createElement("span");
  box.className = "sign";
  box.setAttribute("aria-hidden", "true");
  box.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`;
  return box;
}

const live = new WeakMap<SVGSVGElement, ReturnType<typeof mountScene>>();
function release(root: HTMLElement) {
  for (const svg of root.querySelectorAll<SVGSVGElement>("svg[data-reference-art]")) {
    live.get(svg)?.destroy();
    live.delete(svg);
  }
}

function drawing(words: string, other?: Device): SVGSVGElement | null {
  const device = topicDevice(words) ?? other;
  if (!device) return null;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "iso-scene");
  svg.setAttribute("viewBox", "0 0 480 372");
  svg.setAttribute("aria-hidden", "true");
  const scene = deviceScene([{ id: device, device }]);
  svg.innerHTML = renderScene(scene);
  svg.dataset.referenceArt = device;
  requestAnimationFrame(() => {
    if (svg.isConnected) live.set(svg, mountScene(svg, scene));
  });
  return svg;
}

declare global {
  interface Window { ResanaArt?: unknown }
}
window.ResanaArt = { release, section: (id: string) => sign(sections[id] ?? null), topic: (words: string) => sign(topicIcon(words)), drawing };
