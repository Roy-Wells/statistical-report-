// Integration test: actual mini-program page JS + real FastAPI HTTP + isolated SQLite.
// Only the wx host API is adapted; external WeChat identity exchange is tested separately by Python.
import {createRequire} from 'node:module';
import {spawn,spawnSync} from 'node:child_process';
import {mkdtemp,writeFile,readFile,copyFile,unlink} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,dirname,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {randomBytes} from 'node:crypto';
import {createServer} from 'node:net';
import assert from 'node:assert/strict';
import {freePort,verifyWebBrowser} from './verify-web-browser.mjs';
const root=dirname(fileURLToPath(import.meta.url)), repo=dirname(root), require=createRequire(import.meta.url);
const dataDir=await mkdtemp(join(tmpdir(),'field-feedback-verify-'));
const password='Seed'+randomBytes(14).toString('hex'),newPassword='New'+randomBytes(14).toString('hex');
const server=createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));const port=server.address().port;await new Promise(r=>server.close(r));
const base=`http://127.0.0.1:${port}/api`;
const webPort=process.argv.includes('--browser')?await freePort():null;
const child=spawn(join(repo,'backend/.venv/bin/python'),['-m','uvicorn','app.main:app','--host','127.0.0.1','--port',String(port)],{cwd:join(repo,'backend'),env:{...process.env,DATA_DIR:dataDir,APP_SECRET:randomBytes(32).toString('hex'),SEED_INITIAL_PASSWORD:password,WECHAT_MINI_DEV_AUTH:'1',PYTHONDONTWRITEBYTECODE:'1',...(webPort?{FRONTEND_ORIGINS:`http://localhost:${webPort},http://127.0.0.1:${webPort}`}:{})},stdio:'ignore'});
const pause=ms=>new Promise(r=>setTimeout(r,ms));
let navigate='',toast='',simulateUploadFailure=false,dropCreateResponse=false;
const store=new Map();let app,pageDefinition,activeRoute='pages/bind/index';
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jMs0AAAAASUVORK5CYII=','base64');const screenshot=join(dataDir,'mock-scene.png');await writeFile(screenshot,png);
function response(options,status,data){options.success({statusCode:status,data});}
global.wx={getStorageSync:k=>store.get(k),setStorageSync:(k,v)=>store.set(k,structuredClone(v)),removeStorageSync:k=>store.delete(k),showToast:o=>{toast=o.title},hideKeyboard(){},onKeyboardHeightChange(){},offKeyboardHeightChange(){},setNavigationBarTitle(){},pageScrollTo(){},stopPullDownRefresh(){},navigateTo:o=>{navigate=o.url},redirectTo:o=>{navigate=o.url},switchTab:o=>{navigate=o.url},previewImage(){},showLoading(){},hideLoading(){},
 request(o){(async()=>{try{const method=o.method||'GET',url=new URL(o.url);let body;if(method==='GET'){for(const [k,v] of Object.entries(o.data||{}))if(v!==undefined&&v!==null)url.searchParams.set(k,String(v))}else if(o.data)body=JSON.stringify(o.data);const r=await fetch(url,{method,headers:o.header,body});const data=await r.json();if(dropCreateResponse&&method==='POST'&&url.pathname.endsWith('/items')){dropCreateResponse=false;o.fail({errMsg:'request:fail timeout'});return}response(o,r.status,data)}catch(e){o.fail({errMsg:e.message})}})()},
 uploadFile(o){const task={onProgressUpdate(fn){fn({progress:30})}};(async()=>{if(simulateUploadFailure){simulateUploadFailure=false;o.fail({errMsg:'uploadFile:fail timeout'});return}try{let body=new FormData();body.append('upload_key',o.formData.upload_key);body.append('file',new Blob([await readFile(o.filePath)],{type:'image/png'}),'scene.png');const r=await fetch(o.url,{method:'POST',body,headers:o.header});response(o,r.status,await r.text())}catch(e){o.fail({errMsg:e.message})}})();return task;},
 chooseMedia(o){o.success({tempFiles:[{tempFilePath:screenshot,size:png.length}]})},getFileSystemManager(){return {saveFile(o){const path=join(dataDir,'saved-'+randomBytes(6).toString('hex')+'.png');copyFile(o.tempFilePath,path).then(()=>o.success({savedFilePath:path})).catch(o.fail)},unlink(o){unlink(o.filePath).then(()=>o.success?.()).catch(()=>o.fail?.())}}}
};
global.App=o=>{app=o};global.getApp=()=>app;global.Page=o=>{pageDefinition=o};global.getCurrentPages=()=>[{route:activeRoute}];
const config=require('./miniprogram/config');config.apiBase=base+'/mini/feedback';config.devLogin=true;require('./miniprogram/app');
function page(name){const p=join(root,'miniprogram/pages',name,'index.js');delete require.cache[require.resolve(p)];require(p);activeRoute='pages/'+name+'/index';const obj={...pageDefinition,data:structuredClone(pageDefinition.data),setData(patch){for(const [k,v] of Object.entries(patch)){const keys=k.split('.');let parent=this.data;for(let i=0;i<keys.length-1;i++)parent=parent[keys[i]];parent[keys.at(-1)]=structuredClone(v)}}};return obj}
async function web(path,method='GET',data,token){const r=await fetch(base+path,{method,headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:data?JSON.stringify(data):undefined});let result=await r.json();assert(r.status>=200&&r.status<300,JSON.stringify({status:r.status,path,message:result.detail}));return result}
try{
 let ready=false;for(let i=0;i<100;i++){try{if((await fetch(base+'/health')).ok){ready=true;break}}catch{}await pause(150)}assert(ready,'isolated API starts');
 const admin=await web('/auth/login','POST',{username:'admin',password});const adminToken=admin.access_token;const dept=(await web('/admin/departments','GET',undefined,adminToken))[0].id;
 const suffix=randomBytes(4).toString('hex');const username='mobile-test-'+suffix;const user=await web('/admin/users','POST',{username,display_name:'联调测试人员',password,role:'city_uploader',department_id:dept,city:'南昌市'},adminToken);
 const bind=page('bind');bind.setData({username,password});await bind.bind();assert.equal(bind.data.needNew,true);bind.setData({newPassword});await bind.bind();assert.equal(navigate,'/pages/create/index');assert.equal(app.globalData.context.user.id,user.id);
 const create=page('create');await create.onShow();assert(create.data.ready);create.pickOption({currentTarget:{dataset:{key:'business_stage'}},detail:{value:app.globalData.context.options.business_stage.indexOf('回单')}});create.input({currentTarget:{dataset:{key:'description'}},detail:{value:'虚构联调：回单页面重复录入'}});create.input({currentTarget:{dataset:{key:'suggestion'}},detail:{value:'自动带入信息'}});await create.addPhoto();assert.equal(create.data.photos.length,1);
 simulateUploadFailure=true;await create.submit();assert.equal(create.data.photos[0].status,'failed');assert.equal((await web('/feedback?source=mini_program','GET',undefined,adminToken)).total,0);assert(create.data.form.description.includes('虚构联调'));
 dropCreateResponse=true;await create.submit();assert(create.data.pending);const first=(await web('/feedback?source=mini_program','GET',undefined,adminToken));assert.equal(first.total,1);const id=first.items[0].id;assert.equal(first.items[0].city,'南昌市');
 // Simulate reopening the page after uncertain network response, restore local draft then recover same ID.
 const resumed=page('create');await resumed.onShow();assert(resumed.data.pending);await resumed.submit();assert(navigate.includes('/pages/success/index?id='+id));assert.equal((await web('/feedback?source=mini_program','GET',undefined,adminToken)).total,1);
 const webDetail=await web('/feedback/'+id,'GET',undefined,adminToken);assert.equal(webDetail.attachments.length,1);const downloaded=await fetch(base+'/feedback/attachments/'+webDetail.attachments[0].id+'/download',{headers:{Authorization:'Bearer '+adminToken}});assert.deepEqual(Buffer.from(await downloaded.arrayBuffer()),png);
 seedSalary();
 let browserResult=null;if(webPort)browserResult=await verifyWebBrowser({repo,base,webPort,password,code:webDetail.item.code});else for(const [action,note] of [['triage','网页受理'],['progress','已协调系统人员'],['complete','已修复，请复测']])await web('/feedback/'+id+'/actions','POST',{action,note,assignee_id:admin.user.id,adoption_status:'not_applicable'},adminToken);
 const mine=page('mine');await mine.onShow();assert.equal(mine.data.total,1);assert.equal(mine.data.rows[0].status,'pending_validation');
 const detail=page('detail');detail.onLoad({id});await detail.onShow();assert.equal(detail.data.reply.note,'已修复，请复测');assert.equal(detail.data.item.status,'pending_validation');detail.supplementMode();detail.suppInput({detail:{value:'补充验证说明'}});await detail.addPhoto();await detail.submitSupp();assert.equal(detail.data.attachments.length,2);assert.equal(detail.data.reply.note,'已修复，请复测');
 detail.validateMode();detail.selectVerify({currentTarget:{dataset:{value:'pass'}}});await detail.submitVerify();assert.equal(detail.data.item.status,'closed');assert.equal((await web('/feedback/'+id,'GET',undefined,adminToken)).item.status,'closed');
 const overview=page('overview');await overview.onShow();assert.equal(overview.data.overview.new_count,1);assert.equal(overview.data.overview.counts.closed,1);assert.equal(overview.data.recent[0].id,id);
 const notifications=page('notifications');await notifications.onShow();assert(notifications.data.unread>0);await notifications.open({currentTarget:{dataset:{id:notifications.data.items[0].id}}});assert(navigate.includes('/pages/detail/index?id='+id));
 // Seed an isolated salary fixture and drive the actual native page JS over HTTP.
 function seedSalary(){const salarySeed=spawnSync(join(repo,'backend/.venv/bin/python'),['-c',`from app.db import connection, now_text
from app.salary_analysis import CATS, MONEY, NET, MAINT, GROSS, INS
import json
with connection() as c:
 for m,n in [('203201',4),('203202',8)]:
  sid='mini-salary-'+m; city='南昌市'; now=now_text()
  c.execute('INSERT INTO payroll_submissions(id,city,month,original_filename,status,total_rows,template_version,created_at,completed_at,is_current) VALUES(?,?,?,?,?,?,?,?,?,1)',(sid,city,m,'synthetic.xlsx','passed',n,'test',now,now))
  for i in range(n):
   r={k:0 for k in MONEY};r.update({'人员类别':list(CATS)[i%4],'区县':'测试区','职位':'合成岗位','代维系统ID':str(i),'姓名':'Synthetic private person',NET:1000 if n==4 else 3000,MAINT:800,GROSS:1200,INS:100})
   c.execute('INSERT INTO payroll_records(submission_id,city,month,maintenance_system_id,data_json,created_at) VALUES(?,?,?,?,?,?)',(sid,city,m,str(i),json.dumps(r,ensure_ascii=False),now))
  c.execute('INSERT INTO settlement_fees(city,month,amount_cents,submitted_at,updated_at) VALUES(?,?,?,?,?)',(city,m,1000000,now,now))`],{cwd:join(repo,'backend'),env:{...process.env,DATA_DIR:dataDir},encoding:'utf8'});assert.equal(salarySeed.status,0,salarySeed.stderr);}
 const salary=page('salary');await salary.onShow();assert(salary.data.allowed);assert(salary.data.report.ready);assert.equal(salary.data.report.scope,'南昌市');assert.equal(salary.data.kpis[0].value,'1.5');assert.equal(salary.data.kpis[1].value,'2,333.33');
 salary.switchTab({currentTarget:{dataset:{tab:'1'}}});assert.equal(salary.data.tab,1);assert.equal(salary.data.categories.length,4);assert.equal(salary.data.tiers.length,5);assert(!JSON.stringify(salary.data.report).includes('Synthetic private person'));assert(!('individual_anomalies' in salary.data.report));
 salary.start({detail:{value:'2032-01'}});salary.end({detail:{value:'2032-01'}});await salary.load();assert.equal(salary.data.kpis[1].value,'1,000.00');
 salary.start({detail:{value:'2032-03'}});salary.end({detail:{value:'2032-03'}});await salary.load();assert(!salary.data.report.ready);
 console.log('salary page: real HTTP, city scope, pooled average, page tabs, month filter, missing month and no personal screening passed');
 console.log(JSON.stringify({status:'passed',feedback_id:id,feedback_code:webDetail.item.code,source:webDetail.item.source,city:webDetail.item.city,browser:browserResult,checks:['真实HTTP登录、首次修改密码','地市自动带出','现场PNG原始字节一致','图片上传失败可恢复','成功入库后响应丢失恢复同一编号','网页端更新后小程序读取答复','补充材料双端同步','验证闭环双端状态一致','全省汇总和本人近期动态','站内消息']},null,2));
}finally{child.kill();}
