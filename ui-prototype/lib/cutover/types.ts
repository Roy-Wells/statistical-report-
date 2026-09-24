export type FileGroup = "plan" | "review" | "forms";

export type StaffMember = {
  employeeId: string;
  name: string;
  phone: string;
  unit: string;
};

export type ModelSettings = {
  provider: string;
  baseUrl: string;
  model: string;
  apiKey: string;
};

export type AuditStatus = "pass" | "fail";

export type AuditItem = {
  id: string;
  category: "附件完整性" | "方案完整性" | "时间一致性" | "人员一致性";
  title: string;
  status: AuditStatus;
  rule: string;
  evidence: string;
  source: string;
  location: string;
  suggestion: string;
};

export type AuditResult = {
  id: string;
  title: string;
  createdAt: string;
  batchCount: number;
  status: AuditStatus;
  items: AuditItem[];
};

export type ParsedDocument = {
  name: string;
  text: string;
  imageCount: number;
  pages?: string[];
  parseError?: string;
};
