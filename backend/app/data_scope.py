"""Explicit department grants for the generic datasets and work-order registry."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace

from fastapi import HTTPException

from .db import ACCOUNT_CHANGE_REGISTRY, WORK_ORDER_REGISTRY
from .formula_engine import quote_identifier
from .payroll_service import JIANGXI_CITIES


def full_table_ids() -> set[int]:
    ids = {int(token) for token in os.getenv("DATA_FULL_TABLE_IDS", "").split(",") if token.strip()}
    if any(table_id <= 0 for table_id in ids):
        raise ValueError("DATA_FULL_TABLE_IDS 须由正整数表编号组成")
    return ids


@dataclass(frozen=True)
class RowScope:
    mode: str
    city_field: str | None = None
    cities: tuple[str, ...] = ()
    county_field: str | None = None
    counties: tuple[str, ...] = ()

    def conditions(self, fields, alias=""):
        clauses, values = [], []
        for field, allowed in ((self.city_field, self.cities), (self.county_field, self.counties)):
            if field:
                column = quote_identifier(fields[field])
                placeholders = ",".join("?" for _ in allowed)
                clauses.append(f"{alias}{column} IN ({placeholders})")
                values.extend(allowed)
        return clauses, values


def validate_scope(table, fields, full_table, city_field, cities, county_field, counties, *, bound_city=False):
    registry = table["physical_table"] in {WORK_ORDER_REGISTRY, ACCOUNT_CHANGE_REGISTRY}
    if bound_city:
        if registry or full_table or not city_field or city_field not in fields or cities or county_field or counties:
            raise ValueError("按账号绑定地市授权时须选择数据表地市字段")
        return RowScope("bound_city", city_field)
    for field, values in ((city_field, cities), (county_field, counties)):
        if not isinstance(values, (list, tuple)) or any(
            not isinstance(value, str) or not value.strip() or len(value) > 120 for value in values
        ) or len(values) > 200:
            raise ValueError("地市或区县范围无效")
        if bool(field) != bool(values) or (field and field not in fields):
            raise ValueError("配置的地市或区县字段须存在，且须填写对应范围")
    if full_table:
        if registry or table["id"] not in full_table_ids() or cities or counties:
            raise ValueError("只有经批准的说明类数据表可配置全表授权")
        return RowScope("full")
    if not cities or city_field == county_field:
        raise ValueError("须明确授权地市，授权区县须同时指定地市")
    cities = tuple(sorted({value.strip() for value in cities}))
    counties = tuple(sorted({value.strip() for value in counties}))
    if registry:
        if city_field != "地市" or county_field not in {None, "区县"}:
            raise ValueError("工单稽核须使用地市及区县字段")
        cities = tuple(sorted({value if value.endswith("市") else value + "市" for value in cities}))
        if not set(cities).issubset(JIANGXI_CITIES):
            raise ValueError("工单稽核地市范围无效")
    return RowScope("restricted", city_field, cities, county_field, counties)


def scope_for_department(table, fields, rule):
    if rule is None:
        return None
    try:
        return validate_scope(
            table, fields, rule["full_table"], rule["city_field"], json.loads(rule["cities_json"] or "[]"),
            rule["county_field"], json.loads(rule["counties_json"] or "[]"),
            bound_city=bool(rule["bound_city"]),
        )
    except (TypeError, ValueError):
        return None


def table_scope(conn, table, user, fields, *, schema="main") -> RowScope:
    if user["role"] == "admin":
        return RowScope("admin")
    if user["role"] not in {"viewer", "designer", "city_uploader"}:
        raise HTTPException(403, "当前账号无权访问该数据表")
    grant = conn.execute(f"""SELECT r.* FROM {schema}.table_permissions p
        LEFT JOIN {schema}.row_permissions r ON r.table_id=p.table_id AND r.department_id=p.department_id
        WHERE p.table_id=? AND p.department_id=?""", (table["id"], user["department_id"])).fetchone()
    if grant is None:
        raise HTTPException(403, "无权访问该数据表")
    scope = scope_for_department(table, fields, grant)
    if scope is None:
        raise HTTPException(403, "该数据表缺少有效的行级授权，请联系管理员")
    if scope.mode == "bound_city":
        city = user.get("city")
        if city not in JIANGXI_CITIES:
            raise HTTPException(403, "当前账号缺少有效的地市绑定")
        return replace(scope, cities=(city, city.removesuffix("市")))
    if user["role"] == "city_uploader":
        raise HTTPException(403, "当前账号无权访问该数据表")
    return scope
