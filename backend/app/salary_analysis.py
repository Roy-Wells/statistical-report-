"""Shared, read-only salary statistics for the web and WeChat clients."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import json
import math
import re
import statistics
from typing import Any

from fastapi import HTTPException

from .db import connection, now_text, audit
from .payroll_service import JIANGXI_CITIES, PAYROLL_HEADERS

CATS = {'家客装维人员': '装维', '驻地网人员': '驻地网', '后台人员': '后台', '管理员': '管理人员'}
FRONT = {'家客装维人员', '驻地网人员'}
NET, MAINT, GROSS, INS = '实发工资（银行流水）', '维护实际收入', '应发工资', '公司应缴保险费（元）'
ORDER = '装移机工单总数'
HOUSE = PAYROLL_HEADERS[12:15]
MONEY = PAYROLL_HEADERS[16:28]


def scope(conn, user):
    if user['role'] == 'admin':
        return list(JIANGXI_CITIES)
    if user['role'] == 'city_uploader' and user.get('city') in JIANGXI_CITIES:
        return [user['city']]
    if user['role'] in {'viewer', 'designer'}:
        grant = conn.execute('SELECT city FROM salary_analysis_permissions WHERE user_id=?', (user['id'],)).fetchone()
        if grant and grant['city'] in JIANGXI_CITIES:
            return [grant['city']]
    raise HTTPException(403, '暂无薪酬分析权限，请联系管理员授权')


def months_between(start, end):
    def parse(v):
        if not isinstance(v, str) or not re.fullmatch(r'[0-9]{6}', v) or not 1 <= int(v[4:]) <= 12 or not 1900 <= int(v[:4]) <= 2199:
            raise HTTPException(422, '月份须为有效的YYYYMM')
        return int(v[:4]) * 12 + int(v[4:]) - 1
    a, b = parse(start), parse(end)
    if b < a or b - a >= 60:
        raise HTTPException(422, '请选择有效起止月份（最多60个月）')
    return [f'{i//12:04}{i%12+1:02}' for i in range(a, b+1)]


def context(user):
    with connection() as conn:
        cities = scope(conn, user)
        q = ','.join('?' for _ in cities)
        months = [r[0] for r in conn.execute(f'''SELECT month FROM payroll_submissions WHERE city IN ({q}) AND status='passed' AND is_current=1
            UNION SELECT month FROM settlement_fees WHERE city IN ({q}) ORDER BY month''', cities+cities) if re.fullmatch(r'\d{6}', r[0]) and 1 <= int(r[0][4:]) <= 12]
        this_month = now_text()[:7].replace('-', '')
        end = months[-1] if months else this_month
        start = max(months[0], end[:4]+'01') if months else end
        return {'cities': cities, 'can_select_city': user['role']=='admin', 'default_start': start, 'default_end': end, 'available_months': months}


def permissions(user):
    with connection() as conn:
        return [dict(r) for r in conn.execute('''SELECT u.id,u.username,u.display_name,u.role,u.city AS bound_city,p.city AS grant_city
            FROM users u LEFT JOIN salary_analysis_permissions p ON p.user_id=u.id
            WHERE u.role IN ('viewer','designer') AND u.status='active' ORDER BY u.display_name''')]


def save_permission(user, user_id, city):
    if city is not None and city not in JIANGXI_CITIES:
        raise HTTPException(422, '请选择江西地市')
    with connection() as conn:
        row = conn.execute('SELECT role,status FROM users WHERE id=?', (user_id,)).fetchone()
        if not row or row['role'] not in {'viewer','designer'} or row['status'] != 'active':
            raise HTTPException(422, '仅可授权启用的普通查看者或报表设计者')
        if city is None:
            conn.execute('DELETE FROM salary_analysis_permissions WHERE user_id=?', (user_id,))
        else:
            conn.execute('INSERT INTO salary_analysis_permissions VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET city=excluded.city,created_by=excluded.created_by,updated_at=excluded.updated_at', (user_id,city,user['id'],now_text()))
        audit(conn,user=user,action='salary_analysis.permission',object_type='user',object_id=user_id,summary=f'薪酬分析授权：{city or "撤销"}')
    return {'success': True}


def number(v):
    try:
        n = Decimal(str(v))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def avg(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return float(sum(vals)/len(vals)) if vals else None


def total(rows, key):
    return sum((r[key] for r in rows), Decimal(0)) if rows else None


def ratio(a,b):
    return float(a/b*100) if a is not None and b not in (None,0) else None


def quantile(values, p):
    if not values: return None
    vals = sorted(float(v) for v in values)
    i = (len(vals)-1)*p
    lo, hi = math.floor(i), math.ceil(i)
    return vals[lo]+(vals[hi]-vals[lo])*(i-lo)


def report(user, start, end, city=None, *, mobile=False):
    selected = months_between(start,end)
    with connection() as conn:
        conn.execute('BEGIN')
        allowed = scope(conn,user)
        if city and city != 'all' and city not in allowed:
            raise HTTPException(403, '无权查看该地市薪酬分析')
        if city == 'all' and user['role'] != 'admin':
            raise HTTPException(403, '无权查看全省薪酬分析')
        cities = [city] if city and city != 'all' else allowed
        cq, mq = ','.join('?' for _ in cities), ','.join('?' for _ in selected)
        params = cities+selected
        submissions = defaultdict(list)
        for row in conn.execute(f'''SELECT s.id,s.city,s.month,s.total_rows,s.template_version,s.completed_at,COUNT(r.id) actual_rows
            FROM payroll_submissions s LEFT JOIN payroll_records r ON r.submission_id=s.id AND r.city=s.city AND r.month=s.month
            WHERE s.status='passed' AND s.is_current=1 AND s.city IN ({cq}) AND s.month IN ({mq}) GROUP BY s.id''',params):
            submissions[row['city'],row['month']].append(row)
        fee_rows = {(r['city'],r['month']):r for r in conn.execute(f'SELECT city,month,amount_cents,updated_at FROM settlement_fees WHERE city IN ({cq}) AND month IN ({mq})',params)}
        fees = {k:Decimal(r['amount_cents'])/100 for k,r in fee_rows.items()}
        coverage, complete, ids = [], [], []
        for m in selected:
            cells = []
            for c in cities:
                s = submissions[c,m]
                salary_ok = len(s)==1 and s[0]['total_rows']>0 and s[0]['total_rows']==s[0]['actual_rows']
                fee_ok = (c,m) in fees
                cells.append({'city':c,'salary':salary_ok,'settlement':fee_ok,'rows':s[0]['actual_rows'] if len(s)==1 else None,'complete':salary_ok and fee_ok,'template_version':s[0]['template_version'] if salary_ok else None,'salary_updated_at':s[0]['completed_at'] if salary_ok else None,'settlement_updated_at':fee_rows[c,m]['updated_at'] if fee_ok else None})
            ok = all(x['complete'] for x in cells)
            coverage.append({'month':m,'complete':ok,'cities':cells})
            if ok:
                complete.append(m)
                ids.extend(submissions[c,m][0]['id'] for c in cities)
        result = {'ready':False,'scope':cities[0] if len(cities)==1 else '江西省','cities':cities,'selected_months':selected,'included_months':complete,'coverage':coverage,'generated_at':now_text(),'formula_version':'salary-analysis-v1.1','reason':'没有薪酬与结算均完整的月份'}
        if not complete: return result
        raw = []
        # Bounded parameters and consistent read snapshot, even for long windows.
        for offset in range(0,len(ids),400):
            chunk=ids[offset:offset+400]
            for row in conn.execute(f"SELECT r.city,r.month,r.data_json FROM payroll_records r JOIN payroll_submissions s ON s.id=r.submission_id AND s.city=r.city AND s.month=r.month WHERE r.submission_id IN ({','.join('?' for _ in chunk)})",chunk):
                if row['city'] not in cities or row['month'] not in complete: continue
                raw.append((row['city'],row['month'],json.loads(row['data_json'])))
    data=[]; excluded=0; invalid=0
    for c,m,r in raw:
        category=str(r.get('人员类别') or '').strip()
        if category not in CATS:
            excluded+=1; continue
        row={'city':c,'month':m,'category':category,'district':str(r.get('区县') or '未填').strip(),'position':str(r.get('职位') or '未填').strip(), 'id':str(r.get('代维系统ID') or '').strip(),'status':str(r.get('在职状态') or '').strip(),'hire':str(r.get('入职时间') or '')}
        row.update({k:number(r.get(k)) for k in MONEY+[ORDER]+HOUSE})
        if any(row[k] is None for k in MONEY): invalid+=1
        row['households']=sum(row[k] for k in HOUSE) if all(row[k] is not None for k in HOUSE) else None
        row['salary_cost']=row[MAINT]+row[INS] if row[MAINT] is not None and row[INS] is not None else None
        data.append(row)
    if invalid or not data:
        result['reason']='纳入类别存在缺失或无效金额，请检查有效薪酬数据' if invalid else '完整月份没有四类有效薪酬记录'
        result['invalid_money_rows']=invalid
        return result
    n=len(complete); groups=defaultdict(list); monthly=defaultdict(list); by_city=defaultdict(list)
    for r in data:
        groups[r['city'],r['month'],r['category']].append(r); monthly[r['month']].append(r); by_city[r['city']].append(r)
    ids_count=Counter((r['month'],r['id']) for r in data if r['id'])
    missing=sum(not r['id'] for r in data); conflicts=sum(v for v in ids_count.values() if v>1)
    identity_ok=not missing and not conflicts
    fee_total=sum(fees[c,m] for c in cities for m in complete)
    metrics={'headcount':len(data)/n,'real':avg(data,NET),'maint':avg(data,MAINT),'ying':avg(data,GROSS),'settle':float(fee_total/n),'person_months':len(data)}
    trends=[{'month':m,'headcount':len(monthly[m]),'real':avg(monthly[m],NET),'maint':avg(monthly[m],MAINT),'ying':avg(monthly[m],GROSS),'settle':float(sum(fees[c,m] for c in cities)),**{label:sum(r['category']==k for r in monthly[m]) for k,label in CATS.items()}} for m in complete]
    categories=[]
    for k,label in CATS.items():
        sub=[r for r in data if r['category']==k]
        categories.append({'label':label,'count':len(sub)/n,'share':sum(sum(r['category']==k for r in monthly[m])/len(monthly[m])*100 for m in complete if monthly[m])/sum(bool(monthly[m]) for m in complete),'real':avg(sub,NET),'maint':avg(sub,MAINT)})
    city_rows=[]; front_rates={}; home_rates={}
    for c in cities:
        home=[r for r in by_city[c] if r['category']=='家客装维人员']; front=[r for r in by_city[c] if r['category'] in FRONT]
        home_rate=sum(r[ORDER] is None for r in home)/len(home) if home else None
        front_rate=sum(r[ORDER] is None for r in front)/len(front) if front else None
        home_rates[c]=home_rate; front_rates[c]=front_rate
        city_rows.append({'city':c,'count':len(home)/n,'records':len(home),'real':avg(home,NET),'ying':avg(home,GROSS),'maint':avg(home,MAINT),'order':avg(home,ORDER) if home_rate is not None and home_rate<=.5 else None,'households':avg(home,'households'),'missing_rate':home_rate,'base_pct':ratio(total(home,'存量底薪'),total(home,GROSS)),'perf_pct':ratio(total(home,'按次绩效'),total(home,GROSS))})
    city_rows.sort(key=lambda r:-(r['ying'] if r['ying'] is not None else -math.inf))
    structure=[{'label':label,'avg':avg(data,k),'pct':ratio(total(data,k),total(data,GROSS)),'subtotal':k==MAINT} for label,k in [('包干薪酬','存量底薪'),('按次薪酬','按次绩效'),('当月补贴','当月补贴'),('当月奖惩','当月奖惩'),('随销收入','随销收入'),('看护收入','看护收入'),('维护实际收入',MAINT)]]
    def settle_row(cs,label):
        den=sum(fees[c,m] for c in cs for m in complete)
        def num(cats):
            if any(not groups[c,m,k] for c in cs for m in complete for k in cats): return None
            return sum(total(groups[c,m,k],'salary_cost') for c in cs for m in complete for k in cats)
        whole=num(CATS); front=num(FRONT)
        values={v:ratio(num([k]),den) for k,v in CATS.items()}; values.update({'一线':ratio(front,den),'total':ratio(whole,den)})
        notes=[]
        if not den: notes.append('分母为零')
        if whole is None: notes.append('类别或月份不齐')
        if any(v is not None and v>100 for v in values.values()): notes.append('比率超过100%，需复核')
        return {'city':label,**values,'numerator':float(whole/n) if whole is not None else None,'denominator':float(den/n),'note':'；'.join(notes) or '同范围同周期'}
    settlement=[settle_row([c],c) for c in cities]
    if len(cities)>1: settlement.insert(0,settle_row(cities,'江西省'))
    home=[r for r in data if r['category']=='家客装维人员']
    dashboard_kpi=dict(metrics) if len(cities)>1 else {'headcount':len(home)/n,'real':avg(home,NET),'maint':avg(home,MAINT),'ying':avg(home,GROSS),'settle':metrics['settle'],'person_months':len(home)}
    dashboard_kpi['front_pct']=settlement[0]['一线']
    dashboard_trends=[]
    for m in complete:
        h=[r for r in monthly[m] if r['category']=='家客装维人员']
        dashboard_trends.append({'month':m,'headcount':len(h),'real':avg(h,NET),'maint':avg(h,MAINT),'ying':avg(h,GROSS),'settle':float(sum(fees[c,m] for c in cities))})
    tiers=None
    if all(r[NET]>=0 for r in data):
        tiers=[]
        for label,lo,hi in [('低于3000',0,3000),('3000–4999',3000,5000),('5000–7999',5000,8000),('8000–11999',8000,12000),('12000及以上',12000,None)]:
            count=sum(r[NET]>=lo and (hi is None or r[NET]<hi) for r in data)
            tiers.append({'label':label,'count':count,'monthly_count':count/n,'pct':count/len(data)*100})
    leave=[r for r in data if r['status']=='离职']; by_id={r['id']:r for r in leave}
    stability={'leave_records':len(leave),'leave_n':len(by_id) if identity_ok else None,'leave_real':avg(leave,NET),'new_leave_pct':sum(r['hire'][:4].isdigit() and int(r['hire'][:4])>=2023 for r in by_id.values())/len(by_id)*100 if identity_ok and by_id else None}
    stability['monthly']=[{'month':m,'records':sum(r['status']=='离职' for r in monthly[m])} for m in complete]
    quality={'excluded_records':excluded,'missing_ids':missing,'conflicting_id_records':conflicts,'identity_ok':identity_ok,'home_missing_rates':home_rates,'front_missing_rates':front_rates,'raw_records':len(raw)}
    result.update(ready=True,reason=None,kpi=metrics,dashboard_kpi=dashboard_kpi,dashboard_trends=dashboard_trends,trends=trends,categories=categories,city_rows=city_rows,structure=structure,settlement=settlement,tiers=tiers,quantiles={f'P{p}':quantile([r[NET] for r in data],p/100) for p in (10,25,50,75,90)},positions=[{'label':k,'count':v/n} for k,v in Counter(r['position'] for r in data).most_common(10)],stability=stability,quality=quality)
    if mobile: return result
    eligible=[r for r in data if r['category'] in FRONT and front_rates[r['city']] is not None and front_rates[r['city']]<=.5]
    districts=defaultdict(list)
    for r in eligible: districts[r['city'],r['district']].append(r)
    counties=[{'city':c,'district':d,'order':round(avg(rs,ORDER),1),'maint':round(avg(rs,MAINT)),'records':len(rs)} for (c,d),rs in districts.items() if avg(rs,ORDER) is not None]
    anomalies=None
    if len(counties)>5:
        order=[r['order'] for r in counties]; maint=[r['maint'] for r in counties]; anomalies=[]
        for r in counties:
            flag='工单高·维护薪酬低' if r['order']>=quantile(order,.67) and r['maint']<=quantile(maint,.33) else '工单低·维护薪酬高' if r['order']<=quantile(order,.33) and r['maint']>=quantile(maint,.67) else None
            if flag: anomalies.append(dict(r,flag=flag))
    individual=None
    # Only raw-data roles can see individually ranked screening, and identifiers remain anonymous.
    if identity_ok and user['role'] in {'admin','city_uploader'}:
        persons=defaultdict(list)
        for r in eligible:
            if r[ORDER] is not None: persons[r['id']].append(r)
        p=[{'city':rs[-1]['city'],'district':rs[-1]['district'],'order':avg(rs,ORDER),'maint':avg(rs,MAINT),'months':len(rs)} for rs in persons.values()]
        if len(p)>1:
            os=[r['order'] for r in p]; ms=[r['maint'] for r in p]; so=statistics.stdev(os); sm=statistics.stdev(ms)
            if so>0 and sm>0:
                mo=statistics.mean(os); mm=statistics.mean(ms); individual=[]
                for r in p:
                    zo=(r['order']-mo)/so; zm=(r['maint']-mm)/sm
                    if (zo>.5 and zm<-.5) or (zo<-.5 and zm>.5): individual.append(dict(r,flag='工单高·维护薪酬低' if zo>0 else '工单低·维护薪酬高',severity=abs(zo)+abs(zm)))
                individual=sorted(individual,key=lambda r:-r['severity'])[:20]
                for i,r in enumerate(individual,1): r['rank']=i
    result.update(county_sample=len(counties),county_anomalies=anomalies,individual_anomalies=individual)
    return result
