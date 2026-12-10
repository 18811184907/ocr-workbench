// Run the existing browser suite with all screenshots outside the source tree.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const Module = require('node:module');
const root = path.resolve(__dirname, '../..');
const output = fs.mkdtempSync(path.join(os.tmpdir(), 'ocr-fix2-browser-'));
const original = Module._extensions['.cjs'] || Module._extensions['.js'];
Module._extensions['.cjs'] = function(module, filename) {
  if (!filename.startsWith(path.join(root, 'web', 'tests') + path.sep)) {
    return original(module, filename);
  }
  let source = fs.readFileSync(filename, 'utf8');
  source = source.split("path.join(__dirname,'screenshots'").join('path.join(' + JSON.stringify(output));
  module._compile(source, filename);
};
require(path.join(root, 'web/tests/e2e-walkthrough.cjs')).main().catch(error => {
  console.error(error.stack);
  process.exitCode = 1;
});
