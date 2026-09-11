from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


FUNCTIONS: dict[str, dict[str, Any]] = {
    "SUM": {"min": 1, "max": 2, "aggregate": True, "result": "number"},
    "AVG": {"min": 1, "max": 2, "aggregate": True, "result": "number"},
    "COUNT": {"min": 1, "max": 2, "aggregate": True, "result": "number"},
    "COUNT_DISTINCT": {"min": 1, "max": 2, "aggregate": True, "result": "number"},
    "MAX": {"min": 1, "max": 1, "aggregate": True, "result": "inherit"},
    "MIN": {"min": 1, "max": 1, "aggregate": True, "result": "inherit"},
    "IF": {"min": 3, "max": 3, "aggregate": False, "result": "inherit"},
    "ROUND": {"min": 1, "max": 2, "aggregate": False, "result": "number"},
    "COALESCE": {"min": 2, "max": 8, "aggregate": False, "result": "inherit"},
    "NOW": {"min": 0, "max": 0, "aggregate": False, "result": "datetime"},
    "DATEDIFF": {"min": 2, "max": 3, "aggregate": False, "result": "number"},
    "YEAR": {"min": 1, "max": 1, "aggregate": False, "result": "number"},
    "QUARTER": {"min": 1, "max": 1, "aggregate": False, "result": "number"},
    "MONTH": {"min": 1, "max": 1, "aggregate": False, "result": "number"},
    "DAY": {"min": 1, "max": 1, "aggregate": False, "result": "number"},
    "CONCAT": {"min": 2, "max": 8, "aggregate": False, "result": "text"},
    "SUBSTRING": {"min": 2, "max": 3, "aggregate": False, "result": "text"},
    "TRIM": {"min": 1, "max": 1, "aggregate": False, "result": "text"},
    "REPLACE": {"min": 3, "max": 3, "aggregate": False, "result": "text"},
    "PERCENT_OF_TOTAL": {"min": 1, "max": 1, "aggregate": True, "result": "number"},
}

DISPLAY_FORMATS = {"number", "percent", "currency", "text", "date", "datetime", "duration"}
AGGREGATES = {name for name, spec in FUNCTIONS.items() if spec["aggregate"]}
TOKEN_RE = re.compile(
    r"\s*(?:(?P<bracket>\[[^\]]+\])|(?P<number>\d+(?:\.\d+)?)|(?P<string>'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")|"
    r"(?P<op><=|>=|!=|==|[+\-*/<>=(),])|(?P<identifier>[\w\u4e00-\u9fff.]+))",
    re.UNICODE,
)


class FormulaError(ValueError):
    def __init__(self, message: str, position: int | None = None):
        super().__init__(message)
        self.message = message
        self.position = position


@dataclass
class Token:
    kind: str
    value: str
    position: int


def tokenize(expression: str) -> list[Token]:
    tokens: list[Token] = []
    position = 0
    while position < len(expression):
        match = TOKEN_RE.match(expression, position)
        if not match:
            raise FormulaError(f"无法识别的字符“{expression[position]}”", position)
        kind = match.lastgroup or ""
        value = match.group(kind)
        tokens.append(Token(kind, value, match.start(kind)))
        position = match.end()
    tokens.append(Token("eof", "", len(expression)))
    return tokens


class Parser:
    def __init__(self, expression: str, fields: dict[str, str]):
        self.expression = expression
        self.tokens = tokenize(expression)
        self.fields = fields
        self.index = 0
        self.references: set[str] = set()

    @property
    def current(self) -> Token:
        return self.tokens[self.index]

    def advance(self) -> Token:
        token = self.current
        self.index += 1
        return token

    def accept(self, value: str) -> bool:
        if self.current.value.upper() == value.upper():
            self.advance()
            return True
        return False

    def expect(self, value: str) -> None:
        if not self.accept(value):
            raise FormulaError(f"这里需要“{value}”", self.current.position)

    def parse(self) -> dict[str, Any]:
        if not self.expression.strip():
            raise FormulaError("公式不能为空", 0)
        node = self.parse_or()
        if self.current.kind != "eof":
            raise FormulaError(f"“{self.current.value}”出现在了不正确的位置", self.current.position)
        return node

    def parse_or(self) -> dict[str, Any]:
        node = self.parse_and()
        while self.current.value.upper() in {"OR", "或者"}:
            self.advance()
            node = {"type": "binary", "op": "OR", "left": node, "right": self.parse_and()}
        return node

    def parse_and(self) -> dict[str, Any]:
        node = self.parse_compare()
        while self.current.value.upper() in {"AND", "并且"}:
            self.advance()
            node = {"type": "binary", "op": "AND", "left": node, "right": self.parse_compare()}
        return node

    def parse_compare(self) -> dict[str, Any]:
        node = self.parse_add()
        while self.current.value in {"=", "==", "!=", "<", "<=", ">", ">="}:
            op = self.advance().value
            node = {"type": "binary", "op": "=" if op == "==" else op, "left": node, "right": self.parse_add()}
        return node

    def parse_add(self) -> dict[str, Any]:
        node = self.parse_multiply()
        while self.current.value in {"+", "-"}:
            op = self.advance().value
            node = {"type": "binary", "op": op, "left": node, "right": self.parse_multiply()}
        return node

    def parse_multiply(self) -> dict[str, Any]:
        node = self.parse_unary()
        while self.current.value in {"*", "/"}:
            op = self.advance().value
            node = {"type": "binary", "op": op, "left": node, "right": self.parse_unary()}
        return node

    def parse_unary(self) -> dict[str, Any]:
        if self.current.value in {"+", "-"}:
            op = self.advance().value
            return {"type": "unary", "op": op, "value": self.parse_unary()}
        if self.current.value.upper() in {"NOT", "非"}:
            self.advance()
            return {"type": "unary", "op": "NOT", "value": self.parse_unary()}
        return self.parse_primary()

    def parse_primary(self) -> dict[str, Any]:
        token = self.current
        if token.kind == "number":
            self.advance()
            return {"type": "literal", "value": float(token.value) if "." in token.value else int(token.value)}
        if token.kind == "string":
            self.advance()
            return {"type": "literal", "value": token.value[1:-1]}
        if self.accept("("):
            node = self.parse_or()
            self.expect(")")
            return node
        if token.kind in {"identifier", "bracket"}:
            name = self.advance().value
            if token.kind == "bracket":
                normalized = name[1:-1]
                if normalized not in self.fields:
                    raise FormulaError(f"找不到字段“{normalized}”", token.position)
                self.references.add(normalized)
                return {"type": "field", "name": normalized}
            upper = name.upper()
            if self.accept("("):
                if upper not in FUNCTIONS:
                    raise FormulaError(f"不支持函数“{name}”", token.position)
                args: list[dict[str, Any]] = []
                if not self.accept(")"):
                    while True:
                        args.append(self.parse_or())
                        if self.accept(")"):
                            break
                        self.expect(",")
                spec = FUNCTIONS[upper]
                if not spec["min"] <= len(args) <= spec["max"]:
                    expected = str(spec["min"]) if spec["min"] == spec["max"] else f"{spec['min']}～{spec['max']}"
                    raise FormulaError(f"{upper} 需要 {expected} 个参数，目前有 {len(args)} 个", token.position)
                return {"type": "function", "name": upper, "args": args}
            normalized = name.removeprefix("[").removesuffix("]")
            if upper in {"TRUE", "FALSE"}:
                return {"type": "literal", "value": upper == "TRUE"}
            if normalized not in self.fields:
                raise FormulaError(f"找不到字段“{normalized}”", token.position)
            self.references.add(normalized)
            return {"type": "field", "name": normalized}
        if token.kind == "eof":
            raise FormulaError("公式尚未结束，请补充字段、数值或右括号", token.position)
        raise FormulaError(f"“{token.value}”前后缺少必要内容", token.position)


def walk(node: dict[str, Any]):
    yield node
    for key in ("left", "right", "value"):
        child = node.get(key)
        if isinstance(child, dict):
            yield from walk(child)
    for child in node.get("args", []):
        yield from walk(child)


def infer_type(node: dict[str, Any], fields: dict[str, str]) -> str:
    kind = node["type"]
    if kind == "field":
        return fields.get(node["name"], "text")
    if kind == "literal":
        value = node["value"]
        return "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "text"
    if kind == "unary":
        return "boolean" if node["op"] == "NOT" else infer_type(node["value"], fields)
    if kind == "binary":
        if node["op"] in {"=", "!=", "<", "<=", ">", ">=", "AND", "OR"}:
            return "boolean"
        return "number"
    spec = FUNCTIONS[node["name"]]
    if spec["result"] == "inherit" and node["args"]:
        return infer_type(node["args"][1] if node["name"] == "IF" else node["args"][0], fields)
    return spec["result"]


def validate_formula(
    expression: str,
    fields: dict[str, str],
    display_format: str = "number",
    calculation_level: str = "aggregate",
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    if display_format not in DISPLAY_FORMATS:
        errors.append({"message": f"不支持显示格式“{display_format}”", "position": None})
    try:
        parser = Parser(expression, fields)
        ast = parser.parse()
        nodes = list(walk(ast))
        contains_aggregate = any(n.get("type") == "function" and n.get("name") in AGGREGATES for n in nodes)
        nested_aggregate = False
        for node in nodes:
            if node.get("type") == "function" and node.get("name") in AGGREGATES:
                if any(
                    child is not node and child.get("type") == "function" and child.get("name") in AGGREGATES
                    for arg in node.get("args", []) for child in walk(arg)
                ):
                    nested_aggregate = True
                    break
        if nested_aggregate:
            errors.append({"message": "聚合函数不能直接嵌套，请先保存中间指标再组合", "position": None})
        if calculation_level == "aggregate" and not contains_aggregate:
            errors.append({"message": "汇总指标至少需要一个 SUM、COUNT、AVG 等聚合函数", "position": None})
        if calculation_level == "row" and contains_aggregate:
            errors.append({"message": "逐行计算不能使用聚合函数", "position": None})
        result_type = infer_type(ast, fields)
        if display_format in {"percent", "currency", "duration"} and result_type != "number":
            errors.append({"message": "当前显示格式只适用于数值结果", "position": None})
        if display_format in {"date", "datetime"} and result_type not in {"date", "datetime"}:
            errors.append({"message": "日期显示格式需要公式返回日期或日期时间", "position": None})
        if any(n.get("type") == "binary" and n.get("op") == "/" for n in nodes):
            warnings.append("除数为 0 时系统将显示“--”")
        return {
            "valid": not errors,
            "ast": ast,
            "references": sorted(parser.references),
            "result_type": result_type,
            "errors": errors,
            "warnings": warnings,
            "preview": expression.strip(),
        }
    except FormulaError as exc:
        errors.append({"message": exc.message, "position": exc.position})
        return {
            "valid": False,
            "ast": None,
            "references": [],
            "result_type": None,
            "errors": errors,
            "warnings": warnings,
            "preview": expression.strip(),
        }


def quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def compile_sql(node: dict[str, Any], field_map: dict[str, str]) -> tuple[str, list[Any]]:
    kind = node["type"]
    if kind == "literal":
        return "?", [node["value"]]
    if kind == "field":
        if node["name"] not in field_map:
            raise FormulaError(f"字段“{node['name']}”已不存在")
        return quote_identifier(field_map[node["name"]]), []
    if kind == "unary":
        expression, params = compile_sql(node["value"], field_map)
        return f"({node['op']} {expression})", params
    if kind == "binary":
        left, left_params = compile_sql(node["left"], field_map)
        right, right_params = compile_sql(node["right"], field_map)
        if node["op"] == "/":
            return f"(CAST({left} AS REAL) / NULLIF({right}, 0))", left_params + right_params
        return f"({left} {node['op']} {right})", left_params + right_params
    name = node["name"]
    compiled = [compile_sql(arg, field_map) for arg in node.get("args", [])]
    sql_args = [item[0] for item in compiled]
    params = [param for item in compiled for param in item[1]]
    if name == "COUNT_DISTINCT":
        if len(sql_args) == 1:
            return f"COUNT(DISTINCT {sql_args[0]})", params
        return f"COUNT(DISTINCT CASE WHEN {sql_args[1]} THEN {sql_args[0]} END)", params
    if name == "COUNT":
        if len(sql_args) == 1:
            return f"COUNT({sql_args[0]})", params
        return f"SUM(CASE WHEN {sql_args[1]} THEN 1 ELSE 0 END)", params
    if name in {"SUM", "AVG"} and len(sql_args) == 2:
        return f"{name}(CASE WHEN {sql_args[1]} THEN {sql_args[0]} END)", params
    if name in {"SUM", "AVG", "MAX", "MIN", "ROUND", "COALESCE", "TRIM", "REPLACE"}:
        return f"{name}({', '.join(sql_args)})", params
    if name == "NOW":
        return "datetime('now', 'localtime')", []
    if name == "IF":
        return f"CASE WHEN {sql_args[0]} THEN {sql_args[1]} ELSE {sql_args[2]} END", params
    if name == "DATEDIFF":
        return f"CAST(julianday({sql_args[1]}) - julianday({sql_args[0]}) AS INTEGER)", params
    if name in {"YEAR", "MONTH", "DAY"}:
        fmt = {"YEAR": "%Y", "MONTH": "%m", "DAY": "%d"}[name]
        return f"CAST(strftime('{fmt}', {sql_args[0]}) AS INTEGER)", params
    if name == "QUARTER":
        return f"((CAST(strftime('%m', {sql_args[0]}) AS INTEGER) - 1) / 3 + 1)", params
    if name == "CONCAT":
        return "(" + " || ".join(f"COALESCE({value}, '')" for value in sql_args) + ")", params
    if name == "SUBSTRING":
        return f"substr({', '.join(sql_args)})", params
    if name == "PERCENT_OF_TOTAL":
        return f"(CAST({sql_args[0]} AS REAL) / NULLIF(SUM({sql_args[0]}) OVER (), 0))", params
    raise FormulaError(f"函数“{name}”暂不能执行")
