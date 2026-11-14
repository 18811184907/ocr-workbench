'use strict';
module.exports=function(){return [
 ['max_tokens','model','integer',4096,256,32768],['api_key','model','string',null],['image_retention_days','account','integer',90,1,3650],['session_idle_minutes','account','integer',30,5,480],['max_image_bytes','image','integer',15728640,1048576,52428800]
].map(([key,group,type,value,min,max])=>({key,group,label:require('../admin.js').SETTING_LABELS[key],type,value,default:value,min,max,source:'default',editable:true,configured:key==='api_key'}));};
