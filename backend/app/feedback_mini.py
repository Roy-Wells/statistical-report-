"""Scoped WeChat client for the existing feedback service and database."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from collections import defaultdict, deque
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import Any

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from starlette.datastructures import Headers

from . import feedback_service as feedback
from . import salary_analysis
from .db import audit, connection, now_text, rows_to_dicts
from .security import hash_password, verify_password

router = APIRouter(prefix="/api/mini/feedback", tags=["微信小程序反馈"])
bearer = HTTPBearer(auto_error=False)
SESSION_SECONDS = 12 * 3600
UPLOAD_SECONDS = 24 * 3600
_attempts: dict[str, deque[float]] = defaultdict(deque)
_attempt_lock = Lock()


def _sha(value: bytes | str) -> str:
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def _digest(value: Any) -> str:
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')))


def _key(value: str) -> str:
    if not (12 <= len(value) <= 100) or not all(c.isascii() and (c.isalnum() or c in '-_') for c in value):
        raise HTTPException(422, "请求标识格式不正确")
    return value


def _dev_enabled() -> bool:
    return os.getenv("WECHAT_MINI_DEV_AUTH", "0") == "1"


def _rate_limit(request: Request, username: str) -> None:
    key = (request.client.host if request.client else "unknown") + ':' + username.lower()[:100]
    now = time.monotonic()
    with _attempt_lock:
        if len(_attempts) > 2000:
            for old in list(_attempts):
                if not _attempts[old] or now - _attempts[old][-1] > 600:
                    del _attempts[old]
        attempts = _attempts[key]
        while attempts and now - attempts[0] > 600:
            attempts.popleft()
        if len(attempts) >= 15:
            raise HTTPException(429, "登录尝试过多，请稍后重试")
        attempts.append(now)


async def exchange_wechat(code: str) -> tuple[str, str]:
    app_id, secret = os.getenv("WECHAT_MINI_APP_ID", ""), os.getenv("WECHAT_MINI_APP_SECRET", "")
    if not app_id or not secret:
        raise HTTPException(503, "微信小程序尚未配置，请联系管理员")
    if not code or len(code) > 256:
        raise HTTPException(422, "微信登录凭证无效，请重新登录")
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            response = await client.get("https://api.weixin.qq.com/sns/jscode2session", params={
                "appid": app_id, "secret": secret, "js_code": code, "grant_type": "authorization_code",
            })
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "微信登录服务暂不可用，请重试") from None
    open_id = data.get("openid")
    if not isinstance(open_id, str) or not open_id or data.get("errcode", 0):
        raise HTTPException(401, "微信登录凭证已失效，请重新登录")
    return app_id, open_id


def _load_user(conn: Any, user_id: int) -> dict[str, Any]:
    row = conn.execute("""SELECT u.id,u.username,u.display_name,u.role,u.city,u.status,u.department_id,
                            u.must_change_password,d.name department_name FROM users u
                            JOIN departments d ON d.id=u.department_id WHERE u.id=?""", (user_id,)).fetchone()
    if not row or row['status'] != 'active':
        raise HTTPException(401, "账号不存在或已停用")
    user = dict(row)
    user['_mini_feedback'] = True
    permission = feedback._permission(conn, user)
    if not permission['can_submit']:
        raise HTTPException(403, "未配置小程序反馈地市，请联系管理员")
    user['feedback_city'] = permission['city']
    return user


def _public(user: dict[str, Any]) -> dict[str, Any]:
    return {k: user[k] for k in ('id', 'username', 'display_name', 'department_name', 'feedback_city')}


def _session(conn: Any, user: dict[str, Any], binding_id: int | None, mode: str) -> dict[str, Any]:
    token = secrets.token_urlsafe(48)
    conn.execute("DELETE FROM feedback_mini_sessions WHERE expires_at<=?", (int(time.time()),))
    conn.execute("INSERT INTO feedback_mini_sessions VALUES(?,?,?,?,?,?)",
                 (_sha(token), user['id'], binding_id, mode, int(time.time()) + SESSION_SECONDS, now_text()))
    return {'bound': True, 'access_token': token, 'user': _public(user), 'expires_in': SESSION_SECONDS}


def current_mini_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict[str, Any]:
    if not credentials:
        raise HTTPException(401, "请先登录小程序")
    token_hash = _sha(credentials.credentials)
    with connection() as conn:
        row = conn.execute("SELECT * FROM feedback_mini_sessions WHERE token_hash=? AND expires_at>?", (token_hash, int(time.time()))).fetchone()
        if not row or (row['login_mode'] == 'dev' and not _dev_enabled()):
            raise HTTPException(401, "登录已过期，请重新登录")
        if row['login_mode'] == 'wechat':
            binding = conn.execute("SELECT id FROM feedback_mini_bindings WHERE id=? AND user_id=? AND app_id=?", (row['binding_id'], row['user_id'], os.getenv('WECHAT_MINI_APP_ID', ''))).fetchone()
            if not binding:
                raise HTTPException(401, "微信绑定已失效，请重新绑定")
        user = _load_user(conn, row['user_id'])
        if user['must_change_password']:
            raise HTTPException(401, "账号需要修改初始密码，请重新登录")
        user['_session_hash'] = token_hash
        return user


class LoginCode(BaseModel):
    code: str = Field(min_length=1, max_length=256)


@router.get('/salary/context')
def salary_context(user=Depends(current_mini_user)):
    return salary_analysis.context(user)


@router.get('/salary/report')
def salary_report(start: str, end: str, city: str | None = None, user=Depends(current_mini_user)):
    return salary_analysis.report(user, start, end, city, mobile=True)


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)
    new_password: str | None = Field(default=None, min_length=8, max_length=256)


class BindPayload(Credentials):
    code: str = Field(min_length=1, max_length=256)


def _credential_user(conn: Any, payload: Credentials) -> dict[str, Any]:
    row = conn.execute("SELECT id,password_hash,status,must_change_password FROM users WHERE username=?", (payload.username.strip(),)).fetchone()
    if not row or row['status'] != 'active' or not verify_password(payload.password, row['password_hash']):
        raise HTTPException(401, "账号或密码错误，或账号已停用")
    user = _load_user(conn, row['id'])
    if row['must_change_password']:
        if not payload.new_password:
            raise HTTPException(409, "首次登录需要设置新密码")
        if payload.password == payload.new_password:
            raise HTTPException(422, "新密码不能与初始密码相同")
        conn.execute("UPDATE users SET password_hash=?,must_change_password=0,updated_at=? WHERE id=?", (hash_password(payload.new_password), now_text(), user['id']))
        user['must_change_password'] = 0
    return user


@router.post('/auth/login')
async def login(payload: LoginCode) -> dict[str, Any]:
    app_id, open_id = await exchange_wechat(payload.code)
    with connection() as conn:
        row = conn.execute("SELECT id,user_id FROM feedback_mini_bindings WHERE app_id=? AND open_id=?", (app_id, open_id)).fetchone()
        if not row:
            return {'bound': False}
        user = _load_user(conn, row['user_id'])
        if user['must_change_password']:
            raise HTTPException(409, "账号需要修改密码，请重新绑定登录")
        return _session(conn, user, row['id'], 'wechat')


@router.post('/auth/bind')
async def bind(payload: BindPayload, request: Request) -> dict[str, Any]:
    _rate_limit(request, payload.username)
    app_id, open_id = await exchange_wechat(payload.code)
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        user = _credential_user(conn, payload)
        by_open = conn.execute("SELECT id,user_id FROM feedback_mini_bindings WHERE app_id=? AND open_id=?", (app_id, open_id)).fetchone()
        by_user = conn.execute("SELECT id,open_id FROM feedback_mini_bindings WHERE app_id=? AND user_id=?", (app_id, user['id'])).fetchone()
        if (by_open and by_open['user_id'] != user['id']) or (by_user and by_user['open_id'] != open_id):
            raise HTTPException(409, "微信或工作账号已绑定其他身份，请联系管理员解除绑定")
        binding_id = by_open['id'] if by_open else conn.execute("INSERT INTO feedback_mini_bindings(app_id,open_id,user_id,created_at) VALUES(?,?,?,?)", (app_id, open_id, user['id'], now_text())).lastrowid
        audit(conn, user=user, action='feedback.mini.bind', object_type='user', object_id=user['id'], summary='微信小程序账号绑定')
        return _session(conn, user, binding_id, 'wechat')


@router.post('/auth/dev-login')
def dev_login(payload: Credentials, request: Request) -> dict[str, Any]:
    if not _dev_enabled():
        raise HTTPException(404, "开发联调登录未启用")
    _rate_limit(request, payload.username)
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        user = _credential_user(conn, payload)
        return _session(conn, user, None, 'dev')


@router.post('/auth/logout')
def logout(user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, bool]:
    with connection() as conn:
        conn.execute('DELETE FROM feedback_mini_sessions WHERE token_hash=?', (user['_session_hash'],))
    return {'success': True}


@router.get('/context')
def context(user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    with connection() as conn:
        return {'user': _public(user), 'options': feedback._option_map(conn), 'status_labels': feedback.STATUS_LABELS,
                'max_files': feedback.MAX_FILES, 'max_file_bytes': feedback.MAX_FILE_BYTES}


@router.get('/overview')
def overview(user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    with connection() as conn:
        current = now_text()[:7]
        counts = {r['status']: r['n'] for r in conn.execute("SELECT status,COUNT(*) n FROM feedback_items WHERE deleted_at IS NULL GROUP BY status")}
        new_count = conn.execute("SELECT COUNT(*) FROM feedback_items WHERE deleted_at IS NULL AND substr(created_at,1,7)=?", (current,)).fetchone()[0]
        stage = rows_to_dicts(conn.execute("SELECT business_stage name,COUNT(*) value FROM feedback_items WHERE deleted_at IS NULL AND substr(created_at,1,7)=? GROUP BY business_stage ORDER BY value DESC", (current,)).fetchall())
        category = rows_to_dicts(conn.execute("SELECT problem_category name,COUNT(*) value FROM feedback_items WHERE deleted_at IS NULL AND substr(created_at,1,7)=? GROUP BY problem_category ORDER BY value DESC", (current,)).fetchall())
        year, month = map(int,current.split('-')); months = [f'{(year * 12 + month - 1 - i)//12:04d}-{(year * 12 + month - 1 - i)%12+1:02d}' for i in range(5,-1,-1)]
        trend_rows = {r['month']: r['n'] for r in conn.execute("SELECT substr(created_at,1,7) month,COUNT(*) n FROM feedback_items WHERE deleted_at IS NULL AND substr(created_at,1,7)>=? GROUP BY month", (months[0],))}
        return {'period': current, 'raw_count': sum(counts.values()), 'new_count': new_count, 'counts': counts,
                'stage_distribution': stage, 'category_distribution': category,
                'trend': [{'month': m, 'value': trend_rows.get(m,0)} for m in months], 'scope': '全省汇总'}


@router.get('/items')
def items(page: int = 1, page_size: int = 10, status: str | None = None, keyword: str | None = None,
          user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    result = feedback.list_feedback(user, page=page, page_size=page_size, status=status, keyword=keyword)
    for item in result['items']:
        item.pop('duplicate_of_id', None)
        item.pop('common_issue_id', None)
    return result


@router.get('/items/{item_id}')
def detail(item_id: int, user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    result = feedback.detail(item_id, user)
    # A duplicate pointer can refer to another person's record; leave it on the web side.
    for key in ('duplicate_of_id','duplicate_code','duplicate_title','common_issue_id','common_issue_code','common_issue_title'):
        result['item'].pop(key, None)
    return result


@router.get('/attachments/{attachment_id}')
def attachment(attachment_id: int, user: dict[str, Any] = Depends(current_mini_user)) -> FileResponse:
    path, filename, content_type = feedback.attachment_path(attachment_id, user)
    return FileResponse(path, filename=filename, media_type=content_type, headers={'Cache-Control': 'private, no-store'})


@router.get('/notifications')
def notifications(user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    with connection() as conn:
        base = "FROM notifications n JOIN feedback_items f ON CAST(f.id AS TEXT)=n.object_id WHERE n.user_id=? AND n.category='feedback' AND f.created_by=? AND f.deleted_at IS NULL"
        args = (user['id'],user['id'])
        return {'items': rows_to_dicts(conn.execute(f'SELECT n.* {base} ORDER BY n.id DESC LIMIT 50', args).fetchall()),
                'unread': conn.execute(f'SELECT COUNT(*) {base} AND n.is_read=0',args).fetchone()[0]}


@router.patch('/notifications/{notification_id}/read')
def read_notification(notification_id: int, user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, bool]:
    with connection() as conn:
        row=conn.execute("SELECT n.id FROM notifications n JOIN feedback_items f ON CAST(f.id AS TEXT)=n.object_id WHERE n.id=? AND n.user_id=? AND n.category='feedback' AND f.created_by=? AND f.deleted_at IS NULL",(notification_id,user['id'],user['id'])).fetchone()
        if not row: raise HTTPException(404,'消息不存在')
        conn.execute('UPDATE notifications SET is_read=1 WHERE id=?',(notification_id,))
    return {'success': True}


@router.post('/uploads')
async def upload(file: UploadFile = File(...), upload_key: str = Form(...), user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    upload_key = _key(upload_key)
    data = await file.read(feedback.MAX_FILE_BYTES+1)
    if not data or len(data) > feedback.MAX_FILE_BYTES:
        raise HTTPException(422,'图片为空或超过10MB')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        content_type, suffix = 'image/png', '.png'
    elif data.startswith(b'\xff\xd8\xff'):
        content_type, suffix = 'image/jpeg', '.jpg'
    else:
        raise HTTPException(422,'仅支持 JPG、PNG 图片，请转换格式后重新上传')
    raw_name = Path(file.filename or '截图').stem[:80] or '截图'
    filename = raw_name + suffix
    digest = _sha(data); now = int(time.time())
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('DELETE FROM feedback_mini_uploads WHERE expires_at<=?', (now,))
        old = conn.execute('SELECT id,digest FROM feedback_mini_uploads WHERE user_id=? AND upload_key=?', (user['id'],upload_key)).fetchone()
        if old:
            if old['digest'] != digest: raise HTTPException(409,'同一上传标识的图片内容不一致')
            return {'upload_id':old['id'],'filename':filename}
        if conn.execute('SELECT COUNT(*) FROM feedback_mini_uploads WHERE user_id=?',(user['id'],)).fetchone()[0]>=25:
            raise HTTPException(429,'待提交图片过多，请先删除或提交已有图片')
        identifier = secrets.token_urlsafe(24)
        conn.execute('INSERT INTO feedback_mini_uploads VALUES(?,?,?,?,?,?,?,?)',(identifier,user['id'],upload_key,filename,content_type,data,digest,now+UPLOAD_SECONDS))
        return {'upload_id':identifier,'filename':filename}


@router.delete('/uploads/{upload_id}')
def delete_upload(upload_id: str, user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, bool]:
    with connection() as conn:
        conn.execute('DELETE FROM feedback_mini_uploads WHERE id=? AND user_id=?',(upload_id,user['id']))
    return {'success':True}


class CreatePayload(BaseModel):
    request_key: str
    upload_ids: list[str] = Field(default_factory=list,max_length=5)
    feedback_type: str = 'problem'
    business_stage: str = Field(min_length=1,max_length=100)
    description: str = Field(min_length=1,max_length=2000)
    suggestion: str = Field(default='',max_length=1000)
    title: str = Field(default='',max_length=100)
    problem_category: str = Field(default='',max_length=100)
    involved_system: str = Field(default='',max_length=100)
    county: str = Field(default='',max_length=100)
    impact_scope: str = 'individual'
    impact_description: str = Field(default='',max_length=1000)
    reproduction_steps: str = Field(default='',max_length=1000)
    contact_phone: str = Field(default='',max_length=100)


class SupplementPayload(BaseModel):
    request_key: str
    upload_ids: list[str] = Field(default_factory=list,max_length=5)
    note: str = Field(default='',max_length=2000)


class VerifyPayload(BaseModel):
    request_key: str
    passed: bool
    note: str = Field(default='',max_length=2000)


def _existing(conn: Any, user: dict[str, Any], operation: str, key: str, digest: str) -> dict[str, Any] | None:
    row = conn.execute('SELECT digest,response_json FROM feedback_mini_requests WHERE user_id=? AND operation=? AND request_key=?',(user['id'],operation,key)).fetchone()
    if row:
        if row['digest'] != digest: raise HTTPException(409,'同一提交标识的内容已改变，请确认原提交结果')
        return json.loads(row['response_json'])
    return None


def _remember(conn: Any, user: dict[str, Any], operation: str, key: str, digest: str, response: dict[str, Any]) -> None:
    conn.execute('INSERT INTO feedback_mini_requests VALUES(?,?,?,?,?,?)',(user['id'],operation,key,digest,json.dumps(response,ensure_ascii=False),now_text()))


def _files(conn: Any, user: dict[str, Any], ids: list[str]) -> list[UploadFile]:
    if len(set(ids)) != len(ids): raise HTTPException(422,'不能重复选择同一图片')
    files=[]
    for identifier in ids:
        row=conn.execute('SELECT * FROM feedback_mini_uploads WHERE id=? AND user_id=? AND expires_at>?',(identifier,user['id'],int(time.time()))).fetchone()
        if not row: raise HTTPException(422,'图片已过期或不存在，请重新上传')
        stream=BytesIO(row['content']);stream._rolled=False
        files.append(UploadFile(stream,filename=row['filename'],headers=Headers({'content-type':row['content_type']})))
    return files


def _consume(conn: Any, user: dict[str, Any], ids: list[str]) -> None:
    conn.executemany('DELETE FROM feedback_mini_uploads WHERE id=? AND user_id=?',[(i,user['id']) for i in ids])


@router.get('/requests/{request_key}')
def request_status(request_key: str, user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    with connection() as conn:
        row=conn.execute('SELECT response_json FROM feedback_mini_requests WHERE user_id=? AND operation=? AND request_key=?',(user['id'],'create',_key(request_key))).fetchone()
        return {'committed':bool(row),'result':json.loads(row['response_json']) if row else None}


@router.post('/items')
async def create(payload: CreatePayload, user: dict[str, Any] = Depends(current_mini_user)) -> dict[str, Any]:
    data=payload.model_dump(); key=_key(data.pop('request_key')); ids=data.pop('upload_ids'); digest=_digest({'data':data,'uploads':ids}); written=[]
    try:
        with connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            previous=_existing(conn,user,'create',key,digest)
            if previous: return previous
            files=_files(conn,user,ids)
            description=data['description'].strip()
            if not description: raise HTTPException(422,'请填写问题描述')
            if not data['title'].strip(): data['title']=description[:40]
            if data['suggestion'].strip(): data['description']=description+'\n\n改进建议：'+data['suggestion'].strip()
            if not data['problem_category']:
                options=feedback._option_map(conn).get('problem_category',[])
                if '其他' not in options: raise HTTPException(422,'请选择问题类别')
                data['problem_category']='其他'
            data['contact_name']=user['display_name'];data['city']=user['feedback_city']
            result=await feedback.create_feedback(data,files,user,db_conn=conn,source='mini_program',written_paths=written)
            _consume(conn,user,ids);_remember(conn,user,'create',key,digest,result)
            audit(conn,user=user,action='feedback.create',object_type='feedback',object_id=result['id'],summary='微信小程序提交 '+result['code'])
            return result
    except Exception:
        for path in written: path.unlink(missing_ok=True)
        raise


@router.post('/items/{item_id}/supplements')
async def supplement(item_id: int,payload: SupplementPayload,user: dict[str, Any]=Depends(current_mini_user)) -> dict[str, Any]:
    operation=f'supplement:{item_id}';key=_key(payload.request_key);digest=_digest(payload.model_dump(exclude={'request_key'}));written=[]
    try:
        with connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            feedback._get_item(conn,item_id,user)
            previous=_existing(conn,user,operation,key,digest)
            if previous: return previous
            result=await feedback.supplement(item_id,payload.note,_files(conn,user,payload.upload_ids),user,db_conn=conn,written_paths=written)
            _consume(conn,user,payload.upload_ids);_remember(conn,user,operation,key,digest,result)
            audit(conn,user=user,action='feedback.supplement',object_type='feedback',object_id=item_id,summary='微信小程序补充材料')
            return result
    except Exception:
        for path in written: path.unlink(missing_ok=True)
        raise


@router.post('/items/{item_id}/validate')
def validate(item_id: int,payload: VerifyPayload,user: dict[str, Any]=Depends(current_mini_user)) -> dict[str, Any]:
    operation=f'validate:{item_id}';key=_key(payload.request_key);digest=_digest(payload.model_dump(exclude={'request_key'}))
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        feedback._get_item(conn,item_id,user)
        previous=_existing(conn,user,operation,key,digest)
        if previous: return previous
        result=feedback.action(item_id,{'action':'validate_pass' if payload.passed else 'validate_fail','note':payload.note},user,db_conn=conn)
        _remember(conn,user,operation,key,digest,result)
        audit(conn,user=user,action='feedback.validate',object_type='feedback',object_id=item_id,summary='微信小程序验证结果')
        return result


def revoke_binding(user_id: int, operator: dict[str, Any]) -> dict[str, bool]:
    with connection() as conn:
        conn.execute('DELETE FROM feedback_mini_sessions WHERE user_id=?',(user_id,))
        conn.execute('DELETE FROM feedback_mini_bindings WHERE user_id=?',(user_id,))
        audit(conn,user=operator,action='feedback.mini.unbind',object_type='user',object_id=user_id,summary='解除微信绑定和小程序会话')
    return {'success':True}
