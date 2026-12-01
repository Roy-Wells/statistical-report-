'use client';

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, '') ??
  'http://127.0.0.1:8000/api';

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
  row_count: number;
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

export function getToken() {
  return typeof window === 'undefined'
    ? ''
    : window.localStorage.getItem('indicator-platform-token') || '';
}

export function setToken(token: string) {
  window.localStorage.setItem('indicator-platform-token', token);
}

export function clearToken() {
  window.localStorage.removeItem('indicator-platform-token');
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
  const headers = new Headers(options.headers);
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  } catch {
    throw new ApiError(
      0,
      '无法连接本地数据服务，请确认后台服务已经启动',
    );
  }
  const data: any = await parseResponse(response);
  if (!response.ok) {
    const detail = data?.detail ?? data;
    const message =
      typeof detail === 'string'
        ? detail
        : detail?.message || `请求失败（${response.status}）`;
    if (response.status === 401) clearToken();
    throw new ApiError(response.status, message, detail);
  }
  return data as T;
}

export async function download(
  path: string,
  fallbackName: string,
  options: RequestInit = {},
) {
  const headers = new Headers(options.headers);
  headers.set('Authorization', `Bearer ${getToken()}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!response.ok) {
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
  link.click();
  URL.revokeObjectURL(url);
}
