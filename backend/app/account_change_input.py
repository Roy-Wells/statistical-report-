"""Read-only parsers for account changes and OLT room snapshots."""
from __future__ import annotations

import codecs
import csv
import re
from ipaddress import IPv4Address
from itertools import chain
from pathlib import Path

from fastapi import HTTPException

from .payroll_service import JIANGXI_CITIES
from .work_order_import import Cell, _source as excel_sheets, cell_text, city_name, key, text

CHANGES = {
    "account": ("账号", "宽带账号", "接入账号", "宽带帐号"),
    "before_city": ("变更前地市",), "before_county": ("变更前区县",),
    "before_ip": ("变更前OLTIP",), "before_sn": ("变更前SN",),
    "city": ("变更后地市",), "county": ("变更后区县",),
    "after_ip": ("变更后OLTIP",), "after_sn": ("变更后SN",),
}
ROOMS = {
    "city": ("地市",), "county": ("区县",), "olt": ("OLT名称",),
    "vendor": ("设备制造商",), "ip": ("网元IPV4地址", "网元IP地址", "OLTIP"),
    "model": ("设备型号",), "room": ("机房名称",), "region": ("区域",),
    "town": ("所属乡镇名称",), "room_type": ("机房类型一",),
    "room_subtype": ("机房类型二",), "direct": ("是否直连BRAS",),
    "transport": ("上行承载方式",),
}
KINDS = {"changes": "账号变化表", "before": "变更前机房信息表", "after": "变更后机房信息表"}
IDENTIFIERS = {"account", "ip", "before_ip", "after_ip", "before_sn", "after_sn"}
UNKNOWN_COUNTY = "区县待核实"
INVALID = {"", "#单元格错误", "-", "--"}


def identifier(value):
    value = text(value)
    return value if value not in INVALID else ""


def ipv4(value):
    try:
        return str(IPv4Address(identifier(value)))
    except ValueError:
        return ""


def csv_encoding(path):
    for encoding in ("utf-8-sig", "gb18030"):
        decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
        try:
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    if "\0" in decoder.decode(chunk):
                        raise HTTPException(422, "CSV 包含无效文本")
                decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            continue
        return encoding
    raise HTTPException(422, "CSV 编码无法识别，请使用 UTF-8 或 GB18030")


def sheets(path: Path, encoding):
    if encoding:
        with path.open(encoding=encoding, newline="") as source:
            reader = csv.reader(source, strict=True)
            yield "CSV数据", None, ((i, [Cell(v) for v in row]) for i, row in enumerate(reader, 1))
    else:
        yield from excel_sheets(path)


def header(row, aliases):
    mapped = {}
    duplicates = set()
    for index, cell in enumerate(row):
        field = aliases.get(key(cell.value))
        if field:
            if field in mapped:
                duplicates.add(field)
            mapped[field] = index
    return mapped, duplicates


def row_values(row, positions):
    return {field: text(cell_text(row[index], field in IDENTIFIERS)) if index < len(row) else ""
            for field, index in positions.items()}


def resembles(values, kind):
    if kind == "changes":
        return bool(re.fullmatch(r"[0-9A-Za-z_.@-]+", values.get("account", ""))) and (
            city_name(values.get("city")) in JIANGXI_CITIES or ipv4(values.get("before_ip"))
            or ipv4(values.get("after_ip"))
        )
    return bool(ipv4(values.get("ip")) and identifier(values.get("room")))


def inspect_input(path: Path, kind: str, consume):
    """Read each matching sheet, with independent headers or proven continuation layouts."""
    definitions = CHANGES if kind == "changes" else ROOMS
    required = set(CHANGES) if kind == "changes" else {"ip", "room"}
    aliases = {key(alias): field for field, names in definitions.items() for alias in names}
    signatures, headers = {}, {}
    encoding = csv_encoding(path) if path.suffix == ".csv" else None
    with_rows = sheets(path, encoding)
    try:
        for name, _, rows in with_rows:
            for i, row in rows:
                if i > 32:
                    break
                mapped, duplicates = header(row, aliases)
                if {"account", "before_ip"} <= mapped.keys() or {"ip", "room"} <= mapped.keys():
                    headers[name] = (i, mapped, duplicates)
                    if not duplicates and required <= mapped.keys():
                        width = max((j + 1 for j, cell in enumerate(row) if text(cell.value)), default=0)
                        signatures[(width, tuple(sorted(mapped.items())))] = mapped
                    break
    finally:
        with_rows.close()
    results = []
    with_rows = sheets(path, encoding)
    try:
        for name, declared_width, rows in with_rows:
            prefix = []
            for i, row in rows:
                if any(text(cell.value) for cell in row):
                    prefix.append((i, row))
                if len(prefix) == 16:
                    break
            info = {"sheet": name, "rows": 0, "status": "skipped", "reason": "空表"}
            results.append(info)
            if not prefix:
                continue
            if name in headers:
                start, positions, duplicates = headers[name]
                if duplicates or required - positions.keys():
                    missing = [definitions[field][0] for field in definitions if field not in positions and field in required]
                    info.update(status="review", reason="存在重复表头或缺少关键字段", missing=missing)
                    continue
                info["reason"] = "按独立表头读取"
            else:
                first_rows = [row for _, row in prefix[:8]]
                candidates = [
                    p for (width, _), p in signatures.items()
                    if (declared_width is None or width <= declared_width)
                    and all(not any(text(cell.value) for cell in row[width:]) for row in first_rows)
                    and all(resembles(row_values(row, p), kind) for row in first_rows)
                ]
                if len(candidates) != 1:
                    plausible = bool(candidates) or any(
                        len(header(row, aliases)[0]) >= 2 or any(ipv4(cell.value) for cell in row)
                        for row in first_rows
                    )
                    info.update(status="review" if plausible else "skipped",
                                reason="无法唯一识别续表布局" if plausible else "说明、封面或汇总表")
                    continue
                start, positions = 0, candidates[0]
                info["reason"] = "按已验证列布局读取续表"
            for line, row in chain(prefix, rows):
                if line > start and any(text(cell.value) for cell in row):
                    consume(name, line, row_values(row, positions))
                    info["rows"] += 1
            info["status"] = "imported" if info["rows"] else "skipped"
            if not info["rows"]:
                info["reason"] = "仅有表头"
    finally:
        with_rows.close()
    return results
