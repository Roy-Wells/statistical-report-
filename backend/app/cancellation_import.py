"""Read uploaded installation workbooks; retain only cancellation-audit fields."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook

from .payroll_service import JIANGXI_CITIES
from .work_order_import import _source, _xlsx_rows, cell_text, city_name, civil_time, key, text

HEADERS = {
    "serial": ("工单流水号",), "city": ("地市",), "county": ("区县",),
    "number": ("接入号码",), "product": ("Pboss产品类型", "产品类型"),
    "order_type": ("pboss订单类型", "订单类型"),
    "business_type": ("Pboss业务类型", "业务类型"),
    "result": ("安装结果",), "archived": ("归档时间", "归档日期"),
    "created": ("创建时间", "建单时间"), "ended": ("最后一次上门安装结束时间",),
    "deadline": ("完成时限",), "reason": ("退回一级原因",),
    "address": ("安装地址",), "access": ("接入方式",),
    "hall": ("受理营业厅名称", "受理营业厅"),
    "staff": ("装维人员", "装维员"), "account": ("装维账号", "装维工号"),
}
LOOKUP = {key(alias): field for field, aliases in HEADERS.items() for alias in aliases}
REQUIRED = set(HEADERS) - {"business_type", "created"}
IDENTIFIERS = {"serial", "number", "account"}
EMPTY = {"", "-", "--", "/", "无", "null", "none", "n/a", "#单元格错误"}
PRODUCTS = ("宽带", "机顶盒", "安防", "组网", "FTTR", "其他")
REASONS = ("建设原因（含FTTB）", "前台原因", "网络原因", "用户原因", "其他")
EPOCH = datetime(1970, 1, 1)


def clean(value):
    value = unicodedata.normalize("NFKC", text(value))
    return "" if value.casefold() in EMPTY else value


def seconds(value):
    dt = civil_time(value)
    return int((dt - EPOCH).total_seconds()) if dt is not None else None


def stamp(value):
    from datetime import timedelta
    return (EPOCH + timedelta(seconds=value)).isoformat(sep=" ") if value is not None else ""


def product_mask(product, business):
    p, b = product.upper(), business.upper()
    flags = (
        p == "有线宽带" and ("新装" in b or "移机" in b) and "千里眼" not in b and "泛终端" not in b,
        any(term in p or term in b for term in ("IPTV", "HITV")),
        "爱家看家" in p or "爱家看家" in b,
        "组网" in p or "组网" in b,
        "FTTR" in p or "FTTR" in b,
    )
    return sum(1 << i for i, flag in enumerate(flags) if flag)


def reason_category(reason):
    if reason in {"建设原因", "FTTB小区待改造"}:
        return 0
    return {"前台原因": 1, "网络原因": 2, "用户原因": 3}.get(reason, 4)


def normalize(raw):
    r = {name: clean(raw.get(name)) for name in HEADERS}
    # The exported template contains two identical pboss订单类型 columns but no 业务类型.
    r["business_type"] = r["business_type"] or r["order_type"]
    r["city"] = city_name(r["city"])
    result = {"成功": 1, "安装成功": 1, "失败": 0, "安装失败": 0}.get(r["result"])
    archived = seconds(r["archived"])
    if not r["serial"] or r["city"] not in JIANGXI_CITIES or not r["county"] or archived is None or result is None or not r["product"] or not r["order_type"]:
        return None, "invalid"
    if any(term in r[field] for term in ("换机", "改") for field in ("product", "order_type")):
        return None, "excluded"
    r.update(result=result, archived=archived, month=stamp(archived)[:7],
             created=seconds(r["created"]), ended=seconds(r["ended"]), deadline=seconds(r["deadline"]),
             address_key=re.sub(r"\s+", "", r["address"]),
             product_mask=product_mask(r["product"], r["business_type"]),
             reason_category=reason_category(r["reason"]))
    return r, "valid"


def _positions(row):
    found = {}
    for i, cell in enumerate(row):
        if field := LOOKUP.get(key(cell.value)):
            found.setdefault(field, []).append(i)
    return found


def _values(row, positions):
    raw = {}
    for field, indexes in positions.items():
        values = [clean(cell_text(row[p], field in IDENTIFIERS)) for p in indexes if p < len(row)]
        populated = {v for v in values if v}
        if len(populated) > 1:
            raise ValueError(HEADERS[field][0])
        raw[field] = values[0] if len(values) == 1 else next(iter(populated), "")
    return raw


def _workbook_source(path):
    if path.suffix.lower() == ".xls":
        yield from _source(path)
        return
    # Explicitly own the OS file handle. In particular on Windows, aborting a
    # read-only worksheet iterator must not leave the staged upload locked.
    with path.open("rb") as stream:
        book=load_workbook(stream,read_only=True,data_only=True)
        try:
            for sheet in book.worksheets:
                rows=_xlsx_rows(sheet)
                try:
                    yield sheet.title, sheet.max_column, rows
                finally:
                    rows.close()
        finally:
            book.close()


def inspect(path: Path, consume, progress=None):
    """Import distinct detail sheets, ignore repeated headings and summary sheets.

    Duplicate columns with identical values are allowed. Conflicting values are
    rejected, not silently selected. The caller owns the transaction.
    """
    if path.suffix.lower() == ".xlsx":
        with ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > 6 * 1024**3:
                raise HTTPException(413, "工作簿解压后超过6GB，请拆分上传")
    counts = Counter()
    sheets = []
    source = _workbook_source(path)
    try:
        for sheet, _, rows in source:
            positions = None
            for i, row in rows:
                p = _positions(row)
                if "serial" in p and ("result" in p or {"city", "archived"} <= p.keys()):
                    positions = p
                    break
                if i >= 30:
                    break
            if positions is None:
                sheets.append({"sheet": sheet, "status": "skipped", "rows": 0, "reason": "未匹配工单明细表头"})
                continue
            if missing := REQUIRED - positions.keys():
                names = "、".join(HEADERS[k][0] for k in HEADERS if k in missing)
                raise HTTPException(422, f"工作表 {sheet} 缺少必需字段：{names}")
            n = 0
            for i, row in rows:
                serial_pos = positions["serial"][0]
                if not any(text(row[p].value) for p in (indexes[0] for indexes in positions.values()) if p < len(row)):
                    continue
                if serial_pos < len(row) and key(row[serial_pos].value) in {key(x) for x in HEADERS["serial"]}:
                    counts["repeated_headers"] += 1
                    continue
                counts["read"] += 1
                try:
                    raw = _values(row, positions)
                except ValueError as exc:
                    raise HTTPException(422, f"工作表 {sheet} 第{i}行的同名字段 {exc} 值不一致") from None
                record, status = normalize(raw)
                if record is None:
                    counts[status] += 1
                    continue
                if consume(record, sheet, i):
                    counts["valid"] += 1
                    n += 1
                    for f in ("number", "account", "staff", "address", "access", "ended", "deadline", "hall", "reason"):
                        if record[f] in (None, ""):
                            counts[f"missing_{f}"] += 1
                    if re.search(r"[*＊×]", record["number"]):
                        counts["masked_number"] += 1
                else:
                    counts["duplicates"] += 1
                if progress and counts["read"] % 25000 == 0:
                    progress(counts["read"])
            sheets.append({"sheet": sheet, "status": "imported", "rows": n, "reason": "按表头映射"})
    finally:
        source.close()
    if not any(s["status"] == "imported" for s in sheets):
        raise HTTPException(422, "未找到撤单稽核工单明细表，请检查表头")
    if not counts["valid"]:
        raise HTTPException(422, "没有可统计工单，请检查安装结果、归档时间及换机/改类剔除口径")
    return {"counts": dict(counts), "sheets": sheets}
