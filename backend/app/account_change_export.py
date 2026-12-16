"""Streaming workbooks for the account-change audit."""
from __future__ import annotations

import json

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import account_change_audit as audit


class Sheet:
    def __init__(self, book, title, headers):
        self.book, self.title, self.headers = book, title, headers
        self.index = 0
        self.count = 0
        self._open()

    def _open(self):
        self.index += 1
        self.sheet = self.book.create_sheet(self.title if self.index == 1 else f"{self.title}({self.index})")
        self.sheet.freeze_panes = "C2"
        for i, label in enumerate(self.headers, 1):
            self.sheet.column_dimensions[get_column_letter(i)].width = min(32, max(14, len(label)*2+4))
        cells = []
        for label in self.headers:
            cell = self._cell(label)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="164D8E")
            cells.append(cell)
        self.sheet.append(cells)
        self.count = 1

    def _cell(self, value):
        if isinstance(value, str):
            cell = WriteOnlyCell(self.sheet, value=ILLEGAL_CHARACTERS_RE.sub("", value)[:32767])
            cell.data_type = "s"
            return cell
        return WriteOnlyCell(self.sheet, value=value)

    def finish(self):
        self.sheet.auto_filter.ref = f"A1:{get_column_letter(len(self.headers))}{self.count}"

    def push(self, row):
        if self.count == 1_048_576:
            self.finish()
            self._open()
        self.sheet.append([self._cell(value) for value in row])
        self.count += 1


def verify_kind(scope, kind):
    if kind not in {"summary", "hits", "room", "quality"}:
        raise HTTPException(422, "请选择导出类型")
    if scope.mode != "admin" and kind != "summary":
        raise HTTPException(403, "只有管理员可导出稽核明细")


def _summary_rows(conn, args, scope, group):
    result_id, city, county = (args[key] for key in ("result_id", "city", "county"))
    if scope.mode != "admin" or (county and not city):
        return audit._statistics(conn, result_id, scope, city, county, group=group)
    where, values = audit.clauses(scope, city, county if group != "city" else "")
    geography = {
        "city": "city<>'' AND county=''",
        "county": "city<>'' AND county<>''",
        "": "city=? AND county=?",
    }
    if group == "city" and county:
        # A city row for a county filter must use that county's counts.
        return [{**row, "county": ""} for row in _summary_rows(conn, args, scope, "county")]
    if not group:
        where, values = "1=1", [city, county]
    rows = conn.execute(f"""SELECT data FROM ac_summary
        WHERE result_id=? AND {where} AND {geography[group]} ORDER BY city,county""", (result_id, *values))
    return [json.loads(row[0]) for row in rows]


def _summary_sheet(workbook, conn, args, scope, title, label, total):
    columns = ("accounts", "offline", "offline0", "offline1", "offline2", "drift", "drift0", "drift1",
               "drift2", "crosssn", "lost", "abnormal")
    headers = ("地市", "区县", "区域变化账号数", "疑似线下移机", "移机跨地市", "移机同市跨区县",
               "移机同市同区县", "疑似账号漂移", "漂移跨地市", "漂移同市跨区县", "漂移同市同区县",
               "不同地市使用同一SN登陆", "疑似终端遗失", "异常账号总数", "移机占比", "漂移占比", "遗失占比", "总异常占比")
    rows = _summary_rows(conn, args, scope, label)
    sheet = Sheet(workbook,title,headers)
    result = [*rows, *({**r,"city": "范围合计"} for r in total)]
    for row in result:
        rates = [f"{row[k]/row['accounts']:.2%}" if row["accounts"] else "—"
                 for k in ("offline","drift","lost","abnormal")]
        sheet.push([row["city"],row["county"],*(row.get(k,0) for k in columns),*rates])
    sheet.finish()
    return len(result)


def make_file(args, user, scope, path, platform, progress):
    verify_kind(scope,args["kind"])
    workbook = Workbook(write_only=True)
    count = 0
    with audit.connect(platform) as conn:
        conn.execute("BEGIN")
        row = audit.result_row(conn,args["result_id"],scope)
        spec = json.loads(row["manifest"])
        title = Sheet(workbook,"导出说明",["项目","内容"])
        for name, value in (("结果版本",row["id"]),("变化月份",spec["month"]),("规则版本",spec["rule"]),
                            ("工单归档范围",f"{spec['start']} 至 {spec['end']}"),
                            ("观测区间",f"{spec['before_date']} 00:00 至 {spec['after_date']} 00:00（北京时间）"),
                            ("统计范围",args["city"]+" "+args["county"] if args["city"] else "当前账号授权范围")):
            title.push([name,value])
        title.finish()
        progress("生成工作簿")
        if args["kind"] == "summary":
            total = _summary_rows(conn, args, scope, "")
            count += _summary_sheet(workbook,conn,args,scope,"地市汇总","city",total)
            count += _summary_sheet(workbook,conn,args,scope,"区县汇总","county",total)
            if scope.mode == "admin":
                progress("写入异常账号明细")
                count += _details(workbook, conn, {**args, "metric": "abnormal", "keyword": ""}, scope,
                                  include_orders=False)
        elif args["kind"] == "hits":
            count = _details(workbook,conn,args,scope)
        else:
            count = _quality(workbook,conn,args,scope)
    workbook.save(path)
    return count


def _details(workbook, conn, args, scope, *, include_orders=True):
    common, where, params = audit._candidate_sql(scope,args["result_id"],args["city"],args["county"],
                                               args["metric"],args["keyword"])
    fields = ("account","before_city","before_county","before_ip","before_sn","city","county","after_ip","after_sn")
    sheet = Sheet(workbook,"异常账号明细",["明细编号",*(audit.CHANGES[k][0] for k in fields),
                  "变更前机房","变更后机房","命中指标","判定依据","变动来源"])
    orders = Sheet(workbook,"关联工单",["地市","区县","账号","工单流水号","归档月份","类型","产品","订单类型",
                   "业务类型","安装结果","光猫编号","所用时间字段","所用时间","原始来源"]) if include_orders else None
    count = 0
    rows = conn.execute(f"""{common} SELECT c.*,r.raw FROM grouped g
        JOIN candidate c USING(account) JOIN ac_row r ON r.id=c.row_id WHERE {where} ORDER BY c.row_id""", params)
    exported = set()
    for row in rows:
        raw = json.loads(row["raw"])
        hit = conn.execute("SELECT rule,detail FROM ac_hit WHERE result_id=? AND row_id=? ORDER BY rule",
                           (args["result_id"],row["row_id"])).fetchall()
        sheet.push([f"AC-{row['row_id']}",*(raw.get(k,"") for k in fields),row["room_before"],row["room_after"],
                    "、".join(audit.RULES[h[0]] for h in hit),"；".join(h[1] for h in hit),
                    audit.dump(audit._origins(conn,row["row_id"],True))])
        count += 1
        identity = (row["account"],row["city"])
        if orders is not None and identity not in exported:
            exported.add(identity)
            for item in conn.execute("""SELECT raw FROM ac_order WHERE result_id=? AND account=? AND city=?
                                     ORDER BY order_id""", (args["result_id"],*identity)):
                evidence = json.loads(item[0])
                orders.push([evidence["city"],evidence["county"],row["account"],*(evidence.get(k,"") for k in
                             ("serial","month","kind","product","order_type","business_type","result","modem",
                              "time_field","used_time")),audit.dump(evidence["sources"])])
                count += 1
    sheet.finish()
    if orders is not None:
        orders.finish()
    return count


def _quality(workbook, conn, args, scope):
    where, params = audit.clauses(scope,args["city"],args["county"],"r.")
    rows = conn.execute(f"""SELECT q.row_id,q.reason,r.account,r.city,r.county,r.raw FROM ac_quality q
                          JOIN ac_row r ON r.id=q.row_id WHERE q.result_id=? AND q.kind=? AND {where}
                          ORDER BY q.row_id,q.reason""", (args["result_id"],args["kind"],*params))
    sheet = Sheet(workbook,"机房匹配异常" if args["kind"]=="room" else "数据质量异常",
                  ["明细编号","地市","区县","账号","原因","原始字段","来源"])
    count = 0
    for count, row in enumerate(rows,1):
        sheet.push([f"AC-{row['row_id']}",row["city"],row["county"],row["account"],row["reason"],row["raw"],
                    audit.dump(audit._origins(conn,row["row_id"],True))])
    sheet.finish()
    return count
