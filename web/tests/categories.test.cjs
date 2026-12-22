'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {formValues}=require('../management-categories.js');

test('类别表单值：空模型跟随当前启用模型，名称去空白，排序转数字',()=>{
 const form={name:{value:' 对公开户 '},description:{value:'开户申请书'},model:{value:''},prompt:{value:''},enabled:{checked:true},sort:{value:'3'}};
 assert.deepEqual(formValues(form),{name:'对公开户',description:'开户申请书',model_id:null,prompt:'',enabled:true,layout_mode:false,sort:3});
 assert.equal(formValues({...form,layout:{checked:true}}).layout_mode,true);
 assert.equal(formValues({...form,compareModel:{value:''}}).compare_model_id,null);
 assert.equal(formValues({...form,compareModel:{value:'0'}}).compare_model_id,0);
 form.model.value='7';form.sort.value='';form.enabled.checked=false;
 const values=formValues(form);
 assert.equal(values.model_id,7);assert.equal(values.sort,0);assert.equal(values.enabled,false);
});
