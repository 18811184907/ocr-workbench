'use strict';
// 供 check.py 调用：读入掩码与识别文本，返回指定定位函数的结果。
const fs = require('fs'), path = require('path');
const core = require(path.join(__dirname, '../../web/core.js'));
const marked = require(path.join(__dirname, '../../web/vendor/marked/marked.umd.js'));
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const {width, height} = input, mask = new Uint8Array(width * height);
for(let i = 0; i < mask.length; i++)
  mask[i] = input.mask.charCodeAt(i) === 49 ? 1 : 0;
const rows = new Uint32Array(height);
rows.width = width;
rows.left = new Int32Array(height).fill(-1);
rows.right = new Int32Array(height).fill(-1);
for(let y = 0; y < height; y++)
  for(let x = 0; x < width; x++)
    if(mask[y * width + x]) {
      rows[y]++;
      if(rows.left[y] < 0)
        rows.left[y] = x;
      rows.right[y] = x;
    }
const blocks = core.resultBlocks(input.text, marked.lexer);
let regions;
if(input.fn === 'locateBlocks')
  regions = core.locateBlocks(blocks, core.inkBands(rows, height), height);
else
  regions = core[input.fn](blocks, {rows, mask, width, height});
process.stdout.write(JSON.stringify({regions, blocks: blocks.map(b => b.type)}));
