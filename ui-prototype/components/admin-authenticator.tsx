'use client';

import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { api, ApiError } from '@/lib/api';

export default function AdminAuthenticator() {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [password, setPassword] = useState('');
  const [otp, setOtp] = useState('');
  const [secret, setSecret] = useState('');
  const [code, setCode] = useState('');
  const [recovery, setRecovery] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api<{ enabled: boolean }>('/auth/mfa', { signal: controller.signal, cache: 'no-store' })
      .then((result) => { if (!controller.signal.aborted) setEnabled(result.enabled); })
      .catch(() => { if (!controller.signal.aborted) setError('暂时无法读取验证器状态'); });
    return () => controller.abort();
  }, []);

  async function setup() {
    setError('');
    setBusy(true);
    try {
      const result = await api<{ secret: string }>('/auth/mfa/setup', {
        method: 'POST', body: JSON.stringify({ password, otp: otp || undefined }),
      });
      setPassword('');
      setOtp('');
      setSecret(result.secret);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '无法开启绑定，请重试');
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setError('');
    setBusy(true);
    try {
      const result = await api<{ recovery_codes: string[] }>('/auth/mfa/confirm', {
        method: 'POST', body: JSON.stringify({ code }),
      });
      setSecret('');
      setCode('');
      setEnabled(true);
      setRecovery(result.recovery_codes);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '验证器绑定失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3 border-t border-slate-100 pt-5">
      <h3 className="text-sm font-semibold">管理员双重验证{enabled && ' · 已启用'}</h3>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {recovery.length > 0 ? (
        <div className="space-y-2">
          <p className="text-sm text-slate-600">请先保存这些一次性恢复码。关闭后将无法再次查看。</p>
          <pre className="select-all rounded-lg bg-slate-100 p-3 font-mono text-sm">{recovery.join('\n')}</pre>
        </div>
      ) : secret ? (
        <div className="space-y-2">
          <p className="text-sm text-slate-600">在验证器中手动添加此密钥，选择基于时间的验证码。</p>
          <Input readOnly value={secret} aria-label="验证器绑定密钥" className="font-mono" />
          <Input value={code} onChange={(event) => setCode(event.target.value)}
            maxLength={6} inputMode="numeric" autoComplete="one-time-code"
            aria-label="新验证器验证码" placeholder="输入验证器显示的六位验证码" />
          <Button onClick={() => void confirm()} disabled={busy || !/^\d{6}$/.test(code)}>确认绑定</Button>
          <Button variant="ghost" onClick={() => { setSecret(''); setCode(''); }} disabled={busy}>取消</Button>
        </div>
      ) : enabled !== null && (
        <div className="space-y-2">
          <Input type="password" value={password} onChange={(event) => setPassword(event.target.value)}
            aria-label="绑定验证器的当前密码" autoComplete="current-password" placeholder="输入当前登录密码" />
          {enabled && <Input value={otp} onChange={(event) => setOtp(event.target.value)}
            autoComplete="one-time-code" placeholder="输入原验证器验证码或恢复码" />}
          <Button variant="outline" onClick={() => void setup()} disabled={busy || !password || (enabled && !otp)}>
            {enabled ? '重新绑定验证器' : '绑定验证器'}
          </Button>
        </div>
      )}
    </section>
  );
}
