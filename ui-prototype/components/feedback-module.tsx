'use client';

import { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Clock3,
  Download,
  FileText,
  Filter,
  Inbox,
  Lightbulb,
  ListTodo,
  MessageSquarePlus,
  Paperclip,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  Trash2,
  UploadCloud,
  Users,
} from 'lucide-react';

import { api, ApiError, CurrentUser, download } from '@/lib/api';

type FeedbackTab = 'overview' | 'list' | 'create' | 'detail' | 'config';

type FeedbackContext = {
  permissions: {
    can_submit: boolean;
    can_view: boolean;
    can_validate: boolean;
    can_export: boolean;
    can_manage: boolean;
    can_delete: boolean;
    can_config: boolean;
    view_all: boolean;
    can_select_city: boolean;
    city?: string | null;
    can_write_item?: boolean;
  };
  options: Record<string, string[]>;
  cities: string[];
  handlers: Array<{ id: number; display_name: string; username: string; department_name: string }>;
  status_labels: Record<string, string>;
  settings: Record<string, any>;
};

type FeedbackItem = {
  source?: 'web' | 'mini_program';
  id: number;
  code: string;
  title: string;
  feedback_type: 'problem' | 'suggestion';
  city: string;
  county?: string | null;
  business_stage: string;
  problem_category: string;
  involved_system?: string | null;
  description: string;
  impact_scope: string;
  impact_description?: string | null;
  reproduction_steps?: string | null;
  contact_name: string;
  contact_phone?: string | null;
  status: string;
  adoption_status: string;
  assignee_id?: number | null;
  assignee_name?: string | null;
  creator_name?: string;
  next_action?: string | null;
  follow_up_at?: string | null;
  created_at: string;
  updated_at: string;
  latest_progress?: string;
  attachment_count?: number;
  duplicate_code?: string | null;
  duplicate_title?: string | null;
  common_issue_code?: string | null;
  common_issue_title?: string | null;
};

type Overview = {
  new_count: number;
  counts: Record<string, number>;
  overdue_count: number | null;
  raw_count: number;
  deduplicated_count: number;
  type_distribution: Array<{ name: string; value: number }>;
  stage_distribution: Array<{ name: string; value: number }>;
  category_distribution: Array<{ name: string; value: number }>;
  recent_events: Array<{
    id: number;
    feedback_id: number;
    code: string;
    title: string;
    note: string;
    operator_name: string;
    created_at: string;
  }>;
};

type FeedbackDetail = {
  item: FeedbackItem;
  events: Array<{
    id: number;
    event_type: string;
    from_status?: string | null;
    to_status?: string | null;
    note: string;
    next_action?: string | null;
    operator_name: string;
    created_at: string;
  }>;
  attachments: Array<{
    id: number;
    event_id?: number | null;
    original_filename: string;
    content_type?: string | null;
    size_bytes: number;
    uploader_name: string;
    created_at: string;
  }>;
  permissions: FeedbackContext['permissions'];
  duplicate_candidates: Array<{ id: number; code: string; title: string; city: string; status: string }>;
  common_issues: Array<{ id: number; code: string; title: string; linked_count: number; city_count: number }>;
};

const STATUS_COLORS: Record<string, string> = {
  pending_triage: 'bg-amber-50 text-amber-700 ring-amber-200',
  processing: 'bg-blue-50 text-blue-700 ring-blue-200',
  pending_validation: 'bg-violet-50 text-violet-700 ring-violet-200',
  closed: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  deferred: 'bg-slate-100 text-slate-700 ring-slate-200',
  not_adopted: 'bg-rose-50 text-rose-700 ring-rose-200',
  duplicate_linked: 'bg-cyan-50 text-cyan-700 ring-cyan-200',
};

const IMPACT_LABELS: Record<string, string> = {
  individual: '个别人员', county: '区县', city: '地市', common: '疑似共性问题',
};

function formatTime(value?: string | null) {
  if (!value) return '--';
  return value.replace('T', ' ').replace('+08:00', '').slice(0, 16);
}

function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : '操作失败，请稍后重试';
}

function StatusBadge({ status, labels }: { status: string; labels: Record<string, string> }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${STATUS_COLORS[status] || 'bg-slate-100 text-slate-700 ring-slate-200'}`}>{labels[status] || status}</span>;
}

export default function FeedbackModule({ user, flash }: { user: CurrentUser; flash: (message: string) => void }) {
  const [context, setContext] = useState<FeedbackContext | null>(null);
  const [tab, setTab] = useState<FeedbackTab>('overview');
  const [overview, setOverview] = useState<Overview | null>(null);
  const [detail, setDetail] = useState<FeedbackDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [listRefresh, setListRefresh] = useState(0);

  const loadContext = async () => {
    setLoading(true); setError('');
    try {
      const result = await api<FeedbackContext>('/feedback/context');
      setContext(result);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void loadContext(); }, []);
  useEffect(() => {
    if (!context || tab !== 'overview') return;
    api<Overview>('/feedback/overview').then(setOverview).catch((reason) => setError(errorMessage(reason)));
  }, [context, tab, listRefresh]);

  const openDetail = async (id: number) => {
    setLoading(true); setError('');
    try {
      setDetail(await api<FeedbackDetail>(`/feedback/${id}`));
      setTab('detail');
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (reason) {
      setError(errorMessage(reason));
    } finally { setLoading(false); }
  };

  useEffect(() => {
    if (!context) return;
    const pendingId = window.sessionStorage.getItem('feedback-open-id');
    if (!pendingId) return;
    window.sessionStorage.removeItem('feedback-open-id');
    void openDetail(Number(pendingId));
  }, [context]);

  const openList = (status = '') => {
    sessionStorage.setItem('feedback-status-filter', status);
    setTab('list');
  };

  if (loading && !context) {
    return <div className="grid min-h-[420px] place-items-center"><RefreshCw className="size-6 animate-spin text-blue-600" /></div>;
  }

  if (!context) {
    return <div className="mx-auto max-w-3xl rounded-2xl border border-rose-200 bg-white p-8 text-center text-rose-700"><AlertCircle className="mx-auto mb-3 size-8" />{error || '无法加载一线反馈模块'}<button className="btn mx-auto mt-5" onClick={loadContext}>重新加载</button></div>;
  }

  return (
    <div className="mx-auto max-w-[1540px] p-4 md:p-7 xl:p-8">
      <div className="mb-6 flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold text-blue-600"><MessageSquarePlus className="size-4" />专项业务</div>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-950">一线流程意见反馈</h1>
          <p className="mt-1 text-sm text-slate-500">一线反馈—省级研判—协同处理—结果反馈—效果验证</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {context.permissions.can_config && <button className="btn" onClick={() => setTab('config')}><Settings2 className="size-4" />基础配置</button>}
          {context.permissions.can_submit && <button className="btn border-blue-600 bg-blue-600 text-white hover:bg-blue-700" onClick={() => setTab('create')}><Plus className="size-4" />新增反馈</button>}
        </div>
      </div>

      <div className="mb-6 flex gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
        {([
          ['overview', '反馈总览', Inbox], ['list', '反馈列表', ListTodo], ['create', '新增反馈', MessageSquarePlus],
        ] as Array<[FeedbackTab, string, typeof Inbox]>).filter(([key]) => key !== 'create' || context.permissions.can_submit).map(([key, label, Icon]) => (
          <button key={key} onClick={() => setTab(key)} className={`flex h-10 min-w-fit items-center gap-2 rounded-lg px-4 text-sm font-semibold transition ${tab === key || (tab === 'detail' && key === 'list') ? 'bg-blue-50 text-blue-700' : 'text-slate-500 hover:bg-slate-50'}`}><Icon className="size-4" />{label}</button>
        ))}
      </div>

      {error && <div className="mb-5 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700"><AlertCircle className="size-4" />{error}</div>}
      {tab === 'overview' && <OverviewView data={overview} context={context} openList={openList} openDetail={openDetail} />}
      {tab === 'list' && <ListView context={context} refreshKey={listRefresh} openDetail={openDetail} flash={flash} />}
      {tab === 'create' && <CreateView user={user} context={context} flash={flash} onCreated={(id) => { setListRefresh((v) => v + 1); void openDetail(id); }} />}
      {tab === 'detail' && detail && <DetailView detail={detail} context={context} flash={flash} back={() => setTab('list')} reload={() => openDetail(detail.item.id)} />}
      {tab === 'config' && context.permissions.can_config && <ConfigView context={context} flash={flash} reload={loadContext} />}
    </div>
  );
}

function OverviewView({ data, context, openList, openDetail }: { data: Overview | null; context: FeedbackContext; openList: (status?: string) => void; openDetail: (id: number) => void }) {
  if (!data) return <div className="grid min-h-[300px] place-items-center"><RefreshCw className="size-5 animate-spin text-blue-600" /></div>;
  const cards = [
    ['本月新增', data.new_count, '', MessageSquarePlus, 'text-blue-600 bg-blue-50'],
    ['待研判', data.counts.pending_triage || 0, 'pending_triage', Clock3, 'text-amber-600 bg-amber-50'],
    ['处理中', data.counts.processing || 0, 'processing', ListTodo, 'text-blue-600 bg-blue-50'],
    ['待验证', data.counts.pending_validation || 0, 'pending_validation', ShieldCheck, 'text-violet-600 bg-violet-50'],
    ['超期事项', data.overdue_count === null ? '未启用' : data.overdue_count, '', AlertCircle, 'text-rose-600 bg-rose-50'],
  ] as const;
  const maxStage = Math.max(1, ...data.stage_distribution.map((item) => item.value));
  return <div className="space-y-5">
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      {cards.map(([label, value, status, Icon, color]) => <button key={label} onClick={() => status && openList(status)} className="rounded-2xl border border-slate-200 bg-white p-5 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-md">
        <div className={`mb-4 grid size-10 place-items-center rounded-xl ${color}`}><Icon className="size-5" /></div>
        <div className="text-2xl font-bold text-slate-950">{value}</div><div className="mt-1 text-sm text-slate-500">{label}</div>
      </button>)}
    </div>
    <div className="grid gap-5 xl:grid-cols-[1.05fr_.95fr]">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between"><div><h2 className="font-bold text-slate-900">高频业务环节</h2><p className="mt-1 text-xs text-slate-500">用于识别共性流程痛点，不作为地市负面排名</p></div><button onClick={() => openList()} className="text-sm font-semibold text-blue-600">查看全部</button></div>
        <div className="mt-6 space-y-4">{data.stage_distribution.length ? data.stage_distribution.map((item) => <div key={item.name}><div className="mb-1.5 flex justify-between text-sm"><span className="font-medium text-slate-700">{item.name}</span><span className="text-slate-500">{item.value}条</span></div><div className="h-2 rounded-full bg-slate-100"><div className="h-full rounded-full bg-blue-500" style={{ width: `${Math.max(8, item.value / maxStage * 100)}%` }} /></div></div>) : <Empty text="暂无反馈数据" />}</div>
      </section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="font-bold text-slate-900">统计口径</h2>
        <div className="mt-4 grid grid-cols-2 gap-3"><Metric label="原始反馈数" value={data.raw_count} /><Metric label="去重后问题数" value={data.deduplicated_count} /><Metric label="问题反馈" value={data.type_distribution.find((i) => i.name === 'problem')?.value || 0} /><Metric label="优化建议" value={data.type_distribution.find((i) => i.name === 'suggestion')?.value || 0} /></div>
        <div className="mt-5 border-t border-slate-100 pt-4"><div className="mb-3 text-sm font-semibold text-slate-800">高频问题类别</div><div className="flex flex-wrap gap-2">{data.category_distribution.map((item) => <span key={item.name} className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{item.name} · {item.value}</span>)}</div></div>
      </section>
    </div>
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h2 className="font-bold text-slate-900">近期处理动态</h2><div className="mt-4 divide-y divide-slate-100">{data.recent_events.length ? data.recent_events.map((event) => <button key={event.id} onClick={() => openDetail(event.feedback_id)} className="flex w-full gap-3 py-3 text-left"><div className="mt-1 size-2 shrink-0 rounded-full bg-blue-500" /><div className="min-w-0 flex-1"><div className="truncate text-sm font-medium text-slate-800">{event.code} · {event.title}</div><div className="mt-1 text-xs text-slate-500">{event.operator_name}：{event.note}</div></div><span className="shrink-0 text-xs text-slate-400">{formatTime(event.created_at)}</span></button>) : <Empty text="暂无处理动态" />}</div></section>
  </div>;
}

function ListView({ context, refreshKey, openDetail, flash }: { context: FeedbackContext; refreshKey: number; openDetail: (id: number) => void; flash: (message: string) => void }) {
  const [items, setItems] = useState<FeedbackItem[]>([]); const [total, setTotal] = useState(0); const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Set<number>>(new Set()); const [deleting, setDeleting] = useState(false);
  const [page, setPage] = useState(1); const [pageSize, setPageSize] = useState(10);
const [filters, setFilters] = useState({ city: '', business_stage: '', problem_category: '', status: sessionStorage.getItem('feedback-status-filter') || '', feedback_type: '', source: '', start_date: '', end_date: '', keyword: '', sort: 'updated_desc' });
  const query = useMemo(() => { const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) }); Object.entries(filters).forEach(([key, value]) => value && params.set(key, value)); return params; }, [filters, page, pageSize]);
  const load = async () => { setLoading(true); try { const result = await api<{ items: FeedbackItem[]; total: number }>(`/feedback?${query}`); setItems(result.items); setTotal(result.total); } finally { setLoading(false); } };
  useEffect(() => { void load(); }, [query.toString(), refreshKey]);
  const setFilter = (key: string, value: string) => { setFilters((old) => ({ ...old, [key]: value })); setPage(1); };
  const exportRows = () => { const params = new URLSearchParams(); Object.entries(filters).forEach(([key, value]) => value && params.set(key, value)); void download(`/feedback/export?${params}`, '一线流程意见反馈.xlsx'); };
  const allCurrentSelected = items.length > 0 && items.every((item) => selected.has(item.id));
  const toggleCurrentPage = () => setSelected((current) => { const next = new Set(current); items.forEach((item) => allCurrentSelected ? next.delete(item.id) : next.add(item.id)); return next; });
  const toggleOne = (id: number) => setSelected((current) => { const next = new Set(current); next.has(id) ? next.delete(id) : next.add(id); return next; });
  const deleteSelected = async () => {
    if (!selected.size || !window.confirm(`确定删除已选的 ${selected.size} 条反馈吗？删除后不再参与统计和导出。`)) return;
    setDeleting(true);
    try {
      await api('/admin/feedback', { method: 'DELETE', body: JSON.stringify({ ids: Array.from(selected) }) });
      setSelected(new Set());
      await load();
      flash('已删除所选反馈');
    } catch (reason) { flash(errorMessage(reason)); } finally { setDeleting(false); }
  };
  return <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
    <div className="border-b border-slate-100 p-5"><div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between"><div><h2 className="font-bold text-slate-900">反馈列表</h2><p className="mt-1 text-xs text-slate-500">共 {total} 条，地市反馈量用于识别问题和改进贡献</p></div><div className="flex flex-wrap gap-2">{context.permissions.can_export && <button className="btn" onClick={exportRows}><Download className="size-4" />导出筛选结果</button>}{context.permissions.can_delete && <button className="btn border-rose-200 text-rose-600 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50" disabled={!selected.size || deleting} onClick={deleteSelected}><Trash2 className="size-4" />{deleting ? '正在删除…' : `删除已选（${selected.size}）`}</button>}</div></div>
      <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
        <div className="relative sm:col-span-2"><Search className="absolute left-3 top-3 size-4 text-slate-400" /><input className="input w-full pl-9" value={filters.keyword} onChange={(e) => setFilter('keyword', e.target.value)} placeholder="搜索编号、标题或描述" /></div>
        {context.permissions.view_all && <Select value={filters.city} onChange={(v) => setFilter('city', v)} options={context.cities} placeholder="全部地市" />}
        <Select value={filters.business_stage} onChange={(v) => setFilter('business_stage', v)} options={context.options.business_stage || []} placeholder="全部环节" />
        <Select value={filters.problem_category} onChange={(v) => setFilter('problem_category', v)} options={context.options.problem_category || []} placeholder="全部类别" />
        <Select value={filters.status} onChange={(v) => setFilter('status', v)} options={Object.keys(context.status_labels)} labels={context.status_labels} placeholder="全部状态" />
        <Select value={filters.feedback_type} onChange={(v) => setFilter('feedback_type', v)} options={['problem', 'suggestion']} labels={{ problem: '问题反馈', suggestion: '优化建议' }} placeholder="全部类型" />
        <Select value={filters.source} onChange={(v) => setFilter('source', v)} options={['web','mini_program']} labels={{ web: '网页', mini_program: '微信小程序' }} placeholder="全部来源" />
        <input className="input" type="date" value={filters.start_date} onChange={(e) => setFilter('start_date', e.target.value)} aria-label="开始日期" />
        <input className="input" type="date" value={filters.end_date} onChange={(e) => setFilter('end_date', e.target.value)} aria-label="结束日期" />
        <Select value={filters.sort} onChange={(v) => setFilter('sort', v)} options={['updated_desc', 'created_desc', 'created_asc']} labels={{ updated_desc: '最近进展优先', created_desc: '最新提交优先', created_asc: '最早提交优先' }} />
      </div>
    </div>
    <div className="overflow-x-auto"><table className="data-table min-w-[1050px]"><thead><tr>{context.permissions.can_delete && <th className="w-12"><input type="checkbox" aria-label="全选当前页" checked={allCurrentSelected} onChange={toggleCurrentPage} /></th>}<th>编号/标题</th><th>地市</th><th>业务环节</th><th>问题类别</th><th>状态</th><th>责任人</th><th>提交时间</th><th>最近进展</th></tr></thead><tbody>{loading ? <tr><td colSpan={context.permissions.can_delete ? 9 : 8} className="py-12 text-center">正在加载…</td></tr> : items.length ? items.map((item) => <tr key={item.id} onClick={() => openDetail(item.id)} className="cursor-pointer hover:bg-blue-50/40">{context.permissions.can_delete && <td onClick={(event) => event.stopPropagation()}><input type="checkbox" aria-label={`选择${item.code}`} checked={selected.has(item.id)} onChange={() => toggleOne(item.id)} /></td>}<td><div className="font-mono text-xs text-blue-600">{item.code}</div><div className="mt-1 max-w-[260px] truncate font-semibold text-slate-800">{item.title}</div><span className="mt-1 inline-flex rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">{item.source === 'mini_program' ? '微信小程序' : '网页'}</span></td><td>{item.city}{item.county ? ` · ${item.county}` : ''}</td><td>{item.business_stage}</td><td>{item.problem_category}</td><td><StatusBadge status={item.status} labels={context.status_labels} /></td><td>{item.assignee_name || '待分派'}</td><td>{formatTime(item.created_at)}</td><td><div className="max-w-[240px] truncate">{item.latest_progress || '--'}</div></td></tr>) : <tr><td colSpan={context.permissions.can_delete ? 9 : 8}><Empty text="没有符合条件的反馈" /></td></tr>}</tbody></table></div>
    <div className="flex flex-col gap-3 border-t border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between"><div className="text-xs text-slate-500">第 {page} / {Math.max(1, Math.ceil(total / pageSize))} 页</div><div className="flex items-center gap-2"><select className="input h-9" value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}>{[10,20,50,100].map((size) => <option key={size} value={size}>{size}条/页</option>)}</select><button className="btn h-9" disabled={page <= 1} onClick={() => setPage((v) => v - 1)}>上一页</button><button className="btn h-9" disabled={page * pageSize >= total} onClick={() => setPage((v) => v + 1)}>下一页</button></div></div>
  </section>;
}

function CreateView({ user, context, flash, onCreated }: { user: CurrentUser; context: FeedbackContext; flash: (message: string) => void; onCreated: (id: number) => void }) {
  const [submitting, setSubmitting] = useState(false); const [files, setFiles] = useState<File[]>([]);
  const [form, setForm] = useState({ title: '', feedback_type: 'problem', city: context.permissions.city || context.cities[0] || '', county: '', business_stage: '', problem_category: '', involved_system: '', description: '', impact_scope: 'individual', impact_description: '', reproduction_steps: '', contact_name: user.display_name, contact_phone: '' });
  const set = (key: string, value: string) => setForm((old) => ({ ...old, [key]: value }));
  const submit = async () => { if (!form.title.trim() || !form.business_stage || !form.problem_category || !form.description.trim()) { flash('请先完成标题、业务环节、问题类别和问题描述'); return; } if (files.length > 5 || files.some((file) => file.size > 10 * 1024 * 1024)) { flash('最多5个附件，单个文件不能超过10MB'); return; } setSubmitting(true); try { const data = new FormData(); data.append('data', JSON.stringify(form)); files.forEach((file) => data.append('files', file)); const result = await api<{ id: number; code: string }>('/feedback', { method: 'POST', body: data }); flash(`提交成功，编号 ${result.code}`); onCreated(result.id); } catch (reason) { flash(errorMessage(reason)); } finally { setSubmitting(false); } };
  return <div className="mx-auto max-w-4xl rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
    <div className="mb-6"><h2 className="text-lg font-bold text-slate-900">新增反馈</h2><p className="mt-1 text-sm text-slate-500">简明描述现状、问题和希望怎样改，不要求填写根因或技术方案。</p></div>
    <div className="space-y-6">
      <FormSection title="基本信息"><Field label="反馈标题" required><input className="input w-full" maxLength={100} value={form.title} onChange={(e) => set('title', e.target.value)} placeholder="例如：回单页面偶发无法提交" /></Field><Field label="反馈类型" required><Select value={form.feedback_type} onChange={(v) => set('feedback_type', v)} options={['problem','suggestion']} labels={{ problem: '问题反馈', suggestion: '优化建议' }} /></Field><Field label="所属地市" required>{context.permissions.can_select_city ? <Select value={form.city} onChange={(v) => set('city', v)} options={context.cities} /> : <div className="input flex items-center bg-slate-50 text-slate-600">{form.city || '未配置提交地市'}</div>}</Field><Field label="区县"><input className="input w-full" value={form.county} onChange={(e) => set('county', e.target.value)} placeholder="选填，不作为账号权限边界" /></Field><Field label="业务环节" required><Select value={form.business_stage} onChange={(v) => set('business_stage', v)} options={context.options.business_stage || []} placeholder="请选择" /></Field><Field label="问题类别" required><Select value={form.problem_category} onChange={(v) => set('problem_category', v)} options={context.options.problem_category || []} placeholder="请选择" /></Field><Field label="涉及系统或终端"><Select value={form.involved_system} onChange={(v) => set('involved_system', v)} options={context.options.involved_system || []} placeholder="请选择" /></Field></FormSection>
      <FormSection title="问题或建议"><Field label="问题或建议描述" required wide><textarea className="min-h-32 w-full rounded-lg border border-slate-200 p-3 text-sm outline-none focus:border-blue-500 focus:ring-4 focus:ring-blue-100" value={form.description} onChange={(e) => set('description', e.target.value)} placeholder="请说明目前怎样、存在什么问题、希望怎样改。请勿填写客户姓名、完整电话或宽带账号。" /></Field><Field label="影响范围" required><Select value={form.impact_scope} onChange={(v) => set('impact_scope', v)} options={Object.keys(IMPACT_LABELS)} labels={IMPACT_LABELS} /></Field><Field label="影响说明" wide><textarea className="min-h-24 w-full rounded-lg border border-slate-200 p-3 text-sm" value={form.impact_description} onChange={(e) => set('impact_description', e.target.value)} placeholder="例如：增加重复操作、阻碍生产或影响客户服务" /></Field><Field label="复现步骤与示例" wide><textarea className="min-h-24 w-full rounded-lg border border-slate-200 p-3 text-sm" value={form.reproduction_steps} onChange={(e) => set('reproduction_steps', e.target.value)} placeholder="问题类反馈建议填写，优化建议可不填" /></Field></FormSection>
      <FormSection title="附件与联系方式"><Field label="附件" wide><label className="flex cursor-pointer flex-col items-center rounded-xl border-2 border-dashed border-slate-200 p-6 text-center hover:border-blue-300 hover:bg-blue-50/30"><UploadCloud className="mb-2 size-7 text-blue-600" /><span className="text-sm font-semibold text-slate-700">点击选择截图或必要文档</span><span className="mt-1 text-xs text-slate-400">JPG、PNG、PDF、Word、Excel；最多5个，单个不超过10MB</span><input type="file" multiple className="hidden" accept=".jpg,.jpeg,.png,.pdf,.doc,.docx,.xls,.xlsx" onChange={(e) => setFiles(Array.from(e.target.files || []))} /></label>{files.length > 0 && <div className="mt-2 flex flex-wrap gap-2">{files.map((file) => <span key={file.name} className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{file.name}</span>)}</div>}<div className="mt-3 rounded-lg bg-amber-50 p-3 text-xs leading-5 text-amber-800">请勿上传包含客户姓名、完整电话号码、宽带账号、身份证号等敏感信息的未脱敏材料。</div></Field><Field label="联系人" required><input className="input w-full" value={form.contact_name} onChange={(e) => set('contact_name', e.target.value)} /></Field><Field label="业务联系方式"><input className="input w-full" value={form.contact_phone} onChange={(e) => set('contact_phone', e.target.value)} placeholder="选填" /></Field></FormSection>
    </div><div className="mt-7 flex justify-end"><button disabled={submitting} onClick={submit} className="btn min-w-32 border-blue-600 bg-blue-600 text-white hover:bg-blue-700">{submitting ? '正在提交…' : '提交反馈'}</button></div>
  </div>;
}

function DetailView({ detail, context, flash, back, reload }: { detail: FeedbackDetail; context: FeedbackContext; flash: (message: string) => void; back: () => void; reload: () => Promise<void> }) {
  const { item } = detail; const [note, setNote] = useState(''); const [nextAction, setNextAction] = useState(''); const [actionName, setActionName] = useState(''); const [assignee, setAssignee] = useState(String(item.assignee_id || context.handlers[0]?.id || '')); const [adoptionStatus, setAdoptionStatus] = useState(item.feedback_type === 'suggestion' ? 'pending' : 'not_applicable'); const [followUp, setFollowUp] = useState(''); const [targetId, setTargetId] = useState(''); const [commonIssueId, setCommonIssueId] = useState(''); const [files, setFiles] = useState<File[]>([]); const [busy, setBusy] = useState(false);
  const runAction = async () => { if (!actionName) return; setBusy(true); try { await api(`/feedback/${item.id}/actions`, { method: 'POST', body: JSON.stringify({ action: actionName, note, next_action: nextAction, assignee_id: assignee ? Number(assignee) : null, follow_up_at: followUp || null, target_id: targetId ? Number(targetId) : null, common_issue_id: commonIssueId ? Number(commonIssueId) : null, adoption_status: adoptionStatus }) }); flash('处理状态已更新'); setNote(''); setNextAction(''); setActionName(''); await reload(); } catch (reason) { flash(errorMessage(reason)); } finally { setBusy(false); } };
  const supplement = async () => { if (!note.trim() && !files.length) { flash('请填写补充说明或选择附件'); return; } setBusy(true); try { const data = new FormData(); data.append('note', note); files.forEach((file) => data.append('files', file)); await api(`/feedback/${item.id}/supplements`, { method: 'POST', body: data }); flash('补充材料已提交'); setNote(''); setFiles([]); await reload(); } catch (reason) { flash(errorMessage(reason)); } finally { setBusy(false); } };
  const adminActions = actionOptions(item.status);
  return <div className={`space-y-5 ${detail.permissions.can_write_item ? '' : 'feedback-readonly'}`}>
    <button onClick={back} className="flex items-center gap-2 text-sm font-semibold text-slate-500 hover:text-slate-900"><ArrowLeft className="size-4" />返回反馈列表</button>
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7"><div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between"><div><div className="font-mono text-xs font-semibold text-blue-600">{item.code}</div><h2 className="mt-2 text-xl font-bold text-slate-950">{item.title}</h2><div className="mt-3 flex flex-wrap gap-2"><StatusBadge status={item.status} labels={context.status_labels} /><span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">{item.feedback_type === 'problem' ? '问题反馈' : '优化建议'}</span><span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">{item.city}{item.county ? ` · ${item.county}` : ''}</span></div></div><div className="rounded-xl bg-blue-50 p-4 md:min-w-72"><div className="text-xs text-blue-600">当前处理责任人</div><div className="mt-1 font-bold text-slate-900">{item.assignee_name || '待省级研判分派'}</div><div className="mt-3 text-xs text-blue-600">下一步</div><div className="mt-1 text-sm text-slate-700">{item.next_action || nextStep(item.status)}</div></div></div></section>
    <div className="grid gap-5 xl:grid-cols-[1.2fr_.8fr]"><div className="space-y-5"><section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h3 className="font-bold text-slate-900">反馈信息</h3><div className="mt-4 grid gap-4 text-sm sm:grid-cols-2"><Info label="业务环节" value={item.business_stage} /><Info label="问题类别" value={item.problem_category} /><Info label="涉及系统或终端" value={item.involved_system || '--'} /><Info label="影响范围" value={IMPACT_LABELS[item.impact_scope] || item.impact_scope} /><Info label="提交人" value={item.creator_name || '--'} /><Info label="提交时间" value={formatTime(item.created_at)} /></div><div className="mt-5 border-t border-slate-100 pt-5"><Info label="问题或建议描述" value={item.description} block />{item.impact_description && <Info label="影响说明" value={item.impact_description} block />}{item.reproduction_steps && <Info label="复现步骤与示例" value={item.reproduction_steps} block />}</div>{item.duplicate_code && <div className="mt-4 rounded-xl bg-cyan-50 p-3 text-sm text-cyan-800">已关联主反馈：{item.duplicate_code} · {item.duplicate_title}</div>}{item.common_issue_code && <div className="mt-4 rounded-xl bg-violet-50 p-3 text-sm text-violet-800">共性问题：{item.common_issue_code} · {item.common_issue_title}</div>}</section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h3 className="font-bold text-slate-900">附件</h3><div className="mt-4 space-y-2">{detail.attachments.length ? detail.attachments.map((file) => <button key={file.id} onClick={() => download(`/feedback/attachments/${file.id}/download`, file.original_filename)} className="flex w-full items-center gap-3 rounded-xl border border-slate-200 p-3 text-left hover:bg-slate-50"><FileText className="size-5 text-blue-600" /><div className="min-w-0 flex-1"><div className="truncate text-sm font-medium text-slate-800">{file.original_filename}</div><div className="text-xs text-slate-400">{file.uploader_name} · {(file.size_bytes / 1024).toFixed(1)}KB</div></div><Download className="size-4 text-slate-400" /></button>) : <Empty text="暂无附件" />}</div></section>
      </div><section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h3 className="font-bold text-slate-900">全过程时间轴</h3><div className="mt-5 space-y-0">{detail.events.map((event, index) => <div key={event.id} className="relative flex gap-3 pb-6"><div className="relative z-10 mt-1.5 size-3 shrink-0 rounded-full bg-blue-600 ring-4 ring-blue-100" />{index < detail.events.length - 1 && <div className="absolute left-[5px] top-4 h-full w-px bg-slate-200" />}<div className="min-w-0"><div className="text-sm font-semibold text-slate-800">{event.operator_name}</div><div className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-600">{event.note}</div>{event.next_action && <div className="mt-2 rounded-lg bg-blue-50 px-3 py-2 text-xs text-blue-700">下一步：{event.next_action}</div>}<div className="mt-1 text-xs text-slate-400">{formatTime(event.created_at)}</div></div></div>)}</div></section></div>
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h3 className="font-bold text-slate-900">补充材料与处理</h3><div className="mt-4 grid gap-4 lg:grid-cols-[1fr_320px]"><div><textarea className="min-h-28 w-full rounded-xl border border-slate-200 p-3 text-sm" value={note} onChange={(e) => setNote(e.target.value)} placeholder="填写补充说明、处理进展、处理结果或验证意见" /><div className="mt-2 flex flex-wrap gap-2"><label className="btn cursor-pointer"><Paperclip className="size-4" />选择附件<input type="file" className="hidden" multiple accept=".jpg,.jpeg,.png,.pdf,.doc,.docx,.xls,.xlsx" onChange={(e) => setFiles(Array.from(e.target.files || []))} /></label><button className="btn" disabled={busy} onClick={supplement}>提交补充材料</button></div>{files.length > 0 && <div className="mt-2 text-xs text-slate-500">已选择：{files.map((f) => f.name).join('、')}</div>}</div><div className="space-y-2">{context.permissions.can_manage && adminActions.length > 0 && <><Select value={actionName} onChange={setActionName} options={adminActions.map((a) => a.value)} labels={Object.fromEntries(adminActions.map((a) => [a.value, a.label]))} placeholder="选择处理动作" />{actionName === 'triage' && <><Select value={assignee} onChange={setAssignee} options={context.handlers.map((h) => String(h.id))} labels={Object.fromEntries(context.handlers.map((h) => [String(h.id), h.display_name]))} placeholder="选择责任人" />{item.feedback_type === 'suggestion' && <Select value={adoptionStatus} onChange={setAdoptionStatus} options={['pending','adopted']} labels={{ pending: '采纳结论待定', adopted: '已采纳并进入实施' }} />}</>}{actionName === 'defer' && <input type="datetime-local" className="input w-full" value={followUp} onChange={(e) => setFollowUp(e.target.value)} />}{actionName === 'link_duplicate' && <Select value={targetId} onChange={setTargetId} options={detail.duplicate_candidates.map((row) => String(row.id))} labels={Object.fromEntries(detail.duplicate_candidates.map((row) => [String(row.id), `${row.code} · ${row.title}`]))} placeholder="选择主反馈" />}{actionName === 'link_common' && <Select value={commonIssueId} onChange={setCommonIssueId} options={detail.common_issues.map((row) => String(row.id))} labels={Object.fromEntries(detail.common_issues.map((row) => [String(row.id), `${row.code} · ${row.title}`]))} placeholder="选择共性问题" />}<input className="input w-full" value={nextAction} onChange={(e) => setNextAction(e.target.value)} placeholder="下一步动作（选填）" /><button className="btn w-full border-blue-600 bg-blue-600 text-white hover:bg-blue-700" disabled={!actionName || busy} onClick={runAction}>确认处理</button></>}{!context.permissions.can_manage && context.permissions.can_validate && item.status === 'pending_validation' && <><button onClick={() => setActionName('validate_pass')} className={`btn w-full ${actionName === 'validate_pass' ? 'border-emerald-600 bg-emerald-600 text-white' : ''}`}><CheckCircle2 className="size-4" />验证通过</button><button onClick={() => setActionName('validate_fail')} className={`btn w-full ${actionName === 'validate_fail' ? 'border-rose-600 bg-rose-600 text-white' : ''}`}><AlertCircle className="size-4" />验证不通过</button><button className="btn w-full border-blue-600 bg-blue-600 text-white" disabled={!actionName || busy} onClick={runAction}>提交验证结果</button></>}</div></div></section>
  </div>;
}

function ConfigView({ context, flash, reload }: { context: FeedbackContext; flash: (message: string) => void; reload: () => Promise<void> }) {
  const [data, setData] = useState<any>(null); const [editing, setEditing] = useState<Record<string,string>>({});
  useEffect(() => { api('/admin/feedback/config').then(setData).catch((reason) => flash(errorMessage(reason))); }, []);
  if (!data) return <div className="grid min-h-[260px] place-items-center"><RefreshCw className="size-5 animate-spin text-blue-600" /></div>;
  const saveOptions = async () => { try { await api('/admin/feedback/options', { method: 'PUT', body: JSON.stringify({ business_stage: editing.business_stage?.split('\n').filter(Boolean) || data.options.business_stage, problem_category: editing.problem_category?.split('\n').filter(Boolean) || data.options.problem_category, involved_system: editing.involved_system?.split('\n').filter(Boolean) || data.options.involved_system }) }); flash('基础选项已保存'); await reload(); } catch (reason) { flash(errorMessage(reason)); } };
  return <div className="space-y-5"><section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h2 className="font-bold text-slate-900">基础选项配置</h2><p className="mt-1 text-xs text-slate-500">每行一个选项；已有历史记录不受后续配置调整影响。</p><div className="mt-5 grid gap-4 lg:grid-cols-3">{[['business_stage','业务环节'],['problem_category','问题类别'],['involved_system','涉及系统或终端']].map(([key,label]) => <Field key={key} label={label}><textarea className="min-h-48 w-full rounded-xl border border-slate-200 p-3 text-sm" value={editing[key] ?? (data.options[key] || []).join('\n')} onChange={(e) => setEditing((old) => ({ ...old, [key]: e.target.value }))} /></Field>)}</div><div className="mt-4 flex justify-end"><button className="btn border-blue-600 bg-blue-600 text-white" onClick={saveOptions}>保存选项</button></div></section><section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><h2 className="font-bold text-slate-900">反馈授权及微信绑定</h2><p className="mt-1 text-xs text-slate-500">地市填报员使用账号绑定地市；其他角色需启用反馈提交并配置地市后才能绑定小程序。</p><div className="mt-4 divide-y divide-slate-100">{data.users.map((u: any) => <PermissionRow key={u.id} user={u} cities={data.cities} flash={flash} reload={reload} />)}{!data.users.length && <Empty text="当前没有需要单独授权的普通账号" />}</div></section></div>;
}

function PermissionRow({ user, cities, flash, reload }: { user: any; cities: string[]; flash: (message: string) => void; reload: () => Promise<void> }) {
  const [city, setCity] = useState(user.city || user.permission_city || ''); const [enabled, setEnabled] = useState(Boolean(user.can_submit));
  const [canView, setCanView] = useState(Boolean(user.can_view));
  const [canValidate, setCanValidate] = useState(Boolean(user.can_validate));
  const [canExport, setCanExport] = useState(Boolean(user.can_export));
  const [bound, setBound] = useState(Boolean(user.mini_bound));
  const save = async () => { if (!city) { flash('请选择地市'); return; } try { await api('/admin/feedback/permissions', { method: 'PUT', body: JSON.stringify({ user_id: user.id, city, can_submit: enabled, can_view: canView, can_validate: canValidate, can_export: canExport }) }); flash('账号权限已更新'); } catch (reason) { flash(errorMessage(reason)); } };
  const unbind = async () => { if (!window.confirm(`确认解除 ${user.display_name} 的微信绑定并退出小程序？`)) return; try { await api(`/admin/feedback/mini-bindings/${user.id}`, { method: 'DELETE' }); setBound(false); flash('已解除微信绑定'); await reload(); } catch (reason) { flash(errorMessage(reason)); } };
  return <div className="flex flex-col gap-3 py-4"><div className="flex flex-wrap items-center justify-between gap-3"><div className="min-w-0 flex-1"><div className="font-semibold text-slate-800">{user.display_name} <span className="font-normal text-slate-400">@{user.username}</span></div><div className="text-xs text-slate-500">{user.department_name}</div></div><span className="whitespace-nowrap text-xs text-slate-500">{bound ? '微信已绑定' : '微信未绑定'}</span>{bound && <button className="btn border-rose-200 text-rose-600" onClick={unbind}>解除绑定</button>}</div>{user.role === 'city_uploader' ? <span className="text-sm text-slate-600">绑定地市：{user.city || '未绑定地市'}（默认开通小程序）</span> : <div className="flex flex-wrap items-center gap-3"><div className="w-40"><Select value={city} onChange={setCity} options={cities} placeholder="请选择地市" /></div><label className="flex items-center gap-2 text-sm text-slate-600"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />启用小程序反馈提交</label>{user.role === 'viewer' && <><label className="flex items-center gap-1 text-xs text-slate-600"><input type="checkbox" checked={canView} onChange={(e) => setCanView(e.target.checked)} />原反馈查看授权</label><label className="flex items-center gap-1 text-xs text-slate-600"><input type="checkbox" checked={canValidate} onChange={(e) => setCanValidate(e.target.checked)} />网页验证</label><label className="flex items-center gap-1 text-xs text-slate-600"><input type="checkbox" checked={canExport} onChange={(e) => setCanExport(e.target.checked)} />网页导出</label></>}<button className="btn" onClick={save}>保存</button></div>}</div>;
}

function actionOptions(status: string) {
  const map: Record<string, Array<{ value: string; label: string }>> = {
    pending_triage: [{ value: 'triage', label: '受理并分派' }, { value: 'defer', label: '暂缓处理' }, { value: 'not_adopt', label: '暂不采纳' }, { value: 'link_duplicate', label: '关联重复反馈' }, { value: 'create_common', label: '新建共性问题' }, { value: 'link_common', label: '关联已有共性问题' }],
    processing: [{ value: 'progress', label: '更新处理进展' }, { value: 'complete', label: '提交处理结果' }, { value: 'defer', label: '暂缓处理' }, { value: 'not_adopt', label: '暂不采纳' }, { value: 'link_duplicate', label: '关联重复反馈' }, { value: 'create_common', label: '新建共性问题' }, { value: 'link_common', label: '关联已有共性问题' }],
    deferred: [{ value: 'progress', label: '更新跟踪进展' }, { value: 'resume', label: '恢复处理' }],
    closed: [{ value: 'reopen', label: '重新打开' }],
    not_adopted: [{ value: 'reopen', label: '重新打开' }],
  };
  return map[status] || [];
}

function nextStep(status: string) { return ({ pending_triage: '等待省级完成分类研判并指定责任人', processing: '责任人更新处理进展并提交处理结果', pending_validation: '等待所属地市验证处理效果', closed: '流程已完成闭环', deferred: '按跟踪计划继续关注', not_adopted: '已记录暂不采纳原因', duplicate_linked: '跟踪关联主问题的处理进展' } as Record<string,string>)[status] || '--'; }
function Metric({ label, value }: { label: string; value: number }) { return <div className="rounded-xl bg-slate-50 p-4"><div className="text-xl font-bold text-slate-900">{value}</div><div className="mt-1 text-xs text-slate-500">{label}</div></div>; }
function Select({ value, onChange, options, labels = {}, placeholder }: { value: string; onChange: (value: string) => void; options: string[]; labels?: Record<string,string>; placeholder?: string }) { return <select className="input w-full" value={value} onChange={(e) => onChange(e.target.value)}>{placeholder !== undefined && <option value="">{placeholder}</option>}{options.map((option) => <option key={option} value={option}>{labels[option] || option}</option>)}</select>; }
function Field({ label, required, wide, children }: { label: string; required?: boolean; wide?: boolean; children: React.ReactNode }) { return <label className={wide ? 'block sm:col-span-2' : 'block'}><span className="mb-2 block text-sm font-semibold text-slate-700">{label}{required && <span className="ml-1 text-rose-500">*</span>}</span>{children}</label>; }
function FormSection({ title, children }: { title: string; children: React.ReactNode }) { return <section><div className="mb-4 flex items-center gap-2"><div className="h-4 w-1 rounded-full bg-blue-600" /><h3 className="font-bold text-slate-900">{title}</h3></div><div className="grid gap-4 sm:grid-cols-2">{children}</div></section>; }
function Info({ label, value, block }: { label: string; value: string; block?: boolean }) { return <div className={block ? 'mb-4' : ''}><div className="text-xs text-slate-400">{label}</div><div className={`mt-1 text-sm leading-6 text-slate-700 ${block ? 'whitespace-pre-wrap' : ''}`}>{value}</div></div>; }
function Empty({ text }: { text: string }) { return <div className="py-10 text-center text-sm text-slate-400">{text}</div>; }
