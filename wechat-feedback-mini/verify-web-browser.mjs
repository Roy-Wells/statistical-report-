// Optional visible-page verification using an isolated headless Chrome and local frontend.
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdtemp,readFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const pause=ms=>new Promise(r=>setTimeout(r,ms));
export async function freePort(){const s=createServer();await new Promise(r=>s.listen(0,'127.0.0.1',r));const port=s.address().port;await new Promise(r=>s.close(r));return port;}
export async function verifyWebBrowser({repo,base,webPort,password,code}){
 const url=`http://localhost:${webPort}/`;const frontend=spawn('npm',['run','dev','--','--port',String(webPort)],{cwd:join(repo,'ui-prototype'),env:{...process.env,NEXT_PUBLIC_API_URL:base},stdio:'ignore',detached:true});
 const profile=await mkdtemp(join(tmpdir(),'feedback-web-verify-'));
 const chrome=spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',['--headless=new','--remote-debugging-port=0','--user-data-dir='+profile,'--no-first-run','--no-default-browser-check','--disable-gpu','about:blank'],{stdio:'ignore'});let ws;
 try{
   let ready=false;for(let i=0;i<150;i++){try{if((await fetch(url)).ok){ready=true;break}}catch{}await pause(200)}assert(ready,'isolated website startup');
   let port;for(let i=0;i<100;i++){try{port=(await readFile(join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0];break}catch{await pause(100)}}assert(port,'Chrome startup');const targets=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();ws=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);await new Promise((r,j)=>{ws.onopen=r;ws.onerror=j});let seq=0;const pending=new Map();ws.onmessage=e=>{const d=JSON.parse(e.data);if(pending.has(d.id)){const [r,j]=pending.get(d.id);pending.delete(d.id);d.error?j(d.error):r(d.result)}};const cmd=(method,params={})=>new Promise((r,j)=>{const id=++seq;pending.set(id,[r,j]);ws.send(JSON.stringify({id,method,params}))});
   const run=async expression=>{const x=await cmd('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(x.exceptionDetails)throw Error(x.exceptionDetails.exception?.description||x.exceptionDetails.text);return x.result.value};
   const wait=async (expr,label)=>{for(let i=0;i<100;i++){try{if(await run(expr))return}catch{}await pause(150)}throw Error('网页未显示 '+label+'; '+String(await run('document.body.innerText.slice(0,600)')).replace(/\n/g,' '))};
   const clickText=async text=>{const result=await run(`(()=>{const target=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()===${JSON.stringify(text)}&&b.getBoundingClientRect().width>0);if(!target)return false;target.click();return true})()`);assert(result,'网页按钮 '+text)};
   const field=(selector,value)=>run(`(()=>{const el=document.querySelector(${JSON.stringify(selector)});if(!el)return false;const proto=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}));return true})()`);
   await cmd('Page.enable');await cmd('Emulation.setDeviceMetricsOverride',{width:1440,height:980,deviceScaleFactor:1,mobile:false});await cmd('Page.navigate',{url});
   await wait("!!document.querySelector('input[autocomplete=username]')",'登录页');await field('input[autocomplete=username]','admin');await field('input[autocomplete=current-password]',password);await clickText('登录系统');
   await wait("[...document.querySelectorAll('button')].some(b=>b.innerText.includes('一线流程意见反馈'))",'工作台');await run("[...document.querySelectorAll('button')].find(b=>b.innerText.includes('一线流程意见反馈')).click()");await wait("[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='反馈列表')",'反馈模块');await clickText('反馈列表');
   await wait(`document.body.innerText.includes(${JSON.stringify(code)})`,'反馈记录');assert(await run("document.body.innerText.includes('微信小程序')"));
   assert(await run("(()=>{const el=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value==='mini_program'));if(!el)return false;el.value='mini_program';el.dispatchEvent(new Event('change',{bubbles:true}));return true})()"));await wait(`document.body.innerText.includes(${JSON.stringify(code)})`,'来源筛选结果');
   await run(`(()=>{const row=[...document.querySelectorAll('tr')].find(r=>r.innerText.includes(${JSON.stringify(code)}));row.click()})()`);await wait("document.body.innerText.includes('全过程时间轴')",'反馈详情');assert(await run("document.body.innerText.includes('自动带入信息') && document.body.innerText.includes('scene.png')"),'原始描述及附件在网页显示');
   async function perform(action,note){const result=await run(`(()=>{const el=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value===${JSON.stringify(action)}));if(!el)return false;el.value=${JSON.stringify(action)};el.dispatchEvent(new Event('change',{bubbles:true}));return true})()`);assert(result,'处理动作 '+action);await pause(100);assert(await field('textarea',note));await clickText('确认处理');await wait(`document.body.innerText.includes(${JSON.stringify(note)})`,'处理记录 '+action);await pause(250);}
   await perform('triage','网页受理');await wait("[...document.querySelectorAll('select')].some(s=>[...s.options].some(o=>o.value==='progress'))",'处理中');await perform('progress','已协调系统人员');await perform('complete','已修复，请复测');await wait("document.body.innerText.includes('待验证')",'待验证状态');
   await run("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='装维薪酬分析').click()");
   await wait("document.body.innerText.includes('没有薪酬与结算均完整的月份')",'全省缺报提示');
   assert(await run("(()=>{const el=[...document.querySelectorAll('select')].find(x=>[...x.options].some(o=>o.value==='南昌市'));if(!el)return false;el.value='南昌市';el.dispatchEvent(new Event('change',{bubbles:true}));return true})()"));
   await clickText('查询分析'); await wait("document.body.innerText.includes('2,333.33') && document.body.innerText.includes('地市薪酬与人效对比')",'地市真实薪酬聚合');
   await clickText('人员与结构');await wait("document.body.innerText.includes('实发工资分布') && document.body.innerText.includes('职位分布')",'人员结构');
   await clickText('异常明细');await wait("document.body.innerText.includes('有效区县样本')",'异常明细');
   await clickText('数据完整性');await wait("document.body.innerText.includes('数据完整性矩阵')",'数据完整性');
   await clickText('数据与口径');await wait("document.body.innerText.includes('人月记录数')",'口径');
   return {source_filter:true,record_found:true,attachment_visible:true,web_processing:true,salary_dashboard:true,salary_people:true,salary_completeness:true,code};
 }finally{if(ws)ws.close();chrome.kill();try{process.kill(-frontend.pid,'SIGTERM')}catch{}}
}
