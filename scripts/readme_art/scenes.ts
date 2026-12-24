/** Export the same solids the live product handbook uses, retaining each moving piece. */
import { devices, type Device } from "../iso/devices";
import { renderScene, type Solid } from "../iso/engine";
import { block } from "../iso/kit";

const drawing = (id: Device) => {
  const make = devices[id] as (p: [number, number, number], g: string) => Solid[];
  const parts = [
    { id: "plate", solids: [
        block([55, 42, -15], [110, 106, 7], { r: 12, tone: "depth" }),
        block([55, 42, -7], [110, 106, 7], { r: 12, tone: "paper" }),
    ] },
    { id, solids: make([70, 59, 0], id) },
  ];
  // Only keep the world coordinates. A single scale aligns stations of different heights.
  const shapes = renderScene({ parts }).replace(/^<g class="iso-world"[^>]+>/, "")
    .replace(/<g class="iso-flows"><\/g>/g, "").slice(0, -4)
    .replace(/ data-(key|on)(?=[ >])/g, ' data-$1=""');
  return shapes;
};
process.stdout.write(JSON.stringify(Object.fromEntries(
  (Object.keys(devices) as Device[]).map(name => [name, drawing(name)])
)));
