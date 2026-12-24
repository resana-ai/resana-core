// node icons.mjs <lucide-react folder>: writes lucide.ts with the drawings of the icons topics.ts names (Lucide, ISC licence).
import { readFileSync, writeFileSync } from "node:fs";

const from = process.argv[2];
const names = readFileSync("topics.ts", "utf8").match(/import \{([^}]*)\} from "lucide-react"/)[1].split(",").map((n) => n.trim()).filter((n) => n && !n.startsWith("type "));
const file = (name) => name.replace(/([a-z])([A-Z0-9])/g, "$1-$2").replace(/([0-9])([A-Z])/g, "$1-$2").toLowerCase();
const read = (path) => {
  const source = readFileSync(path, "utf8");
  const other = source.match(/export \{[^}]*default[^}]*\} from '(\.\/[^']+)'/);
  if (other) return read(new URL(other[1], `file://${path}`).pathname);
  const data = source.match(/__iconData = (\{[\s\S]*?\n\});/);
  if (!data) throw new Error(`no drawing in ${path}`);
  return new Function(`return ${data[1]}`)().node;
};
const drawn = (name) =>
  read(`${from}/dist/esm/icons/${file(name)}.mjs`)
    .map(([tag, { key, ...attributes }]) => `<${tag} ${Object.entries(attributes).map(([k, v]) => `${k}="${v}"`).join(" ")}/>`)
    .join("");
writeFileSync(
  "lucide.ts",
  `// Written by icons.mjs from lucide-react (ISC licence). Do not edit.\nexport type LucideIcon = string;\n${names.map((n) => `export const ${n} = ${JSON.stringify(drawn(n))};`).join("\n")}\n`,
);
