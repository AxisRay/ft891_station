const assert = require('node:assert/strict');
const Raster = require('../static/waterfall.js');
let painted = [];
const canvas = () => ({ width: 0, height: 0, getContext: () => ({
  createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
  clearRect() {}, drawImage() {}, putImageData(image, x, y) { painted.push({ image, y }); },
}) });
const renderer = new Raster(canvas), palette = Array.from({ length: 256 }, (_, i) => [i, i, i]);
const frame = level => ({ center: 1500, sample_rate: 3000, bins: [level, level, level, level] });
const a = frame(-50), b = frame(-20);
renderer.render([a], 4, 10, 0, 3000, -100, 0, palette);
assert.equal(painted.length, 1);
assert.equal(painted[0].image.data[0], 128);
renderer.render([a], 4, 10, 0, 3000, -100, 0, palette);
assert.equal(painted.length, 1, 'pointer redraw must reuse existing pixels');
renderer.render([b, a], 4, 10, 0, 3000, -100, 0, palette);
assert.equal(painted.length, 2, 'a new frame must only rasterize one row');
assert.equal(painted[1].image.data[0], 204);
renderer.render([b, a], 4, 10, 0, 3000, -80, 0, palette);
assert.equal(painted.length, 4, 'changing color scale must rebuild history');
renderer.render([b, a], 4, 10, 5000, 3000, -80, 0, palette);
assert.equal(painted.at(-1).image.data[3], 0, 'out of range frequencies must remain transparent');
console.log('FT8 waterfall cache tests passed');
