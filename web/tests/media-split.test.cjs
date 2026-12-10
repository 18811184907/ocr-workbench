'use strict';
const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
function harness() {
  const width = 100, height = 1000, draws = [], pixels = new Uint8ClampedArray(width * height * 4);
  pixels.fill(255);
  for(let y = 0; y < height; y++)
    if(y < 460 || y > 480)
      for(let x = 0; x < 30; x++) {
        const i = (y * width + x) * 4;
        pixels[i] = pixels[i + 1] = pixels[i + 2] = 150;
      }
  const context = {window: {}, pdfjsLib: {GlobalWorkerOptions: {}}, URL, Blob,
    location: {href: 'http://localhost/', origin: 'http://localhost'},
    OCRCore: require('../core.js'),
    fetch: async () => ({ok: true, blob: async () => new Blob(['image'])}),
    createImageBitmap: async () => ({width, height, close() {}}),
    FileReader: class {
      readAsDataURL(blob) { this.result = 'data:' + blob.type + ';base64,aW1hZ2U='; this.onload(); }
    },
    document: {createElement: () => ({
      width: 0, height: 0,
      getContext() { return {fillRect() {}, drawImage(...args) {draws.push(args);}, getImageData: () => ({data: pixels})}; },
      toBlob(done, type) {done(new Blob(['encoded'], {type}));}
    })}
  };
  vm.runInNewContext(fs.readFileSync(require.resolve('../media.js'), 'utf8'), context);
  return {media: context.window.OCRMedia, draws};
}
test('canvas split uses median background and cuts in the ink-free band', async () => {
  const h = harness(), strips = await h.media.split('/api/pages/18/image', 2, {max_image_bytes: 1024});
  assert.equal(strips.length, 2);
  assert.ok(strips.every(s => s.startsWith('data:image/jpeg;base64,')));
  assert.deepEqual(h.draws.slice(1).map(args => [args[2], args[4]]), [[0, 470], [470, 530]]);
});
test('canvas split rejects external and non-page URLs before loading', async () => {
  const h = harness();
  await assert.rejects(h.media.split('http://example.invalid/image', 2, {max_image_bytes: 1024}), /原图地址无效/);
  await assert.rejects(h.media.split('/other', 2, {max_image_bytes: 1024}), /原图地址无效/);
});
test('rotating keeps PNG lossless and re-encodes JPEG at higher quality', async () => {
  const calls = [];
  const context = {window: {}, pdfjsLib: {GlobalWorkerOptions: {}}, URL, Blob, OCRCore: require('../core.js'),
    createImageBitmap: async () => ({width: 300, height: 200, close() {}}),
    document: {createElement: () => ({width: 0, height: 0,
      getContext() { return {fillRect() {}, translate() {}, rotate() {}, drawImage() {}}; },
      toBlob(done, type, q) { calls.push([type, q]); done(new Blob(['encoded'], {type})); }})}};
  vm.runInNewContext(fs.readFileSync(require.resolve('../media.js'), 'utf8'), context);
  const media = context.window.OCRMedia;
  assert.equal((await media.rotated(new Blob(['x'], {type: 'image/png'}), 90, 1024)).type, 'image/png');
  assert.equal((await media.rotated(new Blob(['x'], {type: 'image/jpeg'}), 90, 1024)).type, 'image/jpeg');
  assert.deepEqual(calls, [['image/png', .95], ['image/jpeg', .95]]);
});
