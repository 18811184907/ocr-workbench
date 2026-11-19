(function(root){
  'use strict';
  const api={
    visibleDocs(docs, options = {}) {
      const query = (options.query || '').trim().toLowerCase();
      const states = {'待识别':'待解析','处理中':'解析中','需处理':'解析失败','完成':'解析完成'};
      return docs.filter(doc => {
        const type = /\.pdf$/i.test(doc.name) ? '文档' : '图片';
        const state = states[api.recognitionStatus(doc.pages)];
        return (!options.favorites || doc.favorite) && doc.name.toLowerCase().includes(query)
          && (!options.type || options.type === '全部' || options.type === type)
          && (!options.status || options.status === '全部' || options.status === state);
      }).sort((a,b) => options.oldest ? a.uploaded-b.uploaded : b.uploaded-a.uploaded);
    },
    canReplace(doc,indices){return indices.every(i=>doc.pages[i]&&doc.pages[i].text===doc.pages[i].baseline);},
    validateFile(file){
      if(!/\.(pdf|png|jpe?g|webp)$/i.test(file.name))return '仅支持 PDF、PNG、JPG、WebP 文件';
      if(!Number.isFinite(file.size)||file.size<=0)return '文件为空或大小无效';
      if(file.size>30*1024*1024)return '演示文件上限为 30 MB';
      return null;
    },
    recognitionStatus(pages){
      if(!pages.length||pages.every(p=>p.status==='waiting'))return '待识别';
      if(pages.some(p=>['queued','recognizing','waiting'].includes(p.status)))return '处理中';
      return pages.every(p=>p.status==='done')?'完成':'需处理';
    },
    editPage(doc,index,text){
      if(!doc.pages[index])throw new Error('页面不存在');
      const changed=doc.pages[index].text!==text;
      return {...doc,reviewed:changed?false:doc.reviewed,pages:doc.pages.map((p,i)=>i===index?{...p,text}:p)};
    },
    confirmReview(doc){
      if(!doc.pages.length||doc.pages.some(p=>p.status!=='done'||!p.text.trim()))throw new Error('存在未完成、空结果或异常页，不能确认核对');
      return {...doc,reviewed:true,reviewSnapshot:doc.pages.map(p=>p.text)};
    },
    validateSettings(values){
      const specs={maxTokens:[256,32768,'输出上限'],timeout:[10,600,'请求超时'],concurrency:[1,8,'并发页数'],retention:[1,3650,'原件保留天数']};
      const errors=[];
      for(const [key,[min,max,label]] of Object.entries(specs)){
        const n=Number(values[key]);if(!Number.isInteger(n)||n<min||n>max)errors.push(`${label}应为 ${min} 至 ${max} 的整数`);
      }
      return errors;
    }
  };
  if(typeof module!=='undefined')module.exports=api;else root.DemoCore=api;
})(typeof window==='undefined'?globalThis:window);
