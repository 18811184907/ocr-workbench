'use strict';
// Reuse the project's offline pdf.js bundle. Never extract/upload PDF text.
pdfjsLib.GlobalWorkerOptions.workerSrc='vendor/pdfjs/pdf.worker.min.js';
window.PDFPreview={
  async load(file){
    const task=pdfjsLib.getDocument({data:new Uint8Array(await file.arrayBuffer()),isEvalSupported:false,useSystemFonts:true});
    try{const pdf=await task.promise;if(pdf.numPages>30){await task.destroy();throw new Error('原型最多预览 30 页 PDF');}return pdf;}
    catch(error){await task.destroy();throw new Error(error.name==='PasswordException'?'PDF 已加密，请先解除密码保护':'PDF 无法预览：'+error.message);}
  },
  async render(pdf,index,container){
    const page=await pdf.getPage(index),base=page.getViewport({scale:1});
    const viewport=page.getViewport({scale:1400/Math.max(base.width,base.height)});
    const canvas=document.createElement('canvas');canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);canvas.setAttribute('role','img');canvas.setAttribute('aria-label',`PDF 第 ${index} 页原件`);canvas.style.width='100%';
    container.append(canvas);
    await page.render({canvasContext:canvas.getContext('2d'),viewport,background:'#ffffff'}).promise;
    page.cleanup();
  }
};
