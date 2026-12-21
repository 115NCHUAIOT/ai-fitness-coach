import { cp, mkdir, readFile, readdir, rm, stat } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(scriptDir, "../../../..");
const distDir = resolve(repoRoot, "dist");
const webRoot = join(repoRoot, "app", "webUI");
const iconRoot = join(webRoot, "icon");

async function assertPath(path, kind) {
  const info = await stat(path).catch(() => null);
  if (!info || (kind === "directory" ? !info.isDirectory() : !info.isFile())) {
    throw new Error(`Required ${kind} is missing: ${path}`);
  }
}

async function copyContents(source, destination, excluded = new Set()) {
  await mkdir(destination, { recursive: true });
  for (const entry of await readdir(source, { withFileTypes: true })) {
    if (excluded.has(entry.name)) continue;
    await cp(join(source, entry.name), join(destination, entry.name), {
      recursive: true,
      force: true,
    });
  }
}

async function copyFile(source, destination) {
  await mkdir(dirname(destination), { recursive: true });
  await cp(source, destination, { force: true });
}

const requiredInputs = [
  [join(iconRoot, "public"), "directory"],
  [join(iconRoot, "src"), "directory"],
  [join(iconRoot, "node_modules", "katex", "dist"), "directory"],
  [
    join(
      iconRoot,
      "node_modules",
      "@openai",
      "agents-realtime",
      "dist",
      "bundle",
      "openai-realtime-agents.umd.js",
    ),
    "file",
  ],
  [join(webRoot, "dataWindow"), "directory"],
  [join(webRoot, "openStreet"), "directory"],
  [join(webRoot, "foodCaleries"), "directory"],
  [join(repoRoot, "cloudflare", "pages", "_routes.json"), "file"],
  [join(repoRoot, "functions", "[[path]].js"), "file"],
];

for (const [path, kind] of requiredInputs) await assertPath(path, kind);

if (distDir !== resolve(repoRoot, "dist")) {
  throw new Error("Refusing to build outside the repository dist directory");
}

await rm(distDir, { recursive: true, force: true });
await mkdir(distDir, { recursive: true });

await copyContents(join(iconRoot, "public"), distDir, new Set(["dev"]));
await copyContents(join(iconRoot, "src"), join(distDir, "src"));
await copyContents(
  join(iconRoot, "node_modules", "katex", "dist"),
  join(distDir, "vendor", "katex"),
);
await copyFile(
  join(
    iconRoot,
    "node_modules",
    "@openai",
    "agents-realtime",
    "dist",
    "bundle",
    "openai-realtime-agents.umd.js",
  ),
  join(distDir, "vendor", "openai-realtime-agents.umd.js"),
);

const dataWindow = join(webRoot, "dataWindow");
for (const file of ["fitnessPanel.js", "runAssist.mjs", "outdoorResult.js"]) {
  await copyFile(join(dataWindow, file), join(distDir, file));
}
await copyFile(
  join(dataWindow, "fitnessPanel.css"),
  join(distDir, "styles", "fitnessPanel.css"),
);

const mapRoot = join(webRoot, "openStreet");
const mapAssetsDir = join(distDir, "map-assets");
await copyContents(mapRoot, mapAssetsDir, new Set(["index.html", "demo-login.html"]));
await copyFile(join(mapRoot, "index.html"), join(distDir, "map.html"));

await copyContents(join(webRoot, "foodCaleries"), join(distDir, "food"));
await copyFile(
  join(repoRoot, "cloudflare", "pages", "_routes.json"),
  join(distDir, "_routes.json"),
);

const requiredOutputs = [
  "index.html",
  "src/main.js",
  "styles/style.css",
  "styles/fitnessPanel.css",
  "vendor/katex/katex.min.css",
  "vendor/katex/katex.min.js",
  "vendor/openai-realtime-agents.umd.js",
  "fitnessPanel.js",
  "runAssist.mjs",
  "outdoorResult.js",
  "map.html",
  "map-assets/src/pages/outdoors.js",
  "map-assets/vendor/leaflet/leaflet.js",
  "food/food.html",
  "food/src/styles/food.css",
  "_routes.json",
];

for (const relativePath of requiredOutputs) {
  await assertPath(join(distDir, relativePath), "file");
}

const routes = JSON.parse(await readFile(join(distDir, "_routes.json"), "utf8"));
if (!Array.isArray(routes.include) || !routes.include.includes("/api/*")) {
  throw new Error("Pages _routes.json is missing the API function route");
}

console.log(`Cloudflare Pages static output ready: ${distDir}`);
console.log(`Verified ${requiredOutputs.length} required output files and _routes.json.`);