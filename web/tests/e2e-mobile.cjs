'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {wait}=require('./e2e-proto-driver.cjs');
const {mobileHistory}=require('./e2e-history.cjs');
async function capture(b,name,width){
  const shot=await b.send('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(path.join(__dirname,'screenshots','proto',name+'-mobile-'+width+'.png'),Buffer.from(shot.data,'base64'));
}
async function mobileLoginFlow(b){
  try{
    for(const [width,height] of [[390,844],[360,740]]){
      await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:2,mobile:true});
      assert.ok(await b.evaluate(`(()=>{const r=document.querySelector('.auth-card').getBoundingClientRect();
        return r.left>=16&&r.right<=innerWidth-16&&document.documentElement.scrollWidth<=innerWidth})()`),'mobile login fits');
      await capture(b,'login',width);
    }
  }finally{
    await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
  }
}
async function mobileFlow(b,p){
  try{
    for(const [width,height] of [[390,844],[360,740]]){
      await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:2,mobile:true});
      for(const view of ['home','workspace','history','settings']){
        await p.route(view);
        await b.evaluate('scrollTo(0,0)');
        if(view==='workspace'){
          assert.ok(await b.visible('#mobile-pane-switch'),'mobile pane switch visible');
          assert.equal(await b.visible('.text-column'),true,'text pane selected by default');
          assert.equal(await b.visible('.original-column'),false,'original hidden by default');
          for(const pane of ['text','original','text']){
            await b.click('#mobile-pane-switch [data-mobile-pane="'+pane+'"]');
            assert.equal(await b.visible('.'+pane+'-column'),true,pane+' shown');
            assert.equal(await b.visible('.'+(pane==='text'?'original':'text')+'-column'),false,'other pane hidden');
          }
          assert.ok(await b.evaluate(`(()=>{const r=document.querySelector('#confirm-review').getBoundingClientRect();
            return r.width>0&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight})()`),'review button in viewport');
          assert.ok(await b.evaluate(`Array.from(document.querySelectorAll('.result-tools button')).filter(e=>!e.hidden).every(e=>{
            const r=e.getBoundingClientRect();return r.width>=40&&r.height>=40})`),'tool touch targets');
        }
        if(view==='history'){
          await wait(async()=>/查询完成/.test(await b.text('#history .v2Status')),'mobile history');
          await mobileHistory(b,width,p);
        }
        if(view==='settings'){
          assert.ok(await b.evaluate(`(()=>{const t=Array.from(document.querySelectorAll('#settings .v2AdminTab')).map(e=>e.getBoundingClientRect().top);
            return t.length===7&&t.every(v=>Math.abs(v-t[0])<2)})()`),'mobile settings nav is one row');
          for(const tab of ['users','audit','models','api-clients','settings']){
            await b.click('[data-testid="admin-tab-'+tab+'"]');
            await wait(async()=>!/正在处理/.test(await b.text('#settings>.v2Status')),'mobile settings '+tab);
            assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'settings '+tab+' overflow '+width);
          }
        }
        assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),view+' mobile overflow '+width);
        assert.ok(await b.evaluate(`Array.from(document.querySelectorAll('input,select,textarea')).filter(e=>
          e.getBoundingClientRect().width>0).every(e=>{
            const size=parseFloat(getComputedStyle(e).fontSize);
            return e.closest('#history,#settings')?size===14:size>=16})`),'mobile input font '+view);
        await capture(b,view,width);
      }
    }
  }finally{
    await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
  }
}
module.exports={mobileFlow,mobileLoginFlow};
