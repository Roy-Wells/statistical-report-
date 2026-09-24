import * as XLSX from "xlsx";
import type { StaffMember } from "./types";

export async function parseStaffFile(file: File): Promise<StaffMember[]> {
  const workbook = XLSX.read(await file.arrayBuffer(), { type: "array" });
  const sheet = workbook.Sheets[workbook.SheetNames[0]];
  const rows = XLSX.utils.sheet_to_json<Record<string, unknown>>(sheet, { defval: "" });
  if (!rows.length) throw new Error("人员表没有可读取的数据");
  const read = (row: Record<string, unknown>, names: string[]) => {
    const key = Object.keys(row).find((candidate) => names.some((name) => candidate.replace(/\s/g, "").includes(name)));
    return key ? String(row[key]).trim() : "";
  };
  const parsed = rows.map((row) => ({
    employeeId: read(row, ["员工编号", "工号", "员工号"]),
    name: read(row, ["姓名"]),
    phone: read(row, ["联系方式", "联系电话", "手机号", "手机号码"]),
    unit: read(row, ["所属单位", "单位", "部门"]),
  }));
  const invalid = parsed.findIndex((row) => !row.employeeId || !row.name || !row.phone || !row.unit);
  if (invalid >= 0) throw new Error(`第 ${invalid + 2} 行缺少员工编号、姓名、联系方式或所属单位`);
  const ids = new Set<string>();
  parsed.forEach((row) => { if (ids.has(row.employeeId)) throw new Error(`员工编号重复：${row.employeeId}`); ids.add(row.employeeId); });
  return parsed;
}
