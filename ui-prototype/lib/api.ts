'use client';

const loopback = typeof window !== 'undefined' && window.location.hostname === 'localhost' ? 'localhost' : '127.0.0.1';
export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, '') ??
  `http://${loopback}:8000/api`;

export const MAX_IMPORT_FILE_BYTES = 200 * 1024 * 1024;

export type CurrentUser = {
  id: number;
  username: string;
  display_name: string;
  role: 'admin' | 'designer' | 'viewer' | 'city_uploader' | 'cutover_auditor';
  department_id: number;
  department_name: string;
  status: string;
  city?: string | null;
  payroll_access?: boolean;
  payroll_export?: boolean;
  feedback_access?: boolean;
  salary_analysis_access?: boolean;
  work_order_audit_access?: boolean;
  account_change_audit_access?: boolean;
  bound_data_access?: boolean;
};

export type PayrollIssue = {
  row: number;
  column: number;
  field: string;
  reason: string;
  value: string;
};

export type PayrollAuditResult = {
  status: 'passed' | 'failed';
  submission_id: string;
  city: string;
  month: string;
  total_rows: number;
  error_rows: number;
  issue_count: number;
  issues: PayrollIssue[];
  result_token?: string;
  template_version: string;
};

export type PayrollSubmission = {
  id: string;
  city: string;
  month: string;
  original_filename: string;
  status: 'passed' | 'failed' | 'replaced';
  total_rows: number;
  error_rows: number;
  issue_count: number;
  template_version: string;
  created_at: string;
  completed_at: string;
  is_current: number;
  creator_name?: string;
  downloadable: boolean;
};

export type PayrollContext = {
  cities: string[];
  bound_city?: string | null;
  selected_city?: string | null;
  can_upload: boolean;
  can_manage_templates: boolean;
  can_export: boolean;
  template: { id: number; version: string; filename: string; effective_date: string };
  current?: PayrollSubmission | null;
};

export type SettlementContext = {
  cities: string[];
  bound_city?: string | null;
  can_select_city: boolean;
  can_submit: boolean;
};

export type SettlementEntry = {
  id: number;
  city: string;
  month: string;
  amount: number;
  submitted_at: string;
  submitter_name?: string;
  updated?: boolean;
  message?: string;
};

export type SettlementAdminEntry = SettlementEntry;

export type SettlementReport = {
  year: string;
  cities: string[];
  rows: Array<{
    month: string;
    month_key: string;
    values: Record<string, number | null>;
    total: number;
  }>;
  city_totals: Record<string, number>;
  grand_total: number;
  unit: string;
};

export type DataField = {
  id: number;
  display_name: string;
  original_name: string;
  internal_name: string;
  data_type: string;
  date_format?: string | null;
  ordinal: number;
};

export type DataTable = {
  id: number;
  name: string;
  source_file: string;
  source_sheet?: string;
  row_count: number | null;
  column_count: number;
  status: string;
  updated_at: string;
  department_name?: string;
  unique_field?: string;
  fields?: DataField[];
};

export type SheetInspection = {
  name: string;
  rows: number;
  columns: number;
  fields: Array<{
    name: string;
    original_name: string;
    type: string;
    success_rate: number;
    date_format?: string | null;
  }>;
  preview: Record<string, unknown>[];
  issues: Array<{ level: 'error' | 'warning'; message: string }>;
};

export type UploadInspection = {
  upload_id: string;
  filename: string;
  size_bytes: number;
  sheets: SheetInspection[];
  blocking_errors: number;
  warnings: number;
};

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export const SESSION_ENDED = 'indicator-platform-session-ended';

export function notifySessionEnded() {
  window.dispatchEvent(new Event(SESSION_ENDED));
}

function requestOptions(options: RequestInit): RequestInit {
  const headers = new Headers(options.headers);
  headers.set('X-Report-Browser', '1');
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  return { ...options, credentials: 'include', headers };
}

async function parseResponse(response: Response) {
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) return response.json();
  return response.text();
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, requestOptions(options));
  } catch {
    throw new ApiError(
      0,
      '无法连接本地数据服务，请确认后台服务已经启动',
    );
  }
  if (response.status === 413 && !response.headers.get('content-type')?.includes('application/json')) {
    throw new ApiError(413, '服务器拒绝接收该文件。请联系管理员检查 Nginx 的上传大小限制。');
  }
  const data: any = await parseResponse(response);
  if (!response.ok) {
    const detail = data?.detail ?? data;
    const message =
      typeof detail === 'string'
        ? detail
        : detail?.message || `请求失败（${response.status}）`;
    if (response.status === 401) notifySessionEnded();
    throw new ApiError(response.status, message, detail);
  }
  return data as T;
}

export async function download(
  path: string,
  fallbackName: string,
  options: RequestInit = {},
) {
  const response = await fetch(`${API_BASE}${path}`, requestOptions(options));
  if (!response.ok) {
    if (response.status === 401) notifySessionEnded();
    const data: any = await parseResponse(response);
    throw new ApiError(response.status, data?.detail || '导出失败', data);
  }
  const blob = await response.blob();
  const disposition = response.headers.get('content-disposition') || '';
  const match = disposition.match(/filename\*?=(?:UTF-8'')?([^;]+)/i);
  const name = match ? decodeURIComponent(match[1].replace(/["']/g, '')) : fallbackName;
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Give Safari time to begin reading the blob after the synthetic click.
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
