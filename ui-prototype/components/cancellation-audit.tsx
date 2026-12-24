'use client';

import { Fragment, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ArrowLeft, ChevronDown, ClipboardCheck, Download, FileSpreadsheet, UploadCloud } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { api, download } from '@/lib/api';

const BASE = '/cancellation-audit';
const panel = 'min-w-0 rounded-xl border border-slate-200 bg-white';
const field = 'min-h-10 min-w-0 rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-700';
const cell = 'whitespace-nowrap px-4 py-3 text-right tabular-nums';
const head = 'whitespace-nowrap border-b border-slate-200 bg-slate-50 px-4 py-3 text-right font-medium text-slate-600';
const num = (v: number) => v.toLocaleString('zh-CN');
const pct = (v: number | null) => v == null ? '—' : `${(v*100).toFixed(2)}%`;
const PRODUCTS = ['宽带', '机顶盒', '安防', '组网', 'FTTR', '其他'];
const REASONS = ['建设原因（含FTTB）', '前台原因', '网络原因', '用户原因', '其他'];
type Metric = {name: string; total: number; failed: number; rate: number | null};
type Reason = Omit<Metric, 'total'>;
type Region = {city:string;county:string;total:number;success:number;failed:number;rate:number|null;highlight?:boolean;products:Metric[];reasons:Reason[];anomalies:Record<string,number>};
type Rank = {city:string;county:string;name:string;identity?:string;total:number;failed:number;rate:number};
type Report = {rows:Region[];total:Region;city:string;county:string;scope_label:string;metrics:Record<string,string>;rankings:{counties:Rank[];halls:Rank[];staff:Rank[];staff_causes:Record<string,Rank[]>}};
type Run = {id:number;label:string;finished_at:string;months:{month:string;count:number}[]};
type Context = {runs:Run[];can_import:boolean;scope_label:string;max_upload_bytes:number;metrics:Record<string,string>;definitions:Record<string,string>};
type Job = {id:number;filename:string;status:string;stage:string;created_at:string;finished_at?:string;error?:string;duplicate_file?:boolean;metadata?:{counts:Record<string,number>;sheets:{sheet:string;status:string;rows:number;reason:string}[];months:{month:string;count:number}[];distinct_numbers:number;maximum_number_frequency:number}};
type Order = {serial:string;city:string;county:string;number:string;product:string;order_type:string;business_type:string;result:string;staff:string;account:string;reason:string;address:string;access:string;hall:string;archived:string;created:string;ended:string;deadline:string;sheet:string;source_row:number};
type Hit = Order & {group_count:number;related:Order[]};
type HitPage = {items:Hit[];total:number;page:number;size:number;metric:string};
type Selection = {metric:string;city:string;county:string};

function useQuery<T>(path:string|null,revision:number) {
  const k=path?`${revision}:${path}`:'';
  const [state,setState]=useState<{key:string;data?:T;error?:string}>({key:''});
  useEffect(()=>{
    if(!path)return;
    const c=new AbortController();
    api<T>(BASE+path,{signal:c.signal,cache:'no-store'}).then(data=>{
      if(!c.signal.aborted)setState({key:k,data});
    }).catch(error=>{if(!c.signal.aborted)setState({key:k,error:error instanceof Error?error.message:'加载失败'});});
    return ()=>c.abort();
  },[path,k]);
  return state.key===k?state:{data:undefined,error:undefined};
}

function Notice({children,error=false}:{children:ReactNode;error?:boolean}) {
  return <div role={error?'alert':'status'} className={`rounded-lg border p-3 text-sm leading-6 ${error?'border-red-200 bg-red-50 text-red-800':'border-amber-200 bg-amber-50 text-amber-950'}`}>{children}</div>;
}

function ImportPanel({ctx,onReady}:{ctx:Context;onReady:(id:number)=>void}) {
  const [file,setFile]=useState<File|null>(null);
  const [jobs,setJobs]=useState<Job[]>([]);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [refresh,setRefresh]=useState(0);
  const previous=useRef<Map<number,string>|null>(null);
  const readyRef=useRef(onReady); readyRef.current=onReady;
  useEffect(()=>{
    const c=new AbortController();let timer:number|undefined;
    async function poll(){
      let delay=6000;
      try{
        const result=await api<Job[]>(BASE+'/import-jobs',{signal:c.signal,cache:'no-store'});
        if(c.signal.aborted)return;
        if(previous.current){const ready=result.find(j=>j.status==='succeeded'&&previous.current?.get(j.id)!=='succeeded');if(ready)readyRef.current(ready.id);}
        previous.current=new Map(result.map(j=>[j.id,j.status]));setJobs(result);
        if(result.some(j=>j.status==='queued'||j.status==='running'))delay=2000;
      }catch(e){if(!c.signal.aborted)setError(e instanceof Error?e.message:'读取导入记录失败');}
      finally{if(!c.signal.aborted)timer=window.setTimeout(()=>void poll(),delay);}
    }
    void poll();return()=>{c.abort();window.clearTimeout(timer);};
  },[refresh]);
  async function submit(e:FormEvent){
    e.preventDefault();if(!file||busy)return;setError('');
    if(file.size>ctx.max_upload_bytes){setError(`单个文件不能超过 ${Math.floor(ctx.max_upload_bytes/1024**2)}MB`);return;}
    const body=new FormData();body.set('file',file);setBusy(true);
    try{const job=await api<Job>(BASE+'/import-jobs',{method:'POST',body});
      previous.current??=new Map();previous.current.set(job.id,job.status);
      setJobs(old=>[job,...old.filter(j=>j.id!==job.id)]);if(job.status==='succeeded')readyRef.current(job.id);setRefresh(n=>n+1);
    }catch(e){setError(e instanceof Error?e.message:'上传失败，请先检查任务记录再重试');setRefresh(n=>n+1);}finally{setBusy(false);}
  }
  return <section className={panel}>
    <form className="space-y-4 border-b border-slate-200 p-5" onSubmit={submit}>
      <div><h2 className="font-semibold text-slate-900">导入撤单稽核工单</h2><p className="mt-1 text-sm text-slate-600">支持 .xls、.xlsx，单文件上限 {Math.floor(ctx.max_upload_bytes/1024**2)}MB。每次上传形成独立分析批次，按实际归档时间区分月份。</p></div>
      <input className="block w-full min-w-0 rounded-lg border border-slate-200 p-2 text-sm file:mr-3 file:rounded file:border-0 file:bg-blue-50 file:px-3 file:py-1 file:text-blue-700" aria-label="上传工单 Excel" type="file" accept=".xlsx,.xls" disabled={busy} onChange={e=>{setFile(e.target.files?.[0]||null);setError('');}}/>
      <Button disabled={!file||busy} type="submit"><UploadCloud size={16}/>{busy?'正在上传…':'开始导入'}</Button>
      {busy&&<p className="text-sm text-slate-600">文件接收后在后台处理，可继续查看已完成的分析批次。</p>}
      {error&&<Notice error>{error}</Notice>}
    </form>
    <div className="space-y-3 p-5"><h3 className="text-sm font-semibold text-slate-900">导入任务与历史记录</h3>
      {!jobs.length&&<p className="text-sm text-slate-500">暂无导入记录</p>}
      {jobs.map(j=><details key={j.id} className="rounded-lg border border-slate-200 p-3" open={j.status==='running'||j.status==='failed'}>
        <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 text-sm"><span className="min-w-0 break-all font-medium text-slate-800">{j.filename}</span><span className={j.status==='failed'?'text-red-700':j.status==='succeeded'?'text-emerald-700':'text-blue-700'}>{({queued:'等待处理',reading:'正在读取并校验',running:'处理中',succeeded:'处理完成',failed:'处理失败'} as Record<string,string>)[j.stage]||j.status}</span></summary>
        <p className="mt-2 text-xs text-slate-500">提交时间：{j.created_at}</p>
        {j.error&&<p className="mt-2 text-sm text-red-700">{j.error}</p>}
        {j.metadata&&<div className="mt-3 space-y-2 text-sm text-slate-700">
          <p>有效工单 {num(j.metadata.counts.valid||0)} 单 · 剔除换机/改类 {num(j.metadata.counts.excluded||0)} 单 · 去重 {num(j.metadata.counts.duplicates||0)} 单 · 无效记录 {num(j.metadata.counts.invalid||0)} 条 · 重复表头 {num(j.metadata.counts.repeated_headers||0)} 行</p>
          <p>归档月份：{j.metadata.months.map(m=>`${m.month}（${num(m.count)}单）`).join('、')}</p>
          <p>接入号码去重 {num(j.metadata.distinct_numbers)} 个 · 单个号码最大工单数 {num(j.metadata.maximum_number_frequency)} 单</p>
          {!!j.metadata.counts.masked_number&&<Notice>检测到含掩码字符的接入号码，同账号匹配结果可能偏高。</Notice>}
          {!!Object.entries(j.metadata.counts).some(([k,v])=>k.startsWith('missing_')&&v>0)&&<p className="text-amber-800">部分工单缺少匹配字段，对应异常规则无法判定；这些工单仍参与基础总量统计。</p>}
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr><th className="py-2 text-left">工作表</th><th className="py-2 text-left">状态</th><th className="py-2 text-right">有效工单</th></tr></thead><tbody>{j.metadata.sheets.map(s=><tr key={s.sheet} className="border-t border-slate-100"><td className="py-2">{s.sheet}</td><td className="py-2">{s.status==='imported'?'已导入':`跳过：${s.reason}`}</td><td className="py-2 text-right">{num(s.rows)}</td></tr>)}</tbody></table></div>
        </div>}
      </details>)}
    </div>
  </section>;
}

function Section({title,children,subtitle}:{title:string;children:ReactNode;subtitle?:string}){
  return <section className={panel}><div className="border-b border-slate-100 px-5 py-4"><h2 className="font-semibold text-slate-900">{title}</h2>{subtitle&&<p className="mt-1 text-xs text-slate-500">{subtitle}</p>}</div>{children}</section>;
}
function RowName({row,onCity,footer=false}:{row:Region;onCity:(city:string)=>void;footer?:boolean}){
  return <td className={`sticky left-0 z-10 whitespace-nowrap px-4 py-3 text-left ${footer?'bg-blue-50 font-semibold':'bg-white'}`}>{footer?row.city:row.county||<button className="font-medium text-blue-700 hover:underline" onClick={()=>onCity(row.city)}>{row.city}</button>}</td>;
}
function RegionTables({data,onCity,onHit}:{data:Report;onCity:(city:string)=>void;onHit:(s:Selection)=>void}){
  const labels=Object.entries(data.metrics);
  const first=data.city?'区县':'地市';
  const regionRows=(render:(r:Region,footer:boolean)=>ReactNode)=><><tbody className="divide-y divide-slate-100">{data.rows.map(r=><tr key={`${r.city}/${r.county}`} className="hover:bg-slate-50">{render(r,false)}</tr>)}</tbody><tfoot className="border-t border-blue-100 bg-blue-50 font-semibold"><tr>{render(data.total,true)}</tr></tfoot></>;
  return <>
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{([['装移机工单总量',num(data.total.total)],['安装成功',num(data.total.success)],['安装失败 / 撤单',num(data.total.failed)],['撤单率',pct(data.total.rate)]] as const).map(([label,value],i)=><div key={label} className={`${panel} p-4`}><p className="text-sm text-slate-500">{label}</p><p className={`mt-2 text-2xl font-semibold tabular-nums ${i>=2?'text-amber-700':'text-slate-900'}`}>{value}</p></div>)}</div>
    <Section title="各地市整体撤单情况" subtitle="撤单率前三名标红，点击地市可下钻区县。">
      <div className="overflow-x-auto"><table className="w-full border-collapse text-sm"><thead><tr>{[first,'装移机工单总量','安装成功装移机工单量','安装失败装移机工单量','撤单率'].map((x,i)=><th key={x} className={`${head} ${i===0?'text-left':''}`}>{x}</th>)}</tr></thead>{regionRows((r,f)=><><RowName row={r} footer={f} onCity={onCity}/><td className={cell}>{num(r.total)}</td><td className={cell}>{num(r.success)}</td><td className={cell}>{num(r.failed)}</td><td className={`${cell} ${r.highlight?'font-semibold text-red-600':''}`}>{pct(r.rate)}</td></>)}</table></div>
    </Section>
    <Section title="各地市分产品撤单情况" subtitle="产品口径独立统计；融合订单可能计入多个产品，整体仍按流水号去重。">
      <div className="overflow-x-auto"><table className="w-full border-collapse text-sm"><thead><tr><th rowSpan={2} className={`${head} sticky left-0 z-20 text-left`}>{first}</th>{PRODUCTS.map(p=><th key={p} colSpan={3} className={`${head} border-l border-slate-200 text-center`}>{p}</th>)}</tr><tr>{PRODUCTS.flatMap(p=>['总工单量','安装失败工单量','撤单率'].map((v,i)=><th key={`${p}${v}`} className={`${head} ${i===0?'border-l border-slate-200':''}`}>{v}</th>))}</tr></thead>{regionRows((r,f)=><><RowName row={r} footer={f} onCity={onCity}/>{r.products.flatMap(p=>[<td key={`${p.name}t`} className={`${cell} border-l border-slate-100`}>{num(p.total)}</td>,<td key={`${p.name}f`} className={cell}>{num(p.failed)}</td>,<td key={`${p.name}r`} className={cell}>{pct(p.rate)}</td>])}</>)}</table></div>
    </Section>
    <Section title="各地市撤单异常情况" subtitle="点击非零指标查看命中工单及匹配依据；重复撤单按组合、回捞按接入号码，其余按撤单工单计数。下钻按区县独立匹配，跨区县关联可能导致与地市口径不同。">
      <div className="overflow-x-auto"><table className="w-full border-collapse text-sm"><thead><tr><th className={`${head} sticky left-0 z-20 text-left`}>{first}</th>{labels.map(([k,v])=><th key={k} className={`${head} whitespace-normal min-w-[110px] text-center`}>{v}</th>)}</tr></thead>{regionRows((r,f)=><><RowName row={r} footer={f} onCity={onCity}/>{labels.map(([k])=><td key={k} className={`${cell} text-center`}>{!f&&r.anomalies[k]>0?<button className="font-medium text-blue-700 underline-offset-4 hover:underline" onClick={()=>onHit({metric:k,city:r.city,county:r.county})}>{num(r.anomalies[k])}</button>:num(r.anomalies[k]||0)}</td>)}</>)}</table></div>
    </Section>
    <Section title="各地市分原因撤单情况" subtitle="原因占比 = 对应原因撤单数 ÷ 总撤单数；其他包含未归类原因。">
      <div className="overflow-x-auto"><table className="w-full border-collapse text-sm"><thead><tr><th rowSpan={2} className={`${head} sticky left-0 z-20 text-left`}>{first}</th>{REASONS.map(p=><th key={p} colSpan={2} className={`${head} border-l border-slate-200 text-center`}>{p}</th>)}</tr><tr>{REASONS.flatMap(p=>['撤单数','占比'].map((v,i)=><th key={`${p}${v}`} className={`${head} ${i===0?'border-l border-slate-200':''}`}>{v}</th>))}</tr></thead>{regionRows((r,f)=><><RowName row={r} footer={f} onCity={onCity}/>{r.reasons.flatMap(p=>[<td key={`${p.name}f`} className={`${cell} border-l border-slate-100`}>{num(p.failed)}</td>,<td key={`${p.name}r`} className={cell}>{pct(p.rate)}</td>])}</>)}</table></div>
    </Section>
  </>;
}

function RankTable({rows,kind,compact=false}:{rows:Rank[];kind:string;compact?:boolean}){
  const showName=kind!=='区县';const columns=['排名','地市','区县',...(showName?[kind]:[]),...(compact?[]:['工单总量','撤单数量']),'撤单率'];
  return <div className="overflow-x-auto"><table className="w-full border-collapse text-sm"><thead><tr>{columns.map((x,i)=><th key={x} className={`${head} ${i<(showName?4:3)?'text-left':''}`}>{x}</th>)}</tr></thead><tbody className="divide-y divide-slate-100">{rows.map((r,i)=><tr key={`${r.city}/${r.county}/${r.name}/${r.identity||''}`}><td className={`${cell} text-left`}>{i+1}</td><td className={`${cell} text-left`}>{r.city}</td><td className={`${cell} text-left`}>{r.county}</td>{showName&&<td className="max-w-[220px] break-words px-4 py-3 text-left">{r.name||'—'}</td>}{!compact&&<><td className={cell}>{num(r.total)}</td><td className={cell}>{num(r.failed)}</td></>}<td className={`${cell} font-medium text-amber-700`}>{pct(r.rate)}</td></tr>)}{!rows.length&&<tr><td colSpan={columns.length} className="px-5 py-8 text-center text-sm text-slate-500">暂无符合条件的数据</td></tr>}</tbody></table></div>;
}

function Rankings({data}:{data:Report}){
  return <div className="space-y-4"><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold text-slate-900">撤单排名</h2><span className="text-sm text-slate-500">统计范围：{data.scope_label} · {data.city?'排名不随区县下钻变动':'按归档月份'}</span></div>
    <Section title="撤单率冒高区县 TOP10（≥25%）"><RankTable rows={data.rankings.counties} kind="区县"/></Section>
    <Section title="撤单率冒高营业厅 TOP10（≥30%）"><RankTable rows={data.rankings.halls} kind="营业厅"/></Section>
    <Section title="撤单率冒高装维 TOP20（≥30%）" subtitle="仅统计总工单量≥10单的装维人员。"><RankTable rows={data.rankings.staff} kind="装维人员"/></Section>
    <Section title="各类撤单原因装维 TOP10" subtitle="仅统计总工单量≥10单的装维人员。各类原因撤单率 = 该原因撤单量 ÷ 装维总工单量。"><div className="grid gap-4 p-4 xl:grid-cols-2">{Object.entries(data.rankings.staff_causes).map(([cause,rows])=><div key={cause} className="min-w-0 rounded-lg border border-slate-200"><h3 className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-800">{cause}</h3><RankTable rows={rows} kind="装维人员" compact/></div>)}</div></Section>
  </div>;
}

function OrderFacts({order}:{order:Order}){
  const facts:Record<string,string|number>={'工单流水号':order.serial,'地市/区县':`${order.city} / ${order.county}`,'安装结果':order.result,'接入号码':order.number,'产品/订单类型':`${order.product} / ${order.order_type}`,'装维人员/账号':`${order.staff} / ${order.account}`,'退回原因':order.reason,'归档时间':order.archived,'创建时间':order.created,'最后一次上门安装结束时间':order.ended,'完成时限':order.deadline,'安装地址':order.address,'接入方式':order.access,'受理营业厅':order.hall,'数据来源':`${order.sheet} · 第${order.source_row}行`};
  return <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{Object.entries(facts).map(([k,v])=><div key={k} className="min-w-0 rounded-md bg-slate-50 p-3"><dt className="text-xs font-medium text-slate-500">{k}</dt><dd className="mt-1 break-all text-sm text-slate-800">{v||'—'}</dd></div>)}</dl>;
}
function HitList({data,selection,ctx,onPage}:{data:HitPage;selection:Selection;ctx:Context;onPage:(p:number)=>void}){
  const [expanded,setExpanded]=useState<string|null>(null);
  const detailCell='px-4 py-3 text-left align-top text-slate-800';
  return <Section title={ctx.metrics[selection.metric]} subtitle={ctx.definitions[selection.metric]}>
    <div className="overflow-x-auto"><table className="w-full border-collapse text-sm"><thead><tr>{['工单流水号','区县','接入号码','产品/订单类型','装维人员','归档时间','退回原因','命中依据'].map(x=><th key={x} className={`${head} text-left`}>{x}</th>)}</tr></thead><tbody className="divide-y divide-slate-100">{data.items.map(r=><Fragment key={r.serial}><tr className="hover:bg-slate-50"><td className={`${detailCell} break-all font-medium`}>{r.serial}</td><td className={detailCell}>{r.county}</td><td className={`${detailCell} break-all`}>{r.number||'—'}</td><td className={detailCell}>{r.product} / {r.order_type}</td><td className={detailCell}>{r.staff||r.account||'—'}</td><td className={`${detailCell} whitespace-nowrap`}>{r.archived}</td><td className={detailCell}>{r.reason||'—'}</td><td className={detailCell}><button className="flex items-center gap-1 whitespace-nowrap text-blue-700" aria-expanded={expanded===r.serial} onClick={()=>setExpanded(old=>old===r.serial?null:r.serial)}>{expanded===r.serial?'收起':'展开'} <ChevronDown size={14} className={expanded===r.serial?'rotate-180':''}/></button></td></tr>{expanded===r.serial&&<tr><td colSpan={8} className="space-y-3 bg-slate-50/60 p-4"><h3 className="text-sm font-semibold text-slate-900">原撤单工单 {r.group_count>1?`（该组合 ${r.group_count} 条命中记录）`:''}</h3><OrderFacts order={r}/>{r.related.length>0&&<><h3 className="text-sm font-semibold text-slate-900">对照工单{r.related.length===10?'（最多展示10条）':''}</h3>{r.related.map(s=><OrderFacts key={s.serial} order={s}/>)}</>}</td></tr>}</Fragment>)}{!data.items.length&&<tr><td colSpan={8} className="px-5 py-8 text-center text-slate-500">无命中记录</td></tr>}</tbody></table></div>
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 p-4 text-sm text-slate-600"><span>共 {num(data.total)} 条 · 第 {data.page} / {Math.max(1,Math.ceil(data.total/data.size))} 页</span><div className="flex gap-2"><Button variant="outline" size="sm" disabled={data.page<=1} onClick={()=>onPage(data.page-1)}>上一页</Button><Button variant="outline" size="sm" disabled={data.page*data.size>=data.total} onClick={()=>onPage(data.page+1)}>下一页</Button></div></div>
  </Section>;
}

export default function CancellationAudit(){
  const [revision,setRevision]=useState(0),[tab,setTab]=useState<'report'|'import'|'definitions'>('report');
  const [runId,setRunId]=useState<number|null>(null),[month,setMonth]=useState(''),[city,setCity]=useState('');
  const [selection,setSelection]=useState<Selection|null>(null),[page,setPage]=useState(1);
  const [exporting,setExporting]=useState(false),[exportError,setExportError]=useState('');
  const context=useQuery<Context>('/context',revision),ctx=context.data;
  const run=ctx?.runs.find(r=>r.id===runId)||ctx?.runs[0];
  const selectedMonth=run?.months.some(m=>m.month===month)?month:run?.months[0]?.month||'';
  const params=new URLSearchParams({month:selectedMonth,city});
  const report=useQuery<Report>(tab==='report'&&run&&selectedMonth&&!selection?`/runs/${run.id}/summary?${params}`:null,revision);
  const hits=useQuery<HitPage>(tab==='report'&&run&&selectedMonth&&selection?`/runs/${run.id}/hits?${new URLSearchParams({month:selectedMonth,...selection,page:String(page),size:'20'})}`:null,revision);
  const clear=()=>{setCity('');setSelection(null);setPage(1);setExportError('');};
  function ready(id:number){setRunId(id);setMonth('');clear();setRevision(v=>v+1);}
  async function exportReport(){if(!run||!selectedMonth)return;setExporting(true);setExportError('');try{await download(`${BASE}/runs/${run.id}/export?${params}`,`异常撤单稽核_${selectedMonth}.xlsx`,{cache:'no-store'});}catch(e){setExportError(e instanceof Error?e.message:'导出失败');}finally{setExporting(false);}}
  return <div className="space-y-5">
    <header className="flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-3"><div className="rounded-xl bg-blue-50 p-3 text-blue-700"><ClipboardCheck size={23}/></div><div><h1 className="text-2xl font-semibold text-slate-900">异常撤单稽核</h1><p className="mt-1 text-sm text-slate-600">按归档月份查看撤单情况、异常线索及重点排名</p></div></div>{ctx?.can_import&&<Button variant="outline" onClick={()=>{setTab(tab==='import'?'report':'import');setSelection(null);}}><FileSpreadsheet size={16}/>导入记录</Button>}</header>
    <div className={`${panel} flex flex-wrap items-center justify-between gap-3 p-3`}><div className="flex flex-wrap gap-2"><Button variant={tab==='report'?'default':'ghost'} onClick={()=>{setTab('report');setSelection(null);}}>稽核报表</Button><Button variant={tab==='definitions'?'default':'ghost'} onClick={()=>setTab('definitions')}>口径说明</Button>{ctx?.can_import&&<Button variant={tab==='import'?'default':'ghost'} onClick={()=>setTab('import')}>导入工单</Button>}</div>
      {tab==='report'&&<div className="flex min-w-0 flex-wrap items-center gap-2 text-sm"><label className="flex min-w-0 items-center gap-2">分析批次<select className={`${field} max-w-[220px]`} value={run?.id||''} onChange={e=>{setRunId(Number(e.target.value));setMonth('');clear();}}><option value="" disabled>暂无批次</option>{ctx?.runs.map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</select></label><label className="flex items-center gap-2">归档月份<select className={field} value={selectedMonth} onChange={e=>{setMonth(e.target.value);clear();}}><option value="" disabled>请选择</option>{run?.months.map(m=><option key={m.month} value={m.month}>{m.month}</option>)}</select></label><Button variant="outline" disabled={!run||!selectedMonth||exporting||!!selection} onClick={()=>void exportReport()}><Download size={16}/>{exporting?'正在生成…':'导出 Excel'}</Button></div>}
    </div>
    {context.error&&<Notice error>{context.error}</Notice>}{exportError&&<Notice error>{exportError}</Notice>}
    {tab==='import'&&ctx?.can_import&&<ImportPanel ctx={ctx} onReady={ready}/>}
    {tab==='definitions'&&ctx&&<Section title="撤单稽核口径"><div className="divide-y divide-slate-100 text-sm"><div className="space-y-2 p-5 text-slate-700"><p>基础范围：剔除 Pboss 产品类型或订单类型含“换机”“改”的工单，流水号去重；安装结果为失败即撤单。</p><p>归档月份按归档时间，跨月关联仅使用同一上传批次内的数据。各产品独立统计。</p><p>冒高榜门槛为区县撤单率≥25%，营业厅撤单率≥30%，装维撤单率≥30%。装维冒高榜和各原因装维榜均要求总工单量≥10单。</p><p>业务类型字段缺失时使用 pboss 订单类型。其他原因包括其他原因及未归类原因。无可用分母时撤单率显示为“—”。</p></div>{Object.entries(ctx.definitions).map(([k,v])=><div key={k} className="grid gap-2 p-5 sm:grid-cols-[minmax(200px,.5fr)_1fr]"><h3 className="font-medium text-slate-900">{ctx.metrics[k]}</h3><p className="leading-6 text-slate-600">{v}</p></div>)}</div></Section>}
    {tab==='report'&&ctx&&!run&&<section className={`${panel} p-10 text-center`}><FileSpreadsheet className="mx-auto mb-4 text-slate-400" size={36}/><h2 className="font-semibold text-slate-900">暂无可用撤单稽核数据</h2><p className="mt-2 text-sm text-slate-500">{ctx.can_import?'上传工单明细 Excel 后自动生成报表。':'请联系管理员导入工单数据。'}</p>{ctx.can_import&&<Button className="mt-4" onClick={()=>setTab('import')}><UploadCloud size={16}/>导入工单</Button>}</section>}
    {tab==='report'&&run&&selectedMonth&&<>
      <Notice>当前结果为稽核线索，不直接作为违规定性。匹配仅使用当前上传批次；跨月回捞需要一并提供相邻月份工单，脱敏接入号码可能影响准确性。</Notice>
      {(city||selection)&&<div className="flex flex-wrap items-center gap-3 text-sm text-slate-600"><Button variant="outline" size="sm" onClick={()=>selection?setSelection(null):setCity('')}><ArrowLeft size={15}/>{selection?'返回撤单报表':'返回地市汇总'}</Button>{selectedMonth} / {selection?.city||city}{selection?.county?' / '+selection.county:''}</div>}
      {(report.error||hits.error)&&<Notice error>{report.error||hits.error}</Notice>}
      {selection?hits.data&&ctx?<HitList data={hits.data} selection={selection} ctx={ctx} onPage={setPage}/>:!hits.error&&<p className={`${panel} p-5 text-sm text-slate-600`}>正在读取命中工单…</p>:report.data?<><RegionTables data={report.data} onCity={v=>{setCity(v);setSelection(null);}} onHit={v=>{setSelection(v);setPage(1);}}/><Rankings data={report.data}/></>:!report.error&&<p className={`${panel} p-5 text-sm text-slate-600`}>正在计算撤单稽核报表…</p>}
    </>}
  </div>;
}
