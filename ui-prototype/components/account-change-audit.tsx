'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ArrowLeft, ClipboardCheck, Download, UploadCloud } from 'lucide-react';
import { api, download, type CurrentUser } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

const base='/account-change-audit';
const kinds={changes:'账号变化表',before:'变更前机房信息表',after:'变更后机房信息表'} as const;
const rules:Record<string,string>={all:'区域变化账号数',offline:'疑似线下移机',drift:'疑似账号漂移',
  crosssn:'不同地市使用同一SN登陆（需重点核查）',lost:'疑似终端遗失',abnormal:'异常账号总数'};
const levels=['跨地市','同市跨区县','同市同区县'];
const rooms:Record<string,string>={matched:'已匹配',missing:'IP为空或无效',unmatched:'未匹配',conflict:'多个机房'};
const fields:Record<string,string>={account:'宽带账号',before_city:'变更前地市',before_county:'变更前区县',
  before_ip:'变更前 OLT IP',before_sn:'变更前 SN',city:'变更后地市',county:'变更后区县',after_ip:'变更后 OLT IP',after_sn:'变更后 SN'};
const panel='min-w-0 rounded-xl border border-slate-200 bg-white p-4';
const select='h-9 min-w-0 rounded-md border border-slate-200 bg-white px-2 text-sm';
const link='whitespace-nowrap rounded px-1 text-primary hover:underline';
const cell='whitespace-nowrap border-b border-slate-100 px-3 py-2';
const num=(n=0)=>n.toLocaleString('zh-CN');
const pct=(n=0,d=0)=>d?(100*n/d).toFixed(2)+'%':'—';
const errorText=(e:unknown)=>e instanceof Error?e.message:'操作失败';
const params=(v:Record<string,string|number>)=>new URLSearchParams(
  Object.entries(v).filter(([,value])=>value!=='').map(([k,value])=>[k,String(value)])).toString();
const post=(payload:unknown)=>({method:'POST',body:JSON.stringify(payload),headers:{'Content-Type':'application/json'}});
const monthNow=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit'}).format(new Date());
type Kind=keyof typeof kinds;
type Tab='report'|'sources'|'history'|'quality'|'rules';
type Page<T>={rows:T[];total:number};
type Geo={city:string;county:string};
type Selection=Geo&{metric:string};
type Combo={change_id:number;before_id:number;after_id:number;start:string;end:string};
type Origin={filename?:string;sheet?:string;line:number};
type Source={id:number;kind:Kind;month:string;snapshot:string;before_date:string;after_date:string;filename:string;
  read:number;valid:number;duplicates:number;invalid:number;created_at:string;created_by:number;
  sheets:{sheet:string;rows:number;reason:string}[]};
type Context={admin:boolean;sources?:Source[];work_months?:string[]};
type Result={id:number;month:string;start:string;end:string;before_date:string;after_date:string;rule:string;
  created_at:string;archived:boolean;sources?:Record<Kind,{id:number;filename:string}>};
type Stat=Geo&Record<string,number|string>;
type Summary={result:Result;rows:Stat[];total:Partial<Stat>};
type Job={id:number;kind:'upload'|'run'|'export';filename:string;stage:string;status:string;error?:string;
  result?:{result_id?:number;download?:boolean}};
const jobFinished=(job:Job)=>job.status==='succeeded'||job.status==='failed';
type SummaryExport={key:string;month:string;job?:Job;state:'preparing'|'downloading'|'ready'|'failed';error?:string};
type Hit={row_id:number;account:string;city:string;county:string;room_after:string;records:number};
type Quality={row_id:number;account:string;city:string;county:string;room_decision:string;reason:string;sources:Origin[];
  raw:Record<string,string>;room_before?:string;room_after?:string;match_before?:string;match_after?:string};
type Detail={account:string;record_total:number;order_total:number;records:{
  row_id:number;raw:Record<string,string>;room_before:string;room_after:string;match_before:string;match_after:string;
  hits:{rule:string;detail:string}[];problems:{reason:string}[];
}[];orders:{serial:string;city:string;county:string;kind:string;result:string;order_type:string;modem:string;within:boolean;
  disputed:boolean;time_field:string;used_time:string;match_on:string;sources:Origin[]}[];
  peers:{row_id:number;account:string;city:string;county:string}[]};
const origin=(rows:Origin[])=>rows.map(r=>[r.filename,r.sheet,'第 '+r.line+' 行'].filter(Boolean).join(' · ')).join('；')||'—';
const stat=(row:Partial<Stat>,key:string)=>Number(row[key]||0);
const metricLabel=(metric:string)=>{
  const [name,level]=metric.split(':');
  return (rules[name]||name)+(level===undefined?'':' · '+levels[+level]);
};

export default function AccountChangeAudit({user}:{user:CurrentUser}){
  const admin=user.role==='admin';
  const [tab,setTab]=useState<Tab>('report');
  const [context,setContext]=useState<Context>();
  const [result,setResult]=useState<Result>();
  const [summary,setSummary]=useState<Summary>();
  const [history,setHistory]=useState<Page<Result>>();
  const [historyMonth,setHistoryMonth]=useState('');
  const [historyPage,setHistoryPage]=useState(1);
  const [jobs,setJobs]=useState<Job[]>([]);
  const [watch,setWatch]=useState<number>();
  const [summaryExport,setSummaryExport]=useState<SummaryExport>();
  const downloadAttempt=useRef<number>(undefined);
  const [form,setForm]=useState<Combo>({change_id:0,before_id:0,after_id:0,start:'',end:''});
  const [dirty,setDirty]=useState(false);
  const [geo,setGeo]=useState<Geo>({city:'',county:''});
  const [sort,setSort]=useState('area');
  const [selection,setSelection]=useState<Selection>();
  const [listing,setListing]=useState<Page<Hit>>();
  const [search,setSearch]=useState('');
  const [applied,setApplied]=useState('');
  const [page,setPage]=useState(1);
  const [size,setSize]=useState(10);
  const [rowId,setRowId]=useState<number>();
  const [detail,setDetail]=useState<Detail>();
  const [detailPage,setDetailPage]=useState(1);
  const [orderPage,setOrderPage]=useState(1);
  const [upload,setUpload]=useState({month:monthNow,before_date:'',after_date:'',before:'',after:''});
  const [files,setFiles]=useState<Partial<Record<Kind,File>>>({});
  const [quality,setQuality]=useState<Page<Quality>>();
  const [qualityKind,setQualityKind]=useState<'room'|'quality'>('room');
  const [qualityPage,setQualityPage]=useState(1);
  const [review,setReview]=useState<Quality>();
  const [decision,setDecision]=useState('same');
  const [reason,setReason]=useState('');
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState('');
  const [error,setError]=useState('');

  async function act(fn:()=>Promise<void>){
    setBusy(true);setError('');setNotice('');
    try{await fn();}catch(err){setError(errorText(err));}finally{setBusy(false);}
  }
  function open(value:Result){
    setResult(value);setGeo({city:'',county:''});setSelection(undefined);setRowId(undefined);setTab('report');setDirty(false);
    setForm({change_id:value.sources?.changes.id||0,before_id:value.sources?.before.id||0,
      after_id:value.sources?.after.id||0,start:value.start,end:value.end});
  }
  useEffect(()=>{
    const controller=new AbortController();
    const options={signal:controller.signal};
    Promise.all([api<Context>(base+'/context',options),api<Page<Result>>(base+'/results?size=20',options)]).then(([ctx,h])=>{
      if(controller.signal.aborted)return;
      setContext(ctx);
      const last=h.rows.find(r=>!r.archived);
      if(last)open(last);
      else{
        const source=ctx.sources?.find(s=>s.kind==='changes');
        setForm({change_id:source?.id||0,before_id:ctx.sources?.find(s=>s.kind==='before'&&s.snapshot===source?.before_date)?.id||0,
          after_id:ctx.sources?.find(s=>s.kind==='after'&&s.snapshot===source?.after_date)?.id||0,
          start:ctx.work_months?.[0]||'',end:ctx.work_months?.at(-1)||''});
      }
    }).catch(e=>{if(!controller.signal.aborted)setError(errorText(e));});
    return ()=>controller.abort();
  },[user.id]);
  useEffect(()=>{
    let canceled=false;let timer:ReturnType<typeof setTimeout>;
    async function poll(){
      try{
        const pending=await api<Job[]>(base+'/jobs');
        if(canceled)return;
        setJobs(pending);
        const watched=pending.find(job=>job.id===watch);
        if(watched?.status==='succeeded'&&watched.result?.result_id){
          const saved=await api<Summary>(base+'/results/'+watched.result.result_id+'/summary');
          if(!canceled){open(saved.result);setWatch(undefined);setNotice('新结果已发布');}
        }else if(watched?.status==='failed'){setError(watched.error||'稽核失败');setWatch(undefined);}
        if(tab==='sources'&&pending.some(j=>j.kind==='upload'&&j.status==='succeeded')){
          const data=await api<Context>(base+'/context');
          if(!canceled)setContext(data);
        }
        if(!canceled)timer=setTimeout(poll,pending.some(j=>j.status==='queued'||j.status==='running')?1800:6500);
      }catch(e){if(!canceled){setError(errorText(e));timer=setTimeout(poll,6500);}}
    }
    void poll();
    return ()=>{canceled=true;clearTimeout(timer);};
  },[user.id,watch,tab,summaryExport?.job?.id]);
  useEffect(()=>{
    if(summaryExport?.state!=='preparing'||!summaryExport.job)return;
    const job=jobs.find(item=>item.id===summaryExport.job?.id);
    if(job?.status==='failed'){
      setSummaryExport({...summaryExport,state:'failed',error:job.error||'汇总生成失败，请重试。'});
    }else if(job?.status==='succeeded'&&job.result?.download&&downloadAttempt.current!==job.id){
      downloadAttempt.current=job.id;
      void downloadSummary({...summaryExport,job});
    }
  },[jobs,summaryExport]);
  useEffect(()=>{
    if(tab!=='history')return;
    const c=new AbortController();
    api<Page<Result>>(base+'/results?'+params({month:historyMonth,page:historyPage,size:15}),{signal:c.signal})
      .then(r=>{if(!c.signal.aborted)setHistory(r);}).catch(e=>{if(!c.signal.aborted)setError(errorText(e));});
    return ()=>c.abort();
  },[tab,historyMonth,historyPage]);
  useEffect(()=>{
    if(!result||tab!=='report'||selection)return;
    const c=new AbortController();setSummary(undefined);
    api<Summary>(base+'/results/'+result.id+'/summary?'+params(geo),{signal:c.signal})
      .then(r=>{if(!c.signal.aborted)setSummary(r);}).catch(e=>{if(!c.signal.aborted)setError(errorText(e));});
    return ()=>c.abort();
  },[result?.id,tab,geo.city,geo.county,selection]);
  useEffect(()=>{
    if(!result||!selection)return;
    const c=new AbortController();setListing(undefined);
    api<Page<Hit>>(base+'/results/'+result.id+'/hits?'+params({...selection,keyword:applied,page,size}),{signal:c.signal})
      .then(r=>{if(!c.signal.aborted)setListing(r);}).catch(e=>{if(!c.signal.aborted)setError(errorText(e));});
    return ()=>c.abort();
  },[result?.id,selection,applied,page,size]);
  useEffect(()=>{
    if(!result||!selection||rowId===undefined)return;
    const c=new AbortController();setDetail(undefined);
    api<Detail>(base+'/results/'+result.id+'/hits/'+rowId+'?'+params({city:selection.city,county:selection.county,
      page:detailPage,order_page:orderPage}),{signal:c.signal})
      .then(r=>{if(!c.signal.aborted)setDetail(r);}).catch(e=>{if(!c.signal.aborted)setError(errorText(e));});
    return ()=>c.abort();
  },[result?.id,selection,rowId,detailPage,orderPage]);
  useEffect(()=>{
    if(tab!=='quality'||!result)return;
    const c=new AbortController();setQuality(undefined);
    api<Page<Quality>>(base+'/results/'+result.id+'/quality?'+params({kind:qualityKind,page:qualityPage}),{signal:c.signal})
      .then(r=>{if(!c.signal.aborted)setQuality(r);}).catch(e=>{if(!c.signal.aborted)setError(errorText(e));});
    return ()=>c.abort();
  },[tab,result?.id,qualityKind,qualityPage]);

  const input=context?.sources?.find(s=>s.id===form.change_id);
  const canRun=Boolean(form.change_id&&form.before_id&&form.after_id&&form.start&&form.end&&form.start<=form.end);
  function chooseAccount(id:number){
    const data=context?.sources?.find(s=>s.id===id);
    setForm(v=>({...v,change_id:id,before_id:context?.sources?.find(s=>s.kind==='before'&&s.snapshot===data?.before_date)?.id||0,
      after_id:context?.sources?.find(s=>s.kind==='after'&&s.snapshot===data?.after_date)?.id||0}));
    setDirty(true);
  }
  function appendJob(job:Job){setJobs(old=>[job,...old.filter(x=>x.id!==job.id)]);}
  function removeJobs(job?:Job){
    const message=job?'删除这条后台任务及其可下载的文件？':'清空已结束的后台任务及其可下载的文件？';
    if(!window.confirm(message+' 已发布的稽核结果和导入的数据仍可查询。'))return;
    void act(async()=>{
      const path=base+'/jobs'+(job?'/'+job.id:'');
      const response=await api<{removed:number}>(path,{method:'DELETE'});
      const remaining=await api<Job[]>(base+'/jobs');
      setJobs(remaining);
      setSummaryExport(previous=>previous?.job&&(!job||job.id===previous.job.id)&&
        !remaining.some(item=>item.id===previous.job?.id)?undefined:previous);
      setNotice(response.removed?'已清理 '+num(response.removed)+' 条后台任务。':'暂无可清理的后台任务。');
    });
  }
  function uploadFile(kind:Kind){
    void act(async()=>{
      const file=files[kind];if(!file)return;
      const data=new FormData();data.set('file',file);data.set('kind',kind);
      if(kind==='changes'){data.set('month',upload.month);data.set('before_date',upload.before_date);data.set('after_date',upload.after_date);}
      else data.set('snapshot',upload[kind]);
      appendJob(await api<Job>(base+'/imports',{method:'POST',body:data}));setFiles(old=>({...old,[kind]:undefined}));
      setNotice('文件已进入后台导入队列');
    });
  }
  const exportKey=result?params({id:result.id,...geo}):'';
  const exporting=summaryExport?.state==='preparing'||summaryExport?.state==='downloading';
  const visibleExport=summaryExport?.key===exportKey?summaryExport:undefined;
  async function downloadSummary(task:SummaryExport){
    if(!task.job)return;
    setSummaryExport({...task,state:'downloading',error:undefined});
    try{
      await download(base+'/exports/'+task.job.id+'/download','账号变动异常稽核-'+task.month+'.xlsx');
      setSummaryExport({...task,state:'ready'});
    }catch(e){
      setSummaryExport({...task,state:'ready',error:errorText(e)});
    }
  }
  async function exportSummary(){
    if(!result||exporting)return;
    const task:SummaryExport={key:exportKey,month:result.month,state:'preparing'};
    setSummaryExport(task);
    try{
      const job=await api<Job>(base+'/exports',post({result_id:result.id,kind:'summary',...geo}));
      appendJob(job);
      setSummaryExport({...task,job});
    }catch(e){
      setSummaryExport({...task,state:'failed',error:errorText(e)});
    }
  }
  function exportFile(kind:'hits'|'room'|'quality'){
    if(!result)return;
    void act(async()=>{
      const scope=kind==='hits'&&selection?{...selection,keyword:applied}:{...geo,metric:'abnormal'};
      appendJob(await api<Job>(base+'/exports',post({result_id:result.id,kind,...scope})));
      setNotice('已提交导出。生成完成后从后台任务下载。');
    });
  }
  function jump(value:Selection){setSelection(value);setPage(1);setSearch('');setApplied('');setRowId(undefined);}
  const names:Record<Tab,string>={report:'稽核报表',sources:'数据管理',history:'历史结果',quality:'待核实',rules:'口径说明'};
  const tabs:Tab[]=admin?['report','sources','history','quality','rules']:['report','history','rules'];

  return <div className="space-y-4">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex gap-3"><ClipboardCheck className="mt-1 text-primary"/><div><h1 className="text-2xl font-semibold">账号变动异常稽核</h1>
        <p className="mt-1 text-sm text-slate-500">按月关联机房台账与原始装移机工单</p></div></div>
      {jobs.length>0&&<details className={panel+' max-w-xl py-2'}><summary className="cursor-pointer text-sm">后台任务（{jobs.filter(j=>!jobFinished(j)).length} 待完成）</summary>
        <div className="mt-2 flex justify-end">
          <Button size="sm" variant="outline" disabled={busy||exporting||!jobs.some(jobFinished)} onClick={()=>removeJobs()}>清空已结束</Button>
        </div>
        <div className="mt-2 max-h-64 overflow-y-auto">{jobs.map(job=><div key={job.id} className="flex flex-wrap items-center gap-2 border-t border-slate-100 py-2 text-sm">
          <span>#{job.id} {job.kind==='upload'?'导入':job.kind==='run'?'稽核':'Excel 导出'}</span>
          <span className="text-slate-500">{job.filename} {job.stage} {job.error||''}</span>
          {job.kind==='export'&&job.result?.download&&<Button size="sm" variant="outline" onClick={()=>void act(()=>download(base+'/exports/'+job.id+'/download','账号变动异常稽核.xlsx'))}>下载</Button>}
          {jobFinished(job)&&<Button size="sm" variant="ghost" className="text-red-700" disabled={busy||exporting}
            aria-label={'删除任务 #'+job.id} onClick={()=>removeJobs(job)}>删除</Button>}
        </div>)}</div></details>}
    </header>
    <nav className="flex flex-wrap gap-2 border-b border-slate-200" aria-label="稽核页签">
      {tabs.map(t=><button key={t} onClick={()=>setTab(t)} aria-current={tab===t?'page':undefined}
        className={'px-3 pb-2 text-sm '+(tab===t?'border-b-2 border-primary font-semibold text-primary':'text-slate-600')}>{names[t]}</button>)}
    </nav>
    {error&&<p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    {notice&&<p role="status" className="rounded-lg bg-blue-50 p-3 text-sm text-blue-800">{notice}</p>}
    {tab==='report'&&admin&&!selection&&<section className={panel+' space-y-3'}>
      <div className="grid grid-cols-2 gap-3 text-sm xl:grid-cols-5">
        <label className="grid gap-1">账号变化月份<select className={select} value={form.change_id} onChange={e=>chooseAccount(+e.target.value)}>
          <option value={0}>选择账号变化表</option>{context?.sources?.filter(s=>s.kind==='changes').map(s=><option key={s.id} value={s.id}>{s.month}</option>)}</select></label>
        {(['start','end'] as const).map(k=><label key={k} className="grid gap-1">{k==='start'?'工单起始月份':'工单结束月份'}
          <select className={select} value={form[k]} onChange={e=>{setForm({...form,[k]:e.target.value});setDirty(true);}}>
            <option value="">选择月份</option>{context?.work_months?.map(m=><option key={m}>{m}</option>)}</select></label>)}
        {(['before','after'] as const).map(k=><label key={k} className="grid gap-1">{k==='before'?'变更前机房版本':'变更后机房版本'}
          <select className={select} value={k==='before'?form.before_id:form.after_id} onChange={e=>{setForm({...form,[k+'_id']:+e.target.value});setDirty(true);}}>
            <option value={0}>选择机房版本</option>{context?.sources?.filter(s=>s.kind===k&&s.snapshot===(k==='before'?input?.before_date:input?.after_date))
                .map(s=><option key={s.id} value={s.id}>{s.snapshot} · #{s.id}</option>)}</select></label>)}
      </div>
      <div className="flex flex-wrap justify-between gap-2"><p className="self-center text-sm text-slate-500">{input?
        '采集区间 '+input.before_date+' 00:00 至 '+input.after_date+' 00:00（北京时间）':'请先导入账号变化表及对应日期的机房台账'}</p>
        <div className="flex gap-2"><Button variant="outline" disabled={!canRun||busy} onClick={()=>void act(async()=>{
          const r=await api<{result:Result|null;stale:boolean}>(base+'/find',post(form));
          if(r.result){open(r.result);if(r.stale){setForm(form);setDirty(true);}}
          setNotice(r.stale?'正在查看旧版结果。原始依据已有更新，可主动重算。':r.result?'已读取已发布结果':'当前数据组合尚无结果，可发起后台计算。');
        })}>查询已有结果</Button>
          <Button disabled={!canRun||busy||watch!==undefined} onClick={()=>void act(async()=>{
            const r=await api<{result:Result|null;job:Job|null}>(base+'/runs',post(form));
            if(r.result){open(r.result);setNotice('数据组合一致，已复用已保存结果');}
            if(r.job){appendJob(r.job);setWatch(r.job.id);setNotice('已发起后台稽核');}
          })}>发起稽核 / 重算</Button></div></div>
    </section>}
    {tab==='report'&&result&&<div className="flex flex-wrap items-center gap-2 text-sm">
      <button className={link} onClick={()=>{setGeo({city:'',county:''});setSelection(undefined);setRowId(undefined);}}>{admin?'全省汇总':'授权范围'}</button>
      {(selection?.city||geo.city)&&<button className={link} onClick={()=>{setGeo({city:selection?.city||geo.city,county:''});setSelection(undefined);setRowId(undefined);}}>{selection?.city||geo.city}</button>}
      {(selection?.county||geo.county)&&<span>{selection?.county||geo.county}</span>}
      <span className="text-slate-500">{result.month} · 结果 #{result.id} · 规则 V{result.rule}{result.archived?' · 已归档':''}</span>
      {dirty&&<span className="rounded bg-amber-50 px-2 py-1 text-amber-800">筛选已修改，当前仍展示已保存结果</span>}
    </div>}
    {tab==='report'&&!result&&<div className={panel+' text-center text-sm text-slate-500'}>{context?'暂无已发布稽核结果':'正在读取数据…'}</div>}
    {tab==='report'&&result&&!selection&&summary&&<>
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {([['区域变化账号数',num(stat(summary.total,'accounts'))],['双侧机房匹配率',pct(stat(summary.total,'matched'),stat(summary.total,'records'))],
          ['异常账号总数',num(stat(summary.total,'abnormal'))],['异常占比',pct(stat(summary.total,'abnormal'),stat(summary.total,'accounts'))]]).map(([label,value])=>
          <div key={label} className={panel}><span className="text-sm text-slate-600">{label}</span><div className="mt-1 text-2xl font-semibold">{value}</div></div>)}
      </div>
      <section className={panel}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">{geo.city?geo.city+'区县汇总':'账号变动异常稽核统计'}</h2>
          <div className="flex gap-2"><select aria-label="统计排序" className={select} value={sort} onChange={e=>setSort(e.target.value)}>
            <option value="area">地域顺序</option>{['abnormal','offline','drift','lost'].map(k=><option key={k} value={k}>{rules[k]}降序</option>)}</select>
            <Button variant="outline" title={admin?'导出地市、区县及异常账号明细':'导出授权范围内的地市和区县汇总'}
              disabled={exporting} onClick={()=>void exportSummary()}><Download size={14}/>{visibleExport?.state==='preparing'?'正在生成…':visibleExport?.state==='downloading'?'正在下载…':'导出汇总'}</Button></div></div>
        {visibleExport&&<div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm">
          {visibleExport.error?<p role="alert" className="text-red-700">{visibleExport.error}</p>:
            <p role="status" className="text-slate-600">{visibleExport.state==='ready'?'Excel 已生成，已发起下载。':
              visibleExport.state==='downloading'?'正在下载 Excel…':admin?'正在生成汇总和异常账号明细，完成后会自动下载。':'正在生成汇总 Excel，完成后会自动下载。'}</p>}
          {visibleExport.state==='ready'&&<Button size="sm" variant="outline" onClick={()=>void downloadSummary(visibleExport)}>重新下载 Excel</Button>}
        </div>}
        <SummaryTable summary={summary} geo={geo} admin={admin} sort={sort} jump={jump} visit={setGeo}/>
        <p className="mt-3 text-xs text-slate-500">全省和各地市分别去重，地市相加可能大于全省合计。</p>
      </section></>}
    {tab==='report'&&selection&&rowId===undefined&&<section className={panel+' space-y-3'}>
      <div className="flex flex-wrap justify-between gap-2"><h2 className="font-semibold">{metricLabel(selection.metric)}</h2><div className="flex gap-2">
        {admin&&<Button variant="outline" disabled={busy} onClick={()=>exportFile('hits')}>导出当前明细</Button>}
        <Button variant="outline" onClick={()=>setSelection(undefined)}><ArrowLeft size={15}/>返回汇总</Button></div></div>
      <form className="flex flex-wrap gap-2" onSubmit={e=>{e.preventDefault();setApplied(search);setPage(1);}}>
        <Input aria-label="搜索稽核记录" value={search} onChange={e=>setSearch(e.target.value)}
          placeholder={admin?'明细编号、账号或机房':'明细编号或脱敏账号'} className="max-w-md"/>
        <Button type="submit">查询</Button><Button type="button" variant="outline" onClick={()=>{setSearch('');setApplied('');setPage(1);}}>清空</Button></form>
      <Table headers={['明细编号','宽带账号','地市','区县','变更后机房','记录数','操作']} rows={listing?.rows.map(r=>
        ['AC-'+r.row_id,r.account,r.city,r.county,r.room_after||'—',r.records,
          <button key={r.row_id} className={link} onClick={()=>{setRowId(r.row_id);setDetailPage(1);setOrderPage(1);}}>查看明细</button>])}
        empty={listing?'当前范围暂无记录':'正在查询…'}/>
      <Pager page={page} size={size} total={listing?.total} turn={setPage} resize={n=>{setSize(n);setPage(1);}}/>
    </section>}
    {tab==='report'&&selection&&rowId!==undefined&&<section className={panel+' space-y-4'}>
      <div className="flex justify-between gap-2"><h2 className="font-semibold">账号变动详情 {detail?.account}</h2>
        <Button variant="outline" onClick={()=>setRowId(undefined)}><ArrowLeft size={15}/>返回账号列表</Button></div>
      {!detail?<p className="text-sm text-slate-500">正在读取证据…</p>:<>
        {detail.records.map(r=><details open={r.row_id===rowId} key={r.row_id} className="rounded-lg border border-slate-200 p-3">
          <summary className="cursor-pointer font-medium">记录 AC-{r.row_id} · {r.hits.map(x=>rules[x.rule]).join('、')||'变动依据'}</summary>
          <dl className="mt-2 grid grid-cols-2 gap-2 text-sm lg:grid-cols-3">{Object.entries(r.raw).map(([k,v])=>
            <div key={k}><dt className="text-xs text-slate-500">{fields[k]||k}</dt><dd className="break-all">{v||'—'}</dd></div>)}
            <div><dt className="text-xs text-slate-500">变更前机房</dt><dd>{r.room_before||rooms[r.match_before]}</dd></div>
            <div><dt className="text-xs text-slate-500">变更后机房</dt><dd>{r.room_after||rooms[r.match_after]}</dd></div></dl>
          <div className="mt-2 space-y-1 text-base font-bold leading-relaxed text-red-700">
            {r.hits.map(h=><p key={h.rule}>{h.detail}</p>)}
            {r.problems.map(p=><p key={p.reason}>{p.reason}</p>)}
          </div>
        </details>)}
        <Pager page={detailPage} size={10} total={detail.record_total} turn={setDetailPage}/>
        <h3 className="font-semibold">关联原始工单</h3>
        <Table headers={['流水号','地市 / 区县','订单类型','安装结果','光猫编号','使用的时间字段','时间','说明','来源']}
          rows={detail.orders.map(o=>[o.serial,o.city+' '+o.county,o.order_type,o.result,o.modem||'—',o.time_field,o.used_time||'—',
            o.disputed?'来源冲突':!o.within?'区间外':o.result!=='安装成功'?'失败或未成功':'按'+o.match_on+'匹配',origin(o.sources)])}
          empty="当前授权范围内暂无关联工单"/>
        <Pager page={orderPage} size={10} total={detail.order_total} turn={setOrderPage}/>
        {detail.peers.length>0&&<><h3 className="font-semibold">授权范围内同 SN 账号</h3><Table headers={['明细编号','宽带账号','地市','区县']}
          rows={detail.peers.map(p=>['AC-'+p.row_id,p.account,p.city,p.county])}/></>}
      </>}
    </section>}
    {tab==='sources'&&admin&&<>
      <section className={panel+' space-y-3'}><h2 className="font-semibold">源表上传</h2>
        <p className="text-sm text-slate-500">支持 XLS、XLSX、CSV。采集日期统一按北京时间当天 00:00 处理。</p>
        <div className="grid gap-3 lg:grid-cols-3">{(Object.keys(kinds) as Kind[]).map(k=><section key={k}
          onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();const f=e.dataTransfer.files[0];if(f)setFiles(old=>({...old,[k]:f}));}}
          className="grid content-start gap-3 rounded-lg border border-dashed border-blue-200 bg-blue-50/40 p-3">
          <h3 className="font-medium">{kinds[k]}</h3>
          {k==='changes'?<div className="grid grid-cols-2 gap-2 text-sm">
            <label className="col-span-2 grid gap-1">数据月份<Input type="month" value={upload.month} onChange={e=>setUpload({...upload,month:e.target.value})}/></label>
            {(['before_date','after_date'] as const).map(key=><label className="grid gap-1" key={key}>{key==='before_date'?'变更前采集日期':'变更后采集日期'}
              <Input type="date" value={upload[key]} onChange={e=>setUpload({...upload,[key]:e.target.value})}/></label>)}</div>:
            <label className="grid gap-1 text-sm">机房采集日期<Input type="date" value={upload[k]} onChange={e=>setUpload({...upload,[k]:e.target.value})}/></label>}
          <Input type="file" aria-label={kinds[k]+'文件'} accept=".xls,.xlsx,.csv" onChange={e=>setFiles({...files,[k]:e.target.files?.[0]})}/>
          <p className="min-h-5 break-all text-xs text-slate-500">{files[k]?.name||'选择或拖放文件'}</p>
          <Button disabled={!files[k]||busy||(k==='changes'?!(upload.month&&upload.before_date&&upload.after_date):!upload[k])}
            onClick={()=>uploadFile(k)}><UploadCloud size={14}/>上传并校验</Button>
        </section>)}</div></section>
      <section className={panel+' space-y-3'}><h2 className="font-semibold">已导入数据</h2>
        <Table headers={['源表','文件 / 版本','月份','读取','有效','重复','异常','上传时间','上传人编号','校验']}
          rows={context?.sources?.map(s=>[kinds[s.kind],s.filename+' · #'+s.id,s.month,s.read,s.valid,s.duplicates,s.invalid,s.created_at,s.created_by,
            <details key={s.id}><summary className="cursor-pointer">工作表</summary>{s.sheets.map(row=><div key={row.sheet}>{row.sheet} · {row.rows} 行 · {row.reason}</div>)}</details>])}
          empty="尚未导入源表"/></section>
    </>}
    {tab==='history'&&<section className={panel+' space-y-3'}>
      <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">历史稽核结果</h2>
        <label className="flex items-center gap-2 text-sm">月份<Input type="month" value={historyMonth} onChange={e=>{setHistoryMonth(e.target.value);setHistoryPage(1);}}/></label></div>
      <Table headers={['结果','变化月份','归档范围','采集日期','规则','发布时间','状态','操作']}
        rows={history?.rows.map(r=>['#'+r.id,r.month,r.start+' 至 '+r.end,r.before_date+' 至 '+r.after_date,'V'+r.rule,r.created_at,r.archived?'已归档':'已发布',
          <div className="flex gap-2" key={r.id}><button className={link} onClick={()=>open(r)}>打开</button>
            {admin&&!r.archived&&<button className={link} onClick={()=>void act(async()=>{
              if(!confirm('归档该结果？已保存的数据会保留。'))return;
              await api(base+'/results/'+r.id+'/archive',post({}));setHistory(old=>old?{...old,rows:old.rows.map(x=>x.id===r.id?{...x,archived:true}:x)}:old);
            })}>归档</button>}</div>])}/>
      <Pager page={historyPage} size={15} total={history?.total} turn={setHistoryPage}/></section>}
    {tab==='quality'&&admin&&<section className={panel+' space-y-3'}>
      <div className="flex flex-wrap justify-between gap-2"><h2 className="font-semibold">待核实记录 {result?'· '+result.month+' #'+result.id:''}</h2>
        {result&&<div className="flex gap-2"><select className={select} value={qualityKind} onChange={e=>{setQualityKind(e.target.value as typeof qualityKind);setQualityPage(1);}}>
          <option value="room">机房匹配异常</option><option value="quality">数据质量异常</option></select>
          <Button variant="outline" onClick={()=>exportFile(qualityKind)}>导出当前分类</Button></div>}</div>
      <Table headers={['明细编号','宽带账号','地市 / 区县','原因','依据','来源','操作']} rows={quality?.rows.map(q=>
        ['AC-'+q.row_id,q.account,q.city+' '+q.county,q.reason,
          <details key={q.row_id}><summary className="cursor-pointer">查看字段</summary>
            {qualityKind==='room'&&<div>{q.room_before||rooms[q.match_before||'']} → {q.room_after||rooms[q.match_after||'']}</div>}
            {Object.entries(q.raw).map(([name,value])=><div key={name}>{fields[name]||name} · {value||'—'}</div>)}</details>,
          origin(q.sources),q.room_decision==='review'&&q.reason.includes('同一IP')?
          <button key={q.row_id} className={link} onClick={()=>{setReview(q);setReason('');}}>记录核实结果</button>:'—'])}
        empty={result?'当前分类暂无记录':'请先打开一份已发布结果'}/>
      <Pager page={qualityPage} size={10} total={quality?.total} turn={setQualityPage}/>
      {review&&result&&<div className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-3"><span>AC-{review.row_id} · {review.room_before} → {review.room_after}</span>
        <select className={select} value={decision} onChange={e=>setDecision(e.target.value)}><option value="same">仅更名</option><option value="changed">确认实际变更机房</option></select>
        <Input className="max-w-xs" value={reason} onChange={e=>setReason(e.target.value)} placeholder="核实依据"/>
        <Button disabled={busy||!reason.trim()} onClick={()=>void act(async()=>{
          await api(base+'/results/'+result.id+'/review/'+review.row_id,post({decision,reason}));setReview(undefined);
          setNotice('已保存核实依据，主动重算后生成新结果。');
        })}>保存</Button><Button variant="outline" onClick={()=>setReview(undefined)}>取消</Button></div>}
    </section>}
    {tab==='rules'&&<section className={panel+' space-y-3 text-sm'}><h2 className="font-semibold">稽核口径</h2>
      <p><strong>疑似线下移机</strong>　确认机房变化，且未匹配到变更后地市的合格成功移机工单。同区县换机房也参与稽核。</p>
      <p><strong>移机工单识别（V1.1）</strong>　匹配同一账号、变更后地市和采集区间内的安装成功工单。产品类型为「有线宽带」时，业务类型须包含「移机」。产品类型为「移机」或「IPTV业务」时，业务类型不限。</p>
      <p><strong>疑似账号漂移</strong>　同一变更后 SN 对应两个或以上不同账号。涉及多个变更后地市时单列重点核查。</p>
      <p><strong>疑似终端遗失</strong>　前后 SN 不同，期间有合格成功换机单的光猫编号可比对，且均与变更后 SN 不一致。</p>
      <p><strong>采集区间</strong>　日期统一取北京时间当天 00:00。工单时间应晚于前采集时点，且不晚于后采集时点。优先取施工结束时间，缺失时取归档时间。</p>
      <p><strong>统计与权限</strong>　按变更后地域和去重账号统计。全省独立去重，非管理员仅查询授权范围的脱敏明细及汇总导出。</p>
    </section>}
  </div>;
}

function Pager({page,size,total,turn,resize}:{page:number;size:number;total?:number;turn:(n:number)=>void;resize?:(n:number)=>void}){
  const pages=Math.max(1,Math.ceil((total||0)/size));
  return <div className="flex flex-wrap justify-between gap-2 text-sm text-slate-500">
    <span>共 {num(total)} 条 · 第 {page}/{pages} 页</span><div className="flex items-center gap-2">
      {resize&&<select className={select} aria-label="每页条数" value={size} onChange={e=>resize(+e.target.value)}>
        {[10,20,50,100].map(n=><option key={n} value={n}>{n} 条/页</option>)}</select>}
      <Button size="sm" variant="outline" disabled={page<=1} onClick={()=>turn(page-1)}>上一页</Button>
      <Button size="sm" variant="outline" disabled={page>=pages} onClick={()=>turn(page+1)}>下一页</Button></div></div>;
}

function Table({headers,rows,empty='暂无数据'}:{headers:string[];rows?:ReactNode[][];empty?:string}){
  return <div className="overflow-x-auto rounded-lg border border-slate-200"><table className="min-w-full text-sm">
    <thead className="bg-slate-50 text-left text-slate-600"><tr>{headers.map(name=><th key={name} className={cell}>{name}</th>)}</tr></thead>
    <tbody>{rows?.length?rows.map((row,i)=><tr key={i}>{row.map((value,j)=><td key={j} className={cell}>{value}</td>)}</tr>):
      <tr><td colSpan={headers.length} className="p-4 text-center text-slate-500">{empty}</td></tr>}</tbody></table></div>;
}

function SummaryTable({summary,geo,admin,sort,jump,visit}:{summary:Summary;geo:Geo;admin:boolean;sort:string;
  jump:(n:Selection)=>void;visit:(n:Geo)=>void}){
  const rows=[{name:geo.county||geo.city||(admin?'全省合计':'授权范围合计'),v:summary.total,total:true,...geo},
    ...[...summary.rows].sort((a,b)=>sort==='area'?0:stat(b,sort)-stat(a,sort)).map(v=>({
      name:geo.city?v.county:v.city,total:false,v,city:v.city,county:geo.city?v.county:''
    }))];
  return <div className="max-h-[65vh] overflow-auto rounded-lg border border-slate-200">
    <table className="min-w-full border-separate border-spacing-0 text-right text-sm tabular-nums">
      <thead className="sticky top-0 z-10 bg-slate-50 text-slate-700">
        <tr><th className={cell+' sticky left-0 bg-slate-50 text-left'} rowSpan={2}>{geo.city?'区县':'地市'}</th>
          <th className={cell} rowSpan={2}>区域变化账号数</th><th className={cell+' text-center'} colSpan={5}>{rules.offline}</th>
          <th className={cell+' text-center'} colSpan={6}>{rules.drift}</th><th className={cell+' text-center'} colSpan={2}>{rules.lost}</th>
          <th className={cell} rowSpan={2}>异常账号数</th><th className={cell} rowSpan={2}>异常占比</th></tr>
        <tr>{['总量',...levels,'占比','总量',...levels,'跨地市共用 SN','占比','总量','占比'].map((n,i)=>
          <th key={i} title={i===9?rules.crosssn:undefined} className={cell+(i===9?' bg-amber-50 text-amber-900':'')}>{n}</th>)}</tr>
      </thead><tbody>{rows.map((row,i)=>{
        const count=(key:string,metric=key)=>{const n=stat(row.v,key);return <td key={metric} className={cell+(key==='crosssn'?' bg-amber-50':'')}>
          {n?<button className={link} onClick={()=>jump({city:row.city,county:row.county,metric})}
            aria-label={row.name+' '+metricLabel(metric)+' '+n+'个'}>{num(n)}</button>:'0'}</td>;};
        return <tr key={i} className={row.total?'bg-blue-50 font-semibold':''}>
          <td className={cell+' sticky left-0 text-left '+(row.total?'bg-blue-50':'bg-white')}>{row.total?row.name:
            <button className={link} onClick={()=>visit({city:row.city,county:row.county})}>{row.name}</button>}</td>
          {count('accounts','all')}
          {['offline','drift','lost'].map(k=>[
            count(k),...(k==='lost'?[]:levels.map((_,i)=>count(k+i,k+':'+i))),
            ...(k==='drift'?[count('crosssn')]:[]),
            <td key={k+'-rate'} className={cell}>{pct(stat(row.v,k),stat(row.v,'accounts'))}</td>
          ])}
          {count('abnormal')}<td className={cell}>{pct(stat(row.v,'abnormal'),stat(row.v,'accounts'))}</td></tr>;
      })}</tbody></table></div>;
}
