#!/usr/bin/env node
// Compares the colors of one region in two images, on a grid, to check a color or gradient claim.
//
// node compare-colors.cjs --sharp <dir> --a <png> --b <png> [--a-crop x,y,w,h] [--b-crop x,y,w,h]
//   [--cols 5] [--rows 3] [--skip fx,fy,fx2,fy2 ...]
//
// Both regions are scaled to the same size. Each point is the average of an 11x11 patch, which
// smooths dot patterns. --skip leaves out a rectangle in fractions (0..1), for example a logo.
const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : fallback;
};
const all = (name) => args.flatMap((a, i) => (a === `--${name}` ? [args[i + 1]] : []));

const sharpDir = opt("sharp");
const a = opt("a");
const b = opt("b");
if (!sharpDir || !a || !b) {
  console.error("usage: compare-colors.cjs --sharp <dir> --a <png> --b <png> [options]");
  process.exit(2);
}
const sharp = require(sharpDir);
const crop = (s) => {
  if (!s) return undefined;
  const [left, top, width, height] = s.split(",").map(Number);
  return { left, top, width, height };
};
const cols = Number(opt("cols", "5"));
const rows = Number(opt("rows", "3"));
const skips = all("skip").map((s) => s.split(",").map(Number));
const W = 480;
const H = 300;

const load = async (path, region) => {
  let img = sharp(path).removeAlpha();
  if (region) img = img.extract(region);
  const { data } = await img.resize(W, H, { fit: "fill" }).raw().toBuffer({ resolveWithObject: true });
  return (fx, fy) => {
    const cx = Math.round(fx * (W - 1));
    const cy = Math.round(fy * (H - 1));
    const sum = [0, 0, 0];
    let n = 0;
    for (let dx = -5; dx <= 5; dx++)
      for (let dy = -5; dy <= 5; dy++) {
        const x = Math.min(W - 1, Math.max(0, cx + dx));
        const y = Math.min(H - 1, Math.max(0, cy + dy));
        const i = (y * W + x) * 3;
        sum[0] += data[i];
        sum[1] += data[i + 1];
        sum[2] += data[i + 2];
        n++;
      }
    return sum.map((s) => Math.round(s / n));
  };
};

(async () => {
  const pa = await load(a, crop(opt("a-crop")));
  const pb = await load(b, crop(opt("b-crop")));
  let worst = 0;
  console.log("point      a              b              a - b");
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      const fx = cols === 1 ? 0.5 : 0.05 + (0.9 * c) / (cols - 1);
      const fy = rows === 1 ? 0.5 : 0.1 + (0.8 * r) / (rows - 1);
      if (skips.some(([x1, y1, x2, y2]) => fx >= x1 && fx <= x2 && fy >= y1 && fy <= y2)) continue;
      const va = pa(fx, fy);
      const vb = pb(fx, fy);
      const diff = va.map((v, i) => v - vb[i]);
      worst = Math.max(worst, ...diff.map(Math.abs));
      console.log(`${fx.toFixed(2)},${fy.toFixed(2)}  ${va.join(",").padEnd(13)}  ${vb.join(",").padEnd(13)}  ${diff.join(",")}`);
    }
  console.log(`largest channel difference: ${worst}/255`);
})().catch((error) => {
  console.error(String(error));
  process.exit(1);
});
