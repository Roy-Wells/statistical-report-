'use client';

import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ArrowLeft, ClipboardCheck, Download, FileSpreadsheet, UploadCloud } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { WorkOrderAuditDefinitions } from '@/components/work-order-audit-definitions';
import { api, ApiError, download, MAX_IMPORT_FILE_BYTES } from '@/lib/api';

const BASE = '/work-order-audit';
const panel = 'min-w-0 rounded-xl border border-slate-200 bg-white';
const field = 'min-h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-700';
const number = (n: number | undefined) => (n || 0).toLocaleString('zh-CN');
const percent = new Intl.NumberFormat('zh-CN', { style:'percent', minimumFractionDigits:2, maximumFractionDigits:2 });
type Source = { file: string; sheet: string; row: number };
type Facts = Record<string, unknown>;
type Context = {
  months: { month: string; n: number; revision:number; published_at:string }[]; rules: Record<string,string>;
  can_import: boolean; can_view_quality: boolean; can_export_details: boolean; default_month?: string;
  query_scope:string;
};
type SummaryRow = {
  name: string; city: string; complete: boolean; hits: Record<string,number>;
  coverage: Record<string,number>; abnormal_count: number; abnormal_rate: number | null;
};
type Summary = { rows: SummaryRow[]; total: SummaryRow; complete: boolean };
type Hit = { id: number; rule: string; serial: string; city: string; county: string; reason: string; sources: Source[]; basis?:Facts };
type Related = { serial: string; city: string; county: string; month: string; values: Facts; raw: Facts; sources: Source[] };
type Detail = Hit & { month: string; values: Facts; raw: Facts; related: Related[]; related_total: number; restricted_related: boolean };
type Issue = { id: number; serial: string; city: string; county: string; reason: string; fields: Facts; rules: string[]; sources: Source[] };
type PageData<T> = { rows: T[]; total: number; coverage?: Record<string,number> };
type Sheet = { sheet: string; status: string; rows: number; reason: string; missing: string[]; affected_rules?: string[] };
type ImportResult = {
  id: number; filename: string; state: string; rows_read: number; unique_in_file: number; unique_total: number;
  conflicts: number; sheet_count: number; sheet_counts: Record<string,number>;
  sheets: Sheet[]; duplicate_file?: boolean; verified_range: string[] | null;
};
type ImportJob = {
  id:number; filename:string; status:'queued'|'running'|'succeeded'|'failed';
  stage:string; error:string|null; result:ImportResult|null; created_at:string;
};
const IMPORT_STAGES:Record<string,string>={queued:'等待处理',reading:'读取 Excel 工作表',auditing:'计算工单异常稽核',publishing:'生成月度报表',succeeded:'处理完成',failed:'处理失败'};
type Selection = { city: string; county: string; rule: string };
type RegionalCounts = { rows: {city:string; name:string; count:number}[]; total:number };
type SchoolExemption = {
  id:number; serial:string; city:string; county:string; archived:string; school:string;
  rules:string[]; addresses:Record<string,string>;
};
type StaffRank = {account:string; cities:string[]; counties:string[]; order_count:number; hits:Record<string,number>};

function useQuery<T>(path: string | null, revision: number | string, scope = '') {
  const key = path ? `${scope}:${revision}:${path}` : '';
  const [state, setState] = useState<{ key: string; result?: T; error?: string }>({key:''});
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api<T>(BASE+path,{signal:controller.signal,cache:'no-store'}).then(result => {
      if (!controller.signal.aborted) setState({key,result});
    }).catch(error => {
      if (!controller.signal.aborted) setState({key,error:error.message});
    });
    return () => controller.abort();
  },[path,key]);
  return state.key === key ? state : {result:undefined,error:undefined};
}

function Table({ headers, children, footer, compact=false }: {
  headers: ReactNode[]; children: ReactNode; footer?:ReactNode; compact?:boolean;
}) {
  return <div className="overflow-x-auto">
    <table className="w-full border-collapse text-left text-sm">
      <thead className="bg-slate-50 text-slate-600"><tr>
        {headers.map((header,i)=><th key={i} scope="col" className={`whitespace-nowrap border-b border-slate-200 py-3 font-medium ${compact?'px-2':'px-4'}`}>{header}</th>)}
      </tr></thead>
      <tbody className="divide-y divide-slate-100 text-slate-800">{children}</tbody>
      {footer&&<tfoot className="border-t border-blue-100 bg-blue-50 font-semibold text-slate-900">{footer}</tfoot>}
    </table>
  </div>;
}

function Sources({items}: {items: Source[]}) {
  return <>{items.map((s,i)=><div key={i} className="text-xs leading-5 text-slate-600">
    {s.file} · {s.sheet} · 第{s.row}行
  </div>)}</>;
}

function FactList({facts}: {facts: Facts}) {
  return <dl className="grid gap-x-5 gap-y-2 text-sm sm:grid-cols-2">
    {Object.entries(facts).map(([key,value])=><div key={key} className="min-w-0 rounded-lg bg-slate-50 p-3">
      <dt className="text-xs font-medium text-slate-600">{key}</dt>
      <dd className="mt-1 break-all text-slate-900"><FactValue value={value}/></dd>
    </div>)}
  </dl>;
}

function FactValue({value}: {value: unknown}) {
  if (Array.isArray(value) && value.some(v=>v && typeof v==='object')) {
    return <div className="space-y-2">{value.map((item,i)=><div key={i} className="rounded border border-slate-200 p-2">
      <FactValue value={item}/>
    </div>)}</div>;
  }
  if (Array.isArray(value) && value.length>8) {
    return <details><summary className="cursor-pointer text-blue-700">展开 {value.length} 项</summary><div className="mt-2">{value.join('、')}</div></details>;
  }
  if (Array.isArray(value)) return <>{value.join('、') || '—'}</>;
  if (value && typeof value==='object') return <>{Object.entries(value).map(([key,v])=><div key={key}>
    <span className="mr-2 text-slate-500">{key}</span><FactValue value={v}/>
  </div>)}</>;
  return <>{typeof value==='boolean' ? (value?'是':'否') : (value==null || value==='' ? '—' : String(value))}</>;
}

function Paging({page,size,total,change,changeSize}: {page:number;size:number;total:number;change:(n:number)=>void;changeSize?:(n:number)=>void}) {
  const pages = Math.max(1,Math.ceil(total/size));
  return <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 p-3 text-sm text-slate-600">
    <span>共 {number(total)} 条 · 第 {page} / {pages} 页</span>
    <div className="flex items-center gap-2">
      {changeSize&&<select aria-label="每页条数" className={field} value={size} onChange={e=>changeSize(Number(e.target.value))}>
        {[10,20,50,100].map(n=><option key={n} value={n}>{n} 条/页</option>)}
      </select>}
      <Button variant="outline" size="sm" disabled={page<=1} onClick={()=>change(page-1)}>上一页</Button>
      <Button variant="outline" size="sm" disabled={page>=pages} onClick={()=>change(page+1)}>下一页</Button>
    </div>
  </div>;
}

function Notice({children,error=false}: {children:ReactNode;error?:boolean}) {
  return <div role={error?'alert':'status'} className={`rounded-lg border p-4 text-sm ${error?'border-red-200 bg-red-50 text-red-800':'border-amber-200 bg-amber-50 text-amber-950'}`}>{children}</div>;
}

function ImportPanel({revision,onImported}: {revision:number;onImported:()=>void}) {
  const [file,setFile]=useState<File|null>(null);
  const [coverage,setCoverage]=useState(false);
  const [start,setStart]=useState('');
  const [end,setEnd]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [jobs,setJobs]=useState<ImportJob[]>([]);
  const [jobRefresh,setJobRefresh]=useState(0);
  const [jobError,setJobError]=useState('');
  const jobStates=useRef<Map<number,string>|null>(null);
  const history=useQuery<ImportResult[]>('/imports',revision);
  useEffect(()=>{
    const controller=new AbortController();
    let timer:number|undefined;
    async function poll() {
      let delay=6000;
      try {
        const rows=await api<ImportJob[]>(BASE+'/import-jobs',{signal:controller.signal,cache:'no-store'});
        if(controller.signal.aborted)return;
        const previous=jobStates.current;
        if(previous&&rows.some(job=>job.status==='succeeded'&&previous.get(job.id)!=='succeeded'))onImported();
        jobStates.current=new Map(rows.map(job=>[job.id,job.status]));
        setJobs(rows);
        setJobError('');
        if(rows.some(job=>job.status==='queued'||job.status==='running'))delay=2000;
      } catch (reason) {
        if(!controller.signal.aborted)setJobError(reason instanceof Error?reason.message:'读取任务状态失败');
      } finally {
        if(!controller.signal.aborted)timer=window.setTimeout(()=>void poll(),delay);
      }
    }
    void poll();
    return ()=>{controller.abort();window.clearTimeout(timer);};
  },[jobRefresh,onImported]);
  function selectFile(next: File | null) {
    if (next && next.size > MAX_IMPORT_FILE_BYTES) {
      setFile(null);
      setError('单个导入文件不能超过 200 MB。');
      return;
    }
    setFile(next);
    setError('');
  }
  async function upload(e:FormEvent) {
    e.preventDefault();
    if (!file || busy) return;
    const form=new FormData();
    form.set('file',file);
    if(coverage){form.set('complete_start',start);form.set('complete_end',end);}
    setBusy(true);
    setError('');
    try {
      const task=await api<ImportJob>(BASE+'/import-jobs',{method:'POST',body:form});
      jobStates.current??=new Map();
      jobStates.current.set(task.id,task.status);
      setJobs(current=>[task,...current.filter(job=>job.id!==task.id)]);
      setJobRefresh(n=>n+1);
    } catch(e) {
      if(e instanceof ApiError&&e.status===504){
        setError('服务器响应超时。请先在下方查看是否已有该文件的导入任务。');
        setJobRefresh(n=>n+1);
      } else {
        setError(e instanceof Error ? e.message : '上传失败');
      }
    } finally { setBusy(false); }
  }
  const recent=jobs.find(job=>job.status==='succeeded')?.result;
  const historyRows=history.result?.filter(i=>i.id!==recent?.id)||[];
  return <section className={panel}>
    <form onSubmit={upload} className="space-y-4 border-b border-slate-200 p-5">
      <h2 className="font-semibold text-slate-900">导入工单数据</h2>
      <p className="text-sm text-slate-600">支持 .xls 与 .xlsx，最大200MB。系统会遍历全部工作表，保留源工作表和行号。</p>
      <label className="block text-sm text-slate-700">Excel 文件
        <input className="mt-2 block w-full rounded-lg border border-slate-200 p-2 file:mr-4 file:rounded file:border-0 file:bg-blue-50 file:px-3 file:py-1 file:text-blue-700"
          type="file" accept=".xls,.xlsx" disabled={busy} onChange={e=>selectFile(e.target.files?.[0]||null)}/>
      </label>
      <label className="flex items-start gap-2 text-sm text-slate-700">
        <input className="mt-1" type="checkbox" checked={coverage} onChange={e=>setCoverage(e.target.checked)} disabled={busy}/>
        该文件覆盖所含地市的完整归档日期范围，相关历史报钟及施工记录已备齐
      </label>
      {coverage&&<div className="flex flex-wrap gap-3">
        <label className="grid gap-1 text-sm text-slate-600">开始日期<input className={field} type="date" required value={start} onChange={e=>setStart(e.target.value)}/></label>
        <label className="grid gap-1 text-sm text-slate-600">结束日期<input className={field} type="date" required min={start} value={end} onChange={e=>setEnd(e.target.value)}/></label>
      </div>}
      <Button type="submit" disabled={!file||busy}><UploadCloud size={16}/>{busy?'正在上传…':'开始导入'}</Button>
      {busy&&<p role="status" className="text-sm text-slate-600">文件接收后会在后台导入。</p>}
      {error&&<Notice error>{error}</Notice>}
    </form>
    {(jobs.length>0||jobError)&&<section className="space-y-2 border-b border-slate-200 p-5" aria-label="导入任务">
      <h3 className="text-sm font-semibold text-slate-900">导入任务</h3>
      {jobError&&<Notice error>{jobError}</Notice>}
      {jobs.slice(0,8).map(job=><div key={job.id} className="flex flex-wrap items-start justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm">
        <div className="min-w-0 break-all text-slate-800">{job.filename}
          <div className="mt-1 text-xs text-slate-600">{job.created_at}</div>
          {job.error&&<p className="mt-1 text-xs text-red-700">{job.error}</p>}
        </div>
        <span role="status" className={job.status==='failed'?'text-red-700':'text-blue-800'}>{IMPORT_STAGES[job.stage]??job.status}</span>
      </div>)}
    </section>}
    {recent&&<ImportSummary item={recent}/>}
    {history.error&&<Notice error>{history.error}</Notice>}
    {historyRows.map(i=><ImportSummary key={i.id} item={i}/>)}
  </section>;
}

function ImportSummary({item}: {item:ImportResult}) {
  const status=item.duplicate_file?'文件已导入，工单未重复计入':item.state==='partial'?'部分导入':item.state==='empty'?'无可导入工单':'导入完成';
  return <details open className="border-b border-slate-200 px-5 py-4 last:border-b-0">
    <summary className="cursor-pointer text-sm font-medium text-slate-900">{item.filename} · {status}</summary>
    <p className="my-3 text-sm text-slate-600">
      发现 {item.sheet_count} 表 · 导入 {item.sheet_counts.imported} · 跳过 {item.sheet_counts.skipped} · 待核实 {item.sheet_counts.review}
      <br/>读取 {number(item.rows_read)} 条 · 本文件不同流水号 {number(item.unique_in_file)} · 合并后不同流水号 {number(item.unique_total)} · 冲突 {number(item.conflicts)}
    </p>
    <Table headers={['工作表','状态','读取工单','依据']}>
      {item.sheets.map(s=><tr key={s.sheet}><td className="px-4 py-3">{s.sheet}</td>
        <td className="whitespace-nowrap px-4 py-3">{({imported:'已读取',skipped:'跳过',review:'待核实'})[s.status]||s.status}</td>
        <td className="px-4 py-3">{number(s.rows)}</td><td className="px-4 py-3">{s.reason}
          {!!(s.missing.length || s.affected_rules?.length) && <div className="mt-1 text-amber-800">
            {s.missing.length ? `缺少 ${s.missing.join('、')}` : '部分稽核字段未提供'}
            {s.affected_rules?.length ? `（影响 ${s.affected_rules.join('、')}）` : ''}
          </div>}
        </td></tr>)}
    </Table>
  </details>;
}

function SummaryTable({data,ctx,city,onCity,onHit}: {data:Summary;ctx:Context;city:string;onCity:(s:string)=>void;onHit:(s:Selection)=>void}) {
  const rules=Object.entries(ctx.rules);
  const total=data.total;
  const missingR04Fields = total.coverage['R04_分组字段缺失'];
  const missingTypes = total.coverage['稽核类型缺失'];
  const excluded = total.coverage['剔除换机'];
  function coverageBadge(row:SummaryRow) {
    return <span className={`rounded-full px-2 py-1 text-xs ${row.complete?'bg-emerald-50 text-emerald-800':'bg-amber-50 text-amber-900'}`}>
      {row.complete?'覆盖已确认':row.coverage['工单']?'试算':'暂无归档数据'}
    </span>;
  }
  function abnormalCells(row:SummaryRow) {
    return <>
      <td className="border-l border-slate-200 px-2 py-3 text-right font-semibold tabular-nums">{number(row.abnormal_count)}</td>
      <td className="whitespace-nowrap px-2 py-3 text-right font-semibold tabular-nums">{row.abnormal_rate == null?'—':percent.format(row.abnormal_rate)}</td>
    </>;
  }
  return <section className={panel}>
    <div className="flex flex-wrap justify-between gap-2 px-5 py-4">
      <h2 className="font-semibold text-slate-900">{city ? `${city}区县汇总`:'地市汇总'}</h2>
      <span className="text-sm text-slate-600">{data.rows.length} 个{city?'区县':'地市'} · 异常工单跨指标去重，占比以归档工单为分母
        {total.coverage['参与稽核'] !== undefined && ` · ${number(total.coverage['参与稽核'])} 单符合稽核范围`}
        {!!excluded && ` · 已剔除 ${number(excluded)} 单换机工单`}</span>
    </div>
    {!!(missingR04Fields || missingTypes) && <div className="border-t border-amber-100 bg-amber-50 px-5 py-3 text-sm text-amber-900">
      {!!missingR04Fields && <p>R04 有 {number(missingR04Fields)} 单的接入号码、订单类型或产品类型缺失或无效。</p>}
      {!!missingTypes && <p>有 {number(missingTypes)} 单缺少有效类型字段，未参与 11 项稽核。</p>}
    </div>}
    <Table compact headers={[city?'区县':'地市','归档工单','覆盖',...rules.map(([rule,label])=><div key={rule} className="min-w-14 whitespace-normal">
      <div className="text-xs text-blue-700">{rule}</div><div>{label}</div></div>),'异常工单总计','异常工单占比']}
      footer={total&&<tr>
        <th scope="row" className="whitespace-nowrap px-2 py-3 text-left">{total.name}</th>
        <td className="px-2 py-3 tabular-nums">{number(total.coverage['工单'])}</td>
        <td className="whitespace-nowrap px-2 py-3">{coverageBadge(total)}</td>
        {rules.map(([rule])=><td key={rule} className="px-3 py-3 tabular-nums">{number(total.hits[rule])}</td>)}
        {abnormalCells(total)}
      </tr>}>
      {data.rows.map(row=><tr key={row.name} className="hover:bg-slate-50">
        <td className="whitespace-nowrap px-2 py-3 font-medium">{city?row.name:
          <button className="text-blue-700 hover:underline" onClick={()=>onCity(row.city)}>{row.name}</button>}
        </td>
        <td className="px-2 py-3 tabular-nums">{number(row.coverage['工单'])}</td>
        <td className="whitespace-nowrap px-2 py-3">{coverageBadge(row)}</td>
        {rules.map(([rule])=><td key={rule} className="px-2 py-3">
          <button aria-label={`${row.name} ${rule} ${row.hits[rule]}单`} className="min-h-8 min-w-8 rounded px-1 text-blue-700 tabular-nums hover:bg-blue-50 hover:underline"
            onClick={()=>onHit({city:row.city,county:city?row.name:'',rule})}>{number(row.hits[rule])}</button>
        </td>)}
        {abnormalCells(row)}
      </tr>)}
    </Table>
    {!data.rows.length&&<p className="px-5 py-10 text-center text-sm text-slate-600">当前范围暂无可归集工单</p>}
  </section>;
}

function HitTable({data,month,onOpen,page,size,change,changeSize}: {data:PageData<Hit>;month:string;onOpen:(id:number)=>void;page:number;size:number;change:(n:number)=>void;changeSize:(n:number)=>void}) {
  return <section className={panel}>
    <Table headers={['规则','工单流水号','地市','区县','命中原因','关键计算值','数据来源']}>
      {data.rows.map(r=><tr key={r.id}>
        <td className="px-4 py-3">{r.rule}</td><td className="whitespace-nowrap px-4 py-3">
          <button className="font-medium text-blue-700 hover:underline" onClick={()=>onOpen(r.id)}>{r.serial}</button>
          <span className="block text-xs text-slate-500">{month} 计数工单</span>
        </td><td className="whitespace-nowrap px-4 py-3">{r.city}</td>
        <td className="whitespace-nowrap px-4 py-3">{r.county}</td><td className="min-w-32 px-4 py-3">{r.reason}
          <button className="block text-sm text-blue-700 hover:underline" onClick={()=>onOpen(r.id)}>计算依据与关联工单</button>
        </td>
        <td className="min-w-40 px-4 py-3 text-xs"><FactValue value={r.basis}/></td>
        <td className="min-w-40 px-4 py-3"><Sources items={r.sources}/></td>
      </tr>)}
    </Table>
    {!data.total&&<p className="p-8 text-center text-sm text-slate-600">当前数据下没有命中工单。</p>}
    <Paging page={page} size={size} total={data.total} change={change} changeSize={changeSize}/>
  </section>;
}

function HitDetail({data,relatedPage,change}: {data:Detail;relatedPage:number;change:(n:number)=>void}) {
  return <section className={panel}>
    <div className="space-y-4 p-5">
      <div><p className="text-sm text-blue-700">{data.rule} · {data.month} 计数工单</p>
        <h2 className="mt-1 break-all text-xl font-semibold text-slate-900">{data.serial}</h2>
        <p className="mt-1 text-sm text-slate-600">{data.city} · {data.county} · {data.reason}</p>
        <Sources items={data.sources}/>
      </div>
      <h3 className="font-semibold text-slate-900">计算依据</h3>
      <FactList facts={data.values}/>
      <details><summary className="cursor-pointer text-sm font-medium text-blue-700">查看工单原始字段</summary>
        <div className="mt-3"><FactList facts={data.raw}/></div>
      </details>
    </div>
    <div className="border-t border-slate-200 p-5">
      <h3 className="mb-3 font-semibold text-slate-900">关联工单</h3>
      {data.restricted_related&&<p className="mb-3 text-sm text-slate-600">关联明细按当前权限范围显示。</p>}
      {data.related.map(r=><details key={r.serial} className="border-b border-slate-100 py-3">
        <summary className="cursor-pointer break-all text-sm text-slate-800">
          {r.serial} · {r.city} · {r.county} · {r.month===data.month?'同月关联':'历史关联，仅参与判定'}
        </summary>
        <div className="mt-3 space-y-3">
          <Sources items={r.sources}/>
          <FactList facts={r.values}/>
          {r.raw&&<details>
            <summary className="cursor-pointer text-sm font-medium text-blue-700">查看关联工单原始字段</summary>
            <div className="mt-3"><FactList facts={r.raw}/></div>
          </details>}
        </div>
      </details>)}
      {!data.related_total&&<p className="text-sm text-slate-600">当前权限范围内无关联工单。</p>}
    </div>
    {!!data.related_total&&<Paging page={relatedPage} size={10} total={data.related_total} change={change}/>}
  </section>;
}

function QualityTable({data,page,size,change,changeSize}: {data:PageData<Issue>;page:number;size:number;change:(n:number)=>void;changeSize:(n:number)=>void}) {
  return <section className={panel}>
    <div className="p-5">
      <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
        <div className="mb-1 text-sm font-semibold text-slate-900">R01 坐标覆盖</div>
        <p className="text-sm text-slate-600">
          筛选范围 {number(data.coverage?.['R01_范围'])} · 可参与 {number(data.coverage?.['R01_可参与'])}
          <br/>坐标缺失 {number(data.coverage?.['R01_缺失'])} · 坐标无效 {number(data.coverage?.['R01_无效'])}
        </p>
      </div>
    </div>
    <Table headers={['工单流水号','地市 / 区县','异常原因','原始字段值','受影响指标','数据来源']}>
      {data.rows.map(r=><tr key={r.id}>
        <td className="whitespace-nowrap px-4 py-3">{r.serial||'流水号缺失'}</td><td className="px-4 py-3">{r.city||'地市待核实'} / {r.county}</td>
        <td className="min-w-36 px-4 py-3">{r.reason}</td><td className="min-w-36 break-all px-4 py-3"><FactValue value={r.fields}/></td>
        <td className="px-4 py-3">{r.rules.join('、')}</td><td className="px-4 py-3"><Sources items={r.sources}/></td>
      </tr>)}
    </Table>
    {!data.total&&<p className="p-8 text-center text-sm text-slate-600">当前范围没有数据质量异常记录。</p>}
    <Paging page={page} size={size} total={data.total} change={change} changeSize={changeSize}/>
  </section>;
}

function SchoolPanel({month,revision,snapshot,scope,rules}: {month:string;revision:string;snapshot:string;scope:string;rules:Context['rules']}) {
  const [city,setCity]=useState('');
  const [county,setCounty]=useState('');
  const [selection,setSelection]=useState<{city:string;county:string;school:string}|null>(null);
  const [page,setPage]=useState(1);
  const [size,setSize]=useState(10);
  const summary=useQuery<RegionalCounts>(selection?null:'/school/summary?'+new URLSearchParams({month,city,county}),snapshot,scope);
  const details=useQuery<PageData<SchoolExemption>>(selection?
    '/school/details?'+new URLSearchParams({month,...selection,page:String(page),size:String(size)}):null,revision);
  const active=selection?details:summary;
  const title=selection?'学校地址豁免明细':county?`${county}学校地址豁免 · 学校汇总`:city?`${city}学校地址豁免 · 区县汇总`:'学校地址豁免 · 地市汇总';
  function back() {
    if(selection)setSelection(null);
    else if(county)setCounty('');
    else setCity('');
  }
  return <div className="space-y-4">
    {(selection||city)&&<div className="flex flex-wrap items-center gap-3 text-sm text-slate-600">
      <Button variant="outline" size="sm" onClick={back}>
        <ArrowLeft size={15}/>{selection?'返回豁免汇总':county?'返回区县汇总':'返回地市汇总'}
      </Button>
      <span>{[month,selection?.city||city,selection?.county||county,selection?.school].filter(Boolean).join(' / ')}</span>
    </div>}
    {active.error?<Notice error>{active.error}</Notice>:<section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4">
        <h2 className="font-semibold text-slate-900">{title}</h2>
        {active.result&&<span className="text-sm text-slate-600">共豁免 <strong>{number(active.result.total)}</strong> 单</span>}
      </div>
      {!active.result&&<p className="px-5 pb-5 text-sm text-slate-600">正在读取学校地址豁免统计…</p>}
      {!selection&&summary.result&&<>
        <Table headers={[county?'学校名称':city?'区县':'地市','豁免工单数']} footer={<tr>
          <th scope="row" className="px-4 py-3 text-left">{county?'学校合计':city?'区县合计':'范围合计'}</th>
          <td className="px-4 py-3 tabular-nums">{number(summary.result.total)}</td>
        </tr>}>
          {summary.result.rows.map(row=><tr key={row.name} className="hover:bg-slate-50">
            <td className="px-4 py-3 font-medium">{county?row.name:<button className="text-blue-700 hover:underline"
              onClick={()=>city?setCounty(row.name):setCity(row.city)}>{row.name}</button>}</td>
            <td className="px-4 py-3">
              <button aria-label={`${row.name} 豁免 ${row.count} 单`} className="min-h-8 min-w-8 rounded px-1 text-blue-700 tabular-nums hover:bg-blue-50 hover:underline"
                onClick={()=>{setSelection({city:row.city,county:county||(city?row.name:''),school:county?row.name:''});setPage(1);}}>{number(row.count)}</button>
            </td>
          </tr>)}
        </Table>
        {!summary.result.rows.length&&<p className="p-6 text-center text-sm text-slate-600">当前范围暂无学校地址豁免工单。</p>}
      </>}
      {selection&&details.result&&<>
        <Table headers={['工单流水号','地市','区县','学校名称','归档时间','识别用的地址','豁免规则']}>
          {details.result.rows.map(row=><tr key={row.id} className="align-top">
            <td className="whitespace-nowrap px-4 py-3 font-medium">{row.serial}</td>
            <td className="whitespace-nowrap px-4 py-3">{row.city}</td>
            <td className="whitespace-nowrap px-4 py-3">{row.county}</td>
            <td className="min-w-28 px-4 py-3">{row.school}</td>
            <td className="whitespace-nowrap px-4 py-3">{row.archived}</td>
            <td className="min-w-48 px-4 py-3"><FactList facts={row.addresses}/></td>
            <td className="min-w-48 px-4 py-3">
              <div className="flex flex-wrap gap-1.5">{row.rules.map(rule=><span key={rule} className="rounded-md bg-blue-50 px-2 py-1 text-xs text-blue-800">{rule} {rules[rule]}</span>)}</div>
            </td>
          </tr>)}
        </Table>
        {!details.result.total&&<p className="p-6 text-center text-sm text-slate-600">当前范围没有学校地址豁免工单。</p>}
        <Paging page={page} size={size} total={details.result.total} change={setPage} changeSize={n=>{setSize(n);setPage(1);}}/>
      </>}
    </section>}
  </div>;
}

function StaffPanel({month,reportCity,snapshot,queryScope,rules}: {month:string;reportCity:string;snapshot:string;queryScope:string;rules:Context['rules']}) {
  const [city,setCity]=useState(reportCity);
  const [county,setCounty]=useState('');
  const [page,setPage]=useState(1);
  const [size,setSize]=useState(10);
  const rankingRef=useRef<HTMLElement>(null);
  const summary=useQuery<RegionalCounts>('/staff/summary?'+new URLSearchParams({month,city}),snapshot,queryScope);
  const ranking=useQuery<PageData<StaffRank>>('/staff/rank?'+new URLSearchParams({month,city,county,page:String(page),size:String(size)}),snapshot,queryScope);
  const scope=[city,county].filter(Boolean).join(' / ')||'授权范围';

  function pickArea(name:string) {
    setPage(1);
    if(city){
      setCounty(name);
      rankingRef.current?.scrollIntoView({block:'start'});
    } else {
      setCity(name);
    }
  }

  return <>
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4">
        <div>
          <h2 className="font-semibold text-slate-900">人员汇总</h2>
          <p className="mt-1 text-sm text-slate-600">{city?`${city} · 区县汇总`:'按地市汇总'} · 按装维工号去重</p>
        </div>
        {city&&city!==reportCity&&<Button variant="outline" size="sm" onClick={()=>{setCity(reportCity);setCounty('');setPage(1);}}>
          <ArrowLeft size={15}/>返回地市人员汇总
        </Button>}
      </div>
      {summary.error?<Notice error>{summary.error}</Notice>:summary.result?
        <Table headers={[city?'区县':'地市','涉及装维人数']} footer={<tr>
          <th scope="row" className="px-4 py-3 text-left">{city?'全市去重人数':'范围去重人数'}</th>
          <td className="px-4 py-3 tabular-nums">{number(summary.result.total)}</td>
        </tr>}>
          {summary.result.rows.map(row=><tr key={row.name} className={county===row.name?'bg-blue-50':'hover:bg-slate-50'}>
            <td className="px-4 py-3 font-medium">
              <button aria-label={`查看${row.name}人员汇总`} className="text-blue-700 hover:underline" onClick={()=>pickArea(row.name)}>{row.name}</button>
            </td>
            <td className="px-4 py-3">
              <button aria-label={`${row.name} 涉及 ${row.count} 人`} className="min-h-8 min-w-8 rounded px-1 text-blue-700 tabular-nums hover:bg-blue-100 hover:underline"
                onClick={()=>pickArea(row.name)}>{number(row.count)}</button>
            </td>
          </tr>)}
        </Table>:<p className="px-5 pb-5 text-sm text-slate-600">正在读取人员汇总…</p>}
    </section>
    <section ref={rankingRef} className={`${panel} scroll-mt-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4">
        <div>
          <h2 className="font-semibold text-slate-900">装维个人稽核情况</h2>
          <p className="mt-1 text-sm text-slate-600">{scope} · 按命中工单总数倒序</p>
        </div>
        {county&&<Button variant="outline" size="sm" onClick={()=>{setCounty('');setPage(1);}}>查看全市人员</Button>}
      </div>
      {ranking.error?<Notice error>{ranking.error}</Notice>:ranking.result?<>
        <Table compact headers={['装维工号','地市','区县','命中工单总数',...Object.entries(rules).map(([rule,label])=><div key={rule} className="min-w-14 whitespace-normal">
          <div className="text-xs text-blue-700">{rule}</div><div>{label}</div></div>)]}>
          {ranking.result.rows.map(row=><tr key={row.account} className="hover:bg-slate-50">
            <td className="whitespace-nowrap px-2 py-3 font-medium">{row.account}</td>
            <td className="min-w-16 px-2 py-3 text-slate-700">{row.cities.join('、')}</td>
            <td className="min-w-20 px-2 py-3 text-slate-700">{row.counties.join('、')}</td>
            <td className="px-2 py-3 font-semibold tabular-nums">{number(row.order_count)}</td>
            {Object.keys(rules).map(rule=><td key={rule} className="px-2 py-3 tabular-nums">{number(row.hits[rule])}</td>)}
          </tr>)}
        </Table>
        {!ranking.result.total&&<p className="p-6 text-center text-sm text-slate-600">当前范围没有可归属到装维工号的命中工单。</p>}
        <Paging page={page} size={size} total={ranking.result.total} change={setPage} changeSize={n=>{setSize(n);setPage(1);}}/>
      </>:<p className="px-5 pb-5 text-sm text-slate-600">正在读取个人稽核情况…</p>}
    </section>
  </>;
}

export default function WorkOrderAudit() {
  const [revision,setRevision]=useState(0);
  const [contextCheck,setContextCheck]=useState(0);
  const refreshAfterImport=useCallback(()=>{setRevision(n=>n+1);setContextCheck(n=>n+1);},[]);
  const {result:ctx,error:contextError}=useQuery<Context>('/context',contextCheck);
  const [month,setMonth]=useState('');
  const [city,setCity]=useState('');
  const [section,setSection]=useState<'summary'|'school'|'quality'|'definitions'|'import'>('summary');
  const [selection,setSelection]=useState<Selection|null>(null);
  const [openHit,setOpenHit]=useState<{id:number;revision:string}|null>(null);
  const [page,setPage]=useState(1);
  const [size,setSize]=useState(10);
  const [relatedPage,setRelatedPage]=useState(1);
  const [unassigned,setUnassigned]=useState(false);
  const [exporting,setExporting]=useState(false);
  const [exportError,setExportError]=useState('');
  const selectedMonth=month||ctx?.default_month||ctx?.months[0]?.month||'';
  const selectedSnapshot=ctx?.months.find(entry=>entry.month===selectedMonth);
  const snapshot=selectedSnapshot?`${selectedSnapshot.revision}:${selectedSnapshot.published_at}`:'empty';
  const readRevision=`${snapshot}:${contextCheck}`;
  const scope=ctx?.query_scope||'';
  const detailRevision=`${revision}:${scope}:${snapshot}`;
  const hitId=openHit?.revision===detailRevision?openHit.id:null;
  const selectedParams=selectedMonth?new URLSearchParams({month:selectedMonth,city}).toString():'';
  const summary=useQuery<Summary>(selectedMonth&&ctx?'/summary?'+selectedParams:null,readRevision,scope);
  const hits=useQuery<PageData<Hit>>(ctx&&selection&&selectedMonth?
    '/hits?'+new URLSearchParams({month:selectedMonth,...selection,page:String(page),size:String(size)}):null,`${detailRevision}:${contextCheck}`);
  const detail=useQuery<Detail>(ctx&&hitId?'/hits/'+hitId+'?page='+relatedPage:null,`${detailRevision}:${contextCheck}`);
  const quality=useQuery<PageData<Issue>>(ctx?.can_view_quality&&section==='quality'&&selectedMonth?
    '/quality?'+selectedParams+`&page=${page}&size=${size}&unassigned=${unassigned}`:null,`${detailRevision}:${contextCheck}`);
  useEffect(()=>{
    const refresh=()=>setContextCheck(n=>n+1);
    window.addEventListener('focus',refresh);
    return ()=>window.removeEventListener('focus',refresh);
  },[]);
  function showTab(next:typeof section) {
    setContextCheck(n=>n+1);
    if(next===section)return;
    setSection(next);setSelection(null);setOpenHit(null);setPage(1);
  }
  function changeSize(n:number){setSize(n);setPage(1);}
  function chooseMonth(value:string){setContextCheck(n=>n+1);setMonth(value);setSelection(null);setOpenHit(null);setPage(1);setExportError('');}
  function open(id:number){setOpenHit({id,revision:detailRevision});setRelatedPage(1);}
  async function exportMonth() {
    setExporting(true);
    setExportError('');
    try {
      const filters = new URLSearchParams({ month: selectedMonth });
      if (!ctx?.can_export_details && section === 'summary') {
        if (selection?.city || city) filters.set('city', selection?.city || city);
        if (selection?.county) filters.set('county', selection.county);
      }
      await download(`${BASE}/export?${filters}`, `工单异常稽核_${selectedMonth}.xlsx`, { cache: 'no-store' });
    } catch (error) {
      setExportError(error instanceof Error ? error.message : '导出失败，请重试。');
    } finally {
      setExporting(false);
    }
  }
  const showingResults=section==='summary'||section==='quality';
  const canExport=section==='summary'||section==='school';
  const activeError=contextError||(section==='summary'?(hitId?detail.error:selection?hits.error:summary.error):section==='quality'?quality.error:undefined);
  return <div className="space-y-5">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-3">
        <div className="rounded-xl bg-blue-50 p-3 text-blue-700"><ClipboardCheck size={23}/></div>
        <div><h1 className="text-2xl font-semibold text-slate-900">工单异常稽核</h1>
          <p className="mt-1 text-sm text-slate-600">按归档月份查看地市、区县及命中依据</p></div>
      </div>
      {ctx?.can_import&&<Button variant="outline" aria-pressed={section==='import'} onClick={()=>showTab(section==='import'?'summary':'import')}>
        <FileSpreadsheet size={16}/>导入记录
      </Button>}
    </header>
    <div className={`${panel} flex flex-wrap items-center justify-between gap-3 p-3`}>
      <div className="flex flex-wrap gap-2">
        <Button variant={section==='summary'?'default':'ghost'} aria-pressed={section==='summary'} onClick={()=>showTab('summary')}>稽核报表</Button>
        <Button variant={section==='school'?'default':'ghost'} aria-pressed={section==='school'} onClick={()=>showTab('school')}>学校地址豁免</Button>
        {ctx?.can_view_quality&&<Button variant={section==='quality'?'default':'ghost'} aria-pressed={section==='quality'} onClick={()=>showTab('quality')}>数据质量异常</Button>}
        <Button variant={section==='definitions'?'default':'ghost'} aria-pressed={section==='definitions'} onClick={()=>showTab('definitions')}>口径说明</Button>
      </div>
      {section!=='definitions'&&<div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2 text-sm font-medium text-slate-700">归档月份
          <input aria-label="归档月份" className={field} type="month" min="1900-01" max="2199-12" value={selectedMonth} onChange={e=>chooseMonth(e.target.value)}/>
        </label>
        {canExport&&<Button variant="outline" className="min-h-10" disabled={!ctx||!selectedMonth||exporting}
          onClick={()=>void exportMonth()} title={ctx?.can_export_details?'导出所选归档月份的汇总和明细':'导出授权范围汇总'}>
          <Download size={16}/>{exporting?'正在生成 Excel…':'导出 Excel'}
        </Button>}
      </div>}
    </div>
    {section==='definitions'&&<WorkOrderAuditDefinitions/>}
    {section!=='definitions'&&activeError&&<Notice error>{activeError}</Notice>}
    {canExport&&exportError&&<Notice error>{exportError}</Notice>}
    {showingResults&&summary.result&&!summary.result.complete&&<Notice>
      <strong>当前结果仅供试算。</strong> 正式统计需确认整月归档工单、滚动窗口历史数据和稽核所需字段齐备。当前的0表示可参与判定的工单未命中。
    </Notice>}
    {section==='import'&&ctx?.can_import&&<ImportPanel revision={revision} onImported={refreshAfterImport}/>}
    {(showingResults||section==='school')&&!selectedMonth&&!contextError&&<div className={`${panel} p-8 text-center text-sm text-slate-600`}>
      {ctx?'暂无可用归档月份，可选择月份查看数据或导入Excel。':'正在加载稽核范围…'}
    </div>}
    {section==='summary'&&selectedMonth&&<div className="space-y-4">
      {(city||selection||hitId)&&<div className="flex flex-wrap items-center gap-3 text-sm text-slate-600">
        <Button variant="outline" size="sm" onClick={()=>{
          if(hitId)setOpenHit(null);
          else if(selection)setSelection(null);
          else setCity('');
        }}><ArrowLeft size={15}/>{hitId?'返回命中工单':selection?'返回汇总':'返回地市汇总'}</Button>
        <span>{selectedMonth} / {selection?.city||city}{selection?.county?' / '+selection.county:''}
          {selection?' / '+selection.rule+' '+ctx?.rules[selection.rule]:''}</span>
      </div>}
      {hitId&&detail.result&&<HitDetail data={detail.result} relatedPage={relatedPage} change={setRelatedPage}/>}
      {!hitId&&selection&&hits.result&&<HitTable data={hits.result} month={selectedMonth} onOpen={open}
        page={page} size={size} change={setPage} changeSize={changeSize}/>}
      {!selection&&!hitId&&summary.result&&ctx&&<SummaryTable data={summary.result} ctx={ctx} city={city}
        onCity={setCity} onHit={s=>{setSelection(s);setPage(1);}}/>}
      {!selection&&!hitId&&summary.result&&ctx&&<StaffPanel key={`${selectedMonth}/${city}`}
        month={selectedMonth} reportCity={city} snapshot={readRevision} queryScope={scope} rules={ctx.rules}/>}
      {!(hitId?detail.result:selection?hits.result:summary.result)&&!activeError&&<p className={`${panel} p-5 text-sm text-slate-600`}>正在读取稽核结果…</p>}
    </div>}
    {section==='school'&&selectedMonth&&ctx&&<SchoolPanel key={selectedMonth} month={selectedMonth}
      revision={detailRevision} snapshot={readRevision} scope={scope} rules={ctx.rules}/>}
    {ctx?.can_view_quality&&section==='quality'&&selectedMonth&&<div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4 text-sm text-slate-700">
        {city&&<Button variant="outline" size="sm" onClick={()=>{setCity('');setPage(1);}}>取消地市筛选 · {city}</Button>}
        <label className="flex items-center gap-2"><input type="checkbox" checked={unassigned} onChange={e=>{setUnassigned(e.target.checked);setPage(1);}}/>查看归属待核实</label>
      </div>
      {quality.result?<QualityTable data={quality.result} page={page} size={size} change={setPage} changeSize={changeSize}/>:
        !activeError&&<p className={`${panel} p-5 text-sm text-slate-600`}>正在读取数据质量明细…</p>}
    </div>}
  </div>;
}
