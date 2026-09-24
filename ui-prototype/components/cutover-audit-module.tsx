"use client";

import { useState } from "react";
import { AlertCircle, ArrowLeft, Check, CheckCircle2, Database, Download, Eye, FileDown, FilePlus2, FileText, History, LockKeyhole, RefreshCw, Settings2, ShieldCheck, Sparkles, Upload, UploadCloud, Users, X } from "lucide-react";
import { exportAuditReport } from "../lib/cutover/export-report";
import { runAudit } from "../lib/cutover/audit";
import { parseStaffFile } from "../lib/cutover/staff";
import { loadHistory, loadModel, loadStaff, saveHistory, saveModel, saveStaff } from "../lib/cutover/storage";
import type { AuditItem, AuditResult, FileGroup, ModelSettings, StaffMember } from "../lib/cutover/types";
import type { CurrentUser } from "../lib/api";
import "./cutover-audit-module.css";

type Page = "new" | "people" | "history" | "settings";

export default function CutoverAuditModule({ user }: { user: CurrentUser }) {
  const [page, setPage] = useState<Page>("new");
  const [files, setFiles] = useState<Record<FileGroup, File[]>>({ plan: [], review: [], forms: [] });
  const [staff, setStaff] = useState<StaffMember[]>(() => loadStaff());
  const [history, setHistory] = useState<AuditResult[]>(() => loadHistory());
  const [model, setModel] = useState<ModelSettings>(() => loadModel());
  const [result, setResult] = useState<AuditResult | null>(null);
  const [selectedItem, setSelectedItem] = useState<AuditItem | null>(null);
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState("");

  const names: Record<Page, string> = { new: "新建稽核", people: "自有人员库", history: "稽核记录", settings: "系统设置" };
  const startAudit = async () => {
    setRunning(true); setNotice("");
    try {
      const next = await runAudit({ plan: files.plan[0], review: files.review[0], forms: files.forms, staff, model });
      const nextHistory = [next, ...history];
      setHistory(nextHistory); saveHistory(nextHistory); setResult(next); setSelectedItem(next.items.find((item) => item.status === "fail") || next.items[0]);
    } catch (error) { setNotice(error instanceof Error ? error.message : "稽核过程中出现错误"); }
    finally { setRunning(false); }
  };

  const openResult = (record: AuditResult) => { setResult(record); setSelectedItem(record.items.find((item) => item.status === "fail") || record.items[0]); setPage("new"); };
  return (
    <main className="cutover-module app-frame">
      <Sidebar page={page} onChange={(next) => { setPage(next); setResult(null); }} user={user} />
      <section className="workspace">
        <header className="topbar"><strong>{result ? "稽核结果" : names[page]}</strong><span><i />平台服务运行正常</span></header>
        <div className="page-content">
          {page === "new" && (result ? <ResultPage result={result} selected={selectedItem} onSelect={setSelectedItem} onBack={() => setResult(null)} /> : <NewAudit files={files} staff={staff} model={model} running={running} notice={notice} onFiles={setFiles} onStart={startAudit} />)}
          {page === "people" && <PeoplePage staff={staff} onReplace={(rows) => { setStaff(rows); saveStaff(rows); setNotice(`人员库已整体替换，共 ${rows.length} 人`); }} notice={notice} setNotice={setNotice} />}
          {page === "history" && <HistoryPage records={history} onOpen={openResult} />}
          {page === "settings" && <SettingsPage value={model} onSave={(value) => { setModel(value); saveModel(value); setNotice("模型设置已保存在本机"); }} notice={notice} />}
        </div>
      </section>
    </main>
  );
}

function Sidebar({ page, onChange, user }: { page: Page; onChange: (page: Page) => void; user: CurrentUser }) {
  const links: Array<[Page, string, React.ReactNode]> = [["new", "新建稽核", <FilePlus2 key="new" size={18} />], ["people", "自有人员库", <Users key="people" size={18} />], ["history", "稽核记录", <History key="history" size={18} />], ["settings", "系统设置", <Settings2 key="settings" size={18} />]];
  return <aside className="sidebar"><div className="sidebar-brand"><span className="sidebar-mark"><ShieldCheck size={20} /></span><span><strong>智能割接稽核</strong><small>审核工作台</small></span></div><nav>{links.map(([key, label, icon]) => <button key={key} className={page === key ? "active" : ""} onClick={() => onChange(key)}>{icon}{label}</button>)}</nav><div className="sidebar-footer">当前账号<strong>{user.display_name} · {user.department_name}</strong></div></aside>;
}

function NewAudit({ files, staff, model, running, notice, onFiles, onStart }: { files: Record<FileGroup, File[]>; staff: StaffMember[]; model: ModelSettings; running: boolean; notice: string; onFiles: React.Dispatch<React.SetStateAction<Record<FileGroup, File[]>>>; onStart: () => void }) {
  const setGroup = (group: FileGroup, selected: File[]) => onFiles((current) => ({ ...current, [group]: selected }));
  return <><div className="page-heading"><div><h1>上传割接工单附件</h1><p>分别上传三类 Word 文件，系统将自动识别批次并执行规范性稽核。</p></div><span className="security-badge"><LockKeyhole size={16} />原文件仅在本机处理</span></div><div className="steps"><span className="current"><b>1</b>上传附件</span><span><b>2</b>智能解析与稽核</span><span><b>3</b>查看并导出报告</span></div><div className="upload-grid"><UploadZone title="割接方案" group="plan" files={files.plan} multiple={false} onChange={setGroup} /><UploadZone title="会审材料" group="review" files={files.review} multiple={false} onChange={setGroup} /><UploadZone title="集团三张表" group="forms" files={files.forms} multiple onChange={setGroup} /></div>{notice && <div className="inline-error info" role="status">{notice}</div>}<div className="audit-actionbar"><div><span><CheckCircle2 size={16} />本地脱敏</span><span><CheckCircle2 size={16} />人员库 {staff.length ? `已加载 ${staff.length} 人` : "尚未导入"}</span><span className={!model.apiKey ? "warning" : ""}><CheckCircle2 size={16} />大模型接口{model.apiKey ? "已配置" : "未配置"}</span></div><button className="primary-button" onClick={onStart} disabled={running}>{running ? <><RefreshCw className="spin" size={18} />正在解析与稽核</> : <><Sparkles size={18} />开始智能稽核</>}</button></div></>;
}

function UploadZone({ title, group, files, multiple, onChange }: { title: string; group: FileGroup; files: File[]; multiple: boolean; onChange: (group: FileGroup, files: File[]) => void }) {
  const accept = (list: FileList | null) => { if (!list) return; const selected = Array.from(list).filter((file) => /\.docx?$/i.test(file.name)); onChange(group, multiple ? selected : selected.slice(0, 1)); };
  return <section className="upload-card"><div className="upload-title"><h3>{title} <em>*</em></h3><span>{files.length} 份</span></div><label className={`dropzone ${files.length ? "has-files" : ""}`} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); accept(event.dataTransfer.files); }}><input type="file" accept=".doc,.docx" multiple={multiple} onChange={(event) => accept(event.target.files)} />{files.length ? <><FileText size={28} /><strong>{multiple ? `已添加 ${files.length} 个批次文件` : files[0].name}</strong>{multiple && <small>{files.slice(0, 3).map((file) => file.name).join("、")}{files.length > 3 ? "…" : ""}</small>}<small>点击或拖入新文件{multiple ? "重新选择" : "替换"}</small></> : <><UploadCloud size={30} /><strong>点击选择或拖入文件</strong><small>支持 .doc、.docx</small></>}</label><p>{multiple ? "支持多选、批量拖入，数量不限" : "仅允许上传一份文件"}</p></section>;
}

function ResultPage({ result, selected, onSelect, onBack }: { result: AuditResult; selected: AuditItem | null; onSelect: (item: AuditItem) => void; onBack: () => void }) {
  const failed = result.items.filter((item) => item.status === "fail"); const passed = result.items.length - failed.length;
  const categories = ["附件完整性", "方案完整性", "时间一致性", "人员一致性"] as const;
  return <><div className="page-heading"><div><h1>稽核结果</h1><p>{result.title} · {new Date(result.createdAt).toLocaleString("zh-CN")}</p></div><div className="page-tools"><button className="secondary-button" onClick={onBack}><ArrowLeft size={17} />返回上传</button><button className="primary-button" onClick={() => exportAuditReport(result)}><FileDown size={17} />导出 Word 报告</button></div></div><div className="result-summary"><div className="summary-main"><span className={`status-icon ${result.status}`} >{result.status === "pass" ? <Check /> : <X />}</span><div><small>最终结论</small><h2 className={result.status}>{result.status === "pass" ? "合格" : "不合格"}</h2><p>{result.status === "pass" ? "全部稽核项通过" : `存在 ${failed.length} 项不合格，任一项不合格即否决`}</p></div></div><Metric label="稽核项" value={`${result.items.length} 项`} /><Metric label="通过" value={`${passed} 项`} tone="pass" /><Metric label="不合格" value={`${failed.length} 项`} tone="fail" /></div><div className="result-layout"><aside className="rule-list"><h3>稽核分类</h3>{categories.map((category) => { const categoryItems = result.items.filter((item) => item.category === category); const hasFail = categoryItems.some((item) => item.status === "fail"); return <div key={category}><div className="category-title"><span>{category}</span><StatusDot status={hasFail ? "fail" : "pass"} /></div>{categoryItems.map((item) => <button key={item.id} className={selected?.id === item.id ? "active" : ""} onClick={() => onSelect(item)}><span>{item.title}</span><StatusDot status={item.status} /></button>)}</div>; })}</aside>{selected && <section className="evidence-panel"><div className="evidence-head"><h3>{selected.title}</h3><StatusTag status={selected.status} /></div><div className="evidence-body"><div className={`decision-callout ${selected.status}`} >{selected.status === "pass" ? <CheckCircle2 size={20} /> : <AlertCircle size={20} />}<div><strong>判定：{selected.status === "pass" ? "合格" : "不合格"}</strong><p>{selected.rule}</p></div></div><dl><dt>规则编号</dt><dd>{selected.id}</dd><dt>所在附件</dt><dd>{selected.source}</dd><dt>所在位置</dt><dd>{selected.location}</dd><dt>整改建议</dt><dd>{selected.suggestion}</dd></dl><div className="evidence-quote"><strong>原文证据 / 判定说明</strong><p>{selected.evidence}</p></div></div></section>}</div></>;
}

function Metric({ label, value, tone }: { label: string; value: string; tone?: string }) { return <div className="metric"><span>{label}</span><strong className={tone}>{value}</strong></div>; }
function StatusDot({ status }: { status: "pass" | "fail" }) { return <span className={`status-dot ${status}`}>{status === "pass" ? <Check size={13} /> : <X size={13} />}</span>; }
function StatusTag({ status }: { status: "pass" | "fail" }) { return <span className={`status-tag ${status}`}>{status === "pass" ? "合格" : "不合格"}</span>; }

function PeoplePage({ staff, onReplace, notice, setNotice }: { staff: StaffMember[]; onReplace: (rows: StaffMember[]) => void; notice: string; setNotice: (value: string) => void }) {
  const units = new Set(staff.map((row) => row.unit)).size;
  const upload = async (file?: File) => { if (!file) return; try { onReplace(await parseStaffFile(file)); } catch (error) { setNotice(error instanceof Error ? error.message : "人员表解析失败"); } };
  return <><div className="page-heading"><div><h1>自有人员库</h1><p>上传 Excel 或 CSV 后整体替换现有人员数据，以姓名和联系方式联合匹配。</p></div><label className="primary-button file-button"><Upload size={17} />上传并替换人员库<input type="file" accept=".xlsx,.xls,.csv" onChange={(event) => upload(event.target.files?.[0])} /></label></div>{notice && <div className="notice-bar" role="status">{notice}</div>}<div className="people-summary"><div className="summary-main"><span className="status-icon pass"><Database /></span><div><small>当前人员库</small><h2>{staff.length ? "本机自有人员名册" : "尚未导入人员表"}</h2><p>新文件上传成功后将整体替换旧数据</p></div></div><Metric label="人员总数" value={String(staff.length)} /><Metric label="所属单位" value={String(units)} /></div><div className="data-table"><table><thead><tr><th>员工编号</th><th>姓名</th><th>联系方式</th><th>所属单位</th></tr></thead><tbody>{staff.slice(0, 100).map((row) => <tr key={row.employeeId}><td>{row.employeeId}</td><td>{row.name}</td><td>{maskPhone(row.phone)}</td><td>{row.unit}</td></tr>)}{!staff.length && <tr><td colSpan={4} className="empty-cell">请上传包含员工编号、姓名、联系方式、所属单位的 Excel 或 CSV 文件</td></tr>}</tbody></table></div></>;
}

function HistoryPage({ records, onOpen }: { records: AuditResult[]; onOpen: (result: AuditResult) => void }) { return <><div className="page-heading"><div><h1>稽核记录</h1><p>仅保存稽核结果和证据摘要，不保存上传的原始附件。</p></div></div><div className="data-table"><table><thead><tr><th>稽核时间</th><th>工单名称</th><th>批次数</th><th>结论</th><th>问题数</th><th>操作</th></tr></thead><tbody>{records.map((record) => <tr key={record.id}><td>{new Date(record.createdAt).toLocaleString("zh-CN")}</td><td>{record.title}</td><td>{record.batchCount}</td><td><StatusTag status={record.status} /></td><td>{record.items.filter((item) => item.status === "fail").length}</td><td><div className="table-actions"><button onClick={() => onOpen(record)}><Eye size={15} />查看</button><button onClick={() => exportAuditReport(record)}><Download size={15} />导出</button></div></td></tr>)}{!records.length && <tr><td colSpan={6} className="empty-cell">暂无稽核记录</td></tr>}</tbody></table></div></>;
}

function SettingsPage({ value, onSave, notice }: { value: ModelSettings; onSave: (value: ModelSettings) => void; notice: string }) {
  const [form, setForm] = useState(value); const [testState, setTestState] = useState("");
  const test = async () => { if (!form.baseUrl || !form.model || !form.apiKey) { setTestState("请先填写 API 地址、模型名称和密钥"); return; } setTestState("正在测试连接…"); try { const url = `${form.baseUrl.replace(/\/$/, "")}/models`; const response = await fetch(url, { headers: { Authorization: `Bearer ${form.apiKey}` } }); setTestState(response.ok ? "连接成功" : `连接失败（HTTP ${response.status}）`); } catch { setTestState("连接失败，请检查地址、网络或跨域设置"); } };
  return <><div className="page-heading"><div><h1>系统设置</h1><p>配置兼容接口的大模型服务，密钥仅保存在本机。</p></div></div><form className="settings-form" onSubmit={(event) => { event.preventDefault(); onSave(form); }}><label>接口类型<select value={form.provider} onChange={(event) => setForm({ ...form, provider: event.target.value })}><option>OpenAI 兼容接口</option><option>OpenAI</option><option>通义千问</option><option>DeepSeek</option></select></label><label>API 地址<input value={form.baseUrl} onChange={(event) => setForm({ ...form, baseUrl: event.target.value })} placeholder="https://api.example.com/v1" /></label><label>模型名称<input value={form.model} onChange={(event) => setForm({ ...form, model: event.target.value })} placeholder="请输入模型名称" /></label><label>API 密钥<input type="password" value={form.apiKey} onChange={(event) => setForm({ ...form, apiKey: event.target.value })} placeholder="请输入 API Key" /></label><div className="privacy-callout"><ShieldCheck size={19} /><span>安全模式默认开启：原文件不上传，姓名、手机号、员工编号、单位和站点等敏感信息在本地脱敏，仅发送必要的语义判断片段。</span></div>{(testState || notice) && <div className="notice-bar">{testState || notice}</div>}<div className="form-actions"><button className="secondary-button" type="button" onClick={test}>测试连接</button><button className="primary-button" type="submit">保存设置</button></div></form></>;
}

function maskPhone(phone: string) { const value = phone.replace(/\s/g, ""); return value.length >= 7 ? `${value.slice(0, 3)}****${value.slice(-4)}` : value; }
