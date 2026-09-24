import mammoth from "mammoth";
import JSZip from "jszip";
import type { AuditItem, AuditResult, ModelSettings, ParsedDocument, StaffMember } from "./types";
import { api, ApiError } from "../api";

const PLAN_SECTIONS = ["割接依据", "割接影响", "割接人员", "割接准备", "割接步骤", "测试验证", "应急方案"];
const REVIEW_SECTIONS = ["参会时间地点人员", "割接依据及内容", "割接操作及保障人员", "操作前准备及步骤", "高危指令", "割接影响", "测试方案", "回退措施", "会议人员签字"];
const ROLE_PATTERNS: Array<[string, RegExp]> = [
  ["小组组长", /(?:割接)?小组组长[：:\s]+([^\n\t]{2,12})[\s,，]*(1\d{10})?/],
  ["随工人员", /(?:割接)?随工人员[：:\s]+([^\n\t]{2,12})[\s,，]*(1\d{10})?/],
  ["保障人员", /(?:自有)?(?:割接)?保障人员[：:\s]+([^\n\t]{2,12})[\s,，]*(1\d{10})?/],
  ["操作人员", /(?:割接)?操作人员[：:\s]+([^\n\t]{2,12})[\s,，]*(1\d{10})?/],
  ["割接保障人员（厂家）", /割接保障人员[（(]?厂家[）)]?[：:\s]+([^\n\t]{2,12})[\s,，]*(1\d{10})?/],
  ["割接监督人员（厂家）", /割接监督(?:审核)?人员[（(]?厂家?[）)]?[：:\s]+([^\n\t]{2,12})[\s,，]*(1\d{10})?/],
];

export async function parseWordFile(file: File): Promise<ParsedDocument> {
  const lower = file.name.toLowerCase();
  try {
    const bridge = await extractWithDesktopBridge(file);
    if (bridge) return bridge;
  } catch (error) {
    if (lower.endsWith(".doc") && !lower.endsWith(".docx")) return { name: file.name, text: "", imageCount: 0, parseError: error instanceof Error ? error.message : "旧版 DOC 解析失败" };
  }
  if (lower.endsWith(".doc") && !lower.endsWith(".docx")) {
    return { name: file.name, text: "", imageCount: 0, parseError: "本地文档服务未启动，无法转换旧版 .doc 文件" };
  }
  try {
    const buffer = await file.arrayBuffer();
    const result = await mammoth.extractRawText({ arrayBuffer: buffer });
    const zip = await JSZip.loadAsync(buffer);
    const imageCount = Object.keys(zip.files).filter((path) => path.startsWith("word/media/") && !zip.files[path].dir).length;
    return { name: file.name, text: normalizeText(result.value), imageCount };
  } catch (error) {
    return { name: file.name, text: "", imageCount: 0, parseError: error instanceof Error ? error.message : "文件解析失败" };
  }
}

async function extractWithDesktopBridge(file: File): Promise<ParsedDocument | null> {
  const form = new FormData();
  form.append("file", file);
  const parsed = await api<ParsedDocument>("/cutover/extract", { method: "POST", body: form });
  return { ...parsed, text: normalizeText(parsed.text) };
}

function normalizeText(text: string) {
  return text.replace(/\r/g, "\n").replace(/[：﹕]/g, ":").replace(/[（]/g, "(").replace(/[）]/g, ")").replace(/\n{3,}/g, "\n\n").trim();
}

function item(id: string, category: AuditItem["category"], title: string, pass: boolean, rule: string, evidence: string, source: string, suggestion: string, location?: string): AuditItem {
  return { id, category, title, status: pass ? "pass" : "fail", rule, evidence, source, location: location || (source === "系统" ? "—" : "文档正文（未定位到具体页码）"), suggestion: pass ? "无需整改" : suggestion };
}

function locate(doc: ParsedDocument | undefined, keyword: string) {
  if (!doc?.pages?.length) return "文档正文（未定位到具体页码）";
  const index = doc.pages.findIndex((page) => page.replace(/\s/g, "").includes(keyword.replace(/\s/g, "")));
  return index >= 0 ? `第 ${index + 1} 页 · ${keyword}` : "文档正文（未定位到具体页码）";
}

function hasSubstantiveSection(text: string, heading: string) {
  const aliases: Record<string, string[]> = {
    "割接人员": ["割接人员", "人员组成", "人员安排"], "割接准备": ["割接准备", "操作前准备"], "割接步骤": ["割接步骤", "具体步骤"], "测试验证": ["测试验证", "性能及测试验证", "测试方案"], "应急方案": ["应急方案", "回退措施"],
    "参会时间地点人员": ["会议地点", "会议时间", "参会人员"], "会议人员签字": ["会议人员签字", "会议签字"],
  };
  const candidates = aliases[heading] || [heading];
  if (heading === "参会时间地点人员") return candidates.every((name) => text.includes(name));
  const index = candidates.map((name) => text.indexOf(name)).filter((value) => value >= 0).sort((a, b) => a - b)[0];
  if (index === undefined) return false;
  const after = text.slice(index + heading.length, index + heading.length + 260).replace(/^[\s:：一二三四五六七八九十、.0-9]+/, "").trim();
  return after.length >= 2 || /不涉及/.test(after);
}

type TimeRange = { start: Date; end: Date; raw: string };
function extractRanges(text: string): TimeRange[] {
  const normalized = text.replace(/[年/.]/g, "-").replace(/月/g, "-").replace(/日/g, " ").replace(/[：]/g, ":");
  const regex = /(20\d{2})-(\d{1,2})-(\d{1,2})\s*(\d{1,2}):?(\d{2})?\s*(?:-|至|~|—)\s*(?:(20\d{2})-(\d{1,2})-(\d{1,2})\s*)?(\d{1,2}):?(\d{2})?/g;
  const ranges: TimeRange[] = [];
  for (const match of normalized.matchAll(regex)) {
    const [, sy, sm, sd, sh, smin = "00", ey = sy, em = sm, ed = sd, eh, emin = "00"] = match;
    const start = new Date(Number(sy), Number(sm) - 1, Number(sd), Number(sh), Number(smin));
    const end = new Date(Number(ey), Number(em) - 1, Number(ed), Number(eh), Number(emin));
    ranges.push({ start, end, raw: match[0] });
  }
  return dedupeRanges(ranges);
}

function dedupeRanges(ranges: TimeRange[]) {
  const seen = new Set<string>();
  return ranges.filter(({ start, end }) => { const key = `${start.getTime()}-${end.getTime()}`; if (seen.has(key)) return false; seen.add(key); return true; });
}

function rangeKey(range: TimeRange) { return `${range.start.getFullYear()}-${range.start.getMonth() + 1}-${range.start.getDate()} ${range.start.getHours()}:${range.start.getMinutes()}~${range.end.getHours()}:${range.end.getMinutes()}`; }
function rangeSet(ranges: TimeRange[]) { return new Set(ranges.map(rangeKey)); }
function sameRanges(a: TimeRange[], b: TimeRange[]) { const aa = rangeSet(a), bb = rangeSet(b); return aa.size === bb.size && [...aa].every((value) => bb.has(value)); }

function extractMeetingStart(text: string) {
  const match = text.replace(/[年/.]/g, "-").replace(/月/g, "-").replace(/日/g, " ").match(/会议时间\s*:\s*(20\d{2})-(\d{1,2})-(\d{1,2})\s*(\d{1,2}):(\d{2})/);
  return match ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), Number(match[4]), Number(match[5])) : null;
}

function extractPeople(text: string) {
  return ROLE_PATTERNS.map(([role, regex]) => {
    const match = text.match(regex);
    return { role, name: match?.[1]?.replace(/[，,。;；].*$/, "").trim() || "", phone: match?.[2] || "" };
  });
}

function staffMatch(person: { name: string; phone: string }, staff: StaffMember[]) {
  const phone = person.phone.replace(/\D/g, "");
  return staff.some((row) => row.name.trim() === person.name.trim() && row.phone.replace(/\D/g, "") === phone);
}

type SemanticResult = { plan: Record<string, boolean>; review: Record<string, boolean>; error?: string };

async function callSemanticAudit(plan: ParsedDocument | undefined, review: ParsedDocument | undefined, settings: ModelSettings): Promise<SemanticResult> {
  const empty = { plan: {}, review: {} };
  const redact = (text: string) => text
    .replace(/1\d{10}/g, "[PHONE]")
    .replace(/[A-Za-z0-9_-]{10,}/g, "[IDENTIFIER]")
    .replace(/(小组组长|随工人员|保障人员|操作人员|监督审核人员)\s*[:：]?\s*[\u4e00-\u9fa5]{2,4}/g, "$1：[NAME]")
    .replace(/(所属单位|牵头部门|配合部门)\s*[:：]?[^\n]{2,80}/g, "$1：[UNIT]")
    .slice(0, 60000);
  const payload = {
    plan_text: redact(plan?.text || ""),
    review_text: redact(review?.text || ""),
  };
  try {
    const parsed = await api<SemanticResult>("/ai/cutover-audit", { method: "POST", body: JSON.stringify(payload) });
    return { plan: parsed.plan || {}, review: parsed.review || {} };
  } catch (error) {
    return { ...empty, error: error instanceof ApiError ? error.message : "模型调用失败" };
  }
}

export async function runAudit(input: { plan?: File; review?: File; forms: File[]; staff: StaffMember[]; model: ModelSettings }): Promise<AuditResult> {
  const [plan, review, ...forms] = await Promise.all([input.plan ? parseWordFile(input.plan) : Promise.resolve(undefined), input.review ? parseWordFile(input.review) : Promise.resolve(undefined), ...input.forms.map(parseWordFile)]);
  const semantic = await callSemanticAudit(plan, review, input.model);
  const items: AuditItem[] = [];
  items.push(item("AT-01", "附件完整性", "割接方案附件", !!plan, "每个工单必须上传一份割接方案", plan ? `已上传：${plan.name}` : "未上传割接方案", plan?.name || "系统", "请补充上传割接方案"));
  items.push(item("AT-02", "附件完整性", "会审材料附件", !!review, "每个工单必须上传一份会审材料", review ? `已上传：${review.name}` : "未上传会审材料", review?.name || "系统", "请补充上传会审材料"));
  items.push(item("AT-03", "附件完整性", "集团三张表附件", forms.length > 0, "每个割接批次必须且只能对应一份集团三张表", forms.length ? `已上传 ${forms.length} 份集团三张表` : "未上传集团三张表", "系统", "请按批次补充集团三张表"));
  [plan, review, ...forms].filter(Boolean).forEach((doc, index) => { if (doc?.parseError) items.push(item(`AT-P${index}`, "附件完整性", `${doc.name}可解析性`, false, "上传附件必须能够被系统完整解析", doc.parseError, doc.name, "请确认文件未损坏；旧版 DOC 请在 Windows 桌面版中自动转换")); });

  if (plan) PLAN_SECTIONS.forEach((section, index) => { const localPass = !plan.parseError && hasSubstantiveSection(plan.text, section); const pass = !semantic.error && localPass && semantic.plan[section] === true; items.push(item(`SC-P${index + 1}`, "方案完整性", `割接方案：${section}`, pass, `必须包含“${section}”且正文不得为空；明确写“不涉及”视为完整`, semantic.error ? `模型未完成解析：${semantic.error}` : (pass ? `本地结构与模型语义判断均检测到“${section}”的有效正文` : `未检测到“${section}”的有效正文`), plan.name, semantic.error ? "请检查大模型接口配置后重新稽核" : `补充“${section}”正文，或明确填写“不涉及”`, locate(plan, section))); });
  if (review) REVIEW_SECTIONS.forEach((section, index) => { let localPass = !review.parseError && hasSubstantiveSection(review.text, section); const modelPass = section === "会议人员签字" ? true : semantic.review[section] === true; if (section === "会议人员签字") localPass = localPass && review.imageCount > 0; const pass = !semantic.error && localPass && modelPass; items.push(item(`SC-R${index + 1}`, "方案完整性", `会审材料：${section}`, pass, `必须包含“${section}”且正文不得为空${section === "会议人员签字" ? "，签字章节附近须存在图片" : ""}`, semantic.error ? `模型未完成解析：${semantic.error}` : (pass ? `检测到“${section}”及有效内容` : `未检测到“${section}”的有效内容`), review.name, semantic.error ? "请检查大模型接口配置后重新稽核" : `补充“${section}”内容`, locate(review, section))); });

  const planTimes = plan ? extractRanges(plan.text) : [];
  const reviewTimes = review ? extractRanges(review.text) : [];
  const formTimes = forms.flatMap((doc) => extractRanges(doc.text));
  const allTimes = dedupeRanges([...planTimes, ...reviewTimes, ...formTimes]);
  const inWindow = allTimes.length > 0 && allTimes.every(({ start, end }) => start.getDate() === end.getDate() && start.getHours() >= 0 && end.getHours() <= 6 && (end.getHours() < 6 || end.getMinutes() === 0) && end > start);
  items.push(item("TM-01", "时间一致性", "割接时间窗口", inWindow, "每一批次开始和结束时间必须在同一天 00:00—06:00 内", allTimes.length ? allTimes.map((range) => range.raw).join("；") : "未识别到有效割接时间", "全部附件", "将割接时间调整到同一天 00:00—06:00 内"));
  items.push(item("TM-02", "时间一致性", "方案与会审批次时间一致", planTimes.length > 0 && reviewTimes.length > 0 && sameRanges(planTimes, reviewTimes), "割接方案与会审材料中的每一批次及时间必须一致", `方案识别 ${planTimes.length} 个批次；会审材料识别 ${reviewTimes.length} 个批次`, "割接方案、会审材料", "统一两份附件中的批次日期、开始时间和结束时间"));
  items.push(item("TM-03", "时间一致性", "集团三张表一批次一文件", formTimes.length === forms.length && formTimes.length === planTimes.length, "一批次必须且只能对应一份集团三张表", `方案 ${planTimes.length} 个批次；集团三张表 ${forms.length} 份，识别 ${formTimes.length} 个批次`, "全部附件", "按方案批次数补齐或删除重复的集团三张表"));
  items.push(item("TM-04", "时间一致性", "集团三张表与方案时间一致", planTimes.length > 0 && sameRanges(planTimes, formTimes), "每份集团三张表表二的批次时间必须与割接方案一致", `方案批次：${[...rangeSet(planTimes)].join("；") || "未识别"}\n三张表批次：${[...rangeSet(formTimes)].join("；") || "未识别"}`, "全部附件", "统一方案、会审材料和表二中的批次时间"));
  const meetingStart = review ? extractMeetingStart(review.text) : null;
  const firstStart = planTimes.map((range) => range.start).sort((a, b) => a.getTime() - b.getTime())[0];
  items.push(item("TM-05", "时间一致性", "会审会议时间早于割接", !!meetingStart && !!firstStart && meetingStart < firstStart, "会议时间必须早于第一批割接开始时间", meetingStart ? `识别会议时间：${meetingStart.toLocaleString("zh-CN")}` : "未识别到会议时间", review?.name || "会审材料", "补充正确会议时间并确保早于第一批割接"));

  const planPeople = plan ? extractPeople(plan.text) : [];
  const reviewPeople = review ? extractPeople(review.text) : [];
  const comparable = ROLE_PATTERNS.map(([role]) => { const a = planPeople.find((p) => p.role === role); const b = reviewPeople.find((p) => p.role === role); return { role, a, b, same: !!a?.name && !!b?.name && a.name === b.name && a.phone === b.phone }; });
  items.push(item("PS-01", "人员一致性", "方案与会审材料人员一致", comparable.every((row) => row.same), "六个关键岗位在割接方案与会审材料中必须保持一致", comparable.map((row) => `${row.role}：${row.same ? "一致" : "不一致或缺失"}`).join("；"), "割接方案、会审材料", "统一六个关键岗位的姓名和联系方式"));
  const chosenPeople = reviewPeople.length ? reviewPeople : planPeople;
  chosenPeople.forEach((person, index) => {
    const hasIdentity = Boolean(person.name && person.phone);
    const shouldBeOwn = index < 3;
    const isOwn = hasIdentity && staffMatch(person, input.staff);
    const pass = hasIdentity && (shouldBeOwn ? isOwn : !isOwn);
    const missing = !person.name ? "姓名缺失，请补充" : !person.phone ? "联系方式缺失，请补充" : "";
    items.push(item(`PS-${index + 2}`, "人员一致性", `${person.role}身份`, pass, `${person.role}${shouldBeOwn ? "必须为自有人员" : "必须为厂家人员"}，以姓名和联系方式同时匹配人员库`, missing || `${person.name} ${person.phone}：${isOwn ? "匹配自有人员库" : "未匹配自有人员库"}`, review?.name || plan?.name || "系统", missing || `请调整${person.role}人员或更新自有人员库`));
  });
  const populated = chosenPeople.filter((person) => person.name && person.phone).map((person) => `${person.name}|${person.phone}`);
  items.push(item("PS-08", "人员一致性", "同批次岗位人员不重复", populated.length === 6 && new Set(populated).size === populated.length, "同一批次六个关键岗位不得由同一人兼任，不同批次可以复用", populated.join("；") || "未识别到完整人员安排", review?.name || plan?.name || "系统", "调整同一批次内重复任职的人员"));

  const status = items.every((entry) => entry.status === "pass") ? "pass" : "fail";
  const title = plan?.name.replace(/\.(docx?|DOCX?)$/, "") || review?.name.replace(/\.(docx?|DOCX?)$/, "") || "未命名割接工单";
  return { id: crypto.randomUUID(), title, createdAt: new Date().toISOString(), batchCount: formTimes.length || forms.length, status, items };
}
