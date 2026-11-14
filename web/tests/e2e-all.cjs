'use strict';
const {spawnSync}=require('node:child_process');
const path=require('node:path');
const results=[];
for(const script of ['e2e-walkthrough.cjs','r5-e2e.cjs','e2e-v2.cjs']){
 const result=spawnSync(process.execPath,[path.join(__dirname,script)],{stdio:'inherit',windowsHide:true});
 results.push({script,code:result.status,error:result.error?.message});
}
console.table(results);
if(results.some(result=>result.code!==0))process.exitCode=1;
