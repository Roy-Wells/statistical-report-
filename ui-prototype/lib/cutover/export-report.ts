import { AlignmentType, Document, HeadingLevel, Packer, Paragraph, Table, TableCell, TableRow, TextRun, WidthType } from "docx";
import { saveAs } from "file-saver";
import type { AuditResult } from "./types";

export async function exportAuditReport(result: AuditResult) {
  const failed = result.items.filter((item) => item.status === "fail");
  const rows = result.items.map((item, index) => new TableRow({
    children: [
      cell(String(index + 1), 700), cell(item.category, 1200), cell(item.title, 2100),
      cell(item.status === "pass" ? "合格" : "不合格", 900), cell(item.evidence, 3000), cell(`${item.source}\n${item.location}`, 1800),
    ],
  }));
  const doc = new Document({
    sections: [{
      properties: {},
      children: [
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 260 }, children: [new TextRun({ text: "割接工单稽核报告", bold: true, size: 34, font: "Microsoft YaHei" })] }),
        new Paragraph({ children: [new TextRun({ text: `工单名称：${result.title}`, bold: true })] }),
        new Paragraph({ children: [new TextRun(`稽核时间：${new Date(result.createdAt).toLocaleString("zh-CN")}`)] }),
        new Paragraph({ children: [new TextRun(`最终结论：${result.status === "pass" ? "合格" : "不合格"}`)] }),
        new Paragraph({ children: [new TextRun(`稽核项：${result.items.length} 项；不合格：${failed.length} 项；批次数：${result.batchCount}`)] }),
        new Paragraph({ text: "稽核明细", heading: HeadingLevel.HEADING_1, spacing: { before: 300, after: 120 } }),
        new Table({
          width: { size: 100, type: WidthType.PERCENTAGE },
          rows: [new TableRow({ tableHeader: true, children: [cell("序号", 700, true), cell("分类", 1200, true), cell("稽核项", 2100, true), cell("结论", 900, true), cell("原文证据 / 判定说明", 3000, true), cell("附件及位置", 1800, true)] }), ...rows],
        }),
        ...(failed.length ? [new Paragraph({ text: "整改建议", heading: HeadingLevel.HEADING_1, spacing: { before: 300, after: 120 } }), ...failed.map((item, index) => new Paragraph({ text: `${index + 1}. ${item.title}：${item.suggestion}`, spacing: { after: 80 } }))] : []),
      ],
    }],
  });
  const blob = await Packer.toBlob(doc);
  saveAs(blob, `${safeName(result.title)}-稽核报告.docx`);
}

function cell(text: string, width: number, bold = false) {
  return new TableCell({ width: { size: width, type: WidthType.DXA }, margins: { top: 100, bottom: 100, left: 100, right: 100 }, children: text.split("\n").map((line) => new Paragraph({ children: [new TextRun({ text: line, bold, size: 18, font: "Microsoft YaHei" })] })) });
}

function safeName(value: string) { return value.replace(/[\\/:*?"<>|]/g, "-").slice(0, 80); }
