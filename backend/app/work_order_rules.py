"""Work-order audit rules, independent of the website and storage."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

from .work_order_import import HEADERS, city_name, decimal, stamp, text, ticks

RULES = {
    "R01": "处理时长≥7天", "R02": "同小区坐标差异", "R03": "集中报钟",
    "R04": "凌晨报钟", "R05": "同号同类工单≥5单", "R06": "同址多个宽带号码",
    "R07": "同坐标不同楼栋", "R08": "30天同址≥5单", "R09": "施工时长过短",
    "R10": "施工时段交叉", "R11": "调度次数≥5",
}
SECOND = 1_000_000
HOUR = 3600 * SECOND
WINDOW = 720 * HOUR
UNKNOWN = "区县待核实"
REMOTE = "宽带远程销户"
COORD_RULES = ("R02", "R07")
SCHOOL_EXEMPT_RULES = ("R03", "R06", "R08", "R09", "R10")
UNKNOWN_SCHOOL = "学校名称待核实"
LIMIT = 1000


def is_replacement(raw):
    fields = ("order_type", "business_type") if "business_type" in raw else ("product", "order_type")
    return any("换机" in text(raw.get(field)) for field in fields)


def _new_broadband(raw, order_type, product):
    if "business_type" in raw:
        kind, business = order_type, text(raw["business_type"])
    else:
        # In the older export, 有线宽带 is in 产品类型 and 新装 is in 订单类型.
        kind, business = product, order_type if order_type != "有线宽带" else ""
    if kind and kind != "有线宽带":
        return False
    if not kind or not business or business == "#单元格错误":
        return None
    return "新装" in business and "千里眼" not in business


def _access_account(raw):
    return text(raw.get("access_account", raw.get("number")))


# Numeric identifiers retain their original text. These expressions apply only to address text.
_BUILDING = re.compile(r"([0-9A-Za-z一二三四五六七八九十]+)(?:号楼|#楼?|栋|幢|座|栋楼)")
_UNIT = re.compile(r"([0-9A-Za-z一二三四五六七八九十]+)单元")
_ROOM = re.compile(r"(?:房间|房号)?([A-Za-z]?\d{2,6}[A-Za-z]?)(?:室|房|户)(?!箱)")
_HOUSE = re.compile(r"(?:路|街|巷|弄|村|组|队)(\d+[A-Za-z]?)(?:号)(?!楼|栋|箱|杆|机|纤)")
_COMMUNITY = re.compile(r"([\u3400-\u9fffA-Za-z0-9·-]{2,40}?(?:住宅区|生活区|小区|花园|家园|公寓|新城|苑|公馆|府邸|住宅楼))"
                        r"(?=$|[^\u3400-\u9fff]|[东西南北一二三四五六七八九十号栋座幢])")
_DIVISION = re.compile(r"^.*?(?:街道办事处|街道|乡(?=[\u3400-\u9fff])|镇(?=[\u3400-\u9fff]))")
_SCHOOL = re.compile(r"(?:技师学院|技工学校|职业学校|校园|技校|职校|学校|学院|大学(?!生)|校区|小学|中学|高中|幼儿园|职高|中专|高专)(?:校园|校区)?")
_SCHOOL_LANDMARK = re.compile(
    r"^(?:路|大道|街|巷|城|小区|花园|住宅|科技园|产业园|创业园|(?:第[一二三四五六七八九十\d]+)?附属医院|附院"
    r"|(?:(?:[东西南北]+|正|侧)?门)?(?:对面|斜对面|旁|附近|边|后面|前面|隔壁))"
)
_SCHOOL_ADDRESS_PREFIX = re.compile(
    r"街道办事处|街道|管理处|开发区|大道|大街|(?:[国省县]道)|(?<![铁公])路|街|巷|"
    r"(?<!景德)镇|(?<!萍)乡|\d+号|[()_/：:;；,，、-]"
)
_SCHOOL_GENERIC = {
    "学校", "校园", "校区", "大学", "学院", "技校", "职校", "小学", "中学", "高中", "幼儿园",
    "职高", "中专", "高专", "技师学院", "技工学校", "职业学校", "职业技术学院", "职业学院",
}


def address_text(value, city="", county=""):
    s = unicodedata.normalize("NFKC", text(value))
    s = re.sub(r"[\s,，;；、]+", "", s)
    s = s.removeprefix("江西省")
    for prefix in (city, city.removesuffix("市"), county):
        if prefix:
            s = s.removeprefix(prefix)
    return s.replace("()", "")


def is_school_address(value):
    address = re.sub(r"[\s(),，。]+", "", unicodedata.normalize("NFKC", text(value)))
    return any(not _SCHOOL_LANDMARK.match(address[match.end():]) for match in _SCHOOL.finditer(address))


def school_address_fields(raw):
    return tuple(field for field in ("address", "standard") if is_school_address(raw.get(field)))


def school_name(raw, fields):
    # Prefer the standardized address. A named campus rolls up to its institution.
    for field in reversed(fields):
        address = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text(raw.get(field))))
        for match in _SCHOOL.finditer(address):
            if _SCHOOL_LANDMARK.match(address[match.end():]):
                continue
            kind = match[0].removesuffix("校园").removesuffix("校区")
            if not kind:
                continue
            prefix = address[:match.start()]
            boundaries = list(_SCHOOL_ADDRESS_PREFIX.finditer(prefix))
            start = boundaries[-1].end() if boundaries else 0
            if start == len(prefix) and boundaries and boundaries[-1][0] in {"路", "大道", "街", "大街", "巷"}:
                start = boundaries[-2].end() if len(boundaries)>1 else 0
            label = re.sub(r"^[0-9]+(?=[\u3400-\u9fff])", "", prefix[start:]) + kind
            if label not in _SCHOOL_GENERIC and re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9·]{3,48}",label):
                return label
    return UNKNOWN_SCHOOL


def community_name(value, city="", county=""):
    s = address_text(value, city, county)
    s = _DIVISION.sub("", s, count=1)
    m = _COMMUNITY.search(s)
    return m[1] if m else ""


def _identifier(value):
    digits = dict(zip("零一二三四五六七八九", "0123456789"))
    if re.fullmatch("[一二三四五六七八九十]+", value):
        if "十" in value:
            a, b = value.split("十", 1)
            return str(int(digits.get(a, "1")) * 10 + int(digits.get(b, "0")))
        return "".join(digits.get(c, c) for c in value)
    return (value.lstrip("0") or "0") if value.isdecimal() else value.upper()


@dataclass(frozen=True, slots=True)
class Address:
    place: str = ""
    building: str = ""
    unit: str = ""
    room: str = ""
    house: str = ""

    @property
    def exact(self):
        return bool(self.place and (self.house or (self.building and self.room)))

    @property
    def building_key(self):
        if self.place and self.building:
            return self.place, self.building
        if self.place and self.house:
            return self.place, self.house
        return None

    @property
    def label(self):
        parts = (self.place, self.building + "栋" if self.building else "",
                 self.unit + "单元" if self.unit else "", self.room + "室" if self.room else "",
                 self.house + "号" if self.house else "")
        return "".join(parts)


def parse_address(value, city="", county=""):
    s = address_text(value, city, county)
    building = _BUILDING.search(s)
    if building:
        rest = s[building.end():]
        unit = _UNIT.search(rest)
        if unit:
            rest = rest[unit.end():]
        room = _ROOM.search(rest) or re.match(r"^[-:()]*([A-Za-z]?\d{3,6}[A-Za-z]?)(?=$|[)\-/]|农村|散户)", rest)
        prefix = s[:building.start()].strip("-:/()")
        # Preserve locality and phase in the building key. Community names alone
        # cannot distinguish identically named compounds in different towns.
        place = prefix
        if not re.search(r"[\u3400-\u9fff]", place):
            place = ""
        return Address(place, _identifier(building[1]), _identifier(unit[1]) if unit else "",
                       _identifier(room[1]) if room else "")
    house = _HOUSE.search(s)
    if house:
        return Address(place=s[:house.start(1)], house=_identifier(house[1]))
    return Address(place=community_name(s) or s)


def _consistent(a: Address, b: Address):
    if a.place and b.place and a.place != b.place:
        return False
    return all(not x or not y or x == y for x, y in zip(
        (a.building, a.unit, a.room, a.house), (b.building, b.unit, b.room, b.house)))


def exact_address(raw, city, county):
    primary, backup = text(raw.get("standard")), text(raw.get("address"))
    a, b = parse_address(primary, city, county), parse_address(backup, city, county)
    if not primary:
        return (b if b.exact else None), "安装地址", ""
    if a.exact:
        if b.exact and not _consistent(a,b):
            return None, "两列地址", "标准地址与安装地址的户址信息冲突"
        # A reliably consistent unit from the backup disambiguates equal room numbers.
        if b.exact and not a.unit and b.unit and _consistent(a,b):
            return b, "安装地址", ""
        return a, "人工干预标准地址", ""
    if b.exact and a.place and a.place == b.place and _consistent(a,b):
        return b, "安装地址", ""
    return None, "两列地址", "标准地址不完整，安装地址无法一致补足"


def _coords(raw):
    lat, lon = (decimal(raw.get(k)) for k in ("lat", "lon"))
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180 or (lat == lon == 0):
        return None
    return lat, lon


@dataclass(slots=True)
class Order:
    serial: str
    city: str
    county: str
    month: str
    raw: dict
    archived: int
    clock: int | None
    ended: int | None
    address: Address | None = None
    address_source: str = ""
    community: str = ""
    building: tuple | None = None
    coords: tuple | None = None


@dataclass(slots=True)
class Evidence:
    values: dict
    members: tuple[str, ...] = ()


@dataclass(slots=True)
class Hit:
    order: Order
    reason: str
    evidence: Evidence
    values: dict = field(default_factory=dict)


@dataclass(slots=True)
class CityAudit:
    hits: dict[str, dict[str, Hit]] = field(default_factory=lambda: {r: {} for r in RULES})
    quality: list[tuple] = field(default_factory=list)
    coverage: dict = field(default_factory=lambda: defaultdict(Counter))


def _issue(result, o, fields, message, rules):
    result.quality.append((o.serial, o.county, fields, message, tuple(rules)))


def _require(result, o, field, valid, rules):
    if not valid:
        _issue(result,o,{HEADERS[field][0]:o.raw.get(field,"")},"字段缺失或格式无效",rules)
    return valid


def _single(result, month, order, rule, reason, values):
    if order.month == month:
        result.hits[rule][order.serial] = Hit(order, reason, Evidence(values))


def _group_hit(result, month, rule, rows, evidence, reason, extra=None):
    pending = result.hits[rule]
    for row in rows:
        if row.month == month and row.serial not in pending:
            pending[row.serial] = Hit(row, reason, evidence, extra(row) if extra else {})


def _format_interval(start, end):
    return {"起始时间": stamp(start), "结束时间": stamp(end), "跨度秒": (end-start)/SECOND}


def _windows(rows, key, width, label, threshold, value, result, month, rule, description=None):
    """Evaluate maximal windows. Distinct counts are monotone within a window."""
    rows.sort(key=key)
    right = 0
    counts = Counter()
    for left, row in enumerate(rows):
        initial = right
        while right < len(rows) and key(rows[right]) - key(row) <= width:
            counts[value(rows[right])] += 1
            right += 1
        # If the previous window already included this complete window, its evidence was tested.
        if (right > initial or left == 0) and len(counts) >= threshold:
            members = rows[left:right]
            if any(r.month == month and r.serial not in result.hits[rule] for r in members):
                values = _format_interval(key(row), key(members[-1]))
                values[label] = len(counts)
                if description:
                    values.update(description(row))
                _group_hit(result,month,rule,members,Evidence(values,tuple(r.serial for r in members)),
                           f"同一时间窗口{label}达到{threshold}")
        v = value(row)
        counts[v] -= 1
        if not counts[v]:
            del counts[v]


def distance(a, b):
    x, y = map(math.radians, map(float,a))
    u, v = map(math.radians, map(float,b))
    hav = math.sin((x-u)/2)**2 + math.cos(x)*math.cos(u)*math.sin((y-v)/2)**2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1, max(0,hav))))


def majority(adj, weights):
    """Maximum-weight mutually compatible set, with multiplicity capped at two."""
    def bits(mask):
        while mask:
            bit = mask & -mask
            yield bit.bit_length()-1
            mask ^= bit

    @lru_cache(maxsize=32768)
    def solve(mask):
        if not mask:
            return 0,0,1
        isolated = [i for i in bits(mask) if not adj[i]&mask]
        if isolated:
            fixed = sum(1<<i for i in isolated)
            size, chosen, ways = solve(mask ^ fixed)
            return size+sum(weights[i] for i in isolated), chosen|fixed, ways
        if all((adj[i]&mask).bit_count()==mask.bit_count()-1 for i in bits(mask)):
            top = max(weights[i] for i in bits(mask))
            matching = [i for i in bits(mask) if weights[i]==top]
            return top,1<<matching[0],min(2,len(matching))
        root = mask & -mask
        connected = root
        fringe = root
        while fringe:
            edges = 0
            for i in bits(fringe):
                edges |= adj[i]
            fringe = edges & mask & ~connected
            connected |= fringe
        if connected != mask:
            a, sa, ka = solve(connected)
            b, sb, kb = solve(mask ^ connected)
            return a+b,sa|sb,min(2,ka*kb)
        i = max(bits(mask),key=lambda v:(adj[v]&mask).bit_count())
        bit = 1<<i
        if not (adj[i]&mask):
            return weights[i], bit, 1
        a, sa, ka = solve(mask & ~bit & ~adj[i])
        b, sb, kb = solve(mask & ~bit)
        a += weights[i]
        if a > b:
            return a,sa|bit,ka
        if b > a:
            return b,sb,kb
        return a,sa|bit,2

    return solve((1<<len(weights))-1)


def _spatial(rows, result, month):
    rows.sort(key=lambda r:r.archived)
    left, right = 0, 0
    samples = Counter()
    pairs = {}
    last_state = None
    while right < len(rows):
        end = rows[right].archived
        while right < len(rows) and rows[right].archived == end:
            samples[rows[right].coords] += 1
            right += 1
        while rows[left].archived < end-WINDOW:
            point = rows[left].coords
            samples[point] -= 1
            if not samples[point]:
                del samples[point]
            left += 1
        # Compare maximal 720-hour windows, so an earlier prefix of the same
        # window cannot trigger a false tie before its majority arrives.
        if right < len(rows) and rows[right].archived-rows[left].archived <= WINDOW:
            continue
        if rows[right-1].month != month or len(samples) < 2:
            continue
        points = tuple(samples)
        weights = tuple(samples.values())
        state = tuple(zip(points, weights))
        if state == last_state:
            # The group membership and decision remain the same, but a new serial can be present.
            adjacency, good, unique, best = last_graph
        else:
            adjacency = [0]*len(points)
            for i, a in enumerate(points):
                for j in range(i):
                    b = points[j]
                    pair = (min(a,b),max(a,b))
                    if pair not in pairs:
                        pairs[pair] = distance(a,b)
                    if pairs[pair] >= LIMIT:
                        adjacency[i] |= 1<<j
                        adjacency[j] |= 1<<i
            if any(adjacency):
                best,good,unique = majority(adjacency,weights)
            else:
                best,good,unique = sum(weights),(1<<len(points))-1,1
            last_state, last_graph = state, (adjacency,good,unique,best)
        if not any(adjacency):
            continue
        size = right-left
        has_reference = unique == 1 and best*2 > size
        by_point = {p:i for i,p in enumerate(points)}
        suspect = {p for i,p in enumerate(points) if adjacency[i] and
                   (not has_reference or not (good & (1<<i)))}
        pending = [r for r in rows[left:right] if r.coords in suspect and r.month == month
                   and r.serial not in result.hits["R02"]]
        if not pending:
            continue
        members = rows[left:right]
        reference = [r.serial for r in members if has_reference and good&(1<<by_point[r.coords])]
        evidence = Evidence({**_format_interval(members[0].archived,end), "小区": rows[0].community,
                             "有效工单数":size, "最大相容组工单数":best, "多数区域唯一":has_reference,
                             "参照组流水号":reference, "超限阈值米":LIMIT},tuple(r.serial for r in members))
        for order in pending:
            i = by_point[order.coords]
            comparable = adjacency[i] & (good if has_reference else (1<<len(points))-1)
            witness = next(r for r in members if comparable & (1<<by_point[r.coords]))
            d = distance(order.coords,witness.coords)
            result.hits["R02"][order.serial] = Hit(
                order,"偏离唯一多数区域" if has_reference else "无唯一多数区域，参与超限配对",
                evidence,{"超限关联流水号":witness.serial,"距离米":round(d,3),
                          "本单经纬度":[str(x) for x in reversed(order.coords)],
                          "关联单经纬度":[str(x) for x in reversed(witness.coords)]})


def _overlaps(rows, result, month):
    rows.sort(key=lambda r:r.clock)
    active = []
    for row in rows:
        active = [r for r in active if r.ended > row.clock]
        for other in active:
            if row.month != month and other.month != month:
                continue
            if _access_account(row.raw) == _access_account(other.raw):
                continue
            if row.address == other.address and row.county == other.county:
                continue
            # Same building and room with an unspecified unit cannot prove two distinct premises.
            a,b = row.address,other.address
            same_or_unspecified_county = row.county == other.county or UNKNOWN in (row.county,other.county)
            if same_or_unspecified_county and (a.place,a.building,a.room,a.house)==(b.place,b.building,b.room,b.house) and _consistent(a,b):
                continue
            if all(r.month != month or r.serial in result.hits["R10"] for r in (row,other)):
                continue
            start, end = row.clock,min(row.ended,other.ended)
            evidence = Evidence({
                "装维账号": text(row.raw.get("account")), "重叠时段":_format_interval(start,end),
                "双方工单": [{"工单":r.serial,"接入账号":_access_account(r.raw),"地址":r.county+" "+r.address.label,
                              "地址来源":r.address_source, **_format_interval(r.clock,r.ended)} for r in (other,row)]
            },(other.serial,row.serial))
            _group_hit(result,month,"R10",(row,other),evidence,"同一装维员为不同接入账号在不同地址施工，时段重叠")
        active.append(row)


def evaluate(records: Iterable[tuple[str,str,str,dict]], month: str, *, r05_only=False):
    result = CityAudit()
    groups = {r:defaultdict(list) for r in ("R02","R03","R05","R06","R07","R08","R10")}
    for serial, city, archived_month, raw in records:
        county = text(raw.get("county")) or UNKNOWN
        if is_replacement(raw):
            if archived_month == month and not r05_only:
                result.coverage[county]["剔除换机"] += 1
            continue
        archived = ticks(raw.get("archived"))
        clock = None if r05_only else ticks(raw.get("clock"))
        ended = None if r05_only else ticks(raw.get("ended"))
        o = Order(serial,city,county,archived_month,raw,archived,clock,ended)
        target = o.month == month
        success = text(raw.get("result")) == "安装成功"
        remote = text(raw.get("order_type")) == REMOTE
        if target and not r05_only:
            result.coverage[county]["工单"] += 1
            if county == UNKNOWN:
                _issue(result,o,{"区县":""},"区县缺失，汇总归入区县待核实",RULES)
            if text(raw.get("result")) not in {"安装成功","安装失败"}:
                _require(result,o,"result",False,RULES)
            else:
                dispatch = decimal(raw.get("dispatch"))
                if _require(result,o,"dispatch",dispatch is not None and 0<=dispatch and dispatch==int(dispatch),("R11",)) and dispatch>=5:
                    _single(result,month,o,"R11","调度次数达到5次",{"调度次数":int(dispatch)})
        if not success:
            continue
        number, account, product, order_type = [text(raw.get(k)) for k in ("number","account","product","order_type")]
        if "换机" not in product:
            fields = {"接入号码":number,"订单类型":order_type,"产品类型":product}
            invalid = {field:value for field,value in fields.items() if value in ("", "#单元格错误")}
            if not invalid:
                groups["R05"][city,number,product,order_type].append(o)
                if target:
                    result.coverage[county]["R05_可参与"] += 1
            elif target:
                result.coverage[county]["R05_分组字段缺失"] += 1
                _issue(result,o,invalid,"字段缺失或格式无效",("R05",))
        if r05_only:
            continue
        school = bool(school_address_fields(raw))
        access_account = _access_account(raw)
        new_broadband = False if remote or school else _new_broadband(raw, order_type, product)
        duration_rules = ("R09", "R10") if new_broadband else ("R10",)
        if target:
            created = ticks(raw.get("created"))
            if _require(result,o,"created",created is not None,("R01",)):
                delta = archived-created
                if delta < 0:
                    _issue(result,o,{"创建时间":raw.get("created"),"归档时间":raw.get("archived")},"归档早于创建",("R01",))
                elif delta >= 168*HOUR:
                    _single(result,month,o,"R01","归档至创建的间隔达到168小时",_format_interval(created,archived))
            _require(result,o,"clock",clock is not None,("R04",) if school else ("R03","R04") if remote else ("R03","R04",*duration_rules))
            if not school:
                _require(result,o,"account",bool(account),("R03",) if remote else ("R03","R10"))
                _require(result,o,"number",bool(number),("R03","R06"))
                _require(result,o,"product",bool(product),("R06",))
            _require(result,o,"order_type",bool(order_type),("R02","R07") if school else ("R02","R06","R07","R08","R09","R10"))
            if new_broadband is None:
                result.coverage[county]["R08_R09_类型缺失"] += 1
                _issue(result,o,{"产品类型":product,"订单类型":order_type,"PBOSS业务类型":raw.get("business_type", "")},
                       "字段不足，无法确认是否为有线宽带新装",("R08","R09"))
            if clock is not None and clock%(24*HOUR)<6*HOUR:
                _single(result,month,o,"R04","报钟发生在北京时间零点至六点前",{"报钟时间":stamp(clock)})
        if not school and clock is not None and number and account:
            groups["R03"][account].append(o)
        if remote or not order_type:
            continue
        valid_access_account = bool(access_account and access_account != "#单元格错误")
        if target and not school:
            _require(result,o,"access_account" if "access_account" in raw else "number",valid_access_account,("R10",))
        if target:
            for rule in COORD_RULES:
                result.coverage[county][f"{rule}_范围"] += 1
        o.coords = _coords(raw)
        if o.coords is None:
            if target:
                empty = not text(raw.get("lat")) or not text(raw.get("lon"))
                _issue(result,o,{"纬度（维度）":raw.get("lat",""),"经度":raw.get("lon","")},"坐标缺失" if empty else "坐标无效",COORD_RULES)
                for rule in COORD_RULES:
                    result.coverage[county][f"{rule}_{'缺失' if empty else '无效'}"] += 1
        else:
            o.community = (community_name(raw.get("community") or raw.get("standard"),city,county)
                           or community_name(raw.get("address"),city,county))
            o.building = parse_address(raw.get("address"),city,county).building_key
            for rule, value in (("R02",o.community if county!=UNKNOWN else ""),("R07",o.building)):
                if value:
                    if target:
                        result.coverage[county][f"{rule}_可参与"] += 1
                elif target:
                    _issue(result,o,{"标准小区地址":raw.get("community") or raw.get("standard",""),
                                     "安装地址":raw.get("address","")},"小区或区县无法可靠识别" if rule=="R02" else "实际楼栋无法可靠识别",(rule,))
            if o.community and county!=UNKNOWN:
                groups["R02"][county,o.community].append(o)
            if o.building:
                groups["R07"][o.coords].append(o)
        if school:
            continue
        o.address,o.address_source,address_error = exact_address(raw,city,county)
        eligible_r06 = product=="有线宽带" and number and not number.startswith("9")
        if o.address:
            if eligible_r06:
                groups["R06"][county,o.address].append(o)
            if new_broadband:
                groups["R08"][county,o.address].append(o)
            if clock is not None and ended is not None and ended > clock and account and valid_access_account:
                groups["R10"][account].append(o)
        elif target:
            address_rules = ("R10",) + (("R06",) if eligible_r06 else ()) + (("R08",) if new_broadband else ())
            _issue(result,o,{"人工干预标准地址":raw.get("standard",""),"安装地址":raw.get("address","")},
                   address_error or "无法识别到独立门牌或房间",address_rules)
        if target and _require(result,o,"ended",ended is not None,duration_rules) and clock is not None:
            elapsed = ended-clock
            if elapsed < 0:
                _issue(result,o,{"报钟时间":raw.get("clock"),"最后一次上门安装结束时间":raw.get("ended")},
                       "安装结束早于报钟",duration_rules)
            elif new_broadband and elapsed <= 600*SECOND:
                _single(result,month,o,"R09","施工时长在0至10分钟内",_format_interval(clock,ended))

    order_time = lambda r:r.archived
    for rows in groups["R02"].values():
        if len(rows)>1:
            _spatial(rows,result,month)
    for account,rows in groups["R03"].items():
        _windows(rows,lambda r:r.clock,HOUR,"不同接入号码数",3,lambda r:text(r.raw.get("number")),
                 result,month,"R03",lambda r:{"装维账号":account})
    for (_,number,product,kind),rows in groups["R05"].items():
        _windows(rows,order_time,WINDOW,"不同工单数",5,lambda r:r.serial,
                 result,month,"R05",lambda r:{"接入号码":number,"产品类型":product,"订单类型":kind})
    for rule,count,label,value in (("R06",2,"不同接入号码数",lambda r:text(r.raw.get("number"))),
                                   ("R07",2,"不同楼栋数",lambda r:(r.county,r.building)),
                                   ("R08",5,"不同工单数",lambda r:r.serial)):
        for rows in groups[rule].values():
            def extra(r):
                if rule=="R07":
                    return {"坐标":[str(n) for n in reversed(r.coords)]}
                return {"具体地址":r.address.label,"地址来源":r.address_source}
            _windows(rows,order_time,WINDOW,label,count,value,result,month,rule,extra)
    for rows in groups["R10"].values():
        _overlaps(rows,result,month)
    return result
