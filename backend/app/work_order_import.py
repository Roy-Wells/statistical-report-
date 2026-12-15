"""Typed, read-only Excel import for the work-order audit."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

import xlrd
from openpyxl import load_workbook

from .config import TIMEZONE
from .payroll_service import JIANGXI_CITIES

HEADERS = {
    "serial": ("工单流水号",), "city": ("地市",), "county": ("区县",),
    "number": ("接入号码",), "created": ("创建时间", "建单时间"),
    "archived": ("归档时间",), "result": ("安装结果",),
    "lat": ("纬度", "维度"), "lon": ("经度",), "deadline": ("完成时限",),
    "access": ("接入方式",), "community": ("干预后标准小区地址", "人工干预标准小区地址"),
    "standard": ("人工干预标准地址", "干预后标准地址"), "address": ("安装地址",),
    "clock": ("报钟时间", "代维人员报钟时间"), "account": ("装维账号",),
    "product": ("产品类型", "Pboss产品类型"), "order_type": ("pboss订单类型", "订单类型"),
    "ended": ("最后一次上门安装结束时间",), "dispatch": ("调度次数", "总调度次数"),
    "modem": ("光猫",), "stb": ("机顶盒", "机顶盒串号"), "mesh": ("组网", "智能组网MAC"),
    "business_type": ("PBOSS业务类型", "业务类型"), "access_account": ("接入账号", "接入帐号"),
    "terminal_category": ("终端类别", "终端类型"), "terminal_id": ("终端标识", "终端编号", "终端序列号"),
}
TIMES = {"created", "archived", "clock", "ended", "deadline"}
IDS = {"serial", "number", "account", "modem", "stb", "mesh", "access_account", "terminal_id"}
CORE = {"serial", "city", "archived", "result"}
NON_CRITICAL = {"deadline", "access"}
LEGACY_TERMINAL_FIELDS = {"terminal_category", "terminal_id"}
SUPPLEMENTAL_FIELDS = {"business_type", "access_account"}
OPTIONAL_FIELDS = SUPPLEMENTAL_FIELDS | LEGACY_TERMINAL_FIELDS
TERMINAL_SOURCES = {"modem", "stb", "mesh"}
RULE_FIELDS = {
    "R01": {"created"}, "R02": {"county","lat","lon","order_type"},
    "R03": {"clock","account","number"}, "R04": {"clock"},
    "R05": {"number","product","order_type"},
    "R06": {"number","product","order_type"}, "R07": {"lat","lon","address","order_type"},
    "R08": {"order_type"}, "R09": {"ended","clock","order_type"},
    "R10": {"account","ended","clock","order_type"}, "R11": {"dispatch"},
}
ZONE = ZoneInfo(TIMEZONE)
EPOCH = datetime(1970, 1, 1)


def text(value) -> str:
    return "" if value is None else str(value).strip()


def key(value) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text(value))).casefold()


LOOKUP = {key(alias): name for name, aliases in HEADERS.items() for alias in aliases}


def city_name(value) -> str:
    c = text(value)
    return next((city for city in JIANGXI_CITIES if c in (city, city.removesuffix("市"))), c)


def civil_time(value) -> datetime | None:
    try:
        if isinstance(value, datetime):
            result = value
        elif text(value):
            result = datetime.fromisoformat(text(value).replace("/", "-"))
        else:
            return None
        if result.tzinfo is not None:
            result = result.astimezone(ZONE).replace(tzinfo=None)
        return result if 1900 <= result.year <= 2199 else None
    except (ValueError, OverflowError):
        return None


def ticks(value) -> int | None:
    dt = civil_time(value)
    if dt is None:
        return None
    span = dt - EPOCH
    return (span.days * 86400 + span.seconds) * 1_000_000 + span.microseconds


def stamp(value: int) -> str:
    return (EPOCH + timedelta(microseconds=value)).isoformat(sep=" ")


def decimal(value) -> Decimal | None:
    try:
        n = Decimal(text(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


class Cell(NamedTuple):
    value: object
    kind: str = ""
    number_format: str = ""


def cell_text(cell: Cell, identifier=False) -> str:
    v = cell.value
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if cell.kind == "error":
        return "#单元格错误"
    if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) == v:
        s = str(int(v))
        if identifier and re.fullmatch(r"0+", cell.number_format):
            return s.zfill(len(cell.number_format))
        return s
    return str(v)


def _xls_rows(book, sheet):
    for i in range(sheet.nrows):
        cells = []
        for j, (ctype, value) in enumerate(zip(sheet.row_types(i), sheet.row_values(i))):
            fmt = ""
            if ctype == xlrd.XL_CELL_DATE:
                try:
                    value = xlrd.xldate_as_datetime(value, book.datemode)
                except (ValueError, OverflowError):
                    pass
            elif ctype == xlrd.XL_CELL_NUMBER:
                xf = book.xf_list[sheet.cell_xf_index(i, j)]
                fmt = book.format_map[xf.format_key].format_str
            cells.append(Cell(value, "error" if ctype == xlrd.XL_CELL_ERROR else "", fmt))
        yield i + 1, cells


def _xlsx_rows(sheet):
    for i, row in enumerate(sheet.iter_rows(), 1):
        yield i, [Cell(cell.value, "error" if cell.data_type == "e" else "",
                       cell.number_format if cell.data_type == "n" else "") for cell in row]


def _width(row):
    return next((i for i in range(len(row), 0, -1) if text(row[i-1].value)), 0)


def _header(row):
    positions = {}
    duplicates = set()
    for pos, cell in enumerate(row):
        heading = key(cell.value)
        name = LOOKUP.get(heading)
        if name:
            old = positions.get(name)
            if old is not None:
                if name == "lat" and {key(row[old].value), heading} == {"纬度", "维度"}:
                    if heading == "纬度":
                        positions[name] = pos
                    continue
                duplicates.add(name)
            positions[name] = pos
    return positions, duplicates


def _row_values(row, positions):
    return {name: cell_text(row[pos], name in IDS) for name, pos in positions.items() if pos < len(row)}


def _looks_like(row, positions, width):
    if len(row) > width and any(text(cell.value) for cell in row[width:]):
        return False
    # Trailing terminal cells are often blank. City, status and timestamp identify the layout.
    r = _row_values(row, positions)
    if not text(r.get("serial")) or city_name(r.get("city")) not in JIANGXI_CITIES:
        return False
    if text(r.get("result")) not in {"安装成功", "安装失败", "成功", "失败"}:
        return False
    if "number" in r and text(r["number"]) and not re.fullmatch(r"[0-9A-Za-z_-]+",text(r["number"])):
        return False
    for label,limit in (("lat",90),("lon",180)):
        if text(r.get(label)) and ((v:=decimal(r[label])) is None or abs(v)>limit):
            return False
    valid_time = any(civil_time(r.get(k)) is not None for k in ("archived", "created", "clock", "ended"))
    return valid_time and all(p < width for p in positions.values())


def _possible_order(row):
    if any(re.fullmatch(r"[A-Za-z]{1,8}[-_][\w-]*\d[\w-]*", text(c.value)) for c in row):
        return True
    values = {text(cell.value) for cell in row}
    return bool(values & {"安装成功","安装失败","成功","失败"}) and any(
        city_name(v) in JIANGXI_CITIES for v in values) and any(civil_time(c.value) for c in row)


def _source(path: Path):
    if path.suffix.lower() == ".xls":
        book = xlrd.open_workbook(str(path), on_demand=True, formatting_info=True)
        try:
            for name in book.sheet_names():
                sheet = book.sheet_by_name(name)
                yield name, sheet.ncols, _xls_rows(book, sheet)
                book.unload_sheet(name)
        finally:
            book.release_resources()
    else:
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                yield sheet.title, sheet.max_column, _xlsx_rows(sheet)
        finally:
            book.close()


def inspect_workbook(path: Path, consume):
    """Discover all sheet layouts, then stream records with their absolute row numbers."""
    layouts = {}
    headers = {}
    source = _source(path)
    try:
        for sheet, _, rows in source:
            for i, row in rows:
                positions, duplicates = _header(row)
                if "serial" in positions and len(positions) >= 3:
                    width = _width(row)
                    headers[sheet] = (i, positions, duplicates, width)
                    if CORE <= positions.keys() and not duplicates:
                        layouts[(width, tuple(sorted(positions.items())))] = positions
                    break
                known = {text(c.value) for c in row}
                if known & {"安装成功","安装失败","成功","失败"} and _possible_order(row):
                    break
    finally:
        source.close()

    # A workbook consisting solely of continuation sheets can still be recognized against the validated sample.
    reference = ("serial city county number created archived result lat lon deadline access "
                 "standard address clock account product order_type ended dispatch modem stb mesh").split()
    sample_layout = {name: pos for pos, name in enumerate(reference)}
    layouts.setdefault((len(reference), tuple(sorted(sample_layout.items()))), sample_layout)
    results = []
    source = _source(path)
    try:
        for sheet, sheet_width, rows in source:
            prefix = []
            for i, row in rows:
                if _width(row):
                    prefix.append((i, row))
                if len(prefix) >= 24:
                    break
            entry = {"sheet": sheet, "rows": 0, "status": "skipped", "reason": "", "missing": []}
            results.append(entry)
            if not prefix:
                entry["reason"] = "空表"
                continue
            header = headers.get(sheet)
            if header:
                start, positions, duplicates, _ = header
                if duplicates or not CORE <= positions.keys():
                    if not duplicates and not any(_possible_order(r) for i, r in prefix if i > start):
                        entry["reason"] = "汇总表或说明表"
                    else:
                        entry.update(status="review", reason="工单关键列缺失或存在同名列，无法可靠映射")
                    continue
                entry["reason"] = "独立表头，按该表列名映射"
            else:
                start = prefix[0][0] - 1
                candidates = [p for (width, _), p in layouts.items()
                              if (sheet_width is None or width==sheet_width)
                              and all(_looks_like(r, p, width) for _, r in prefix[:8])]
                if len(candidates) != 1:
                    def suspected(row):
                        p, _ = _header(row)
                        return _possible_order(row) or (len(p) >= 4 and len(set(p) & CORE) >= 2)
                    detail = any(suspected(r) or any(_looks_like(r,p,w) for (w,_),p in layouts.items())
                                 for _,r in prefix)
                    entry.update(status="review" if detail else "skipped",
                                 reason="疑似明细，但续表位置无法唯一匹配" if detail else "封面、说明或汇总表")
                    continue
                positions = candidates[0]
                entry["reason"] = "无表头续表，已从首条工单读取"
            entry["missing"] = [HEADERS[k][0] for k in HEADERS if k not in positions
                                and k not in {"community", "standard", "deadline", "access"} | TERMINAL_SOURCES | LEGACY_TERMINAL_FIELDS
                                and not (k == "access_account" and "number" in positions)
                                and not (k == "business_type" and {"product", "order_type"} <= positions.keys())]
            possible_address = {"standard","address"} & positions.keys()
            possible_community = {"community","standard","address"} & positions.keys()
            entry["affected_rules"] = [
                rule for rule, fields in RULE_FIELDS.items()
                if not fields <= positions.keys()
                or (rule in {"R06","R08","R10"} and not possible_address)
                or (rule in {"R08","R09"} and not ("business_type" in positions or "product" in positions))
                or (rule == "R10" and not {"access_account", "number"} & positions.keys())
                or (rule=="R02" and not possible_community)
            ]
            entry["status"] = "imported"
            from itertools import chain
            for i, row in chain(prefix, rows):
                if i <= start or not _width(row):
                    continue
                consume(sheet, i, _row_values(row, positions))
                entry["rows"] += 1
            if not entry["rows"]:
                entry.update(status="skipped", reason="仅有表头，无工单")
    finally:
        source.close()
    return results


def fingerprint(raw, *, legacy=False):
    """Normalize equivalent representations of fields which drive the rules."""
    from hashlib import sha256
    from json import dumps
    normalized = {}
    fields = HEADERS.keys() - NON_CRITICAL - OPTIONAL_FIELDS
    fields = fields - TERMINAL_SOURCES if legacy else fields | (OPTIONAL_FIELDS & raw.keys())
    for name in fields:
        v = text(raw.get(name))
        if name in TIMES and (dt := civil_time(v)) is not None:
            v = dt.isoformat()
        elif name in {"lat", "lon", "dispatch"} and (n := decimal(v)) is not None:
            sign, digits, exponent = n.as_tuple()
            significant = "".join(str(d) for d in digits)
            trimmed = significant.rstrip("0")
            v = (sign, trimmed, exponent+len(significant)-len(trimmed)) if trimmed else (0,"0",0)
        elif name == "city":
            v = city_name(v)
        normalized[name] = v
    return sha256(dumps(normalized, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
