import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import auth_sessions, db, mfa, security
from app.main import app


BROWSER = {"Origin": "http://testserver", "X-Report-Browser": "1"}


class AccountSecurityTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(db, "DB_PATH", scratch / "accounts.db"))
        self.password = secrets.token_urlsafe(24)
        self.enterContext(patch.dict(os.environ, {"SEED_INITIAL_PASSWORD":self.password, "APP_ENV":"development"}))
        self.client = self.enterContext(TestClient(app))

    def login(self, username="admin", password=None, **extra):
        return self.client.post("/api/auth/login", json={
            "username":username, "password":password or self.password, **extra,
        }, headers=BROWSER)

    def bearer(self, username="admin", password=None):
        answer = self.login(username, password)
        self.assertEqual(answer.status_code,200,answer.text)
        return {"Authorization":"Bearer "+answer.json()["access_token"]}

    def test_cookie_csrf_and_logout_revoke_only_the_current_web_session(self):
        separate = self.bearer()
        login = self.login(browser_session=True)
        self.assertEqual(login.status_code,200)
        self.assertNotIn("access_token",login.json())
        self.assertIn("HttpOnly",login.headers["set-cookie"])
        self.assertIn("SameSite=strict",login.headers["set-cookie"])
        self.assertEqual(self.client.get("/api/auth/me").status_code,200)
        previous_cookie = self.client.cookies.get(auth_sessions.COOKIE)
        self.assertEqual(self.client.post("/api/auth/logout",headers={"Origin":"http://other.test",
                                                                    "X-Report-Browser":"1"}).status_code,403)
        self.assertEqual(self.client.post("/api/auth/logout",headers=BROWSER).status_code,200)
        self.assertEqual(self.client.get("/api/auth/me",headers={
            "Cookie":f"{auth_sessions.COOKIE}={previous_cookie}",
        }).status_code,401)
        self.assertEqual(self.client.get("/api/auth/me",headers=separate).status_code,200)

    def test_password_change_and_disable_revoke_web_and_mini_sessions(self):
        first = self.bearer("viewer")
        second = self.bearer("viewer")
        info = self.client.get("/api/auth/me",headers=first).json()
        mini_token = secrets.token_urlsafe(30)
        with db.connection() as conn:
            conn.execute("INSERT INTO feedback_mini_sessions VALUES(?,?,NULL,'dev',?,?)",
                         (auth_sessions._hash(mini_token),info["id"],int(time.time())+600,db.now_text()))
        new = secrets.token_urlsafe(24)
        self.assertEqual(self.client.post("/api/auth/change-password",headers=first,
            json={"current_password":self.password,"new_password":new}).status_code,200)
        for session in (first,second):
            self.assertEqual(self.client.get("/api/auth/me",headers=session).status_code,401)
        with db.connection() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM feedback_mini_sessions WHERE user_id=?",
                                          (info["id"],)).fetchone())
        new_session = self.bearer("viewer",new)
        admin = self.bearer()
        for enabled in ("false","true"):
            changed = self.client.patch(f"/api/admin/users/{info['id']}/status?active={enabled}",headers=admin)
            self.assertEqual(changed.status_code,200)
        self.assertEqual(self.client.get("/api/auth/me",headers=new_session).status_code,401)
        fresh = self.bearer("viewer",new)
        with db.connection() as conn:
            conn.execute("UPDATE web_sessions SET expires_at=0 WHERE user_id=?",(info["id"],))
        self.assertEqual(self.client.get("/api/auth/me",headers=fresh).status_code,401)
        unregistered = security.create_access_token(info["id"])
        self.assertEqual(self.client.get("/api/auth/me",headers={"Authorization":f"Bearer {unregistered}"}).status_code,401)

    def test_failed_login_backoff_persists_and_reaches_the_audit(self):
        with patch.object(auth_sessions,"ACCOUNT_ATTEMPTS",2):
            for _ in range(2):
                self.assertEqual(self.login("viewer","incorrect-synthetic").status_code,401)
            limited = self.login("viewer")
            self.assertEqual(limited.status_code,429)
            self.assertGreater(int(limited.headers["Retry-After"]),0)
        with db.connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='auth.login' AND result='failure'").fetchone()[0],2)
            conn.execute("UPDATE auth_login_budgets SET blocked_until=0")
        self.assertEqual(self.login("viewer").status_code,200)

    def test_admin_mfa_enrollment_and_one_time_recovery(self):
        first = self.bearer()
        new_password = secrets.token_urlsafe(26)
        self.assertEqual(self.client.post("/api/auth/change-password",headers=first,
            json={"current_password":self.password,"new_password":new_password}).status_code,200)
        enroll = self.bearer(password=new_password)
        previous = self.bearer(password=new_password)
        setup = self.client.post("/api/auth/mfa/setup",headers=enroll,json={"password":new_password})
        self.assertEqual(setup.status_code,200,setup.text)
        counter = int(time.time()) // 30
        code = mfa.totp(setup.json()["secret"],counter)
        confirmed = self.client.post("/api/auth/mfa/confirm",headers=enroll,json={"code":code})
        self.assertEqual(confirmed.status_code,200,confirmed.text)
        self.assertEqual(self.client.get("/api/auth/me",headers=previous).status_code,401)
        missing = self.login(password=new_password)
        self.assertEqual(missing.status_code,428)
        self.assertEqual(missing.json()["detail"]["code"],"mfa_required")
        self.assertEqual(self.login(password=new_password, otp=code).status_code,422)
        fresh = mfa.totp(setup.json()["secret"],counter+1)
        self.assertEqual(self.login(password=new_password, otp=fresh).status_code,200)
        recovery = confirmed.json()["recovery_codes"][0]
        self.assertEqual(self.login(password=new_password, otp=recovery).status_code,200)
        self.assertEqual(self.login(password=new_password, otp=recovery).status_code,422)
        self.assertEqual(mfa.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",1),"287082")

    def test_split_keys_can_rotate_existing_credentials(self):
        legacy = secrets.token_urlsafe(48)
        secret = secrets.token_urlsafe(25)
        with db.connection() as conn:
            owner = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
            conn.execute("""INSERT INTO ai_configs(user_id,provider,base_url,model,encrypted_api_key,updated_at)
                         VALUES(?,'example','https://example.test','model',?,?)""",
                         (owner,security._legacy_fernet(legacy).encrypt(secret.encode()).decode(),db.now_text()))
        with patch.dict(os.environ, {"APP_ENV":"production","APP_SIGNING_KEY":secrets.token_urlsafe(48),
                                     "APP_ENCRYPTION_KEY":Fernet.generate_key().decode(),
                                     "APP_LEGACY_ENCRYPTION_SECRET":legacy,"APP_WEB_ORIGIN":"https://portal.test"}):
            security.validate_security_config()
            self.assertEqual(auth_sessions.rotate_stored_secrets(),1)
            self.assertEqual(auth_sessions.rotate_stored_secrets(),0)
            with patch.dict(os.environ, {"APP_LEGACY_ENCRYPTION_SECRET":""}), db.connection() as conn:
                current = conn.execute("SELECT encrypted_api_key FROM ai_configs WHERE user_id=?",(owner,)).fetchone()[0]
                self.assertEqual(security.decrypt_secret(current),secret)
            with patch.dict(os.environ, {"APP_SIGNING_KEY":""}):
                with self.assertRaises(RuntimeError):
                    security.validate_security_config()
