// 契约修订 46：整个文件的 SHA-256，用来判断是否上传过。浏览器自带的 crypto.subtle 只在 HTTPS 或本机地址下可用，
// 行内常用 http 访问，所以另备一份逐块计算的实现，两者结果相同。
(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory();
  else
    root.OCRDigest = factory();
})(typeof globalThis !== "undefined" ? globalThis : this, function() {
  "use strict";
  const CHUNK = 4 * 1024 * 1024;

  // 前 64 个质数立方根、前 8 个质数平方根的小数部分（SHA-256 规定的常数）。
  const K = new Int32Array(64), START = new Int32Array(8);
  (function() {
    const fraction = value => Math.floor((value - Math.floor(value)) * 4294967296) | 0;
    for(let n = 2, count = 0;count < 64;n++) {
      let prime = true;
      for(let i = 2;i * i <= n && prime;i++)
        prime = n % i !== 0;
      if(!prime)
        continue;
      if(count < 8)
        START[count] = fraction(Math.sqrt(n));
      K[count++] = fraction(Math.cbrt(n));
    }
  })();

  function compress(state, bytes, from, to, w) {
    for(let at = from;at < to;at += 64) {
      for(let i = 0, j = at;i < 16;i++, j += 4)
        w[i] = bytes[j] << 24 | bytes[j + 1] << 16 | bytes[j + 2] << 8 | bytes[j + 3];
      for(let i = 16;i < 64;i++) {
        const x = w[i - 15], y = w[i - 2];
        w[i] = w[i - 16] + w[i - 7] + ((x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ x >>> 3) +
          ((y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ y >>> 10) | 0;
      }
      let a = state[0], b = state[1], c = state[2], d = state[3], e = state[4], f = state[5], g = state[6], h = state[7];
      for(let i = 0;i < 64;i++) {
        const t = h + ((e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7)) + (e & f ^ ~e & g) + K[i] + w[i] | 0;
        const u = ((a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10)) + (a & b ^ a & c ^ b & c) | 0;
        h = g;
        g = f;
        f = e;
        e = d + t | 0;
        d = c;
        c = b;
        b = a;
        a = t + u | 0;
      }
      state[0] += a;
      state[1] += b;
      state[2] += c;
      state[3] += d;
      state[4] += e;
      state[5] += f;
      state[6] += g;
      state[7] += h;
    }
  }

  const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');

  // 逐块读入，大文件不必整个放进内存；块与块之间页面仍可响应。
  async function plain(file) {
    const state = Int32Array.from(START), w = new Int32Array(64);
    let tail = new Uint8Array(0);
    for(let at = 0;at < file.size;at += CHUNK) {
      const bytes = new Uint8Array(await file.slice(at, at + CHUNK).arrayBuffer()), whole = bytes.length - bytes.length % 64;
      compress(state, bytes, 0, whole, w);
      tail = bytes.slice(whole);      // 只有最后一块可能不足 64 字节
    }
    const end = new Uint8Array(tail.length < 56 ? 64 : 128), view = new DataView(end.buffer);
    end.set(tail);
    end[tail.length] = 0x80;
    view.setUint32(end.length - 8, Math.floor(file.size / 536870912));
    view.setUint32(end.length - 4, file.size * 8 % 4294967296);
    compress(state, end, 0, end.length, w);
    const out = new DataView(new ArrayBuffer(32));
    state.forEach((value, i) => out.setInt32(i * 4, value));
    return hex(new Uint8Array(out.buffer));
  }

  async function sha256(file) {
    const subtle = typeof crypto !== "undefined" && crypto.subtle;
    return subtle ? hex(new Uint8Array(await subtle.digest('SHA-256', await file.arrayBuffer()))) : plain(file);
  }
  return {
    sha256: sha256,
    plain: plain
  };
});
