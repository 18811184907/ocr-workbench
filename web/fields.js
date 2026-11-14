(function (root) {
'use strict';
const core = typeof module !== 'undefined' && module.exports ? require('./core.js') : root.OCRCore;
const field = (key, label, type, synonyms) => ({key, label, type: type || 'text', synonyms: synonyms || []});
const templates = {
    '业务凭证': [
        field('serial','流水号','text',['交易流水号','凭证号']),
        field('date','交易日期','date',['日期','记账日期','转账日期']),
        field('payerName','付款人户名','name',['付款人','付款单位','付款方','汇款人','出票人']),
        field('payerAccount','付款账号','account',['付款帐号','付款卡号','付款账户','付款人账号','账号','帐号','卡号','账户']),
        field('payerBank','付款行','text',['付款银行','汇出行']),
        field('payeeName','收款人户名','name',['收款人','收款单位','收款方']),
        field('payeeAccount','收款账号','account',['收款帐号','收款卡号','收款账户','收款人账号']),
        field('payeeBank','收款行','text',['收款银行','汇入行']),
        field('amount','金额（小写）','amount',['金额','小写金额','交易金额','转账金额','人民币','小写']),
        field('amountUpper','金额（大写）','amountUpper',['大写','金额大写','大写金额']),
        field('purpose','用途/摘要','text',['用途','摘要','备注'])
    ],
    '身份证': [field('name','姓名','name'),field('sex','性别'),field('ethnicity','民族'),field('birth','出生','date',['出生日期']),field('address','住址','text',['地址']),field('idcard','公民身份号码','idcard',['身份证号','身份证号码','公民身份证号码']),field('issuer','签发机关'),field('validity','有效期限','text',['有效期'])],
    '合同': [field('contractNo','合同编号'),field('contractName','合同名称'),field('partyA','甲方','name'),field('partyB','乙方','name'),field('contractAmount','合同金额','amount'),field('signedDate','签订日期','date',['签署日期']),field('term','履行期限')],
    '财务报表': [field('reportName','报表名称'),field('company','编制单位'),field('period','报表期间','text',['报表日期']),field('unit','单位（元/万元）','text',['单位','金额单位']),field('currency','币种')],
    '未分类': []
};
const clean = s => String(s == null ? '' : s).trim();
const normalize = s => clean(s).replace(/[\s:：]/g,'').replace(/\(/g,'（').replace(/\)/g,'）');
function decodeHTML(s) {
    return s.replace(/<br\s*\/?\s*>/gi,' ').replace(/<[^>]*>/g,'').replace(/&(#x[\da-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi, (all, code) => {
        const entities = {amp:'&',lt:'<',gt:'>',quot:'"',apos:"'",nbsp:' '};
        if (code[0] !== '#') return entities[code.toLowerCase()];
        const n = code[1].toLowerCase() === 'x' ? parseInt(code.slice(2),16) : +code.slice(1);
        return n > 0 && n <= 0x10ffff ? String.fromCodePoint(n) : all;
    }).trim();
}
function splitRow(line) {
    const cells = []; let cell = '';
    for (let i=0;i<line.length;i++) {
        if (line[i] === '\\' && (line[i+1] === '|' || line[i+1] === '\\')) cell += line[++i];
        else if (line[i] === '|') { cells.push(cell.trim()); cell = ''; }
        else cell += line[i];
    }
    cells.push(cell.trim());
    if (line.trim().startsWith('|')) cells.shift();
    if (line.trim().endsWith('|') && !/\\\|\s*$/.test(line)) cells.pop();
    return cells;
}
function parseTables(markdown) {
    const text = clean(markdown), tables = [];
    const lines = text.replace(/<table\b[^>]*>[\s\S]*?<\/table>/gi,'').split(/\r?\n/);
    let block = [];
    function flush() {
        if (block.length) {
            const header = block.shift();
            tables.push({header,rows:block.filter(row => !row.every(c => /^:?-{3,}:?$/.test(c)))});
        }
        block = [];
    }
    lines.forEach(line => {if (line.includes('|') && splitRow(line).length >= 2) block.push(splitRow(line)); else flush();}); flush();
    for (const table of text.matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)) {
        const rows = [];
        for (const row of table[1].matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)) {
            const cells = Array.from(row[1].matchAll(/<t[dh]\b[^>]*>([\s\S]*?)<\/t[dh]>/gi), m => decodeHTML(m[1]));
            if (cells.length) rows.push(cells);
        }
        if (rows.length) tables.push({header:rows.shift(),rows});
    }
    return tables;
}
function pairs(text, definitions) {
    const out = [];
    parseTables(text).forEach(table => [table.header].concat(table.rows).forEach(row => {
        for (let i=0;i+1<row.length;i+=2) out.push([row[i],row[i+1]]);
    }));
    const lines = clean(text).replace(/<table\b[^>]*>[\s\S]*?<\/table>/gi,'').split(/\r?\n/).map(clean);
    const names = definitions.flatMap(f => [f.label].concat(f.synonyms));
    const known = s => names.some(n => normalize(n) === normalize(s));
    lines.forEach((line,i) => {
        if (line.includes('|')) return;
        const match = line.match(/^([^:：]+)[:：]\s*(.*)$/);
        if (match) out.push([match[1],match[2] || (lines[i+1] && !known(lines[i+1]) && !/[:：|]/.test(lines[i+1]) ? lines[i+1] : '')]);
        else if (known(line) && lines[i+1] && !known(lines[i+1]) && !/[:：|]/.test(lines[i+1])) out.push([line,lines[i+1]]);
    });
    return out;
}
function extract(text, category, pages) {
    const definitions = templates[category] || [];
    const sources = Array.isArray(pages) ? pages : [text];
    const found = [];
    sources.forEach((source,page) => pairs(source,definitions).forEach(pair => found.push({name:normalize(pair[0]),label:clean(pair[0]),value:clean(pair[1]),page})));
    const fields = definitions.length ? definitions.map(f => {
        const match = found.find(p => p.value && [f.label].concat(f.synonyms).some(n => normalize(n) === p.name));
        return {key:f.key,label:f.label,type:f.type,value:match ? match.value : '',page:match ? match.page : null,source:'auto'};
    }) : found.filter((p,i,a) => p.name && p.value && a.findIndex(x => x.name === p.name) === i).slice(0,30).map((p,i) => ({key:'field'+i,label:p.label,value:p.value,page:p.page,source:'auto'}));
    return validate(fields,category);
}
function dateValue(value) {
    const m = clean(value).match(/^(\d{4})(?:年|[-./])(\d{1,2})(?:月|[-./])(\d{1,2})日?$/);
    if (!m) return null;
    const y=+m[1], month=+m[2], day=+m[3], d=new Date(0);
    d.setFullYear(y,month-1,day); d.setHours(0,0,0,0);
    return d.getFullYear()===y && d.getMonth()===month-1 && d.getDate()===day ? d.getTime() : null;
}
function amount(value) {
    const s = clean(value).replace(/人民币|[¥￥元,，\s]/g,'');
    return /^\d+(?:\.\d{1,2})?$/.test(s) && Number.isFinite(+s) ? +s : null;
}
function luhn(s) {
    let sum=0;
    for (let i=s.length-1, double=false;i>=0;i--,double=!double) {let n=+s[i]; if(double){n*=2;if(n>9)n-=9;} sum+=n;}
    return sum%10===0;
}
// today accepts a Date, timestamp, YYYY-MM-DD string, or {today: ...}.
function validate(fields, category, today) {
    if (today && typeof today === 'object' && !(today instanceof Date)) today = today.today;
    const now = today == null ? new Date() : new Date(today);
    const limit = new Date(now.getFullYear(),now.getMonth(),now.getDate()).getTime();
    const definitions = templates[category] || [];
    const out = fields.map(f => ({...f,value:clean(f.value),status:clean(f.value)?'ok':'missing',message:clean(f.value)?'校验通过':'未提取到字段，请人工补充'}));
    const definition = f => definitions.find(d => d.key===f.key || d.label===f.label);
    const warn = (f,message) => {if(!f)return; if(f.status !== 'warn')f.message=''; f.status='warn'; if(!f.message.includes(message))f.message+=(f.message?'；':'')+message;};
    out.forEach(f => {
        if (!f.value) return;
        const def=definition(f), type=def ? def.type : 'text', v=f.value;
        if (type==='idcard') {const result=core.checkIdCard(v.replace(/\s/g,'')); if(!result.valid)warn(f,result.reason+'，请核对');}
        if (type==='amount' && amount(v)===null) warn(f,'金额格式无效，请核对');
        if (type==='amountUpper' && core.parseChineseAmount(v.replace(/\s/g,''))===null) warn(f,'大写金额无法解析，请核对');
        if (type==='date') {const d=dateValue(v); if(d===null)warn(f,'日期非法，请核对'); else if(d>limit)warn(f,'日期晚于今天，请核对');}
        if (type==='account') {const s=v.replace(/\s/g,''); if(!/^\d{8,30}$/.test(s))warn(f,'账号应为 8–30 位数字，请核对'); else if(s.length>=16 && s.length<=19 && !luhn(s))warn(f,'卡号校验未通过，请核对');}
        if (def && def.key==='validity') {
            const dates=v.match(/\d{4}(?:年|[-./])\d{1,2}(?:月|[-./])\d{1,2}日?/g) || [];
            if (!dates.length || dates.some(d=>dateValue(d)===null) || (dates.length<2 && !/长期/.test(v))) warn(f,'有效期限格式或日期非法，请核对');
            else if (!/长期/.test(v) && dateValue(dates[dates.length-1])<limit) warn(f,'有效期限已过期，请核对');
            if (dates.length>=2 && dateValue(dates[0])>dateValue(dates[1]))warn(f,'有效期限起止顺序错误，请核对');
        }
    });
    const byKey = key => out.find(f => {const d=definition(f);return d && d.key===key && f.value;});
    const lower=byKey('amount'), upper=byKey('amountUpper');
    if (lower && upper) {const a=amount(lower.value), b=core.parseChineseAmount(upper.value.replace(/\s/g,'')); if(a!==null && b!==null && Math.abs(a-b)>.005) {warn(lower,'金额大写与小写不一致，请核对');warn(upper,'金额大写与小写不一致，请核对');}}
    const payer=byKey('payerAccount'),payee=byKey('payeeAccount');
    if(payer && payee && payer.value.replace(/\s/g,'')===payee.value.replace(/\s/g,'')){warn(payer,'付款账号与收款账号相同，请核对');warn(payee,'付款账号与收款账号相同，请核对');}
    const id=byKey('idcard'),birth=byKey('birth'),sex=byKey('sex');
    if(id && /^\d{17}[\dXx]$/.test(id.value.replace(/\s/g,''))) {
        const s=id.value.replace(/\s/g,''), encoded=dateValue(s.slice(6,10)+'-'+s.slice(10,12)+'-'+s.slice(12,14));
        if(birth && encoded!==null && dateValue(birth.value)!==encoded){warn(id,'证件号与出生日期不一致，请核对');warn(birth,'出生日期与证件号不一致，请核对');}
        if(sex && sex.value!== (+s[16]%2 ? '男':'女')){warn(id,'证件号与性别不一致，请核对');warn(sex,'性别与证件号不一致，请核对');}
    }
    return out;
}
function toRecord(fields) {
    const record={};
    fields.forEach(f => Object.defineProperty(record,f.label,{value:f.value,enumerable:true,writable:true,configurable:true}));
    return record;
}
function mergeManual(fresh, previous) {
    return fresh.map(f => {const old=(previous || []).find(p=>p.key===f.key && p.label===f.label && p.source==='manual');return old ? {...f,value:old.value,source:'manual'} : f;});
}
const api = {templates,extract,validate,parseTables,toRecord,mergeManual};
root.OCRFields = api;
if (typeof module !== 'undefined') module.exports = api;
})(typeof window === 'undefined' ? globalThis : window);
