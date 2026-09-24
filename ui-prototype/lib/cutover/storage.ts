import type { AuditResult, ModelSettings, StaffMember } from "./types";

const STAFF_KEY = "cutover-audit.staff";
const HISTORY_KEY = "cutover-audit.history";
const MODEL_KEY = "cutover-audit.model";

function read<T>(key: string, fallback: T): T {
  if (typeof window === "undefined") return fallback;
  try { return JSON.parse(localStorage.getItem(key) || "") as T; } catch { return fallback; }
}

export const loadStaff = () => read<StaffMember[]>(STAFF_KEY, []);
export const saveStaff = (rows: StaffMember[]) => localStorage.setItem(STAFF_KEY, JSON.stringify(rows));
export const loadHistory = () => read<AuditResult[]>(HISTORY_KEY, []);
export const saveHistory = (rows: AuditResult[]) => localStorage.setItem(HISTORY_KEY, JSON.stringify(rows.slice(0, 200)));
export const loadModel = () => read<ModelSettings>(MODEL_KEY, { provider: "OpenAI 兼容接口", baseUrl: "", model: "", apiKey: "" });
export const saveModel = (settings: ModelSettings) => localStorage.setItem(MODEL_KEY, JSON.stringify(settings));
