import { deviceScene, devices, products, type Device } from "./devices";
import { mountScene, renderScene } from "./engine";
import { topicDevice, topicIcon } from "./topics";

/**
 * Core's isometric scenes. A page asks for them by name:
 *   <svg class="iso-scene" data-iso="board search review">   one to four devices (or product ids) on one floor
 * Headings get a small sign of what they are about, and a page without a scene gets one device beside its title.
 * Both are decoration, chosen by the words (topics.ts); `data-plain` on a heading leaves it alone.
 * Build with `sh scripts/iso/build.sh`; engine.ts, kit.ts, devices.ts and topics.ts are the same files as in `@resana/ui`.
 */

const known = (name: string): name is Device => name in devices;

const SVG = "http://www.w3.org/2000/svg";
const bare = (heading: Element) => !heading.hasAttribute("data-plain") && !heading.querySelector("svg, img, button, input, .avatar");

const title = document.querySelector<HTMLElement>("main h1.section-title") ?? document.querySelector<HTMLElement>("main h1:not(.auth-art *)");
if (title && bare(title) && !document.querySelector("main svg[data-iso]")) {
  // a page can name its own device: a title that is a company's name says nothing about the subject
  const device = (title.dataset.device as Device | undefined) ?? topicDevice(title.textContent ?? "") ?? topicDevice(document.querySelector("main .section-sub")?.textContent ?? "");
  if (device) {
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("class", "iso-scene title-device");
    svg.setAttribute("viewBox", "0 0 480 372");
    svg.setAttribute("aria-hidden", "true");
    svg.dataset.iso = device;
    title.classList.add("with-device");
    title.prepend(svg);
  }
}
for (const heading of document.querySelectorAll<HTMLElement>("main :is(.card, .stack) h2")) {
  const icon = bare(heading) && topicIcon(heading.textContent ?? "");
  if (!icon) continue;
  const sign = document.createElement("span");
  sign.className = "section-sign";
  sign.setAttribute("aria-hidden", "true");
  sign.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">${icon}</svg>`;
  heading.classList.add("signed");
  heading.prepend(sign);
}

for (const svg of document.querySelectorAll<SVGSVGElement>("svg[data-iso]")) {
  const names = (svg.dataset.iso ?? "").split(" ").filter(Boolean).slice(0, 4);
  if (!names.length) continue;
  const scene = deviceScene(names.map((id) => ({ id, device: products[id] ?? (known(id) ? id : "tools") })));
  svg.innerHTML = renderScene(scene);
  const box = svg.parentElement!;
  const pins = new Map([...box.querySelectorAll<HTMLElement>("[data-pin]")].map((node) => [node.dataset.pin!, node]));
  const show = (id: string | null) => {
    for (const [name, node] of pins) node.classList.toggle("hot", name === id);
  };
  const tell = (type: string, id: string | null) => svg.dispatchEvent(new CustomEvent(type, { bubbles: true, detail: id }));
  const mounted = mountScene(svg, scene, {
    pins,
    onHover: (id) => { show(id); tell("iso-hover", id); },
    onPress: (id) => tell("iso-press", id),
  });
  for (const [name, node] of pins) {
    const on = () => { mounted.focus(name); show(name); };
    const off = () => { mounted.focus(null); show(null); };
    node.addEventListener("pointerenter", on);
    node.addEventListener("focus", on);
    node.addEventListener("pointerleave", off);
    node.addEventListener("blur", off);
  }
  // Another control on the page can raise a part: svg.dispatchEvent(new CustomEvent("iso-focus", {detail: name})).
  svg.addEventListener("iso-focus", (event) => {
    const id = (event as CustomEvent<string | null>).detail;
    mounted.focus(id);
    show(id);
  });
}
