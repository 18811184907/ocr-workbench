(function() {
  'use strict';
  pdfjsLib.GlobalWorkerOptions.workerSrc = 'vendor/pdfjs/pdf.worker.min.js';

  function canvas(w, h) {
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    return c;
  }

  function toBlob(c, type, q) {
    return new Promise((resolve, reject) => c.toBlob(b => b ? resolve(b) : reject(new Error(
      '图片编码失败')), type, q));
  }

  async function encode(c, limit, png, quality) {
    let q = quality || .92;
    let b = await toBlob(c, png ? 'image/png' : 'image/jpeg', q);
    for(let i = 0;b.size > limit && i < 16;i++) {
      if(q > .5) {
        q -= .14;
      }
      else {
        const n = canvas(Math.max(1, Math.round(c.width * .75)), Math.max(1, Math.round(
          c.height * .75)));
        n.getContext('2d').drawImage(c, 0, 0, n.width, n.height);
        c = n;
        q = .8;
      }
      b = await toBlob(c, 'image/jpeg', q);
    }
    if(b.size > limit)
      throw new Error('单页图片无法压缩到服务限制以内');
    return b;
  }

  async function bitmap(blob) {
    try {
      return await createImageBitmap(blob, {
        imageOrientation: 'from-image'
      });
    }
    catch(e) {
      const url = URL.createObjectURL(blob);
      try {
        return await new Promise((resolve, reject) => {
          const im = new Image();
          im.onload = () => resolve(im);
          im.onerror = () => reject(new Error('图片损坏或无法解码'));
          im.src = url;
        });
      }
      finally {
        URL.revokeObjectURL(url);
      }
    }
  }

  async function imagePage(file, limits, isPNG) {
    const im = await bitmap(file);
    try {
      const s = OCRCore.scaleToFit(im.width, im.height, limits.image_long_edge || 2560);
      const c = canvas(s.width, s.height);
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(im, 0, 0, c.width, c.height);
      return await encode(c, limits.max_image_bytes, isPNG && Math.max(im.width, im
        .height) <= (limits.image_long_edge || 2560));
    }
    finally {
      if(im.close)
        im.close();
    }
  }

  async function convert(file, limits) {
    const result = OCRCore.validateFile(file, limits);
    if(!result.ok)
      throw new Error(result.reason);
    const head = OCRCore.sniffType(new Uint8Array(await file.slice(0, 16).arrayBuffer()));
    if(head !== result.type)
      throw new Error('扩展名与文件头不一致，或文件已损坏');
    if(head !== 'pdf')
      return [await imagePage(file, limits, head === 'png')];
    const task = pdfjsLib.getDocument({
      data: new Uint8Array(await file.arrayBuffer()),
      isEvalSupported: false
    });
    let pdf;
    try {
      pdf = await task.promise;
      if(pdf.numPages > limits.max_pages)
        throw new Error('PDF 页数超过限制（' + limits.max_pages + ' 页）');
      const pages = [];
      for(let i = 1;i <= pdf.numPages;i++) {
        const p = await pdf.getPage(i);
        const v = p.getViewport({
          scale: 1
        });
        const scaled = p.getViewport({
          scale: (limits.pdf_long_edge || 2000) / Math.max(v.width, v.height)
        });
        const c = canvas(Math.ceil(scaled.width), Math.ceil(scaled.height));
        await p.render({
          canvasContext: c.getContext('2d'),
          viewport: scaled,
          background: '#ffffff'
        }).promise;
        pages.push(await encode(c, limits.max_image_bytes, false));
        p.cleanup();
      }
      return pages;
    }
    catch(e) {
      if(e.name === 'PasswordException')
        throw new Error('PDF 已加密，请先解除密码保护');
      throw new Error('PDF 无法处理：' + e.message);
    }
    finally {
      await task.destroy();
    }
  }

  async function rotated(blob, degrees, limit) {
    const im = await bitmap(blob);
    try {
      const swap = degrees % 180 !== 0;
      const c = canvas(swap ? im.height : im.width, swap ? im.width : im.height);
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.translate(c.width / 2, c.height / 2);
      ctx.rotate(degrees * Math.PI / 180);
      ctx.drawImage(im, -im.width / 2, -im.height / 2);
      // 旋转是对已存原件再编码一次：PNG 保持 PNG（无损，超限时 encode 会转 JPEG），
      // JPEG 用 0.95 起压，尽量少损失扫描件细节（原为一律 JPEG 0.92）。
      return await encode(c, limit, blob.type === 'image/png', .95);
    }
    finally {
      if(im.close)
        im.close();
    }
  }

  async function stream(file, limits, consume) {
    const result = OCRCore.validateFile(file, limits);
    if(!result.ok)
      throw new Error(result.reason);
    if(OCRCore.sniffType(new Uint8Array(await file.slice(0, 16).arrayBuffer())) !== 'pdf')
      throw new Error('扩展名与文件头不一致，或文件已损坏');
    const task = pdfjsLib.getDocument({
      data: new Uint8Array(await file.arrayBuffer()),
      isEvalSupported: false
    });
    try {
      const pdf = await task.promise;
      if(pdf.numPages > limits.max_pages)
        throw new Error('PDF 页数超过限制（' + limits.max_pages + ' 页）');
      return await consume(pdf.numPages, async (emit) => {
        for(let i = 1;i <= pdf.numPages;i++) {
          const p = await pdf.getPage(i);
          let c;
          try {
            const v = p.getViewport({
              scale: 1
            }), scaled = p.getViewport({
              scale: (limits.pdf_long_edge || 2000) / Math.max(v.width, v.height)
            });
            c = canvas(Math.ceil(scaled.width), Math.ceil(scaled.height));
            await p.render({
              canvasContext: c.getContext('2d'),
              viewport: scaled,
              background: '#ffffff'
            }).promise;
            await emit(await encode(c, limits.max_image_bytes, false), i - 1);
          }
          finally {
            p.cleanup();
            if(c) {
              c.width = 0;
              c.height = 0;
            }
          }
        }
      });
    }
    catch(e) {
      if(e.name === 'PasswordException')
        throw new Error('PDF 已加密，请先解除密码保护');
      throw e;
    }
    finally {
      await task.destroy();
    }
  }

  function dataURL(blob) {
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = () => reject(new Error('读取页面失败'));
      r.readAsDataURL(blob);
    });
  }

  function rowInk(pixels, width, height) {
    const histogram = new Uint32Array(256);
    function gray(i) {
      return Math.round(pixels[i] * .299 + pixels[i + 1] * .587 + pixels[i + 2] * .114);
    }
    for(let i = 0; i < pixels.length; i += 4)
      histogram[gray(i)]++;
    let background = 0, accumulated = 0;
    const middle = Math.ceil(width * height / 2);
    for(; background < 255; background++) {
      accumulated += histogram[background];
      if(accumulated >= middle)
        break;
    }
    const rowInk = new Uint32Array(height);
    rowInk.width = width;
    // 每行墨迹的最左、最右列，供定位按文字行宽分配权重；切片只用 rowInk 本身。
    rowInk.left = new Int32Array(height).fill(-1);
    rowInk.right = new Int32Array(height).fill(-1);
    for(let y = 0; y < height; y++)
      for(let x = 0; x < width; x++)
        if(gray((y * width + x) * 4) <= background - 60) {
          rowInk[y]++;
          if(rowInk.left[y] < 0)
            rowInk.left[y] = x;
          rowInk.right[y] = x;
        }
    return rowInk;
  }

  async function split(imageURL, parts, limits) {
    const address = new URL(imageURL, location.href);
    if(address.origin !== location.origin || !/^\/api\/pages\/\d+\/image$/.test(address.pathname))
      throw new Error('原图地址无效');
    const response = await fetch(address.href, {credentials: 'same-origin', cache: 'no-store'});
    if(!response.ok)
      throw new Error('原件读取失败，请刷新材料后重试');
    const im = await bitmap(await response.blob());
    let c;
    try {
      c = canvas(im.width, im.height);
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(im, 0, 0);
      const rows = rowInk(ctx.getImageData(0, 0, c.width, c.height).data, c.width, c.height);
      const points = [0].concat(OCRCore.splitPoints(rows, c.height, parts), [c.height]), strips = [];
      for(let n = 1; n < points.length; n++) {
        const height = points[n] - points[n - 1], strip = canvas(c.width, height);
        try {
          strip.getContext('2d').drawImage(c, 0, points[n - 1], c.width, height, 0, 0, c.width, height);
          strips.push(await dataURL(await encode(strip, limits.max_image_bytes, false)));
        }
        finally {
          strip.width = strip.height = 0;
        }
      }
      return strips;
    }
    finally {
      if(im.close)
        im.close();
      if(c)
        c.width = c.height = 0;
    }
  }
  window.OCRMedia = {
    rowInk,
    split,
    convert,
    stream,
    rotated,
    bitmap,
    dataURL
  };
})();
