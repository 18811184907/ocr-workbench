'use strict';
const test = require('node:test'), assert = require('node:assert/strict');
const core = require('../core.js');
test('splitPoints selects longest blank band', () => {
  const rows = Array(1000).fill(100);
  rows.width = 1000;
  for(let y = 460; y <= 480; y++) rows[y] = 4;
  for(let y = 510; y <= 520; y++) rows[y] = 0;
  assert.deepEqual(core.splitPoints(rows, 1000, 2), [470]);
});
test('splitPoints falls back to minimum ink', () => {
  const rows = Array(1000).fill(100);
  rows.width = 1000;
  rows[500] = 10;
  assert.deepEqual(core.splitPoints(rows, 1000, 2), [500]);
});
test('splitPoints keeps increasing cuts and minimum strip height', () => {
  for(const parts of [2, 3, 4]) {
    for(const height of [20, 101, 1000]) {
      const rows = Array(height).fill(0);
      rows.width = 1000;
      const cuts = core.splitPoints(rows, height, parts);
      assert.equal(cuts.length, parts - 1);
      const points = [0, ...cuts, height];
      for(let i = 1; i < points.length; i++) assert.ok(points[i] - points[i - 1] >= height * .2);
    }
  }
  assert.throws(() => core.splitPoints([], 0, 3), RangeError);
  assert.throws(() => core.splitPoints([1, 2], 2, 4), RangeError);
});
