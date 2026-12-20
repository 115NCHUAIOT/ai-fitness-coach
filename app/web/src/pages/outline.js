const SVG = "http://www.w3.org/2000/svg";
// Render the planned route as a north-up fallback when tiles fail.
export function outline(route) {
  const coords = route.geojson.coordinates;
  const scale = Math.cos((coords[0][1] * Math.PI) / 180);
  const xs = coords.map(([x]) => x * scale);
  const ys = coords.map(([, y]) => -y);
  const left = Math.min(...xs),
    top = Math.min(...ys);
  const width = Math.max(...xs) - left,
    height = Math.max(...ys) - top;
  const factor = 90 / Math.max(width, height);
  const points = xs.map((x, i) => [
    50 + (x - left - width / 2) * factor,
    50 + (ys[i] - top - height / 2) * factor,
  ]);
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "polyline");
  path.setAttribute("points", points.join(" "));
  const start = document.createElementNS(SVG, "circle");
  start.setAttribute("cx", points[0][0]);
  start.setAttribute("cy", points[0][1]);
  start.setAttribute("r", "8");
  svg.append(path, start);
  return svg;
}
