// Exercise the real website with a temporary backend and a real workbook upload.
// Run with the local UI listening on port 3000: node backend/tests/verify_work_order_browser.mjs /path/sample.xls
import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const root=resolve(dirname(fileURLToPath(import.meta.url)),'../..');
const workbook=resolve(process.argv[2] || '');
assert(process.argv[2],'请提供样表路径');
const scratch=await mkdtemp(join(tmpdir(),'work-audit-browser-'));
const website='http://localhost:3000/';
const free=createServer();
await new Promise((ok,reject)=>free.on('error',reject).listen(0,'127.0.0.1',ok));
const port=free.address().port;
await new Promise(ok=>free.close(ok));
const base='http://127.0.0.1:'+port+'/api';
const password=randomBytes(24).toString('hex');
const backend=spawn(join(root,'.venv/bin/python'),['-m','uvicorn','app.main:app','--host','127.0.0.1','--port',String(port)],
  {cwd:join(root,'backend'),env:{...process.env,DATA_DIR:join(scratch,'data'),APP_SECRET:randomBytes(32).toString('hex'),
    SEED_INITIAL_PASSWORD:password,FRONTEND_ORIGINS:'http://localhost:3000'},stdio:'ignore'});
const chrome=spawn(process.env.CHROME_BIN||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ['--headless=new','--remote-debugging-port=0','--no-proxy-server','--user-data-dir='+join(scratch,'chrome'),'--no-first-run','about:blank'],{stdio:'ignore'});
const pause=ms=>new Promise(ok=>setTimeout(ok,ms));
let ws;

async function until(check,label,timeout=30000){
  const deadline=Date.now()+timeout;
  do{
    const value=await Promise.resolve().then(check).catch(()=>false);
    if(value)return value;
    await pause(150);
  }while(Date.now()<deadline);
  throw Error('未通过：'+label);
}

async function stop(child){
  if(child.exitCode!==null||child.signalCode!==null)return;
  await new Promise(ok=>{child.once('exit',ok);child.kill();});
}

try{
  await until(async()=> (await fetch(base+'/health')).ok,'隔离后台启动');
  const login=await fetch(base+'/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({username:'admin',password})});
  assert(login.ok,'隔离测试账号可登录');
  const loginData=await login.json();
  assert(loginData.user.work_order_audit_access,'测试账号拥有模块权限');
  assert((await fetch(website)).ok,'现有前端已启动');
  const debug=await until(async()=> (await readFile(join(scratch,'chrome','DevToolsActivePort'),'utf8')).split('\n')[0],'Chrome启动');
  const targets=await (await fetch('http://127.0.0.1:'+debug+'/json/list')).json();
  ws=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
  await new Promise((ok,reject)=>{ws.onopen=ok;ws.onerror=reject;});
  let seq=0;
  const requests=[];
  const statisticsReads=[];
  const errors=[];
  const pending=new Map();
  ws.onmessage=e=>{
    const event=JSON.parse(e.data);
    const p=pending.get(event.id);
    if(p){pending.delete(event.id);event.error?p.reject(event.error):p.ok(event.result);}
    if(event.method==='Network.responseReceived'&&event.params.response.url.includes('/auth/')){
      requests.push([new URL(event.params.response.url).pathname,event.params.response.status]);
    }
    if(event.method==='Network.responseReceived'&&/\/work-order-audit\/(summary|staff\/summary|staff\/rank)(\?|$)/.test(event.params.response.url)){
      statisticsReads.push(event.params.response.url);
    }
    if(event.method==='Runtime.exceptionThrown') errors.push(event.params.exceptionDetails.exception?.description?.split('\n')[0]);
  };
  const cmd=(method,params={})=>new Promise((ok,reject)=>{
    const id=++seq;pending.set(id,{ok,reject});ws.send(JSON.stringify({id,method,params}));
  });
  const run=async expression=>{
    const r=await cmd('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);
    return r.result.value;
  };
  // Test the live React page against the isolated database with the same API contract.
  await cmd('Page.enable');
  await cmd('Runtime.enable');
  await cmd('Network.enable');
  await cmd('Page.addScriptToEvaluateOnNewDocument',{source:`{
    const original=window.fetch;
    window.fetch=function(input,options){
      if(typeof input==='string'){
        const u=new URL(input,location.href);
        if((u.hostname==='localhost'||u.hostname==='127.0.0.1')&&u.port==='8000'&&u.pathname.startsWith('/api/'))
          input=${JSON.stringify(base)}+u.pathname.slice(4)+u.search;
      }
      return original.call(this,input,options);
    };
    localStorage.setItem('indicator-platform-token', ${JSON.stringify(loginData.access_token)});
  }`});
  await cmd('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await cmd('Page.navigate',{url:website});
  const has=s=>run(`document.body.innerText.includes(${JSON.stringify(s)})`);
  const waitText=(s,ms)=>until(()=>has(s),s,ms);
  const button=async s=>{
    await until(()=>run(`(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.innerText.trim()===${JSON.stringify(s)}&&b.offsetWidth);if(!b||b.disabled)return false;b.click();return true})()`),s);
  };
  const input=(selector,value)=>run(`(()=>{let el=document.querySelector(${JSON.stringify(selector)});
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,${JSON.stringify(value)});
    el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  await waitText('工单异常稽核').catch(async e=>{
    const failure=await run("document.body.innerText.slice(0,300)");
    throw Error(e.message+' · '+failure+' · '+JSON.stringify({requests,errors}));
  });
  await button('工单异常稽核');
  await button('导入记录');
  const dom=await cmd('DOM.getDocument');
  const file=await cmd('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'input[type=file]'});
  assert(file.nodeId);
  await cmd('DOM.setFileInputFiles',{nodeId:file.nodeId,files:[workbook]});
  await until(()=>run("[...document.querySelectorAll('button')].some(b=>b.innerText.trim()==='开始导入'&&!b.disabled)"),'选择样表');
  await button('开始导入');
  await until(async()=>{
    const response=await fetch(base+'/work-order-audit/import-jobs',{headers:{Authorization:'Bearer '+loginData.access_token}});
    const jobs=await response.json();
    return jobs.some(job=>job.status==='running'&&job.stage==='auditing');
  },'大文件已离开上传请求进入后台稽核',240000);
  const duringImport=await fetch(base+'/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({username:'admin',password}),signal:AbortSignal.timeout(10000)});
  assert.equal(duringImport.status,200,'后台稽核写入期间仍应允许登录并记录审计');
  console.log('真实大文件后台稽核进行中，登录成功');
  await waitText('233,109',240000);
  assert(await has('65535')||await has('65,535'));
  assert(await has('65,536')&&await has('36,502'));
  console.log('网页真实上传通过，读取 233109 条');
  await button('稽核报表');
  await waitText('地市汇总');
  await waitText('异常工单总计');
  await waitText('异常工单占比');
  await waitText('全省总计');
  await waitText('已剔除 39,379 单换机工单');
  assert(await run("document.querySelector('tfoot').innerText.includes('188,099')"));
  const displayedR05Total=await run(`(() => {
    const table = document.querySelector('table');
    const index = [...table.tHead.rows[0].cells].findIndex(cell => cell.innerText.startsWith('R05'));
    return Number(table.tFoot.rows[0].cells[index].textContent.trim().replace(/,/g,''));
  })()`);
  await button('口径说明');
  await waitText('换机工单剔除');
  await waitText('排除千里眼');
  await button('稽核报表');
  await waitText('地市汇总');
  await input('input[aria-label="归档月份"]','2026-12');
  await until(()=>run("document.querySelector('input[aria-label=归档月份]').value==='2026-12'"),'切换归档月份');
  await input('input[aria-label="归档月份"]','2026-11');
  await waitText('当前结果仅供试算');
  await button('南昌市');
  await waitText('南昌市区县汇总');
  const numberButton=await run(`(()=>{
    const found=[...document.querySelectorAll('button[aria-label]')].find(b=>/R03 [1-9][0-9]*单/.test(b.getAttribute('aria-label')||''));
    if(!found)return false;found.click();return true;
  })()`);
  assert(numberButton,'区县 R03 数值可点击');
  await waitText('计算依据与关联工单');
  await button('计算依据与关联工单');
  await waitText('查看工单原始字段');
  await waitText('不同接入号码数');
  await button('返回命中工单');await waitText('计算依据与关联工单');
  await button('返回汇总');await waitText('南昌市区县汇总');
  assert.equal(await run("document.querySelector('input[aria-label=归档月份]').value"),'2026-11');
  await button('数据质量异常');await waitText('R02 坐标覆盖');await waitText('R07 坐标覆盖');
  console.log('网页导航、月份、地市/区县下钻、指标明细、证据、回退和数据质量页通过');

  // Reconcile every cell with the actual API results served to the website.
  const auth=await fetch(base+'/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({username:'admin',password})}).then(r=>r.json());
  const get=path=>fetch(base+'/work-order-audit/'+path,{headers:{Authorization:'Bearer '+auth.access_token}}).then(r=>r.json());
  const all=await get('summary?month=2026-11');
  assert.equal(all.rows.length,11);
  assert.equal(all.total.coverage['工单'],188099);
  assert.equal(all.total.coverage['剔除换机'],39379);
  assert(all.total.coverage['R05_可参与']>0);
  assert.equal(all.total.hits.R05,106);
  assert.equal(displayedR05Total,all.total.hits.R05);
  console.log('R05样表核验',JSON.stringify({参与:all.total.coverage['R05_可参与'],命中:all.total.hits.R05,
    分组字段缺失:all.total.coverage['R05_分组字段缺失']??0}));
  assert.equal(all.total.abnormal_count,all.rows.reduce((n,r)=>n+r.abnormal_count,0));
  assert.equal(all.total.abnormal_rate,all.total.abnormal_count/188099);
  const cityRow=all.rows.find(r=>r.name==='南昌市');
  const districts=await get('summary?month=2026-11&city='+encodeURIComponent('南昌市'));
  const abnormalSerials=new Set();
  for(const [rule,count] of Object.entries(cityRow.hits)){
    const path='hits?month=2026-11&city='+encodeURIComponent('南昌市')+'&rule='+rule+'&size=100';
    const detail=await get(path);
    assert.equal(count,detail.total,rule);
    assert.equal(count,districts.rows.reduce((n,d)=>n+d.hits[rule],0),rule);
    const serials=new Set(detail.rows.map(row=>row.serial));
    for(let page=2;page<=Math.ceil(count/100);page++){
      const more=await get(path+'&page='+page);
      for(const row of more.rows)serials.add(row.serial);
    }
    assert.equal(count,serials.size,rule+' 明细去重');
    for(const serial of serials)abnormalSerials.add(serial);
  }
  assert.equal(cityRow.abnormal_count,abnormalSerials.size);
  assert.equal(cityRow.abnormal_rate,abnormalSerials.size/cityRow.coverage['工单']);
  console.log('全省总计、右侧两列及南昌跨规则去重核对通过',JSON.stringify(all.total));
  console.log(JSON.stringify({city:'南昌市',districts:districts.rows.length,counts:cityRow.hits,coverage:cityRow.coverage}));

  await button('稽核报表');
  await waitText('人员汇总');
  await waitText('装维个人稽核情况');
  await waitText('命中工单总数');
  const people=await get('staff/summary?month=2026-11&city='+encodeURIComponent('南昌市'));
  await until(()=>run(`(()=>{
    if(document.body.innerText.includes('南昌市 · 区县汇总'))return true;
    document.querySelector('button[aria-label="查看南昌市人员汇总"]')?.click();
    return false;
  })()`),'人员汇总进入南昌区县');
  const staffDistrict=people.rows.find(row=>row.count>0);
  const districtButton=`查看${staffDistrict.name}人员汇总`;
  await until(()=>run(`(()=>{
    const b=[...document.querySelectorAll('button')].find(cell=>cell.getAttribute('aria-label')===${JSON.stringify(districtButton)});
    if(!b)return false;
    b.click();return true;
  })()`),'查看区县装维稽核');
  await waitText(`南昌市 / ${staffDistrict.name} · 按命中工单总数倒序`);
  const districtRank=await get('staff/rank?month=2026-11&city='+encodeURIComponent('南昌市')+'&county='+encodeURIComponent(staffDistrict.name));
  assert.equal(districtRank.total,staffDistrict.count);
  assert(districtRank.rows.every((row,i,all)=>i===0||row.order_count<=all[i-1].order_count));
  const topAccount=districtRank.rows[0].account;
  await until(()=>run(`(()=>{
    const panel=[...document.querySelectorAll('section')].find(s=>s.querySelector('h2')?.innerText==='装维个人稽核情况');
    return panel?.querySelector('tbody tr td')?.innerText===${JSON.stringify(topAccount)};
  })()`),'区县人员排名与接口相符');

  const school=await get('school/summary?month=2026-11');
  assert(school.total>0);
  const localSchools=await get('school/summary?month=2026-11&city='+encodeURIComponent('南昌市'));
  assert.equal(localSchools.total,school.rows.find(row=>row.name==='南昌市').count);
  await button('学校地址豁免');
  await waitText('学校地址豁免 · 地市汇总');
  await button('南昌市');
  await waitText('南昌市学校地址豁免 · 区县汇总');
  const districtWithSchools=localSchools.rows.find(row=>row.count>0);
  await button(districtWithSchools.name);
  await waitText(`${districtWithSchools.name}学校地址豁免 · 学校汇总`);
  const schools=await get('school/summary?month=2026-11&city='+encodeURIComponent('南昌市')+'&county='+encodeURIComponent(districtWithSchools.name));
  assert.equal(schools.total,districtWithSchools.count);
  const schoolLabel=`${schools.rows[0].name} 豁免 ${schools.rows[0].count} 单`;
  await until(()=>run(`(()=>{
    const button=[...document.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===${JSON.stringify(schoolLabel)});
    if(!button)return false;
    button.click();return true;
  })()`),'点击学校豁免数量');
  await waitText('学校地址豁免明细');
  await waitText('识别用的地址');
  await waitText('豁免规则');
  await button('返回豁免汇总');
  await waitText(`${districtWithSchools.name}学校地址豁免 · 学校汇总`);
  await cmd('Page.setDownloadBehavior',{behavior:'allow',downloadPath:scratch});
  await button('导出 Excel');
  const exported=join(scratch,'工单异常稽核_2026-11.xlsx');
  await until(async()=>(await readFile(exported)).subarray(0,2).toString()==='PK','浏览器下载归档月Excel',120000);
  const staffTotals=await get('staff/summary?month=2026-11');
  execFileSync(join(root,'.venv/bin/python'),['-c',`
import sys
from openpyxl import load_workbook
with open(sys.argv[1], 'rb') as file:
    book = load_workbook(file, read_only=True)
    assert book.sheetnames == ['地市汇总', '区县汇总', '命中工单明细', '学校地址豁免', '人员汇总', '装维个人稽核情况']
    summary = list(book['地市汇总'].values)[-1]
    assert summary[0] == '2026-11' and summary[1] == '全省总计' and summary[2] == int(sys.argv[2])
    records = iter(book['命中工单明细'].values)
    next(records)
    assert sum(1 for _ in records) == int(sys.argv[3])
    school = list(book['学校地址豁免'].values)
    assert next(row[3] for row in school if len(row) > 3 and row[1] == '范围合计') == int(sys.argv[4])
    start = next(i for i,row in enumerate(school) if len(row) > 3 and row[3] == '工单流水号')
    assert school[0][4] == '学校名称'
    assert sum(row[3] for row in school[1:start] if len(row) > 4 and row[4]) == int(sys.argv[4])
    assert len(school[start+1:]) == int(sys.argv[4])
    assert all((row[5] or row[6]) and row[7] == 'R03、R06、R08、R09、R10' and row[8] for row in school[start+1:])
    people = list(book['人员汇总'].values)
    assert people[-1][1] == '范围合计' and people[-1][4] == int(sys.argv[5])
    personal = iter(book['装维个人稽核情况'].values)
    assert next(personal)[4] == '命中工单总数'
    counts = [row[4] for row in personal]
    assert len(counts) == int(sys.argv[5]) and counts == sorted(counts, reverse=True)
    book.close()
`,exported,String(all.total.coverage['工单']),String(Object.values(all.total.hits).reduce((sum,n)=>sum+n,0)),String(school.total),String(staffTotals.total)]);
  console.log('浏览器下钻及管理员Excel导出通过，学校地址豁免总计',school.total);
  const readsBefore=statisticsReads.length;
  await button('稽核报表');
  await waitText('装维个人稽核情况');
  await waitText('命中工单总数');
  await pause(350);
  assert.equal(statisticsReads.length,readsBefore,'相同月份和权限范围内切回报表应直接复用结果');
  console.log('浏览器切回报表未重复请求已加载的月度汇总和人员统计');
}finally{
  ws?.close();
  await Promise.all([stop(chrome),stop(backend)]);
  await rm(scratch,{recursive:true,force:true});
}
