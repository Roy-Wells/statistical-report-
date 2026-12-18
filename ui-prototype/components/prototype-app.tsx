'use client';

import { useEffect, useRef, useState } from 'react';
import type { LucideIcon } from 'lucide-react';
import * as XLSX from 'xlsx';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  Bell,
  Bot,
  Braces,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  ClipboardCheck,
  Clock3,
  Columns3,
  Coins,
  Database,
  Download,
  Eye,
  FileCheck2,
  FileSpreadsheet,
  FileWarning,
  Filter,
  Fingerprint,
  FolderKanban,
  Gauge,
  GripVertical,
  History,
  Home,
  LayoutDashboard,
  Lightbulb,
  Link2,
  ListFilter,
  LockKeyhole,
  MapPin,
  KeyRound,
  Menu,
  MessageSquarePlus,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Send,
  Settings,
  ShieldCheck,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Table2,
  Trash2,
  UploadCloud,
  UserRound,
  Users,
  WandSparkles,
  X,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart as RechartsPieChart,
  XAxis,
  YAxis,
} from 'recharts';

import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
  ChartConfig,
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
} from '@/components/ui/chart';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';
import {
  NativeSelect,
  NativeSelectOption,
} from '@/components/ui/native-select';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';
import {
  api,
  ApiError,
  notifySessionEnded,
  CurrentUser,
  DataTable,
  download,
  MAX_IMPORT_FILE_BYTES,
  PayrollAuditResult,
  PayrollContext,
  PayrollSubmission,
  SESSION_ENDED,
  SettlementContext,
  SettlementAdminEntry,
  SettlementEntry,
  SettlementReport,
  UploadInspection,
} from '@/lib/api';
import CutoverAuditModule from '@/components/cutover-audit-module';
import MaterialManagementModule from '@/components/material-management-module';
import FeedbackModule from '@/components/feedback-module';
import SalaryAnalysisModule from '@/components/salary-analysis-module';
import WorkOrderAudit from '@/components/work-order-audit';
import AccountChangeAudit from '@/components/account-change-audit';
import CancellationAudit from '@/components/cancellation-audit';
import AdminAuthenticator from '@/components/admin-authenticator';

const JIANGXI_CITIES = [
  '南昌市',
  '九江市',
  '上饶市',
  '抚州市',
  '宜春市',
  '吉安市',
  '赣州市',
  '景德镇市',
  '萍乡市',
  '新余市',
  '鹰潭市',
];

type PageKey =
  | 'dashboard'
  | 'upload'
  | 'payroll'
  | 'settlement'
  | 'salary-analysis'
  | 'work-order-audit'
  | 'account-change-audit'
  | 'cancellation-audit'
  | 'feedback'
  | 'raw'
  | 'relations'
  | 'formula'
  | 'designer'
  | 'report'
  | 'permissions'
  | 'system';

type ModuleKey = 'analytics' | 'cutover' | 'materials';

const pageTitles: Record<PageKey, string> = {
  dashboard: '工作台',
  upload: '数据导入',
  payroll: '装维薪酬稽核',
  settlement: '装维结算费用统计',
  'salary-analysis': '装维薪酬分析',
  'work-order-audit': '工单异常稽核',
  'account-change-audit': '账号变动异常稽核',
  'cancellation-audit': '异常撤单稽核',
  feedback: '一线流程意见反馈',
  raw: '线下工单原始报表',
  relations: '表关联',
  formula: '公式设计器',
  designer: '报表设计器',
  report: '线下工单响应表',
  permissions: '权限管理',
  system: '系统管理',
};

function initialAnalyticsPage(user: CurrentUser): PageKey {
  const page = new URLSearchParams(window.location.search).get('page');
  if (page === 'account-change-audit' && user.account_change_audit_access) return page;
  if (page === 'work-order-audit' && user.work_order_audit_access) return page;
  if (page === 'cancellation-audit' && user.work_order_audit_access) return page;
  return 'dashboard';
}

const trendData = [
  { month: '4月', total: 8260, timely: 7680, rate: 92.98 },
  { month: '5月', total: 9120, timely: 8590, rate: 94.19 },
  { month: '6月', total: 10180, timely: 9470, rate: 93.03 },
  { month: '7月', total: 9680, timely: 9140, rate: 94.42 },
  { month: '8月', total: 11260, timely: 10620, rate: 94.32 },
  { month: '9月', total: 12486, timely: 11840, rate: 94.83 },
];

const cityData = [
  { city: '南昌市', total: 3268, timely: 3139, overdue: 129, rate: '96.05%' },
  { city: '九江市', total: 2486, timely: 2340, overdue: 146, rate: '94.13%' },
  { city: '上饶市', total: 2198, timely: 2062, overdue: 136, rate: '93.81%' },
  { city: '抚州市', total: 1754, timely: 1658, overdue: 96, rate: '94.53%' },
  { city: '宜春市', total: 1540, timely: 1436, overdue: 104, rate: '93.25%' },
  { city: '吉安市', total: 1240, timely: 1205, overdue: 35, rate: '97.18%' },
];

const chartConfig = {
  total: { label: '工单总数', color: '#aac8f5' },
  timely: { label: '及时工单', color: '#2475e9' },
  rate: { label: '及时率', color: '#2475e9' },
  overdue: { label: '超时工单', color: '#f59e0b' },
} satisfies ChartConfig;

export default function PrototypeApp() {
  const [module, setModule] = useState<ModuleKey>('analytics');
  const [page, setPage] = useState<PageKey>('dashboard');
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [mobileNav, setMobileNav] = useState(false);
  const [notice, setNotice] = useState('');

  const flash = (message: string) => {
    setNotice(message);
    window.setTimeout(() => setNotice(''), 2200);
  };

  useEffect(() => {
    try { window.localStorage.removeItem('indicator-platform-token'); } catch {}
    const controller = new AbortController();
    const reset = () => {
      setUser(null);
      setPage('dashboard');
      setModule('analytics');
    };
    window.addEventListener(SESSION_ENDED, reset);
    api<CurrentUser>('/auth/me', { signal: controller.signal, cache: 'no-store' })
      .then((currentUser) => {
        if (controller.signal.aborted) return;
        setUser(currentUser);
        setModule(currentUser.role === 'cutover_auditor' ? 'cutover' : 'analytics');
        setPage(initialAnalyticsPage(currentUser));
      })
      .catch(() => undefined)
      .finally(() => { if (!controller.signal.aborted) setAuthLoading(false); });
    return () => {
      controller.abort();
      window.removeEventListener(SESSION_ENDED, reset);
    };
  }, []);

  const logout = async () => {
    try {
      await api('/auth/logout', { method: 'POST' });
      notifySessionEnded();
    } catch (reason) {
      if (!(reason instanceof ApiError) || reason.status !== 401) flash('退出登录失败，请重试');
    }
  };

  if (authLoading) {
    return (
      <main className="grid min-h-screen place-items-center bg-[#f5f7fb] text-sm text-slate-500">
        <div className="flex items-center gap-3 rounded-xl bg-white px-5 py-4 shadow-sm ring-1 ring-slate-200">
          <RefreshCw className="size-4 animate-spin text-primary" />
          正在连接本地数据服务…
        </div>
      </main>
    );
  }

  if (!user) {
    return (
      <LoginScreen
        onLogin={(loggedInUser) => {
          setUser(loggedInUser);
          setPage(initialAnalyticsPage(loggedInUser));
          setModule(loggedInUser.role === 'cutover_auditor' ? 'cutover' : 'analytics');
          flash('登录成功，欢迎回来');
        }}
      />
    );
  }

  const navigate = (next: PageKey) => {
    setPage(next);
    setMobileNav(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <main className="min-h-screen bg-[#f5f7fb] text-slate-900">
      <Topbar
        title={module === 'analytics' ? pageTitles[page] : module === 'materials' ? '物资管理' : '智能割接稽核'}
        module={module}
        onModuleChange={(next) => { setModule(next); setMobileNav(false); window.scrollTo({ top: 0 }); }}
        onOpenFeedback={(id) => {
          window.sessionStorage.setItem('feedback-open-id', String(id));
          setModule('analytics');
          setPage('feedback');
          setMobileNav(false);
        }}
        openMobile={() => setMobileNav(true)}
        onLogout={logout}
        user={user}
        flash={flash}
      />
      {user.role !== 'cutover_auditor' && module === 'analytics' && <Sidebar
        page={page}
        navigate={navigate}
        onLogout={logout}
        user={user}
        className="hidden lg:flex"
      />}
      {user.role !== 'cutover_auditor' && module === 'analytics' && mobileNav && (
        <>
          <div
            className="fixed inset-0 z-40 bg-slate-950/20 backdrop-blur-sm lg:hidden"
            onClick={() => setMobileNav(false)}
          />
          <Sidebar
            page={page}
            navigate={navigate}
            onLogout={logout}
            user={user}
            className="z-50 flex lg:hidden"
          />
        </>
      )}

      <section className="min-w-0 lg:pl-[232px]">
        {user.role === 'cutover_auditor' || module === 'cutover' ? <CutoverAuditModule user={user} /> : module === 'materials' ? <MaterialManagementModule user={user} /> : <div className="mx-auto max-w-[1540px] p-4 md:p-7 xl:p-8">
          {page === 'dashboard' && (
            <DashboardScreen navigate={navigate} user={user} />
          )}
          {page === 'upload' && (
            <UploadScreen navigate={navigate} flash={flash} />
          )}
          {page === 'payroll' && (
            <PayrollAuditScreen user={user} flash={flash} />
          )}
          {page === 'settlement' && (
            <SettlementFeeScreen user={user} flash={flash} />
          )}
          {page === 'salary-analysis' && user.salary_analysis_access && <SalaryAnalysisModule user={user} />}
          {page === 'work-order-audit' && user.work_order_audit_access && <WorkOrderAudit />}
          {page === 'account-change-audit' && user.account_change_audit_access && <AccountChangeAudit user={user} />}
          {page === 'cancellation-audit' && user.work_order_audit_access && <CancellationAudit />}
          {page === 'feedback' && (
            <FeedbackModule user={user} flash={flash} />
          )}
          {page === 'raw' && <RawReportScreen flash={flash} isAdmin={user.role === 'admin'}
            canExport={user.role !== 'city_uploader'} />}
          {page === 'relations' && (
            <RelationsScreen navigate={navigate} flash={flash} />
          )}
          {page === 'formula' && (
            <FormulaScreen navigate={navigate} flash={flash} />
          )}
          {page === 'designer' && (
            <DesignerScreen navigate={navigate} flash={flash} />
          )}
          {page === 'report' && <ReportScreen flash={flash} />}
          {page === 'permissions' && <PermissionsScreen flash={flash} />}
          {page === 'system' && <SystemScreen flash={flash} />}
        </div>}
      </section>

      {notice && (
        <div className="fixed bottom-6 right-6 z-[80] flex items-center gap-2 rounded-xl border border-emerald-200 bg-white px-4 py-3 text-sm font-medium text-slate-700 shadow-2xl">
          <CheckCircle2 className="size-4 text-emerald-500" />
          {notice}
        </div>
      )}
    </main>
  );
}

function LoginScreen({
  onLogin,
}: {
  onLogin: (user: CurrentUser) => void;
}) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [otp, setOtp] = useState('');
  const [needsOtp, setNeedsOtp] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const login = async () => {
    setError('');
    setLoading(true);
    try {
      const result = await api<{
        user: CurrentUser;
      }>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password, otp: otp || undefined, browser_session: true }),
      });
      onLogin(result.user);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 428) setNeedsOtp(true);
      setError(
        reason instanceof ApiError ? reason.message : '登录失败，请稍后重试',
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="grid min-h-screen bg-[#f4f7fb] lg:grid-cols-[1.1fr_0.9fr]">
      <section className="relative hidden overflow-hidden bg-[#0f3974] p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="absolute -right-28 -top-28 size-[460px] rounded-full border border-white/10 bg-blue-400/10" />
        <div className="absolute -bottom-40 left-20 size-[520px] rounded-full border border-white/10 bg-cyan-300/5" />
        <Logo inverse />
        <div className="relative max-w-xl">
          <Badge className="mb-6 bg-white/10 text-blue-100 hover:bg-white/10">
            <Sparkles className="size-3" /> 数据驱动业务决策
          </Badge>
          <h1 className="text-4xl font-semibold leading-[1.25] tracking-tight">
            从数据明细到业务洞察，
            <br />
            让每个人都能轻松完成。
          </h1>
          <p className="mt-5 max-w-lg text-base leading-7 text-blue-100/70">
            上传
            Excel，组合字段与算法，即刻生成可筛选、可下钻、可分享的统计报表。
          </p>
          <div className="mt-10 grid grid-cols-3 gap-6 border-t border-white/10 pt-7">
            <LoginStat value="100万+" label="单表数据行" />
            <LoginStat value="3分钟" label="快速生成报表" />
            <LoginStat value="多层级" label="数据权限" />
          </div>
        </div>
        <p className="relative text-xs text-blue-200/50">
          © 2026 指标分析与快速报表平台
        </p>
      </section>
      <section className="flex items-center justify-center p-6 md:p-12">
        <div className="w-full max-w-[410px]">
          <div className="mb-10 lg:hidden">
            <Logo />
          </div>
          <div className="mb-8">
            <h2 className="text-2xl font-semibold tracking-tight text-slate-950">
              欢迎登录
            </h2>
            <p className="mt-2 text-sm text-slate-500">
              使用公司管理员分配的账号进入系统
            </p>
          </div>
          <div className="space-y-5">
            <label className="block">
              <span className="mb-2 block text-sm font-medium">账号</span>
              <div className="relative">
                <UserRound className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
                <Input
                  value={username}
                  onChange={(event) => { setUsername(event.target.value); setOtp(''); setNeedsOtp(false); }}
                  onKeyDown={(event) => event.key === 'Enter' && login()}
                  className="h-11 bg-white pl-10"
                  autoComplete="username"
                />
              </div>
            </label>
            <label className="block">
              <span className="mb-2 block text-sm font-medium">密码</span>
              <div className="relative">
                <LockKeyhole className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
                <Input
                  type="password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  onKeyDown={(event) => event.key === 'Enter' && login()}
                  className="h-11 bg-white pl-10"
                  autoComplete="current-password"
                />
              </div>
            </label>
            {needsOtp && <label className="block">
              <span className="mb-2 block text-sm font-medium">验证器验证码或恢复码</span>
              <Input value={otp} onChange={(event) => setOtp(event.target.value)}
                onKeyDown={(event) => event.key === 'Enter' && login()}
                autoComplete="one-time-code" maxLength={24} className="h-11 bg-white" />
            </label>}
            <div className="flex items-center justify-between text-xs">
              <label className="flex items-center gap-2 text-slate-500">
                <Checkbox />
                记住账号
              </label>
              <button className="text-primary hover:underline">
                忘记密码？
              </button>
            </div>
            <Button
              className="h-11 w-full bg-primary text-sm shadow-lg shadow-blue-200"
              onClick={login}
              disabled={loading || !username || !password || (needsOtp && !otp)}
            >
              {loading ? '正在登录…' : '登录系统'}{' '}
              {loading ? (
                <RefreshCw className="size-4 animate-spin" />
              ) : (
                <ArrowRight className="size-4" />
              )}
            </Button>
            {error && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                {error}
              </div>
            )}
          </div>
          <div className="mt-7 rounded-xl border border-blue-100 bg-blue-50/70 p-3 text-xs leading-5 text-blue-700">
            <CircleHelp className="mr-1 inline size-3.5" />
            为保障账号安全，系统不会默认填写账号或密码。
          </div>
        </div>
      </section>
    </main>
  );
}

function LoginStat({ value, label }: { value: string; label: string }) {
  return (
    <div>
      <div className="text-xl font-semibold">{value}</div>
      <div className="mt-1 text-xs text-blue-200/60">{label}</div>
    </div>
  );
}

function Logo({ inverse = false }: { inverse?: boolean }) {
  return (
    <div className="relative flex items-center gap-3">
      <div
        className={`grid size-9 place-items-center rounded-[11px] ${inverse ? 'bg-white text-blue-700' : 'bg-primary text-white'} shadow-[0_6px_18px_rgb(31_103_224/24%)]`}
      >
        <BarChart3 className="size-5" />
      </div>
      <div>
        <div
          className={`text-[15px] font-semibold tracking-tight ${inverse ? 'text-white' : 'text-slate-950'}`}
        >
          指标分析平台
        </div>
        <div
          className={`text-[9px] tracking-[0.16em] ${inverse ? 'text-blue-200/70' : 'text-slate-400'}`}
        >
          INSIGHT STUDIO
        </div>
      </div>
    </div>
  );
}

function Sidebar({
  page,
  navigate,
  onLogout,
  user,
  className,
}: {
  page: PageKey;
  navigate: (page: PageKey) => void;
  onLogout: () => void;
  user: CurrentUser;
  className?: string;
}) {
  return (
    <aside
      className={`fixed bottom-0 left-0 top-[72px] w-[232px] flex-col border-r border-slate-200/80 bg-white ${className ?? ''}`}
    >
      <nav
        className="flex-1 space-y-1 overflow-y-auto px-3 py-4"
        aria-label="主导航"
      >
        <NavItem
          icon={Home}
          label="工作台"
          active={page === 'dashboard'}
          onClick={() => navigate('dashboard')}
        />
        {!['viewer', 'city_uploader'].includes(user.role) && (
          <NavItem
            icon={UploadCloud}
            label="数据导入"
            active={page === 'upload'}
            onClick={() => navigate('upload')}
          />
        )}
        {(user.role !== 'city_uploader' || user.bound_data_access) && (
          <NavItem
            icon={Table2}
            label="原始报表"
            active={page === 'raw'}
            onClick={() => navigate('raw')}
          />
        )}
        {(user.role === 'admin' || user.role === 'city_uploader' || user.payroll_access || user.feedback_access || user.salary_analysis_access) && (
          <>
            <div className="px-3 pb-1 pt-4 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">
              专项业务
            </div>
            {(user.role === 'admin' || user.role === 'city_uploader' || user.payroll_access) && <NavItem
              icon={ClipboardCheck}
              label="装维薪酬稽核"
              active={page === 'payroll'}
              onClick={() => navigate('payroll')}
              badge="新"
            />}
            {(user.role === 'admin' || user.role === 'city_uploader') && (
              <NavItem
                icon={Coins}
                label="装维结算费用统计"
                active={page === 'settlement'}
                onClick={() => navigate('settlement')}
                badge="新"
              />
            )}
            {user.feedback_access && (
              <NavItem
                icon={MessageSquarePlus}
                label="一线流程意见反馈"
                active={page === 'feedback'}
                onClick={() => navigate('feedback')}
                badge="新"
              />
            )}
            {user.salary_analysis_access && <NavItem icon={Coins} label="装维薪酬分析" active={page === 'salary-analysis'} onClick={() => navigate('salary-analysis')} />}
          </>
        )}
        {(user.work_order_audit_access || user.account_change_audit_access) && (
          <details open className="group mt-3">
            <summary className="flex cursor-pointer list-none items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
              <ShieldAlert size={17}/>异常稽核 <ChevronDown className="ml-auto size-4 group-open:rotate-180"/>
            </summary>
            <div className="ml-3 border-l border-slate-200 pl-2">
              {user.work_order_audit_access && <NavItem icon={ClipboardCheck} label="工单异常稽核" active={page==='work-order-audit'} onClick={()=>navigate('work-order-audit')}/>}
              {user.account_change_audit_access && <NavItem icon={Fingerprint} label="账号变动异常稽核" active={page==='account-change-audit'} onClick={()=>navigate('account-change-audit')}/>}
              {user.work_order_audit_access && <NavItem icon={FileWarning} label="异常撤单稽核" active={page==='cancellation-audit'} onClick={()=>navigate('cancellation-audit')}/>}
            </div>
          </details>
        )}
        {!['viewer', 'city_uploader'].includes(user.role) && (
          <NavItem
            icon={Link2}
            label="表关联"
            active={page === 'relations'}
            onClick={() => navigate('relations')}
          />
        )}
        {user.role !== 'city_uploader' && (
          <div className="px-3 pb-1 pt-4 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">
            报表工作区
          </div>
        )}
        {!['viewer', 'city_uploader'].includes(user.role) && (
          <>
            <NavItem
              icon={Braces}
              label="公式设计器"
              active={page === 'formula'}
              onClick={() => navigate('formula')}
            />
            <NavItem
              icon={LayoutDashboard}
              label="报表设计器"
              active={page === 'designer'}
              onClick={() => navigate('designer')}
              badge="草稿"
            />
          </>
        )}
        {user.role !== 'city_uploader' && (
          <NavItem
            icon={Eye}
            label="报表查看"
            active={page === 'report'}
            onClick={() => navigate('report')}
          />
        )}
        {user.role === 'admin' && (
          <>
            <div className="px-3 pb-1 pt-4 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">
              系统管理
            </div>
            <NavItem
              icon={ShieldCheck}
              label="权限管理"
              active={page === 'permissions'}
              onClick={() => navigate('permissions')}
            />
            <NavItem
              icon={Settings}
              label="操作日志与回收站"
              active={page === 'system'}
              onClick={() => navigate('system')}
            />
          </>
        )}
      </nav>
      <div className="m-3 border-t border-slate-100 pt-3">
        <button
          onClick={onLogout}
          className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-xs text-slate-500 transition hover:bg-slate-50 hover:text-slate-900"
        >
          <ArrowLeft className="size-4" />
          退出当前账号
        </button>
      </div>
    </aside>
  );
}

function NavItem({
  icon: Icon,
  label,
  active,
  onClick,
  badge,
}: {
  icon: LucideIcon;
  label: string;
  active?: boolean;
  onClick: () => void;
  badge?: string;
}) {
  return (
    <button
      onClick={onClick}
      className={`flex h-10 w-full items-center gap-3 rounded-lg px-3 text-sm font-medium transition ${active ? 'bg-blue-50 text-primary' : 'text-slate-500 hover:bg-slate-50 hover:text-slate-900'}`}
    >
      <Icon className="size-[17px]" />
      <span>{label}</span>
      {badge && (
        <span className="ml-auto rounded-full bg-blue-100 px-2 py-0.5 text-[9px] text-blue-700">
          {badge}
        </span>
      )}
    </button>
  );
}

function Topbar({
  title,
  module,
  onModuleChange,
  onOpenFeedback,
  openMobile,
  onLogout,
  user,
  flash,
}: {
  title: string;
  module: ModuleKey;
  onModuleChange: (module: ModuleKey) => void;
  onOpenFeedback: (id: number) => void;
  openMobile: () => void;
  onLogout: () => void;
  user: CurrentUser;
  flash: (message: string) => void;
}) {
  const [profileOpen, setProfileOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement>(null);
  const [notifications, setNotifications] = useState<Array<{ id: number; title: string; body: string; object_type?: string; object_id?: string; is_read: number; created_at: string }>>([]);
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (user.role === 'cutover_auditor') return;
    api<{ items: typeof notifications; unread: number }>('/notifications')
      .then((result) => { setNotifications(result.items); setUnread(result.unread); })
      .catch(() => undefined);
  }, [user.id]);

  useEffect(() => {
    if (!accountMenuOpen) return;
    const closeOnOutsideClick = (event: MouseEvent) => {
      if (!accountMenuRef.current?.contains(event.target as Node)) setAccountMenuOpen(false);
    };
    document.addEventListener('mousedown', closeOnOutsideClick);
    return () => document.removeEventListener('mousedown', closeOnOutsideClick);
  }, [accountMenuOpen]);

  const openNotification = async (item: (typeof notifications)[number]) => {
    if (!item.is_read) {
      api(`/notifications/${item.id}/read`, { method: 'PATCH' }).catch(() => undefined);
      setNotifications((rows) => rows.map((row) => row.id === item.id ? { ...row, is_read: 1 } : row));
      setUnread((value) => Math.max(0, value - 1));
    }
    if (item.object_type === 'feedback' && item.object_id) onOpenFeedback(Number(item.object_id));
  };

  return (
    <>
      <header className="sticky top-0 z-50 flex h-[72px] items-center justify-between border-b border-slate-200/80 bg-white/95 px-4 backdrop-blur-xl md:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <div className="hidden w-[210px] shrink-0 lg:block"><Logo /></div>
          <button
            aria-label="打开导航"
            onClick={openMobile}
            className="grid size-9 place-items-center rounded-lg hover:bg-slate-100 lg:hidden"
          >
            <Menu className="size-5" />
          </button>
          <div className="hidden text-sm font-semibold text-slate-800 sm:block lg:hidden">
            {title}
          </div>
          {user.role === 'cutover_auditor' ? (
            <div className="flex h-10 items-center gap-2 rounded-xl bg-blue-50 px-4 text-sm font-semibold text-blue-700"><ShieldCheck className="size-4" />智能割接稽核</div>
          ) : user.role === 'admin' ? (
            <div className="flex items-center rounded-xl bg-slate-100 p-1">
              <button onClick={() => onModuleChange('analytics')} className={`flex h-9 items-center gap-2 rounded-lg px-3 text-sm font-semibold transition ${module === 'analytics' ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-500 hover:text-slate-800'}`}><BarChart3 className="size-4" />指标分析</button>
              <button onClick={() => onModuleChange('cutover')} className={`flex h-9 items-center gap-2 rounded-lg px-3 text-sm font-semibold transition ${module === 'cutover' ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-500 hover:text-slate-800'}`}><ShieldCheck className="size-4" />智能割接稽核</button>
              <button onClick={() => onModuleChange('materials')} className={`flex h-9 items-center gap-2 rounded-lg px-3 text-sm font-semibold transition ${module === 'materials' ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-500 hover:text-slate-800'}`}><Database className="size-4" />物资管理</button>
            </div>
          ) : (
            <div className="flex h-10 items-center gap-2 rounded-xl bg-blue-50 px-4 text-sm font-semibold text-blue-700"><BarChart3 className="size-4" />指标分析</div>
          )}
        </div>
        <div className="flex items-center gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger aria-label="消息通知" className="relative grid size-9 place-items-center rounded-lg text-slate-500 outline-none hover:bg-slate-100">
              <Bell className="size-[18px]" />
              {unread > 0 && <span className="absolute right-1 top-0.5 grid min-w-4 place-items-center rounded-full bg-red-500 px-1 text-[9px] font-bold text-white ring-2 ring-white">{unread > 9 ? '9+' : unread}</span>}
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-80">
              <DropdownMenuLabel>站内消息 {unread > 0 && <span className="ml-1 text-blue-600">{unread}条未读</span>}</DropdownMenuLabel>
              <DropdownMenuSeparator />
              {notifications.length ? notifications.slice(0, 8).map((item) => (
                <DropdownMenuItem key={item.id} onClick={() => openNotification(item)} className="items-start gap-3 py-3">
                  <span className={`mt-1.5 size-2 shrink-0 rounded-full ${item.is_read ? 'bg-slate-200' : 'bg-blue-600'}`} />
                  <span className="min-w-0"><span className="block truncate text-xs font-semibold text-slate-800">{item.title}</span><span className="mt-1 block line-clamp-2 text-[11px] leading-4 text-slate-500">{item.body}</span></span>
                </DropdownMenuItem>
              )) : <div className="px-4 py-8 text-center text-xs text-slate-400">暂无站内消息</div>}
            </DropdownMenuContent>
          </DropdownMenu>
          <div className="mx-1 h-6 w-px bg-slate-200" />
          <div ref={accountMenuRef} className="relative">
            <button
              type="button"
              aria-label="打开账号菜单"
              aria-expanded={accountMenuOpen}
              onClick={() => setAccountMenuOpen((value) => !value)}
              className="flex items-center gap-2 rounded-lg p-1 pr-2 outline-none transition hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-blue-200"
            >
              <Avatar size="sm" className="size-8">
                <AvatarFallback className="bg-blue-100 font-semibold text-blue-700">
                  {user.display_name.slice(0, 1)}
                </AvatarFallback>
              </Avatar>
              <div className="hidden text-left sm:block">
                <div className="text-xs font-semibold">{user.display_name}</div>
                <div className="text-[10px] text-slate-400">
                  {user.department_name}
                </div>
              </div>
              <ChevronDown className={`size-3 text-slate-400 transition ${accountMenuOpen ? 'rotate-180' : ''}`} />
            </button>
            {accountMenuOpen && <div className="absolute right-0 top-[calc(100%+8px)] z-[90] w-60 rounded-xl border border-slate-200 bg-white p-2 shadow-2xl">
              <div className="px-2 py-2">
                <span className="block text-sm font-semibold text-slate-900">{user.display_name}</span>
                <span className="mt-0.5 block text-xs text-slate-500">账号：{user.username}</span>
              </div>
              <div className="my-1 h-px bg-slate-100" />
              <button className="flex h-10 w-full items-center gap-2.5 rounded-lg px-2.5 text-sm text-slate-700 hover:bg-slate-50" onClick={() => { setAccountMenuOpen(false); setProfileOpen(true); }}>
                <UserRound className="size-4 text-slate-500" />
                用户中心
              </button>
              <button className="flex h-10 w-full items-center gap-2.5 rounded-lg px-2.5 text-sm text-red-600 hover:bg-red-50" onClick={onLogout}>
                <ArrowLeft className="size-4" />
                退出登录
              </button>
            </div>}
          </div>
        </div>
      </header>
      <UserCenterDialog
        open={profileOpen}
        onOpenChange={setProfileOpen}
        user={user}
        flash={flash}
      />
    </>
  );
}

function UserCenterDialog({
  open,
  onOpenChange,
  user,
  flash,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  user: CurrentUser;
  flash: (message: string) => void;
}) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const roleLabels: Record<CurrentUser['role'], string> = {
    admin: '管理员',
    designer: '报表设计者',
    viewer: '普通查看者',
    city_uploader: '地市填报员',
    cutover_auditor: '割接审核员',
  };

  const clearPasswordForm = () => {
    setCurrentPassword('');
    setNewPassword('');
    setConfirmPassword('');
    setError('');
  };

  const submitPassword = async () => {
    setError('');
    if (!currentPassword) {
      setError('请输入当前密码');
      return;
    }
    if (newPassword.length < 8) {
      setError('新密码至少需要8位');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('两次输入的新密码不一致');
      return;
    }
    setLoading(true);
    try {
      await api('/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      clearPasswordForm();
      onOpenChange(false);
      flash('密码已重置，请使用新密码登录');
      notifySessionEnded();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '密码重置失败，请稍后重试');
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) clearPasswordForm();
        onOpenChange(nextOpen);
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[560px]">
        <DialogHeader>
          <DialogTitle>用户中心</DialogTitle>
          <DialogDescription>账号资料由管理员维护，您可以在此查看资料和重置登录密码。</DialogDescription>
        </DialogHeader>

        <div className="flex items-center gap-4 rounded-xl border border-blue-100 bg-blue-50/60 p-4">
          <Avatar className="size-12">
            <AvatarFallback className="bg-blue-100 text-lg font-semibold text-blue-700">
              {user.display_name.slice(0, 1)}
            </AvatarFallback>
          </Avatar>
          <div className="min-w-0">
            <div className="font-semibold text-slate-950">{user.display_name}</div>
            <div className="mt-1 text-sm text-slate-500">{roleLabels[user.role]} · {user.department_name}</div>
          </div>
          <Badge className="ml-auto bg-emerald-50 text-emerald-700 hover:bg-emerald-50">账号正常</Badge>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <ReadonlyAccountField label="登录账号" value={user.username} />
          <ReadonlyAccountField label="姓名" value={user.display_name} />
          <ReadonlyAccountField label="账号角色" value={roleLabels[user.role]} />
          <ReadonlyAccountField label="所属部门" value={user.department_name || '--'} />
          <ReadonlyAccountField label="绑定地市" value={user.city || '未绑定'} />
          <ReadonlyAccountField label="账号状态" value={user.status === 'active' ? '启用' : user.status} />
        </div>

        <div className="border-t border-slate-100 pt-5">
          <div className="mb-4 flex items-center gap-2">
            <div className="grid size-8 place-items-center rounded-lg bg-blue-50 text-primary">
              <KeyRound className="size-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900">重置登录密码</div>
              <div className="text-xs text-slate-500">需验证当前密码，新密码至少8位</div>
            </div>
          </div>
          <div className="space-y-3">
            <Input
              type="password"
              autoComplete="current-password"
              placeholder="请输入当前密码"
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
            />
            <div className="grid gap-3 sm:grid-cols-2">
              <Input
                type="password"
                autoComplete="new-password"
                placeholder="请输入新密码"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
              />
              <Input
                type="password"
                autoComplete="new-password"
                placeholder="请再次输入新密码"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                onKeyDown={(event) => event.key === 'Enter' && submitPassword()}
              />
            </div>
            {error && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>
            )}
          </div>
        </div>

        {open && user.role === 'admin' && <AdminAuthenticator />}

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>关闭</Button>
          <Button
            onClick={submitPassword}
            disabled={loading || !currentPassword || !newPassword || !confirmPassword}
          >
            {loading ? <RefreshCw className="size-4 animate-spin" /> : <KeyRound className="size-4" />}
            {loading ? '正在重置…' : '重置密码'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ReadonlyAccountField({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2.5">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 truncate text-sm font-medium text-slate-800" title={value}>{value}</div>
    </div>
  );
}

function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight text-slate-950">
          {title}
        </h1>
        <p className="mt-1 text-sm text-slate-500">{description}</p>
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

function DashboardScreen({
  navigate,
  user,
}: {
  navigate: (p: PageKey) => void;
  user: CurrentUser;
}) {
  const [summary, setSummary] = useState<{
    table_count: number;
    report_count: number;
    row_count: number;
    imports: Array<{ id: string; filename: string; status: string }>;
    recent_reports: Array<{
      id: number;
      name: string;
      creator_name: string;
      updated_at: string;
      status: string;
    }>;
  } | null>(null);

  useEffect(() => {
    api<typeof summary>('/dashboard').then(setSummary).catch(() => undefined);
  }, []);

  const stats = [
    {
      label: '数据表',
      value: String(summary?.table_count ?? '--'),
      meta: `共 ${Number(summary?.row_count ?? 0).toLocaleString('zh-CN')} 行数据`,
      icon: Database,
      tone: 'blue',
    },
    {
      label: '统计报表',
      value: String(summary?.report_count ?? '--'),
      meta: '当前账号可访问',
      icon: LayoutDashboard,
      tone: 'violet',
    },
    {
      label: '本月导入',
      value: String(summary?.imports.length ?? '--'),
      meta: '最近导入任务',
      icon: FileSpreadsheet,
      tone: 'emerald',
    },
    {
      label: '待处理任务',
      value: String(
        summary?.imports.filter((item) => item.status !== 'completed').length ??
          '--',
      ),
      meta: '未完成导入任务',
      icon: Clock3,
      tone: 'amber',
    },
  ];
  return (
    <>
      <PageHeader
        title={`你好，${user.display_name}`}
        description={`${new Intl.DateTimeFormat('zh-CN', { dateStyle: 'long' }).format(new Date())}，这里是公司的数据分析与报表工作台。`}
        actions={
          user.role !== 'viewer' ? (
            <Button className="h-9 bg-primary" onClick={() => navigate('upload')}>
              <Plus />
              上传数据
            </Button>
          ) : undefined
        }
      />
      <div className="mb-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {stats.map((s) => (
          <StatCard key={s.label} {...s} />
        ))}
      </div>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.65fr)_minmax(320px,0.8fr)]">
        <TrendCard />
        <CoreMetricCard />
      </div>
      <Card className="mt-5 border-0 bg-white ring-1 ring-slate-200/80">
        <CardHeader>
          <CardTitle>最近报表</CardTitle>
          <CardDescription>快速继续编辑或查看近期使用的报表</CardDescription>
          <CardAction>
            <Button
              variant="ghost"
              size="sm"
              className="text-primary"
              onClick={() => navigate('report')}
            >
              查看全部
            </Button>
          </CardAction>
        </CardHeader>
        <CardContent className="overflow-x-auto px-0">
          <table className="data-table min-w-[700px]">
            <thead>
              <tr>
                <th>报表名称</th>
                <th>负责人</th>
                <th>更新时间</th>
                <th>状态</th>
                <th className="text-right">近30天访问</th>
              </tr>
            </thead>
            <tbody>
              {(summary?.recent_reports ?? []).map((r) => (
                <tr
                  key={r.id}
                  onClick={() =>
                    navigate(r.status === 'draft' ? 'designer' : 'report')
                  }
                  className="cursor-pointer"
                >
                  <td className="font-medium text-slate-800">
                    <span className="mr-3 inline-grid size-8 place-items-center rounded-lg bg-blue-50 text-primary">
                      <BarChart3 className="size-4" />
                    </span>
                    {r.name}
                  </td>
                  <td>{r.creator_name}</td>
                  <td>{new Date(r.updated_at).toLocaleString('zh-CN')}</td>
                  <td>
                    <StatusBadge
                      status={r.status === 'published' ? '已发布' : '草稿'}
                    />
                  </td>
                  <td className="text-right font-medium text-slate-800">
                    --
                  </td>
                </tr>
              ))}
              {summary?.recent_reports.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-10 text-center text-slate-400">
                    暂无可访问的报表
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </>
  );
}

function StatCard({
  label,
  value,
  meta,
  icon: Icon,
  tone,
}: {
  label: string;
  value: string;
  meta: string;
  icon: LucideIcon;
  tone: string;
}) {
  const tones: Record<string, string> = {
    blue: 'bg-blue-50 text-blue-600',
    violet: 'bg-violet-50 text-violet-600',
    emerald: 'bg-emerald-50 text-emerald-600',
    amber: 'bg-amber-50 text-amber-600',
  };
  return (
    <Card className="border-0 bg-white ring-1 ring-slate-200/80">
      <CardContent className="flex items-center gap-4">
        <div
          className={`grid size-11 place-items-center rounded-xl ${tones[tone]}`}
        >
          <Icon className="size-5" />
        </div>
        <div>
          <div className="text-xs text-slate-500">{label}</div>
          <div className="mt-0.5 text-2xl font-semibold tracking-tight text-slate-950">
            {value}
          </div>
          <div className="mt-1 text-[11px] text-slate-400">{meta}</div>
        </div>
      </CardContent>
    </Card>
  );
}

function TrendCard() {
  return (
    <Card className="border-0 bg-white ring-1 ring-slate-200/80">
      <CardHeader>
        <CardTitle>线下工单趋势</CardTitle>
        <CardDescription>近6个月工单总量与及时处理情况</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm">
            近6个月
            <ChevronDown />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        <ChartContainer
          config={chartConfig}
          className="h-[270px] w-full aspect-auto"
        >
          <AreaChart data={trendData} margin={{ left: 0, right: 10, top: 12 }}>
            <defs>
              <linearGradient id="fillTimely" x1="0" y1="0" x2="0" y2="1">
                <stop
                  offset="5%"
                  stopColor="var(--color-timely)"
                  stopOpacity={0.25}
                />
                <stop
                  offset="95%"
                  stopColor="var(--color-timely)"
                  stopOpacity={0.01}
                />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} strokeDasharray="4 4" />
            <XAxis
              dataKey="month"
              tickLine={false}
              axisLine={false}
              tickMargin={12}
            />
            <YAxis
              tickLine={false}
              axisLine={false}
              width={42}
              tickFormatter={(v) => `${Math.round(v / 1000)}k`}
            />
            <ChartTooltip
              cursor={false}
              content={<ChartTooltipContent indicator="line" />}
            />
            <Area
              dataKey="total"
              type="monotone"
              stroke="#a6c8fb"
              fill="transparent"
              strokeWidth={2}
            />
            <Area
              dataKey="timely"
              type="monotone"
              stroke="var(--color-timely)"
              fill="url(#fillTimely)"
              strokeWidth={2.5}
            />
          </AreaChart>
        </ChartContainer>
      </CardContent>
    </Card>
  );
}

function CoreMetricCard() {
  return (
    <Card className="border-0 bg-[#123c78] text-white shadow-[0_12px_34px_rgb(18_60_120/18%)] ring-0">
      <CardHeader>
        <Badge className="mb-2 bg-white/12 text-blue-100 hover:bg-white/12">
          本月核心指标
        </Badge>
        <CardTitle className="text-white">线下工单及时率</CardTitle>
        <CardDescription className="text-blue-100/70">
          数据更新于今天 09:26
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col justify-between">
        <div>
          <div className="text-[52px] font-semibold leading-none tracking-[-0.05em]">
            94.83<span className="ml-1 text-2xl text-blue-200">%</span>
          </div>
          <div className="mt-3 inline-flex rounded-full bg-emerald-400/15 px-2.5 py-1 text-xs text-emerald-200">
            较上月 +1.42%
          </div>
        </div>
        <div className="mt-8 grid grid-cols-2 border-t border-white/10 pt-5">
          <div>
            <div className="text-xs text-blue-100/60">工单总数</div>
            <div className="mt-1 text-xl font-semibold">12,486</div>
          </div>
          <div>
            <div className="text-xs text-blue-100/60">超时工单</div>
            <div className="mt-1 text-xl font-semibold">646</div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function UploadScreen({
  navigate,
  flash,
}: {
  navigate: (p: PageKey) => void;
  flash: (s: string) => void;
}) {
  const [step, setStep] = useState(1);
  const [inspection, setInspection] = useState<UploadInspection | null>(null);
  const [selectedSheets, setSelectedSheets] = useState<string[]>([]);
  const [mode, setMode] = useState('append');
  const [fieldTypes, setFieldTypes] = useState<Record<string, string>>({});
  const [uniqueFields, setUniqueFields] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<{
    tables: Array<{
      table_id: number;
      table_name: string;
      inserted: number;
      updated: number;
    }>;
  } | null>(null);

  const inspectFile = async (file?: File) => {
    if (!file) return;
    if (file.size > MAX_IMPORT_FILE_BYTES) {
      setError('单个导入文件不能超过 200 MB。');
      return;
    }
    setLoading(true);
    setError('');
    try {
      const form = new FormData();
      form.append('file', file);
      const data = await api<UploadInspection>('/imports/inspect', {
        method: 'POST',
        body: form,
      });
      setInspection(data);
      const nextTypes: Record<string, string> = {};
      const nextUnique: Record<string, string> = {};
      for (const sheet of data.sheets) {
        for (const field of sheet.fields) {
          nextTypes[`${sheet.name}:${field.name}`] = field.type;
        }
        nextUnique[sheet.name] =
          sheet.fields.find((field) => /流水号|编号|账号|唯一/.test(field.name))
            ?.name ?? '';
      }
      setFieldTypes(nextTypes);
      setUniqueFields(nextUnique);
      setSelectedSheets(
        data.sheets
          .filter((sheet) => !sheet.issues.some((issue) => issue.level === 'error'))
          .map((sheet) => sheet.name),
      );
      setStep(2);
      flash('文件检查完成，请选择要导入的工作表');
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '文件检查失败');
    } finally {
      setLoading(false);
    }
  };

  const commitImport = async () => {
    if (!inspection || !selectedSheets.length) return;
    setLoading(true);
    setError('');
    try {
      const sheets = selectedSheets.map((sheetName) => {
        const sheet = inspection.sheets.find((item) => item.name === sheetName)!;
        return {
          sheet_name: sheetName,
          table_name: sheetName,
          mode,
          unique_field: uniqueFields[sheetName] || null,
          fields: sheet.fields.map((field) => ({
            ...field,
            type: fieldTypes[`${sheetName}:${field.name}`] ?? field.type,
          })),
        };
      });
      const form = new FormData();
      form.append('config', JSON.stringify({ sheets }));
      const data = await api<typeof result>(
        `/imports/${inspection.upload_id}/commit`,
        { method: 'POST', body: form },
      );
      setResult(data);
      setStep(4);
      flash('数据导入成功，原始报表已经生成');
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '数据导入失败');
    } finally {
      setLoading(false);
    }
  };

  const next = () => {
    if (step === 1) return;
    if (step === 2 && !selectedSheets.length) {
      setError('请至少选择一个工作表');
      return;
    }
    if (step === 3) {
      commitImport();
      return;
    }
    if (step < 4) setStep(step + 1);
    else navigate('raw');
  };
  return (
    <>
      <PageHeader
        title="导入数据"
        description="上传 Excel 或 CSV，系统将自动识别表头、字段类型和数据问题"
      />
      <div className="mb-6 grid grid-cols-4 gap-2 rounded-xl border border-slate-200 bg-white p-3">
        {['选择文件', '选择工作表', '字段与规则', '完成导入'].map(
          (label, i) => (
            <button
              key={label}
              onClick={() => i + 1 <= step && setStep(i + 1)}
              className={`flex min-w-0 items-center gap-2 rounded-lg p-2 text-left text-xs sm:text-sm ${step === i + 1 ? 'bg-blue-50 font-medium text-primary' : i + 1 < step ? 'text-emerald-600' : 'text-slate-400'}`}
            >
              <span
                className={`grid size-6 shrink-0 place-items-center rounded-full text-xs ${i + 1 < step ? 'bg-emerald-100' : step === i + 1 ? 'bg-primary text-white' : 'bg-slate-100'}`}
              >
                {i + 1 < step ? <Check className="size-3.5" /> : i + 1}
              </span>
              <span className="hidden truncate sm:block">{label}</span>
            </button>
          ),
        )}
      </div>
      <Card className="border-0 bg-white ring-1 ring-slate-200/80">
        <CardContent className="py-2">
          {step === 1 && (
            <div className="mx-auto max-w-3xl py-5">
              <label className="group block cursor-pointer rounded-2xl border-2 border-dashed border-blue-200 bg-blue-50/35 px-6 py-16 text-center transition hover:border-blue-400 hover:bg-blue-50/70">
                <input
                  type="file"
                  accept=".xlsx,.xls,.csv"
                  className="sr-only"
                  disabled={loading}
                  onChange={(event) => inspectFile(event.target.files?.[0])}
                />
                <div className="mx-auto grid size-14 place-items-center rounded-2xl bg-white text-primary shadow-sm ring-1 ring-blue-100">
                  {loading ? (
                    <RefreshCw className="size-7 animate-spin" />
                  ) : (
                    <UploadCloud className="size-7" />
                  )}
                </div>
                <h3 className="mt-5 font-semibold text-slate-900">
                  {loading ? '正在读取并检查文件…' : '点击选择需要导入的文件'}
                </h3>
                <p className="mt-2 text-sm text-slate-500">
                  支持 .xlsx、.xls、.csv，单个文件不超过 200MB
                </p>
                <span className="mt-5 inline-flex h-9 items-center rounded-lg bg-primary px-4 text-sm font-medium text-white">
                  选择本地文件
                </span>
              </label>
              <div className="mt-5 flex items-start gap-3 rounded-xl bg-slate-50 p-4">
                <FileSpreadsheet className="mt-0.5 size-5 text-emerald-600" />
                <div>
                  <div className="text-sm font-medium">导入提示</div>
                  <p className="mt-1 text-xs leading-5 text-slate-500">
                    第一行将作为字段表头。上传后可选择工作表、调整字段类型，并选择覆盖、追加或另存为新表。
                  </p>
                </div>
              </div>
            </div>
          )}
          {step === 2 && (
            <div className="py-3">
              {inspection && <FileSummary inspection={inspection} />}
              <h3 className="mt-6 text-sm font-semibold">选择要导入的工作表</h3>
              <div className="mt-3 grid gap-3 md:grid-cols-3">
                {(inspection?.sheets ?? []).map((sheet) => {
                  const checked = selectedSheets.includes(sheet.name);
                  const blocked = sheet.issues.some(
                    (issue) => issue.level === 'error',
                  );
                  return (
                    <button
                      key={sheet.name}
                      disabled={blocked}
                      onClick={() =>
                        setSelectedSheets(
                          checked
                            ? selectedSheets.filter((x) => x !== sheet.name)
                            : [...selectedSheets, sheet.name],
                        )
                      }
                      className={`rounded-xl border p-4 text-left transition ${blocked ? 'cursor-not-allowed border-red-200 bg-red-50/40 opacity-70' : checked ? 'border-blue-300 bg-blue-50/60 ring-2 ring-blue-100' : 'border-slate-200 hover:border-slate-300'}`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="grid size-9 place-items-center rounded-lg bg-emerald-50 text-emerald-600">
                          <Table2 className="size-4" />
                        </span>
                        <Checkbox checked={checked} disabled={blocked} />
                      </div>
                      <div className="mt-4 text-sm font-semibold">
                        {sheet.name}
                      </div>
                      <div className="mt-1 text-xs text-slate-500">
                        {sheet.rows.toLocaleString('zh-CN')} 行 · {sheet.columns}{' '}
                        列
                      </div>
                      {!!sheet.issues.length && (
                        <div
                          className={`mt-2 text-[11px] ${blocked ? 'text-red-600' : 'text-amber-600'}`}
                        >
                          {sheet.issues[0].message}
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          {step === 3 && (
            <div>
              <div className="mb-5 flex items-center justify-between">
                <div>
                  <h3 className="font-semibold">字段检查与导入规则</h3>
                  <p className="mt-1 text-xs text-slate-500">
                    已选择 {selectedSheets.length} 个工作表，字段类型可在此核对
                  </p>
                </div>
                <Badge className="bg-amber-50 text-amber-700 hover:bg-amber-50">
                  {inspection?.warnings ?? 0} 条提示
                </Badge>
              </div>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="data-table min-w-[720px]">
                  <thead>
                    <tr>
                      <th>字段名称</th>
                      <th>识别类型</th>
                      <th>示例值</th>
                      <th>完整率</th>
                      <th>设置</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(inspection?.sheets.find((sheet) =>
                      selectedSheets.includes(sheet.name),
                    )?.fields ?? []).map((field) => {
                      const sheet = inspection?.sheets.find((item) =>
                        selectedSheets.includes(item.name),
                      );
                      const example = sheet?.preview[0]?.[field.name];
                      return (
                      <tr key={field.name}>
                        <td className="font-medium text-slate-800">
                          {field.name}{' '}
                          {/流水号|编号|账号|唯一/.test(field.name) && (
                            <Badge
                              variant="outline"
                              className="ml-2 text-[9px] text-blue-600"
                            >
                              唯一字段
                            </Badge>
                          )}
                        </td>
                        <td>
                          <NativeSelect
                            value={fieldTypes[`${sheet?.name}:${field.name}`] ?? field.type}
                            onChange={(event) =>
                              setFieldTypes({
                                ...fieldTypes,
                                [`${sheet?.name}:${field.name}`]: event.target.value,
                              })
                            }
                            className="w-28"
                          >
                            <NativeSelectOption value="text">文本</NativeSelectOption>
                            <NativeSelectOption value="integer">整数</NativeSelectOption>
                            <NativeSelectOption value="number">小数</NativeSelectOption>
                            <NativeSelectOption value="date">日期</NativeSelectOption>
                            <NativeSelectOption value="datetime">日期时间</NativeSelectOption>
                            <NativeSelectOption value="boolean">布尔值</NativeSelectOption>
                          </NativeSelect>
                        </td>
                        <td className="font-mono text-xs">
                          {example == null ? '--' : String(example)}
                        </td>
                        <td>{field.success_rate}%</td>
                        <td>
                          <Button variant="ghost" size="icon-sm">
                            <MoreHorizontal />
                          </Button>
                        </td>
                      </tr>
                    )})}
                  </tbody>
                </table>
              </div>
              {selectedSheets[0] && (
                <div className="mt-4 max-w-sm">
                  <FormRow label="唯一字段（用于追加更新去重）">
                    <NativeSelect
                      className="w-full"
                      value={uniqueFields[selectedSheets[0]] ?? ''}
                      onChange={(event) =>
                        setUniqueFields({
                          ...uniqueFields,
                          [selectedSheets[0]]: event.target.value,
                        })
                      }
                    >
                      <NativeSelectOption value="">不设置唯一字段</NativeSelectOption>
                      {(inspection?.sheets.find((sheet) => sheet.name === selectedSheets[0])?.fields ?? []).map((field) => (
                        <NativeSelectOption key={field.name} value={field.name}>{field.name}</NativeSelectOption>
                      ))}
                    </NativeSelect>
                  </FormRow>
                </div>
              )}
              <div className="mt-5">
                <div className="mb-2 text-sm font-medium">
                  同名数据表处理方式
                </div>
                <div className="grid gap-3 md:grid-cols-3">
                  {[
                    ['append', '追加并更新', '相同工单流水号更新，其余新增'],
                    ['replace', '覆盖原表', '使用新数据替换全部原数据'],
                    ['new', '另存为新表', '保留现有表并创建一张新表'],
                  ].map((m) => (
                    <button
                      key={m[0]}
                      onClick={() => setMode(m[0])}
                      className={`rounded-xl border p-3 text-left ${mode === m[0] ? 'border-blue-300 bg-blue-50 ring-2 ring-blue-100' : 'border-slate-200'}`}
                    >
                      <div className="text-sm font-medium">{m[1]}</div>
                      <div className="mt-1 text-xs text-slate-500">{m[2]}</div>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}
          {step === 4 && (
            <div className="mx-auto max-w-xl py-10 text-center">
              <div className="mx-auto grid size-16 place-items-center rounded-full bg-emerald-50 text-emerald-600">
                <CheckCircle2 className="size-8" />
              </div>
              <h3 className="mt-5 text-xl font-semibold">数据导入成功</h3>
              <p className="mt-2 text-sm text-slate-500">
                {inspection?.filename} 已完成检查并导入，共写入{' '}
                {(result?.tables ?? [])
                  .reduce((sum, table) => sum + table.inserted, 0)
                  .toLocaleString('zh-CN')}{' '}
                条新数据
              </p>
              <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-4 text-left">
                <div className="flex justify-between text-sm">
                  <span>数据表</span>
                  <strong>
                    {(result?.tables ?? []).map((table) => table.table_name).join('、')}
                  </strong>
                </div>
                <div className="mt-3 flex justify-between text-sm">
                  <span>处理方式</span>
                  <strong>
                    {mode === 'append'
                      ? '追加并更新'
                      : mode === 'replace'
                        ? '覆盖原表'
                        : '另存为新表'}
                  </strong>
                </div>
                <div className="mt-3 flex justify-between text-sm">
                  <span>原始报表</span>
                  <strong className="text-primary">已自动生成</strong>
                </div>
              </div>
            </div>
          )}
        </CardContent>
        <div className="flex justify-between border-t border-slate-100 px-4 py-4">
          <Button
            variant="outline"
            disabled={step === 1}
            onClick={() => setStep(Math.max(1, step - 1))}
          >
            <ArrowLeft />
            上一步
          </Button>
          <div className="flex gap-2">
            {step === 4 && (
              <Button
                variant="outline"
                onClick={() => {
                  setStep(1);
                  flash('可以继续导入另一份数据');
                }}
              >
                继续导入
              </Button>
            )}
            <Button
              className="bg-primary"
              onClick={next}
              disabled={loading || (step === 2 && !selectedSheets.length)}
            >
              {loading
                ? '正在处理…'
                : step === 3
                  ? '确认导入'
                  : step === 4
                    ? '查看原始报表'
                    : '下一步'}
              {loading ? (
                <RefreshCw className="animate-spin" />
              ) : (
                <ArrowRight />
              )}
            </Button>
          </div>
        </div>
      </Card>
      {error && (
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          {error}
        </div>
      )}
    </>
  );
}

function FileSummary({ inspection }: { inspection: UploadInspection }) {
  return (
    <div className="flex flex-col gap-4 rounded-xl border border-emerald-100 bg-emerald-50/50 p-4 sm:flex-row sm:items-center">
      <div className="grid size-11 place-items-center rounded-xl bg-white text-emerald-600 ring-1 ring-emerald-100">
        <FileSpreadsheet className="size-5" />
      </div>
      <div className="flex-1">
        <div className="text-sm font-semibold">{inspection.filename}</div>
        <div className="mt-1 text-xs text-slate-500">
          {(inspection.size_bytes / 1024 / 1024).toFixed(2)} MB ·{' '}
          {inspection.sheets.length} 个工作表 ·{' '}
          {inspection.blocking_errors ? '存在严重错误' : '检查通过'}
        </div>
      </div>
      <Badge className="bg-emerald-100 text-emerald-700 hover:bg-emerald-100">
        <Check />
        已上传
      </Badge>
    </div>
  );
}

function SettlementFeeScreen({
  user,
  flash,
}: {
  user: CurrentUser;
  flash: (message: string) => void;
}) {
  const currentYear = new Date().getFullYear();
  const currentMonth = `${currentYear}${String(new Date().getMonth() + 1).padStart(2, '0')}`;
  const [tab, setTab] = useState('entry');
  const [month, setMonth] = useState(currentMonth);
  const [city, setCity] = useState(user.city || '南昌市');
  const [amount, setAmount] = useState('');
  const [context, setContext] = useState<SettlementContext | null>(null);
  const [existing, setExisting] = useState<SettlementEntry | null>(null);
  const [reportYear, setReportYear] = useState(String(currentYear));
  const [report, setReport] = useState<SettlementReport | null>(null);
  const [managementEntries, setManagementEntries] = useState<SettlementAdminEntry[]>([]);
  const [managementCity, setManagementCity] = useState('all');
  const [managementMonthMode, setManagementMonthMode] = useState<'single' | 'range'>('range');
  const [managementMonth, setManagementMonth] = useState(currentMonth);
  const [managementStartMonth, setManagementStartMonth] = useState(`${currentYear}01`);
  const [managementEndMonth, setManagementEndMonth] = useState(`${currentYear}12`);
  const [managementPage, setManagementPage] = useState(1);
  const [managementPageSize, setManagementPageSize] = useState(10);
  const [selectedEntryIds, setSelectedEntryIds] = useState<number[]>([]);
  const [deleteSettlementOpen, setDeleteSettlementOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const formatAmount = (value: number | null | undefined) =>
    value === null || value === undefined
      ? '--'
      : new Intl.NumberFormat('zh-CN', {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }).format(value);

  const loadContext = async () => {
    try {
      const nextContext = await api<SettlementContext>('/settlement-fees/context');
      setContext(nextContext);
      if (nextContext.bound_city) setCity(nextContext.bound_city);
      setError('');
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '结算费用模块读取失败');
    } finally {
      setLoading(false);
    }
  };

  const loadCurrent = async (nextMonth = month, nextCity = city) => {
    try {
      const record = await api<SettlementEntry | null>(
        `/settlement-fees/current?month=${nextMonth}&city=${encodeURIComponent(nextCity)}`,
      );
      setExisting(record);
      setAmount(record ? String(record.amount) : '');
      setError('');
    } catch (reason) {
      setExisting(null);
      setAmount('');
      setError(reason instanceof ApiError ? reason.message : '当月数据读取失败');
    }
  };

  const loadReport = async (year = reportYear) => {
    try {
      setLoading(true);
      setReport(await api<SettlementReport>(`/settlement-fees/report?year=${year}`));
      setError('');
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '统计报表读取失败');
    } finally {
      setLoading(false);
    }
  };

  const loadManagement = async () => {
    if (user.role !== 'admin') return;
    try {
      setLoading(true);
      const startKey = managementMonthMode === 'single' ? managementMonth : managementStartMonth;
      const endKey = managementMonthMode === 'single' ? managementMonth : managementEndMonth;
      const startYear = Number(startKey.slice(0, 4));
      const endYear = Number(endKey.slice(0, 4));
      const years = Array.from(
        { length: Math.max(1, endYear - startYear + 1) },
        (_, index) => String(startYear + index),
      );
      const groups = await Promise.all(
        years.map((year) => api<SettlementAdminEntry[]>(`/admin/settlement-fees?year=${year}`)),
      );
      setManagementEntries(
        groups.flat().sort((left, right) =>
          right.month.localeCompare(left.month) || left.city.localeCompare(right.city, 'zh-CN'),
        ),
      );
      setSelectedEntryIds([]);
      setError('');
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '结算费用数据读取失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadContext();
  }, []);

  useEffect(() => {
    loadCurrent(month, city);
  }, [month, city]);

  useEffect(() => {
    if (tab === 'report') loadReport(reportYear);
    if (tab === 'management') loadManagement();
  }, [tab, reportYear]);

  useEffect(() => {
    if (tab === 'management') loadManagement();
  }, [managementMonthMode, managementMonth, managementStartMonth, managementEndMonth]);

  const submit = async () => {
    setSubmitting(true);
    setError('');
    setSuccess('');
    try {
      const record = await api<SettlementEntry>('/settlement-fees', {
        method: 'PUT',
        body: JSON.stringify({ month, city, amount }),
      });
      setExisting(record);
      setAmount(String(record.amount));
      const message = `提交成功：${city}${month.slice(0, 4)}年${Number(month.slice(4))}月结算费用为${formatAmount(record.amount)}元`;
      setSuccess(message);
      flash('结算费用提交成功');
      if (reportYear === month.slice(0, 4)) await loadReport(reportYear);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : '提交失败，请稍后重试');
    } finally {
      setSubmitting(false);
    }
  };

  const reportCities = report?.cities || (
    user.role === 'admin' ? JIANGXI_CITIES : [context?.bound_city || city]
  );
  const managementPeriodStart = managementMonthMode === 'single' ? managementMonth : managementStartMonth;
  const managementPeriodEnd = managementMonthMode === 'single' ? managementMonth : managementEndMonth;
  const filteredManagementEntries = managementEntries.filter((entry) =>
    (managementCity === 'all' || entry.city === managementCity)
    && entry.month >= managementPeriodStart
    && entry.month <= managementPeriodEnd,
  );
  const managementTotalPages = Math.max(1, Math.ceil(filteredManagementEntries.length / managementPageSize));
  const visibleManagementEntries = filteredManagementEntries.slice(
    (managementPage - 1) * managementPageSize,
    managementPage * managementPageSize,
  );

  useEffect(() => {
    setManagementPage((current) => Math.min(current, managementTotalPages));
  }, [managementTotalPages]);

  return (
    <>
      <PageHeader
        title="装维结算费用统计"
        description="各地市按月填报铁通结算费用，系统自动汇总形成月度地市对比报表"
        actions={
          <Badge variant="outline" className="h-9 bg-white px-3 text-slate-600">
            <Coins className="size-4 text-primary" />
            单位：元
          </Badge>
        }
      />

      {error && (
        <div className="mb-5 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="mb-5 grid gap-4 sm:grid-cols-3">
        <PayrollOverviewCard
          icon={MapPin}
          label="当前填报地市"
          value={city}
          description={user.role === 'admin' ? '管理员可切换江西各地市' : '由管理员在账号中绑定'}
          tone="blue"
        />
        <PayrollOverviewCard
          icon={CalendarDays}
          label="当前选择月份"
          value={`${month.slice(0, 4)}年${Number(month.slice(4))}月`}
          description="可使用年月弹窗切换任意月份"
          tone="emerald"
        />
        <PayrollOverviewCard
          icon={Coins}
          label="当前已填费用"
          value={existing ? `${formatAmount(existing.amount)}元` : '尚未填报'}
          description={existing ? `${existing.submitter_name || '--'} · ${existing.submitted_at.replace('T', ' ')}` : '提交后将自动进入统计报表'}
          tone="amber"
        />
      </div>

      <Card className="border-0 bg-white ring-1 ring-slate-200/80">
        <CardContent className="pt-1">
          <Tabs value={tab} onValueChange={(value) => setTab(value as string)}>
            <TabsList variant="line" className="mb-6 w-full justify-start">
              <TabsTrigger value="entry">
                <Pencil />
                结算统计
              </TabsTrigger>
              <TabsTrigger value="report">
                <Table2 />
                统计报表
              </TabsTrigger>
              {user.role === 'admin' && (
                <TabsTrigger value="management">
                  <Trash2 />
                  数据清理
                </TabsTrigger>
              )}
            </TabsList>

            <TabsContent value="entry" className="mt-0">
              <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_350px]">
                <section>
                  <div className="mb-5">
                    <h3 className="text-base font-semibold text-slate-900">填报当月结算费用</h3>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      同一地市、同一月份再次提交会更新原费用，统计报表同步刷新。
                    </p>
                  </div>
                  <div className="grid gap-5 sm:grid-cols-2">
                    <FormRow label="所属地市">
                      {context?.can_select_city ? (
                        <NativeSelect
                          className="w-full bg-white"
                          value={city}
                          onChange={(event) => {
                            setCity(event.target.value);
                            setSuccess('');
                          }}
                        >
                          {(context.cities || JIANGXI_CITIES).map((cityName) => (
                            <NativeSelectOption key={cityName} value={cityName}>{cityName}</NativeSelectOption>
                          ))}
                        </NativeSelect>
                      ) : (
                        <div className="flex h-10 items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 text-sm font-medium text-slate-700">
                          <LockKeyhole className="size-4 text-slate-400" />
                          {city}
                        </div>
                      )}
                    </FormRow>
                    <FormRow label="结算年月">
                      <MonthPicker
                        value={month}
                        onChange={(value) => {
                          setMonth(value);
                          setSuccess('');
                        }}
                      />
                    </FormRow>
                  </div>
                  <div className="mt-5">
                    <FormRow label="当月结算给铁通费用">
                      <div className="relative">
                        <Input
                          value={amount}
                          inputMode="decimal"
                          placeholder="请输入金额，例如：125000.00"
                          className="h-12 pr-14 text-base font-medium"
                          onChange={(event) => {
                            setAmount(event.target.value);
                            setSuccess('');
                          }}
                        />
                        <span className="pointer-events-none absolute inset-y-0 right-4 flex items-center text-sm font-medium text-slate-500">元</span>
                      </div>
                      <p className="mt-2 text-xs leading-5 text-slate-500">金额必须大于或等于0，最多保留两位小数。</p>
                    </FormRow>
                  </div>

                  {success && (
                    <div className="mt-5 flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
                      <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
                      <span>{success}</span>
                    </div>
                  )}

                  <div className="mt-6 flex flex-wrap items-center gap-3">
                    <Button className="h-10 bg-primary px-6" onClick={submit} disabled={submitting || !amount.trim()}>
                      {submitting ? <RefreshCw className="animate-spin" /> : <Save />}
                      {submitting ? '正在提交…' : existing ? '更新结算费用' : '提交结算费用'}
                    </Button>
                    <Button variant="outline" className="bg-white" onClick={() => setTab('report')}>
                      <BarChart3 />
                      查看统计报表
                    </Button>
                  </div>
                </section>

                <aside className="rounded-xl border border-blue-100 bg-blue-50/55 p-5">
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                    <ShieldCheck className="size-4 text-primary" />
                    本次填报信息
                  </div>
                  <div className="mt-5 space-y-3 text-sm">
                    <PreviewLine label="填报地市" value={city} />
                    <PreviewLine label="结算月份" value={`${month.slice(0, 4)}年${Number(month.slice(4))}月`} />
                    <PreviewLine label="费用项目" value="结算给铁通费用" />
                    <PreviewLine label="金额单位" value="人民币元" />
                  </div>
                  <div className="mt-5 rounded-lg bg-white px-3 py-3 text-xs leading-5 text-slate-600 ring-1 ring-blue-100">
                    提交后立即计入统计报表。再次提交同一个月时，系统会用新金额更新原记录。
                  </div>
                </aside>
              </div>
            </TabsContent>

            <TabsContent value="report" className="mt-0">
              <div className="mb-5 flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
                <div>
                  <h3 className="text-base font-semibold text-slate-900">装维结算费用月度统计</h3>
                  <p className="mt-1 text-xs text-slate-500">
                    {user.role === 'admin'
                      ? '全省视图 · 行：月份 · 列：江西各地市 · 单位：元'
                      : `本地市视图 · 仅展示${context?.bound_city || city} · 单位：元`}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <NativeSelect
                    className="w-32 bg-white"
                    value={reportYear}
                    onChange={(event) => setReportYear(event.target.value)}
                  >
                    {[currentYear - 2, currentYear - 1, currentYear, currentYear + 1].map((year) => (
                      <NativeSelectOption key={year} value={String(year)}>{year}年</NativeSelectOption>
                    ))}
                  </NativeSelect>
                  <Button variant="outline" className="bg-white" onClick={() => loadReport(reportYear)} disabled={loading}>
                    <RefreshCw className={loading ? 'animate-spin' : ''} />
                    刷新
                  </Button>
                  {user.role === 'admin' && (
                    <Button
                      className="bg-primary"
                      onClick={() =>
                        download(
                          `/settlement-fees/report/export?year=${reportYear}`,
                          `装维结算费用统计_${reportYear}.xlsx`,
                        )
                          .then(() => flash('结算费用统计报表已下载'))
                          .catch((reason) =>
                            flash(reason instanceof ApiError ? reason.message : '报表下载失败'),
                          )
                      }
                    >
                      <Download />
                      下载 Excel
                    </Button>
                  )}
                </div>
              </div>

              <div className={`${user.role === 'admin' ? 'overflow-x-auto' : 'overflow-hidden'} rounded-xl border border-slate-200`}>
                <table className={`data-table ${user.role === 'admin' ? 'min-w-[1650px]' : 'w-full table-fixed'}`}>
                  <thead>
                    <tr>
                      <th className={`${user.role === 'admin' ? 'sticky left-0 z-10' : 'w-1/2'} bg-slate-50`}>月份</th>
                      {reportCities.map((cityName) => <th key={cityName} className={user.role === 'admin' ? '' : 'w-1/2 text-right'}>{cityName}结算费用（元）</th>)}
                      {user.role === 'admin' && <th>月度合计</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {(report?.rows || []).map((row) => (
                      <tr key={row.month_key} className={row.month_key === currentMonth ? 'bg-blue-50/35' : ''}>
                        <td className={`${user.role === 'admin' ? 'sticky left-0 z-10' : ''} whitespace-nowrap bg-white font-medium text-slate-800`}>{row.month}</td>
                        {reportCities.map((cityName) => (
                          <td key={cityName} className={`whitespace-nowrap text-right font-mono ${user.role === 'admin' ? 'text-xs' : 'text-sm font-medium text-slate-700'}`}>
                            {formatAmount(row.values[cityName])}
                          </td>
                        ))}
                        {user.role === 'admin' && <td className="whitespace-nowrap text-right font-semibold text-slate-900">{formatAmount(row.total)}</td>}
                      </tr>
                    ))}
                    {!loading && report && (
                      <tr className="bg-slate-50 font-semibold">
                        <td className={`${user.role === 'admin' ? 'sticky left-0 z-10' : ''} bg-slate-50 text-slate-900`}>年度合计</td>
                        {report.cities.map((cityName) => (
                          <td key={cityName} className={`whitespace-nowrap text-right font-mono text-slate-800 ${user.role === 'admin' ? 'text-xs' : 'text-sm'}`}>
                            {formatAmount(report.city_totals[cityName])}
                          </td>
                        ))}
                        {user.role === 'admin' && <td className="whitespace-nowrap text-right text-primary">{formatAmount(report.grand_total)}</td>}
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {loading && (
                <div className="flex items-center justify-center gap-2 py-10 text-sm text-slate-500">
                  <RefreshCw className="size-4 animate-spin" />
                  正在生成统计报表…
                </div>
              )}
            </TabsContent>

            {user.role === 'admin' && (
              <TabsContent value="management" className="mt-0">
                <div className="mb-5 flex flex-col justify-between gap-4 xl:flex-row xl:items-end">
                  <div>
                    <h3 className="text-base font-semibold text-slate-900">结算费用数据清理</h3>
                    <p className="mt-1 text-xs text-slate-500">勾选需要清除的地市月份记录，删除后统计报表会立即更新。</p>
                  </div>
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                    <NativeSelect
                      className="w-full bg-white sm:w-36"
                      value={managementCity}
                      onChange={(event) => {
                        setManagementCity(event.target.value);
                        setManagementPage(1);
                        setSelectedEntryIds([]);
                      }}
                    >
                      <NativeSelectOption value="all">全省地市</NativeSelectOption>
                      {JIANGXI_CITIES.map((cityName) => (
                        <NativeSelectOption key={cityName} value={cityName}>{cityName}</NativeSelectOption>
                      ))}
                    </NativeSelect>
                    <div className="w-full sm:w-[310px]">
                      <MonthFilterPicker
                        mode={managementMonthMode}
                        month={managementMonth}
                        startMonth={managementStartMonth}
                        endMonth={managementEndMonth}
                        onChange={(value) => {
                          setManagementMonthMode(value.mode);
                          setManagementMonth(value.month);
                          setManagementStartMonth(value.startMonth);
                          setManagementEndMonth(value.endMonth);
                          setManagementPage(1);
                          setSelectedEntryIds([]);
                        }}
                      />
                    </div>
                    <Button variant="outline" className="bg-white" onClick={() => loadManagement()} disabled={loading}>
                      <RefreshCw className={loading ? 'animate-spin' : ''} />
                      刷新
                    </Button>
                    <Button
                      className="bg-red-600 text-white hover:bg-red-700"
                      disabled={selectedEntryIds.length === 0}
                      onClick={() => setDeleteSettlementOpen(true)}
                    >
                      <Trash2 />
                      删除已选（{selectedEntryIds.length}）
                    </Button>
                  </div>
                </div>
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="data-table min-w-[820px]">
                    <thead>
                      <tr>
                        <th className="w-12">
                          <Checkbox
                            aria-label="全选结算费用记录"
                            checked={visibleManagementEntries.length > 0 && visibleManagementEntries.every((item) => selectedEntryIds.includes(item.id))}
                            onCheckedChange={(checked) => setSelectedEntryIds((current) => {
                              const visibleIds = visibleManagementEntries.map((item) => item.id);
                              return checked
                                ? Array.from(new Set([...current, ...visibleIds]))
                                : current.filter((id) => !visibleIds.includes(id));
                            })}
                          />
                        </th>
                        <th>结算月份</th>
                        <th>地市</th>
                        <th>结算费用（元）</th>
                        <th>提交人</th>
                        <th>提交时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleManagementEntries.map((entry) => (
                        <tr key={entry.id}>
                          <td>
                            <Checkbox
                              aria-label={`选择${entry.city}${entry.month}结算费用`}
                              checked={selectedEntryIds.includes(entry.id)}
                              onCheckedChange={(checked) => setSelectedEntryIds((current) => checked ? [...current, entry.id] : current.filter((id) => id !== entry.id))}
                            />
                          </td>
                          <td className="font-medium text-slate-800">{entry.month.slice(0, 4)}年{Number(entry.month.slice(4))}月</td>
                          <td>{entry.city}</td>
                          <td className="text-right font-mono">{formatAmount(entry.amount)}</td>
                          <td>{entry.submitter_name || '--'}</td>
                          <td>{entry.submitted_at.replace('T', ' ')}</td>
                        </tr>
                      ))}
                      {!loading && filteredManagementEntries.length === 0 && (
                        <tr><td colSpan={6} className="py-12 text-center text-slate-400">当前地市和月份范围内暂无可清理数据</td></tr>
                      )}
                    </tbody>
                  </table>
                </div>
                <TablePagination
                  page={managementPage}
                  pageSize={managementPageSize}
                  total={filteredManagementEntries.length}
                  onPageChange={setManagementPage}
                  onPageSizeChange={(value) => {
                    setManagementPageSize(value);
                    setManagementPage(1);
                    setSelectedEntryIds([]);
                  }}
                />
              </TabsContent>
            )}
          </Tabs>
        </CardContent>
      </Card>
      <Dialog open={deleteSettlementOpen} onOpenChange={setDeleteSettlementOpen}>
        <DialogContent className="sm:max-w-[460px]">
          <DialogHeader>
            <DialogTitle>确认删除结算费用数据</DialogTitle>
            <DialogDescription>即将删除所选的{selectedEntryIds.length}条地市月份记录。</DialogDescription>
          </DialogHeader>
          <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-3 text-sm leading-6 text-red-700">
            删除后对应金额会从统计报表中消失，此操作不能撤销，但系统会保留管理员删除日志。
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteSettlementOpen(false)}>取消</Button>
            <Button
              className="bg-red-600 text-white hover:bg-red-700"
              onClick={async () => {
                try {
                  setLoading(true);
                  const result = await api<{ deleted_count: number }>('/admin/settlement-fees', {
                    method: 'DELETE',
                    body: JSON.stringify({ ids: selectedEntryIds }),
                  });
                  flash(`已删除${result.deleted_count}条结算费用记录`);
                  setDeleteSettlementOpen(false);
                  await Promise.all([loadManagement(), loadReport(reportYear)]);
                  await loadCurrent(month, city);
                } catch (reason) {
                  flash(reason instanceof ApiError ? reason.message : '结算费用数据删除失败');
                } finally {
                  setLoading(false);
                }
              }}
            >
              <Trash2 />
              确认删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

type PayrollAuditState = 'ready' | 'checking' | 'failed' | 'passed';

function PayrollAuditScreen({
  user,
  flash,
}: {
  user: CurrentUser;
  flash: (message: string) => void;
}) {
  const [tab, setTab] = useState('submit');
  const [month, setMonth] = useState('202609');
  const [city, setCity] = useState(user.city || '南昌市');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [auditState, setAuditState] = useState<PayrollAuditState>('ready');
  const [result, setResult] = useState<PayrollAuditResult | null>(null);
  const [context, setContext] = useState<PayrollContext | null>(null);
  const [history, setHistory] = useState<PayrollSubmission[]>([]);
  const [pageError, setPageError] = useState('');
  const [guideOpen, setGuideOpen] = useState(false);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [templateFile, setTemplateFile] = useState<File | null>(null);
  const [templateVersion, setTemplateVersion] = useState('V2.2');
  const [templateDate, setTemplateDate] = useState('2026-10-01');
  const [selectedPayrollIds, setSelectedPayrollIds] = useState<string[]>([]);
  const [deletePayrollOpen, setDeletePayrollOpen] = useState(false);
  const [historyCity, setHistoryCity] = useState(user.role === 'admin' ? 'all' : (user.city || '南昌市'));
  const [historyMonth, setHistoryMonth] = useState(
    `${new Date().getFullYear()}${String(new Date().getMonth() + 1).padStart(2, '0')}`,
  );
  const [historyMonthMode, setHistoryMonthMode] = useState<'single' | 'range'>('single');
  const [historyStartMonth, setHistoryStartMonth] = useState(historyMonth);
  const [historyEndMonth, setHistoryEndMonth] = useState(historyMonth);
  const [historyStatus, setHistoryStatus] = useState('all');
  const [historyPage, setHistoryPage] = useState(1);
  const [historyPageSize, setHistoryPageSize] = useState(10);
  const [payrollDownloadMode, setPayrollDownloadMode] = useState<'batch' | 'full' | null>(null);

  const fileName = selectedFile?.name || '';
  const historyPeriodLabel = historyMonthMode === 'single'
    ? `${historyMonth.slice(0, 4)}年${Number(historyMonth.slice(4))}月`
    : `${historyStartMonth.slice(0, 4)}年${Number(historyStartMonth.slice(4))}月—${historyEndMonth.slice(0, 4)}年${Number(historyEndMonth.slice(4))}月`;

  const loadPayroll = async (
    nextCity = city,
    filters: Partial<{
      city: string;
      monthMode: 'single' | 'range';
      month: string;
      startMonth: string;
      endMonth: string;
      status: string;
    }> = {},
  ) => {
    try {
      const nextHistoryCity = filters.city ?? historyCity;
      const nextMonthMode = filters.monthMode ?? historyMonthMode;
      const nextHistoryMonth = filters.month ?? historyMonth;
      const nextStartMonth = filters.startMonth ?? historyStartMonth;
      const nextEndMonth = filters.endMonth ?? historyEndMonth;
      const nextHistoryStatus = filters.status ?? historyStatus;
      const historyParams = new URLSearchParams();
      if (nextMonthMode === 'single') {
        historyParams.set('month', nextHistoryMonth);
      } else {
        historyParams.set('start_month', nextStartMonth);
        historyParams.set('end_month', nextEndMonth);
      }
      if (nextHistoryCity !== 'all') historyParams.set('city', nextHistoryCity);
      if (nextHistoryStatus !== 'all') historyParams.set('status', nextHistoryStatus);
      const [nextContext, nextHistory] = await Promise.all([
        api<PayrollContext>(`/payroll/context?city=${encodeURIComponent(nextCity)}`),
        api<PayrollSubmission[]>(`/payroll/submissions?${historyParams.toString()}`),
      ]);
      setContext(nextContext);
      setHistory(nextHistory);
      setHistoryPage(1);
      setSelectedPayrollIds([]);
      if (nextContext.bound_city && nextContext.bound_city !== city) {
        setCity(nextContext.bound_city);
      }
      setPageError('');
    } catch (reason) {
      setPageError(reason instanceof ApiError ? reason.message : '薪酬稽核数据读取失败');
    }
  };

  useEffect(() => {
    loadPayroll();
  }, []);

  const historyTotalPages = Math.max(1, Math.ceil(history.length / historyPageSize));
  const visibleHistory = history.slice(
    (historyPage - 1) * historyPageSize,
    historyPage * historyPageSize,
  );

  useEffect(() => {
    setHistoryPage((current) => Math.min(current, historyTotalPages));
  }, [historyTotalPages]);

  const selectFile = (file?: File) => {
    if (!file) return;
    setSelectedFile(file);
    setResult(null);
    setAuditState('ready');
    flash('文件已选择，可以开始稽核');
  };

  const startAudit = async () => {
    if (!selectedFile) return;
    setAuditState('checking');
    setPageError('');
    const body = new FormData();
    body.append('month', month);
    body.append('city', city);
    body.append('file', selectedFile);
    try {
      const nextResult = await api<PayrollAuditResult>('/payroll/audit', {
        method: 'POST',
        body,
      });
      setResult(nextResult);
      setAuditState(nextResult.status);
      flash(nextResult.status === 'passed' ? '稽核通过，本月数据已生效' : '稽核未通过，请下载结果修改');
      await loadPayroll(city);
    } catch (reason) {
      const message = reason instanceof ApiError ? reason.message : '稽核失败，请稍后重试';
      setPageError(message);
      setAuditState('ready');
    }
  };

  const resetAudit = () => {
    setAuditState('ready');
    setSelectedFile(null);
    setResult(null);
    setPageError('');
  };

  const changeCity = (nextCity: string) => {
    setCity(nextCity);
    setSelectedFile(null);
    setResult(null);
    setAuditState('ready');
    loadPayroll(nextCity);
  };

  const changeMonth = (nextMonth: string) => {
    setMonth(nextMonth);
    setSelectedFile(null);
    setResult(null);
    setAuditState('ready');
  };

  const currentHistoryParams = () => {
    const params = new URLSearchParams();
    if (historyMonthMode === 'single') {
      params.set('month', historyMonth);
    } else {
      params.set('start_month', historyStartMonth);
      params.set('end_month', historyEndMonth);
    }
    if (historyCity !== 'all') params.set('city', historyCity);
    if (historyStatus !== 'all') params.set('status', historyStatus);
    return params;
  };

  const batchDownloadPayroll = async () => {
    const selectedRecords = history.filter((record) => selectedPayrollIds.includes(record.id));
    if (selectedRecords.some((record) => !record.downloadable)) {
      flash('批量下载仅支持“当前有效”的记录，请取消勾选失败或已替换记录');
      return;
    }
    setPayrollDownloadMode('batch');
    try {
      await download('/payroll/submissions/batch-download', `装维薪酬批量下载_${historyPeriodLabel}.zip`, {
        method: 'POST',
        body: JSON.stringify({ ids: selectedPayrollIds }),
      });
      flash(`已打包下载${selectedPayrollIds.length}份月度薪酬文件`);
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '批量下载失败');
    } finally {
      setPayrollDownloadMode(null);
    }
  };

  const fullDownloadPayroll = async () => {
    setPayrollDownloadMode('full');
    try {
      const scope = historyCity === 'all' ? '全省' : historyCity;
      await download(
        `/payroll/submissions/export?${currentHistoryParams().toString()}`,
        `${scope}装维薪酬明细汇总_${historyPeriodLabel}.xlsx`,
      );
      flash('当前筛选范围的有效薪酬明细已汇总下载');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '全量下载失败');
    } finally {
      setPayrollDownloadMode(null);
    }
  };

  return (
    <>
      <PageHeader
        title="装维薪酬稽核"
        description="按地市和月份提交薪酬明细，系统自动检查模板、数据格式与金额公式"
        actions={
          <>
            <Button
              variant="outline"
              className="bg-white"
              onClick={() => setGuideOpen(true)}
            >
              <CircleHelp />
              填写说明
            </Button>
            <Button
              className="bg-primary"
              onClick={() =>
                download('/payroll/template/download', context?.template.filename || '薪酬收集表模板.xlsx')
                  .then(() => flash('最新薪酬模板已下载'))
                  .catch((reason) => flash(reason instanceof ApiError ? reason.message : '模板下载失败'))
              }
            >
              <Download />
              下载最新模板
            </Button>
          </>
        }
      />

      <div className="mb-5 grid gap-4 sm:grid-cols-3">
        <PayrollOverviewCard
          icon={MapPin}
          label="当前填报地市"
          value={city}
          description={
            user.role === 'admin'
              ? '管理员可切换地市查看或代填'
              : '由管理员在账号中绑定'
          }
          tone="blue"
        />
        <PayrollOverviewCard
          icon={FileCheck2}
          label="当前有效数据"
          value={context?.current ? `${context.current.month.slice(0, 4)}年${Number(context.current.month.slice(4))}月` : '暂无'}
          description={context?.current ? `${context.current.total_rows}条明细 · ${context.current.creator_name || '管理员'}提交` : '当前地市尚无有效数据'}
          tone="emerald"
        />
        <PayrollOverviewCard
          icon={ShieldAlert}
          label="当前筛选情况"
          value={`${history.filter((item) => item.status === 'passed').length}次通过`}
          description={`${historyPeriodLabel} · ${history.filter((item) => item.status === 'failed').length}次失败 · 共${history.length}次提交`}
          tone="amber"
        />
      </div>

      {pageError && (
        <div className="mb-5 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>{pageError}</span>
        </div>
      )}

      <Card className="border-0 bg-white ring-1 ring-slate-200/80">
        <CardContent className="pt-1">
          <Tabs value={tab} onValueChange={(value) => setTab(value as string)}>
            <TabsList variant="line" className="mb-5 w-full justify-start">
              <TabsTrigger value="submit">
                <UploadCloud />
                薪酬上传稽核
              </TabsTrigger>
              <TabsTrigger value="history">
                <History />
                提交记录
              </TabsTrigger>
              {user.role === 'admin' && (
                <TabsTrigger value="template">
                  <FileSpreadsheet />
                  模板管理
                </TabsTrigger>
              )}
            </TabsList>

            <TabsContent value="submit" className="mt-0">
              <div className="mb-5 grid gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-4">
                {[
                  ['1', '选择月份', true],
                  ['2', '上传明细', true],
                  ['3', '自动稽核', auditState !== 'ready'],
                  [
                    '4',
                    '确认结果',
                    auditState === 'failed' || auditState === 'passed',
                  ],
                ].map(([number, label, active]) => (
                  <div
                    key={String(number)}
                    className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm ${active ? 'bg-white font-medium text-slate-800 shadow-sm ring-1 ring-slate-200' : 'text-slate-400'}`}
                  >
                    <span
                      className={`grid size-7 shrink-0 place-items-center rounded-full text-xs ${active ? 'bg-primary text-white' : 'bg-slate-200 text-slate-500'}`}
                    >
                      {number}
                    </span>
                    {label}
                  </div>
                ))}
              </div>

              <div className="mb-5 flex flex-col justify-between gap-4 rounded-xl border border-blue-100 bg-blue-50/55 p-4 lg:flex-row lg:items-center">
                <div className="flex items-start gap-3">
                  <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-white text-primary ring-1 ring-blue-100">
                    <Download className="size-5" />
                  </div>
                  <div>
                    <div className="text-sm font-semibold text-slate-900">
                      上传前请删除模板第2行“填写说明”
                    </div>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      下载模板中第2行是说明文字。完成填报后，删除整个第2行，确保第1行为表头、第2行开始为真实数据。
                    </p>
                  </div>
                </div>
                <Button
                  variant="outline"
                  className="shrink-0 border-blue-200 bg-white text-blue-700"
                  onClick={() => setGuideOpen(true)}
                >
                  查看删除示意
                  <ChevronRight />
                </Button>
              </div>

              {(auditState === 'ready' || auditState === 'checking') && (
                <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_330px]">
                  <div>
                    <div className="mb-3 flex items-center justify-between">
                      <div>
                        <h3 className="text-sm font-semibold text-slate-900">
                          选择填报月份与薪酬文件
                        </h3>
                        <p className="mt-1 text-xs text-slate-500">
                          文件中所有“月份”值必须与所选月份一致
                        </p>
                      </div>
                      <Badge variant="outline" className="bg-white text-slate-500">
                        真实数据稽核
                      </Badge>
                    </div>
                    <div className="mb-4 grid gap-4 sm:grid-cols-2">
                      <FormRow label="所属地市">
                        {user.role === 'admin' ? (
                          <NativeSelect
                            className="w-full bg-white"
                            value={city}
                            onChange={(event) => changeCity(event.target.value)}
                          >
                            {(context?.cities || JIANGXI_CITIES).map((cityName) => (
                              <NativeSelectOption key={cityName} value={cityName}>
                                {cityName}
                              </NativeSelectOption>
                            ))}
                          </NativeSelect>
                        ) : (
                          <div className="flex h-10 items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 text-sm font-medium text-slate-600">
                            <LockKeyhole className="size-4 text-slate-400" />
                            {city}
                          </div>
                        )}
                      </FormRow>
                      <FormRow label="填报月份">
                        <MonthPicker value={month} onChange={changeMonth} />
                      </FormRow>
                    </div>

                    <label
                      className={`group block rounded-2xl border-2 border-dashed px-6 py-9 text-center transition ${auditState === 'checking' ? 'cursor-wait border-blue-300 bg-blue-50/55' : 'cursor-pointer border-slate-200 bg-slate-50/40 hover:border-blue-400 hover:bg-blue-50/35'}`}
                      onDragOver={(event) => event.preventDefault()}
                      onDrop={(event) => {
                        event.preventDefault();
                        selectFile(event.dataTransfer.files?.[0]);
                      }}
                    >
                      <input
                        type="file"
                        accept=".xlsx,.xls"
                        className="sr-only"
                        disabled={auditState === 'checking'}
                        onChange={(event) => selectFile(event.target.files?.[0])}
                      />
                      <div className="mx-auto grid size-14 place-items-center rounded-2xl bg-white text-primary shadow-sm ring-1 ring-slate-200">
                        {auditState === 'checking' ? (
                          <RefreshCw className="size-7 animate-spin" />
                        ) : (
                          <UploadCloud className="size-7" />
                        )}
                      </div>
                      <h4 className="mt-4 text-sm font-semibold text-slate-900">
                        {auditState === 'checking'
                          ? '正在检查模板与薪酬明细…'
                          : '拖动文件到此处，或点击重新选择'}
                      </h4>
                      <p className="mt-1 text-xs text-slate-500">
                        支持 .xlsx、.xls，文件表头必须与当前模板一致
                      </p>
                    </label>

                    {fileName && (
                      <div className="mt-4 flex flex-col gap-3 rounded-xl border border-emerald-100 bg-emerald-50/50 p-4 sm:flex-row sm:items-center">
                        <div className="grid size-10 shrink-0 place-items-center rounded-lg bg-white text-emerald-600 ring-1 ring-emerald-100">
                          <FileSpreadsheet className="size-5" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-sm font-semibold text-slate-800">
                            {fileName}
                          </div>
                          <div className="mt-1 text-xs text-slate-500">
                            {(selectedFile!.size / 1024).toFixed(1)} KB · 等待服务端读取Sheet1
                          </div>
                        </div>
                        <Badge className="bg-white text-emerald-700 hover:bg-white">
                          <CheckCircle2 />
                          已选择
                        </Badge>
                      </div>
                    )}
                  </div>

                  <aside className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-semibold text-slate-900">
                        本次提交
                      </h3>
                      <Badge variant="outline" className="bg-white">
                        模板 {context?.template.version || '--'}
                      </Badge>
                    </div>
                    <div className="mt-4 space-y-3 text-sm">
                      <PreviewLine label="填报地市" value={city} />
                      <PreviewLine
                        label="填报月份"
                        value={`${month.slice(0, 4)}年${Number(month.slice(4))}月`}
                      />
                      <PreviewLine label="数据表" value="Sheet1" />
                      <PreviewLine label="已选文件" value={fileName || '尚未选择'} />
                    </div>
                    <div className="my-4 h-px bg-slate-200" />
                    <div className="rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-xs leading-5 text-blue-700">
                      系统会逐行校验28个字段，并复核维护实际收入、应发工资和实发工资。
                    </div>
                    <Button
                      className="mt-4 h-10 w-full bg-primary"
                      disabled={!fileName || auditState === 'checking'}
                      onClick={startAudit}
                    >
                      {auditState === 'checking' ? (
                        <>
                          <RefreshCw className="animate-spin" />
                          正在稽核…
                        </>
                      ) : (
                        <>
                          <ClipboardCheck />
                          开始自动稽核
                        </>
                      )}
                    </Button>
                    <p className="mt-3 text-center text-[11px] leading-5 text-slate-400">
                      将检查表头、必填项、人员类别、日期、重复数据与金额公式
                    </p>
                  </aside>
                </div>
              )}

              {auditState === 'failed' && (
                <PayrollFailedResult
                  fileName={fileName}
                  result={result}
                  onReset={resetAudit}
                  onDownload={() => {
                    if (!result?.result_token) return;
                    download(`/payroll/results/${result.result_token}/download`, `薪酬稽核结果_${month}.xlsx`)
                      .then(() => flash('稽核结果已下载；服务器临时文件将自动清理'))
                      .catch((reason) => flash(reason instanceof ApiError ? reason.message : '结果下载失败'));
                  }}
                />
              )}

              {auditState === 'passed' && (
                <PayrollPassedResult
                  month={month}
                  city={city}
                  fileName={fileName}
                  totalRows={result?.total_rows || 0}
                  onReset={resetAudit}
                  onHistory={() => setTab('history')}
                />
              )}
            </TabsContent>

            <TabsContent value="history" className="mt-0">
              <div className="mb-4 flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    {user.role === 'admin' && historyCity === 'all' ? '全省提交记录' : `${historyCity}提交记录`}
                  </h3>
                </div>
                <div className="flex flex-wrap gap-2">
                  {user.role === 'admin' && (
                    <NativeSelect
                      className="w-36 bg-white"
                      value={historyCity}
                      onChange={(event) => {
                        const nextHistoryCity = event.target.value;
                        setHistoryCity(nextHistoryCity);
                        loadPayroll(city, { city: nextHistoryCity });
                      }}
                    >
                      <NativeSelectOption value="all">全省地市</NativeSelectOption>
                      {JIANGXI_CITIES.map((cityName) => <NativeSelectOption key={cityName} value={cityName}>{cityName}</NativeSelectOption>)}
                    </NativeSelect>
                  )}
                  <div className="w-[260px]">
                    <MonthFilterPicker
                      mode={historyMonthMode}
                      month={historyMonth}
                      startMonth={historyStartMonth}
                      endMonth={historyEndMonth}
                      onChange={(next) => {
                        setHistoryMonthMode(next.mode);
                        setHistoryMonth(next.month);
                        setHistoryStartMonth(next.startMonth);
                        setHistoryEndMonth(next.endMonth);
                        loadPayroll(city, {
                          monthMode: next.mode,
                          month: next.month,
                          startMonth: next.startMonth,
                          endMonth: next.endMonth,
                        });
                      }}
                    />
                  </div>
                  <NativeSelect
                    className="w-36 bg-white"
                    value={historyStatus}
                    onChange={(event) => {
                      const nextStatus = event.target.value;
                      setHistoryStatus(nextStatus);
                      loadPayroll(city, { status: nextStatus });
                    }}
                  >
                    <NativeSelectOption value="all">全部稽核状态</NativeSelectOption>
                    <NativeSelectOption value="current">当前有效</NativeSelectOption>
                    <NativeSelectOption value="failed">稽核失败</NativeSelectOption>
                    <NativeSelectOption value="replaced">已替换</NativeSelectOption>
                  </NativeSelect>
                  <Button variant="outline" className="h-10 bg-white" onClick={() => loadPayroll(city)}>
                    <RefreshCw />
                    刷新
                  </Button>
                  {user.role === 'admin' && (
                    <Button
                      className="h-10 bg-red-600 text-white hover:bg-red-700"
                      disabled={selectedPayrollIds.length === 0}
                      onClick={() => setDeletePayrollOpen(true)}
                    >
                      <Trash2 />
                      删除已选（{selectedPayrollIds.length}）
                    </Button>
                  )}
                  {context?.can_export && (
                    <Button
                      variant="outline"
                      className="h-10 bg-white text-primary"
                      disabled={selectedPayrollIds.length === 0 || payrollDownloadMode !== null}
                      onClick={batchDownloadPayroll}
                    >
                      {payrollDownloadMode === 'batch' ? <RefreshCw className="animate-spin" /> : <Download />}
                      批量下载（{selectedPayrollIds.length}）
                    </Button>
                  )}
                  {context?.can_export && (
                    <Button
                      className="h-10 bg-primary text-white"
                      disabled={!history.some((record) => record.downloadable) || payrollDownloadMode !== null}
                      onClick={fullDownloadPayroll}
                    >
                      {payrollDownloadMode === 'full' ? <RefreshCw className="animate-spin" /> : <FileSpreadsheet />}
                      全量下载
                    </Button>
                  )}
                </div>
              </div>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="data-table min-w-[1040px]">
                  <thead>
                    <tr>
                      {context?.can_export && (
                        <th className="w-12">
                          <Checkbox
                            aria-label="全选薪酬提交记录"
                            checked={visibleHistory.length > 0 && visibleHistory.every((item) => selectedPayrollIds.includes(item.id))}
                            onCheckedChange={(checked) => setSelectedPayrollIds((current) => {
                              const visibleIds = visibleHistory.map((item) => item.id);
                              return checked
                                ? Array.from(new Set([...current, ...visibleIds]))
                                : current.filter((id) => !visibleIds.includes(id));
                            })}
                          />
                        </th>
                      )}
                      {user.role === 'admin' && <th>地市</th>}
                      <th>填报月份</th>
                      <th>文件名称</th>
                      <th>数据量</th>
                      <th>错误数</th>
                      <th>稽核状态</th>
                      <th>提交时间</th>
                      <th>操作人</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleHistory.map((record) => (
                      <tr key={record.id}>
                        {context?.can_export && (
                          <td>
                            <Checkbox
                              aria-label={`选择${record.city}${record.month}薪酬提交记录`}
                              checked={selectedPayrollIds.includes(record.id)}
                              onCheckedChange={(checked) => setSelectedPayrollIds((current) => checked ? [...current, record.id] : current.filter((id) => id !== record.id))}
                            />
                          </td>
                        )}
                        {user.role === 'admin' && <td className="font-medium text-slate-800">{record.city}</td>}
                        <td className="font-medium text-slate-800">
                          {record.month.slice(0, 4)}年{Number(record.month.slice(4))}月
                        </td>
                        <td className="max-w-[250px] truncate">
                          {record.original_filename}
                        </td>
                        <td>{record.total_rows}条</td>
                        <td
                          className={
                            record.issue_count ? 'font-medium text-red-600' : ''
                          }
                        >
                          {record.issue_count}
                        </td>
                        <td>
                          <PayrollStatus status={record.is_current ? '当前有效' : record.status === 'failed' ? '稽核失败' : '已替换'} />
                        </td>
                        <td>{record.created_at.replace('T', ' ')}</td>
                        <td>{record.creator_name || '--'}</td>
                        <td>
                          {record.downloadable ? (
                            <div className="flex items-center gap-1">
                              <Button
                                size="sm"
                                variant="ghost"
                                className="text-primary"
                                onClick={() => download(`/payroll/submissions/${record.id}/download`, record.original_filename).catch((reason) => flash(reason instanceof ApiError ? reason.message : '附件下载失败'))}
                              >
                                <Download />
                                下载
                              </Button>
                              {user.role === 'admin' && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={async () => {
                                    try {
                                      const nextResult = await api<PayrollAuditResult>(`/admin/payroll/submissions/${record.id}/reaudit`, { method: 'POST' });
                                      setResult(nextResult);
                                      setAuditState(nextResult.status);
                                      setTab('submit');
                                      flash(nextResult.status === 'passed' ? '重新稽核通过' : '重新稽核发现错误');
                                      await loadPayroll(city);
                                    } catch (reason) {
                                      flash(reason instanceof ApiError ? reason.message : '重新稽核失败');
                                    }
                                  }}
                                >
                                  <RefreshCw />
                                  重新稽核
                                </Button>
                              )}
                            </div>
                          ) : (
                            <span className="text-xs text-slate-400">附件已清理</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <TablePagination
                page={historyPage}
                pageSize={historyPageSize}
                total={history.length}
                onPageChange={setHistoryPage}
                onPageSizeChange={(value) => {
                  setHistoryPageSize(value);
                  setHistoryPage(1);
                  setSelectedPayrollIds([]);
                }}
              />
            </TabsContent>

            <TabsContent value="template" className="mt-0">
              <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
                <div>
                  <div className="mb-4 flex items-center justify-between">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900">
                        模板版本
                      </h3>
                      <p className="mt-1 text-xs text-slate-500">
                        新版本启用后，各地市只能使用当前有效模板
                      </p>
                    </div>
                    <Button className="bg-primary" onClick={() => setTemplateOpen(true)}>
                      <Plus />
                      发布新模板
                    </Button>
                  </div>
                  <div className="overflow-hidden rounded-xl border border-slate-200">
                    <div className="flex flex-col gap-4 border-b border-slate-100 bg-blue-50/45 p-5 sm:flex-row sm:items-center">
                      <div className="grid size-12 shrink-0 place-items-center rounded-xl bg-white text-primary shadow-sm ring-1 ring-blue-100">
                        <FileSpreadsheet className="size-6" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h4 className="font-semibold text-slate-900">
                            薪酬收集表模板 {context?.template.version || '--'}
                          </h4>
                          <Badge className="bg-emerald-100 text-emerald-700 hover:bg-emerald-100">
                            当前有效
                          </Badge>
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          28个字段 · 含第2行填写说明 · {context?.template.effective_date || '--'}启用
                        </p>
                      </div>
                      <Button
                        variant="outline"
                        className="bg-white"
                        onClick={() => download('/payroll/template/download', context?.template.filename || '薪酬收集表模板.xlsx')}
                      >
                        <Download />
                        下载
                      </Button>
                    </div>
                    <div className="grid gap-4 p-5 text-sm sm:grid-cols-3">
                      <div>
                        <div className="text-xs text-slate-400">发布人</div>
                        <div className="mt-1 font-medium">系统管理员</div>
                      </div>
                      <div>
                        <div className="text-xs text-slate-400">启用时间</div>
                        <div className="mt-1 font-medium">2026-08-01 00:00</div>
                      </div>
                      <div>
                        <div className="text-xs text-slate-400">适用格式</div>
                        <div className="mt-1 font-medium">.xlsx / .xls</div>
                      </div>
                    </div>
                  </div>
                  <div className="mt-4 overflow-hidden rounded-xl border border-slate-200 opacity-75">
                    <div className="flex items-center gap-4 p-5">
                      <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-slate-100 text-slate-500">
                        <FileSpreadsheet className="size-5" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="font-medium text-slate-700">薪酬收集表模板 V2.0</div>
                        <p className="mt-1 text-xs text-slate-500">2026-04-01至2026-07-31 · 已停用</p>
                      </div>
                      <Badge variant="outline">历史版本</Badge>
                    </div>
                  </div>
                </div>

                <aside className="rounded-xl border border-slate-200 bg-slate-50/60 p-5">
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                    <ShieldCheck className="size-4 text-primary" />
                    当前稽核要点
                  </div>
                  <ul className="mt-4 space-y-3 text-xs leading-5 text-slate-600">
                    {[
                      '表头名称与28个字段顺序必须完全一致',
                      '所有数据月份必须与页面选择月份一致',
                      '地市必须与当前账号绑定地市一致',
                      '同一月份+代维系统ID不得重复',
                      '维护实际收入、应发工资与实发工资按确认公式复核',
                    ].map((rule) => (
                      <li key={rule} className="flex gap-2">
                        <Check className="mt-1 size-3.5 shrink-0 text-emerald-600" />
                        <span>{rule}</span>
                      </li>
                    ))}
                  </ul>
                </aside>
              </div>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>

      <Dialog open={guideOpen} onOpenChange={setGuideOpen}>
        <DialogContent className="sm:max-w-[620px]">
          <DialogHeader>
            <DialogTitle>上传前处理示意</DialogTitle>
            <DialogDescription>
              下载模板保留详细填写说明，上传前需将说明行删除。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="grid grid-cols-[70px_1fr] overflow-hidden rounded-xl border border-slate-200 text-xs">
              <div className="border-b border-r border-slate-200 bg-slate-100 p-3 font-semibold">第1行</div>
              <div className="border-b border-slate-200 bg-slate-100 p-3 font-semibold">月份 · 地市 · 区县 · 姓名 · 代维系统ID…</div>
              <div className="border-b border-r border-red-200 bg-red-50 p-3 font-semibold text-red-700">第2行</div>
              <div className="border-b border-red-200 bg-red-50 p-3 text-red-700 line-through">必填* · 填写规则 · 公式说明…（上传前删除整行）</div>
              <div className="border-r border-slate-200 bg-emerald-50 p-3 font-semibold text-emerald-700">新第2行</div>
              <div className="bg-emerald-50 p-3 text-emerald-700">{month} · {city} · 示例区县 · 张某某 · DW-0187…</div>
            </div>
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-800">
              如果系统在第2行识别到“必填*”或其他说明文字，将直接提示“请删除模板第2行填写说明后重新上传”。
            </div>
          </div>
          <DialogFooter>
            <Button onClick={() => setGuideOpen(false)}>我知道了</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={templateOpen} onOpenChange={setTemplateOpen}>
        <DialogContent className="sm:max-w-[520px]">
          <DialogHeader>
            <DialogTitle>发布新模板</DialogTitle>
            <DialogDescription>
              新版本启用后，所有地市将下载并按新模板提交。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <FormRow label="模板文件">
              <label className="flex h-11 cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-blue-300 bg-blue-50/50 text-sm text-blue-700">
                <UploadCloud className="size-4" />
                {templateFile?.name || '选择 .xlsx 模板'}
                <input type="file" accept=".xlsx" className="sr-only" onChange={(event) => setTemplateFile(event.target.files?.[0] || null)} />
              </label>
            </FormRow>
            <FormRow label="版本号">
              <Input value={templateVersion} onChange={(event) => setTemplateVersion(event.target.value)} />
            </FormRow>
            <FormRow label="启用日期">
              <Input type="date" value={templateDate} onChange={(event) => setTemplateDate(event.target.value)} />
            </FormRow>
            <FormRow label="更新说明">
              <Textarea placeholder="请说明字段或填写规则的变化" />
            </FormRow>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setTemplateOpen(false)}>取消</Button>
            <Button
              disabled={!templateFile || !templateVersion || !templateDate}
              onClick={async () => {
                if (!templateFile) return;
                const body = new FormData();
                body.append('file', templateFile);
                body.append('version', templateVersion);
                body.append('effective_date', templateDate);
                try {
                  await api('/admin/payroll/templates', { method: 'POST', body });
                  setTemplateOpen(false);
                  setTemplateFile(null);
                  flash('新模板已保存并按启用日期生效');
                  await loadPayroll(city);
                } catch (reason) {
                  flash(reason instanceof ApiError ? reason.message : '模板发布失败');
                }
              }}
            >
              <Save />
              确认发布
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={deletePayrollOpen} onOpenChange={setDeletePayrollOpen}>
        <DialogContent className="sm:max-w-[470px]">
          <DialogHeader>
            <DialogTitle>确认删除薪酬稽核数据</DialogTitle>
            <DialogDescription>即将删除所选的{selectedPayrollIds.length}条提交记录。</DialogDescription>
          </DialogHeader>
          <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-3 text-sm leading-6 text-red-700">
            对应薪酬明细、当前有效附件和临时稽核结果将一并删除，删除后不能恢复；系统仅保留管理员操作日志。
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeletePayrollOpen(false)}>取消</Button>
            <Button
              className="bg-red-600 text-white hover:bg-red-700"
              onClick={async () => {
                try {
                  const response = await api<{ deleted_count: number }>('/admin/payroll/submissions', {
                    method: 'DELETE',
                    body: JSON.stringify({ ids: selectedPayrollIds }),
                  });
                  flash(`已删除${response.deleted_count}条薪酬稽核记录及关联数据`);
                  setDeletePayrollOpen(false);
                  await loadPayroll(city);
                } catch (reason) {
                  flash(reason instanceof ApiError ? reason.message : '薪酬稽核数据删除失败');
                }
              }}
            >
              <Trash2 />
              确认删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function MonthFilterPicker({
  mode,
  month,
  startMonth,
  endMonth,
  onChange,
}: {
  mode: 'single' | 'range';
  month: string;
  startMonth: string;
  endMonth: string;
  onChange: (value: {
    mode: 'single' | 'range';
    month: string;
    startMonth: string;
    endMonth: string;
  }) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pickerMode, setPickerMode] = useState<'single' | 'range'>(mode);
  const [viewYear, setViewYear] = useState(Number((mode === 'range' ? startMonth : month).slice(0, 4)));
  const [draftStart, setDraftStart] = useState(startMonth);
  const [draftEnd, setDraftEnd] = useState(endMonth);

  useEffect(() => {
    if (!open) return;
    setPickerMode(mode);
    setViewYear(Number((mode === 'range' ? startMonth : month).slice(0, 4)));
    setDraftStart(startMonth);
    setDraftEnd(endMonth);
  }, [open, mode, month, startMonth, endMonth]);

  const label = mode === 'single'
    ? `${month.slice(0, 4)}年${Number(month.slice(4))}月`
    : `${startMonth.slice(0, 4)}年${Number(startMonth.slice(4))}月 — ${endMonth.slice(0, 4)}年${Number(endMonth.slice(4))}月`;
  const current = new Date();
  const currentMonthKey = `${current.getFullYear()}${String(current.getMonth() + 1).padStart(2, '0')}`;

  const selectMonth = (monthNumber: number) => {
    const value = `${viewYear}${String(monthNumber).padStart(2, '0')}`;
    if (pickerMode === 'single') {
      onChange({ mode: 'single', month: value, startMonth: value, endMonth: value });
      setOpen(false);
      return;
    }
    if (!draftStart || draftEnd) {
      setDraftStart(value);
      setDraftEnd('');
    } else if (value < draftStart) {
      setDraftEnd(draftStart);
      setDraftStart(value);
    } else {
      setDraftEnd(value);
    }
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        aria-label="选择单月或月份范围"
        className="flex h-10 w-full items-center justify-between rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 outline-none transition hover:border-blue-300 focus-visible:ring-2 focus-visible:ring-blue-200"
      >
        <span className="flex min-w-0 items-center gap-2">
          <CalendarDays className="size-4 shrink-0 text-primary" />
          <span className="truncate">{label}</span>
        </span>
        <ChevronDown className="size-4 shrink-0 text-slate-400" />
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[360px] gap-0 p-4">
        <div className="grid grid-cols-2 rounded-lg bg-slate-100 p-1">
          <button
            type="button"
            className={`h-8 rounded-md text-sm font-medium transition ${pickerMode === 'single' ? 'bg-white text-primary shadow-sm' : 'text-slate-500'}`}
            onClick={() => setPickerMode('single')}
          >
            单月
          </button>
          <button
            type="button"
            className={`h-8 rounded-md text-sm font-medium transition ${pickerMode === 'range' ? 'bg-white text-primary shadow-sm' : 'text-slate-500'}`}
            onClick={() => {
              setPickerMode('range');
              if (!draftStart) setDraftStart(month);
              if (!draftEnd) setDraftEnd(month);
            }}
          >
            月份范围
          </button>
        </div>
        <div className="mt-4 flex items-center justify-between border-b border-slate-100 pb-3">
          <button type="button" aria-label="上一年" className="grid size-8 place-items-center rounded-lg text-slate-500 hover:bg-slate-100" onClick={() => setViewYear((year) => year - 1)}>
            <ChevronLeft className="size-4" />
          </button>
          <div className="text-sm font-semibold text-slate-900">{viewYear}年</div>
          <button type="button" aria-label="下一年" className="grid size-8 place-items-center rounded-lg text-slate-500 hover:bg-slate-100" onClick={() => setViewYear((year) => year + 1)}>
            <ChevronRight className="size-4" />
          </button>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {Array.from({ length: 12 }, (_, index) => index + 1).map((monthNumber) => {
            const value = `${viewYear}${String(monthNumber).padStart(2, '0')}`;
            const singleSelected = pickerMode === 'single' && value === month;
            const rangeSelected = pickerMode === 'range' && draftStart && draftEnd && value >= draftStart && value <= draftEnd;
            const endpoint = pickerMode === 'range' && (value === draftStart || value === draftEnd);
            return (
              <button
                key={value}
                type="button"
                onClick={() => selectMonth(monthNumber)}
                className={`relative h-9 rounded-lg text-sm transition ${singleSelected || endpoint ? 'bg-primary font-medium text-white shadow-sm' : rangeSelected ? 'bg-blue-100 font-medium text-blue-700' : 'text-slate-600 hover:bg-blue-50 hover:text-blue-700'}`}
              >
                {monthNumber}月
                {value === currentMonthKey && !singleSelected && !endpoint && (
                  <span className="absolute bottom-1 left-1/2 size-1 -translate-x-1/2 rounded-full bg-primary" />
                )}
              </button>
            );
          })}
        </div>
        {pickerMode === 'range' ? (
          <div className="mt-4 border-t border-slate-100 pt-3">
            <div className="mb-3 rounded-lg bg-blue-50 px-3 py-2 text-xs text-blue-700">
              {draftStart && draftEnd
                ? `已选择：${draftStart.slice(0, 4)}年${Number(draftStart.slice(4))}月 至 ${draftEnd.slice(0, 4)}年${Number(draftEnd.slice(4))}月`
                : draftStart
                  ? '请选择结束月份'
                  : '请选择开始月份'}
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="outline" size="sm" onClick={() => setOpen(false)}>取消</Button>
              <Button
                size="sm"
                disabled={!draftStart || !draftEnd}
                onClick={() => {
                  onChange({ mode: 'range', month, startMonth: draftStart, endMonth: draftEnd });
                  setOpen(false);
                }}
              >
                应用范围
              </Button>
            </div>
          </div>
        ) : (
          <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-3">
            <span className="text-[11px] text-slate-400">点击月份后立即筛选</span>
            <button type="button" className="text-xs font-medium text-primary hover:underline" onClick={() => {
              onChange({ mode: 'single', month: currentMonthKey, startMonth: currentMonthKey, endMonth: currentMonthKey });
              setOpen(false);
            }}>本月</button>
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}

function MonthPicker({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState(Number(value.slice(0, 4)));
  const selectedMonth = Number(value.slice(4));
  const monthNames = [
    '1月',
    '2月',
    '3月',
    '4月',
    '5月',
    '6月',
    '7月',
    '8月',
    '9月',
    '10月',
    '11月',
    '12月',
  ];

  const selectMonth = (monthNumber: number) => {
    onChange(`${viewYear}${String(monthNumber).padStart(2, '0')}`);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        aria-label="选择填报年月"
        className="flex h-10 w-full items-center justify-between rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 outline-none transition hover:border-blue-300 focus-visible:ring-2 focus-visible:ring-blue-200"
      >
        <span className="flex items-center gap-2">
          <CalendarDays className="size-4 text-primary" />
          {value.slice(0, 4)}年{selectedMonth}月
        </span>
        <ChevronDown className="size-4 text-slate-400" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[310px] gap-0 p-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <button
            type="button"
            aria-label="上一年"
            className="grid size-8 place-items-center rounded-lg text-slate-500 transition hover:bg-slate-100"
            onClick={() => setViewYear((year) => year - 1)}
          >
            <ChevronLeft className="size-4" />
          </button>
          <div className="text-sm font-semibold text-slate-900">{viewYear}年</div>
          <button
            type="button"
            aria-label="下一年"
            className="grid size-8 place-items-center rounded-lg text-slate-500 transition hover:bg-slate-100"
            onClick={() => setViewYear((year) => year + 1)}
          >
            <ChevronRight className="size-4" />
          </button>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {monthNames.map((monthName, index) => {
            const monthNumber = index + 1;
            const selected =
              viewYear === Number(value.slice(0, 4)) &&
              monthNumber === selectedMonth;
            const current = viewYear === 2026 && monthNumber === 9;
            return (
              <button
                key={monthName}
                type="button"
                onClick={() => selectMonth(monthNumber)}
                className={`relative h-9 rounded-lg text-sm transition ${selected ? 'bg-primary font-medium text-white shadow-sm' : 'text-slate-600 hover:bg-blue-50 hover:text-blue-700'}`}
              >
                {monthName}
                {current && !selected && (
                  <span className="absolute bottom-1 left-1/2 size-1 -translate-x-1/2 rounded-full bg-primary" />
                )}
              </button>
            );
          })}
        </div>
        <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-3">
          <span className="text-[11px] text-slate-400">可切换年份选择任意月份</span>
          <button
            type="button"
            className="text-xs font-medium text-primary hover:underline"
            onClick={() => {
              setViewYear(2026);
              onChange('202609');
              setOpen(false);
            }}
          >
            本月
          </button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function PayrollOverviewCard({
  icon: Icon,
  label,
  value,
  description,
  tone,
}: {
  icon: LucideIcon;
  label: string;
  value: string;
  description: string;
  tone: 'blue' | 'emerald' | 'amber';
}) {
  const toneClass = {
    blue: 'bg-blue-50 text-blue-700 ring-blue-100',
    emerald: 'bg-emerald-50 text-emerald-700 ring-emerald-100',
    amber: 'bg-amber-50 text-amber-700 ring-amber-100',
  }[tone];
  return (
    <Card className="border-0 bg-white ring-1 ring-slate-200/80">
      <CardContent className="flex items-center gap-4 py-4">
        <div className={`grid size-11 shrink-0 place-items-center rounded-xl ring-1 ${toneClass}`}>
          <Icon className="size-5" />
        </div>
        <div className="min-w-0">
          <div className="text-xs text-slate-500">{label}</div>
          <div className="mt-0.5 text-lg font-semibold text-slate-900">{value}</div>
          <div className="mt-0.5 truncate text-[11px] text-slate-400">{description}</div>
        </div>
      </CardContent>
    </Card>
  );
}

function PayrollFailedResult({
  fileName,
  result,
  onReset,
  onDownload,
}: {
  fileName: string;
  result: PayrollAuditResult | null;
  onReset: () => void;
  onDownload: () => void;
}) {
  return (
    <div>
      <div className="flex flex-col gap-5 rounded-2xl border border-red-200 bg-red-50/55 p-5 lg:flex-row lg:items-center">
        <div className="grid size-14 shrink-0 place-items-center rounded-2xl bg-white text-red-600 shadow-sm ring-1 ring-red-100">
          <FileWarning className="size-7" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-semibold text-slate-950">附件稽核未通过</h3>
            <Badge className="bg-red-100 text-red-700 hover:bg-red-100">{result?.error_rows || 0}条明细异常</Badge>
          </div>
          <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">
            共{result?.total_rows || 0}条明细，发现{result?.issue_count || 0}个问题。本次数据不会入库，请下载带标红的稽核结果，修改后重新上传。
          </p>
          <p className="mt-1 truncate text-xs text-slate-400">{fileName}</p>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button variant="outline" className="border-red-200 bg-white" onClick={onReset}>
            <RotateCcw />
            重新上传
          </Button>
          <Button className="bg-red-600 text-white hover:bg-red-700" onClick={onDownload}>
            <Download />
            下载稽核结果
          </Button>
        </div>
      </div>

      <div className="mt-5 grid gap-3 sm:grid-cols-4">
        {[
          ['明细总数', String(result?.total_rows || 0), '条'],
          ['正确明细', String((result?.total_rows || 0) - (result?.error_rows || 0)), '条'],
          ['错误明细', String(result?.error_rows || 0), '条'],
          ['错误项', String(result?.issue_count || 0), '个'],
        ].map(([label, value, unit], index) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{label}</div>
            <div className={`mt-2 text-2xl font-semibold ${index > 1 ? 'text-red-600' : 'text-slate-900'}`}>
              {value}<span className="ml-1 text-xs font-normal text-slate-400">{unit}</span>
            </div>
          </div>
        ))}
      </div>

      <div className="mt-5 overflow-hidden rounded-xl border border-slate-200">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
          <div>
            <h4 className="text-sm font-semibold text-slate-900">错误明细预览</h4>
            <p className="mt-0.5 text-xs text-slate-500">下载文件中将在AC列写入全部原因，并标红对应单元格</p>
          </div>
          <Badge variant="outline" className="bg-white">展示前{Math.min(result?.issues.length || 0, 200)}条</Badge>
        </div>
        <div className="overflow-x-auto">
          <table className="data-table min-w-[920px]">
            <thead>
              <tr>
                <th>Excel行号</th>
                <th>错误字段</th>
                <th>原值</th>
                <th>稽核结果</th>
              </tr>
            </thead>
            <tbody>
              {(result?.issues || []).map((issue, index) => (
                <tr key={`${issue.row}-${issue.column}-${index}`} className="bg-red-50/25">
                  <td className="font-mono font-medium text-red-600">{issue.row}</td>
                  <td><Badge className="bg-red-50 text-red-700 hover:bg-red-50">{issue.field}</Badge></td>
                  <td className="font-medium text-red-700">{issue.value}</td>
                  <td className="max-w-[420px] whitespace-normal leading-5 text-red-700">{issue.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function PayrollPassedResult({
  month,
  city,
  fileName,
  totalRows,
  onReset,
  onHistory,
}: {
  month: string;
  city: string;
  fileName: string;
  totalRows: number;
  onReset: () => void;
  onHistory: () => void;
}) {
  return (
    <div className="mx-auto max-w-3xl py-8 text-center">
      <div className="mx-auto grid size-20 place-items-center rounded-full bg-emerald-50 text-emerald-600 ring-8 ring-emerald-50/50">
        <CheckCircle2 className="size-10" />
      </div>
      <Badge className="mt-6 bg-emerald-100 text-emerald-700 hover:bg-emerald-100">全部通过</Badge>
      <h3 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950">薪酬明细稽核通过</h3>
      <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">
        {totalRows}条数据已进入独立的“装维薪酬明细”数据集，并已成为{city}{month.slice(0, 4)}年{Number(month.slice(4))}月的当前有效版本。
      </p>
      <div className="mt-7 grid gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-5 text-left sm:grid-cols-2">
        <PreviewLine label="有效文件" value={fileName} />
        <PreviewLine label="数据量" value={`${totalRows}条`} />
        <PreviewLine label="稽核错误" value="0个" />
        <PreviewLine label="数据权限" value="薪酬专项权限" />
      </div>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <Button variant="outline" className="bg-white" onClick={onReset}>
          <UploadCloud />
          继续上传
        </Button>
        <Button className="bg-primary" onClick={onHistory}>
          <History />
          查看提交记录
        </Button>
      </div>
    </div>
  );
}

function PayrollStatus({ status }: { status: string }) {
  const className =
    status === '当前有效'
      ? 'bg-emerald-50 text-emerald-700 hover:bg-emerald-50'
      : status === '稽核失败'
        ? 'bg-red-50 text-red-700 hover:bg-red-50'
        : 'bg-slate-100 text-slate-600 hover:bg-slate-100';
  return <Badge className={className}>{status}</Badge>;
}

function RawReportScreen({ flash, isAdmin, canExport }: {
  flash: (s: string) => void; isAdmin: boolean; canExport: boolean;
}) {
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('全部状态');
  const [hideOperator, setHideOperator] = useState(false);
  const [tables, setTables] = useState<DataTable[]>([]);
  const [tableId, setTableId] = useState<number | null>(null);
  const [page, setRawPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState<{
    table: DataTable;
    fields: Array<{ display_name: string; data_type: string }>;
    rows: Array<Record<string, unknown>>;
    total: number;
    total_pages: number;
  } | null>(null);

  useEffect(() => {
    api<DataTable[]>('/datasets')
      .then((items) => {
        setTables(items);
        if (items[0]) setTableId(items[0].id);
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!tableId) return;
    setLoading(true);
    const filters =
      status === '全部状态'
        ? {}
        : status === '超时'
          ? { 是否超时: '是' }
          : status === '及时'
            ? { 是否超时: '否' }
            : { 工单状态: status };
    const timer = window.setTimeout(() => {
      api<typeof data>(
        `/datasets/${tableId}/rows?page=${page}&page_size=${pageSize}&search=${encodeURIComponent(query)}&filters=${encodeURIComponent(JSON.stringify(filters))}`,
      )
        .then(setData)
        .catch((reason) =>
          flash(reason instanceof ApiError ? reason.message : '数据读取失败'),
        )
        .finally(() => setLoading(false));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [tableId, query, status, page, pageSize]);

  const visibleFields = (data?.fields ?? []).filter(
    (field) => !(hideOperator && field.display_name === '操作人'),
  );

  const exportData = async () => {
    if (!tableId) return;
    try {
      const filters = status === '超时' ? { 是否超时: '是' }
        : status === '全部状态' ? {} : { 工单状态: status };
      const params = new URLSearchParams({ search: query });
      if (!isAdmin) params.set('filters', JSON.stringify(filters));
      await download(
        `/datasets/${tableId}/export?${params}`,
        `${data?.table.name ?? '原始报表'}.xlsx`,
      );
      flash('Excel 导出完成');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '导出失败');
    }
  };

  return (
    <>
      <PageHeader
        title={`${data?.table.name ?? '数据表'}原始报表`}
        description={
          data
            ? `来源：${data.table.source_file} · ${data.total.toLocaleString('zh-CN')} 条 · 更新于 ${new Date(data.table.updated_at).toLocaleString('zh-CN')}`
            : '正在读取有权限的数据表…'
        }
        actions={
          <>
            <NativeSelect
              value={tableId ?? ''}
              onChange={(event) => {
                setTableId(Number(event.target.value));
                setRawPage(1);
              }}
              className="w-44"
            >
              {tables.map((table) => (
                <NativeSelectOption key={table.id} value={table.id}>
                  {table.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
            <Button
              variant="outline"
              onClick={() => {
                setRawPage((value) => value);
                setQuery((value) => `${value} `);
                window.setTimeout(() => setQuery((value) => value.trim()), 0);
              }}
            >
              <RefreshCw />
              刷新
            </Button>
            {canExport && <Button className="bg-primary" onClick={exportData}>
              <Download />
              导出 Excel
            </Button>}
          </>
        }
      />
      <Card className="border-0 bg-white ring-1 ring-slate-200/80">
        <CardContent>
          <div className="mb-4 flex flex-col gap-3 xl:flex-row xl:items-center">
            <div className="relative min-w-0 flex-1">
              <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
              <Input
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setRawPage(1);
                }}
                className="h-9 pl-9"
                placeholder="搜索工单流水号、操作人或代维公司"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <NativeSelect
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setRawPage(1);
                }}
                className="w-32"
              >
                <NativeSelectOption>全部状态</NativeSelectOption>
                <NativeSelectOption>及时</NativeSelectOption>
                <NativeSelectOption>超时</NativeSelectOption>
                <NativeSelectOption>处理中</NativeSelectOption>
              </NativeSelect>
              <Button variant="outline">
                <CalendarDays />
                建单时间
              </Button>
              <Button variant="outline">
                <Filter />
                高级筛选
              </Button>
              <Button
                variant="outline"
                onClick={() => setHideOperator(!hideOperator)}
              >
                <Columns3 />
                {hideOperator ? '显示操作人' : '隐藏操作人'}
              </Button>
            </div>
          </div>
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="data-table min-w-[1080px]">
              <thead>
                <tr>
                  <th><Checkbox /></th>
                  {visibleFields.map((field) => (
                    <th key={field.display_name}>{field.display_name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(data?.rows ?? []).map((row) => (
                  <tr key={String(row._row_id)}>
                    <td>
                      <Checkbox />
                    </td>
                    {visibleFields.map((field, index) => (
                      <td
                        key={field.display_name}
                        className={
                          index === 0
                            ? 'font-mono text-xs font-medium text-primary'
                            : ''
                        }
                      >
                        {field.display_name === '是否超时' ? (
                          <StatusBadge
                            status={row[field.display_name] === '是' ? '超时' : '及时'}
                          />
                        ) : row[field.display_name] == null || row[field.display_name] === '' ? (
                          '--'
                        ) : (
                          String(row[field.display_name])
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
                {!loading && !data?.rows.length && (
                  <tr>
                    <td colSpan={visibleFields.length + 1} className="py-12 text-center text-slate-400">
                      没有符合当前筛选条件的数据
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {loading ? (
            <div className="mt-4 text-sm text-slate-500">正在加载…</div>
          ) : (
            <TablePagination
              page={page}
              pageSize={pageSize}
              total={data?.total ?? 0}
              onPageChange={setRawPage}
              onPageSizeChange={(value) => {
                setPageSize(value);
                setRawPage(1);
              }}
            />
          )}
        </CardContent>
      </Card>
    </>
  );
}

function RelationsScreen({
  navigate,
  flash,
}: {
  navigate: (p: PageKey) => void;
  flash: (s: string) => void;
}) {
  const [tables, setTables] = useState<DataTable[]>([]);
  const [mainTableId, setMainTableId] = useState<number | null>(null);
  const [relatedTableId, setRelatedTableId] = useState<number | null>(null);
  const [mainTable, setMainTable] = useState<DataTable | null>(null);
  const [relatedTable, setRelatedTable] = useState<DataTable | null>(null);
  const [mainFieldId, setMainFieldId] = useState<number | null>(null);
  const [relatedFieldId, setRelatedFieldId] = useState<number | null>(null);
  const [relationType, setRelationType] = useState('many_to_one');
  const [joinType, setJoinType] = useState('left');
  const [testResult, setTestResult] = useState<{
    match_rate: number;
    matched_rows: number;
    total_rows: number;
    duplicate_keys: number;
    message: string;
  } | null>(null);
  const [working, setWorking] = useState(false);

  useEffect(() => {
    api<DataTable[]>('/datasets').then((items) => {
      setTables(items);
      if (items[0]) setMainTableId(items[0].id);
      if (items[1]) setRelatedTableId(items[1].id);
    });
  }, []);

  useEffect(() => {
    if (!mainTableId) return;
    api<DataTable>(`/datasets/${mainTableId}`).then((table) => {
      setMainTable(table);
      setMainFieldId(table.fields?.[0]?.id ?? null);
    });
  }, [mainTableId]);

  useEffect(() => {
    if (!relatedTableId) return;
    api<DataTable>(`/datasets/${relatedTableId}`).then((table) => {
      setRelatedTable(table);
      setRelatedFieldId(table.fields?.[0]?.id ?? null);
    });
  }, [relatedTableId]);

  const relationPayload = () => ({
    name: `${mainTable?.name ?? '主表'} → ${relatedTable?.name ?? '关联表'}`,
    main_table_id: mainTableId,
    related_table_id: relatedTableId,
    main_field_id: mainFieldId,
    related_field_id: relatedFieldId,
    relation_type: relationType,
    join_type: joinType,
  });

  const testRelation = async () => {
    if (!mainTableId || !relatedTableId || !mainFieldId || !relatedFieldId) {
      flash('请先选择两张数据表及关联字段');
      return;
    }
    setWorking(true);
    try {
      const result = await api<typeof testResult>('/relations/test', {
        method: 'POST',
        body: JSON.stringify(relationPayload()),
      });
      setTestResult(result);
      flash(result?.message ?? '关联测试完成');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '关联测试失败');
    } finally {
      setWorking(false);
    }
  };

  const saveRelation = async () => {
    if (!testResult) {
      flash('保存前请先测试关联');
      return;
    }
    setWorking(true);
    try {
      await api('/relations', {
        method: 'POST',
        body: JSON.stringify(relationPayload()),
      });
      flash('关联已保存');
      navigate('formula');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '关联保存失败');
    } finally {
      setWorking(false);
    }
  };
  return (
    <>
      <PageHeader
        title="数据表关联"
        description="连接不同数据表，让字段可以共同参与报表计算"
        actions={
          <Button
            className="bg-primary"
            onClick={() => {
              setTestResult(null);
              flash('关联画布已重置');
            }}
          >
            <Plus />
            新增关联
          </Button>
        }
      />
      <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)_300px]">
        <Card className="border-0 bg-white ring-1 ring-slate-200/80">
          <CardHeader>
            <CardTitle>可用数据表</CardTitle>
            <CardDescription>仅显示你有权限的数据</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {tables.map((table) => (
              <button
                key={table.id}
                onClick={() =>
                  !mainTableId || mainTableId === table.id
                    ? setMainTableId(table.id)
                    : setRelatedTableId(table.id)
                }
                className={`w-full rounded-xl border p-3 text-left transition ${[mainTableId, relatedTableId].includes(table.id) ? 'border-blue-200 bg-blue-50/50' : 'border-slate-200 hover:bg-slate-50'}`}
              >
                <div className="flex items-center gap-2">
                  <Database className="size-4 text-primary" />
                  <span className="text-sm font-medium">{table.name}</span>
                </div>
                <div className="mt-2 text-[11px] text-slate-400">
                  {table.column_count} 个字段{table.row_count != null && ` · ${table.row_count.toLocaleString('zh-CN')} 行`}
                </div>
              </button>
            ))}
          </CardContent>
        </Card>
        <Card className="relative min-h-[560px] border-0 bg-[radial-gradient(#dbe5f2_1px,transparent_1px)] bg-[size:18px_18px] ring-1 ring-slate-200/80">
          <div className="absolute left-1/2 top-1/2 h-0.5 w-[20%] -translate-x-1/2 -translate-y-1/2 bg-blue-300">
            <Badge className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 bg-white text-blue-700 ring-1 ring-blue-200 hover:bg-white">
              {relationType === 'one_to_one' ? '一对一' : relationType === 'one_to_many' ? '一对多' : '多对一'}
            </Badge>
          </div>
          <RelationTable
            className="absolute left-[6%] top-[18%]"
            title={mainTable?.name ?? '请选择主表'}
            primary={mainTable?.fields?.find((field) => field.id === mainFieldId)?.display_name ?? '关联字段'}
            fields={(mainTable?.fields ?? []).slice(0, 5).map((field) => field.display_name)}
          />
          <RelationTable
            className="absolute right-[6%] top-[24%]"
            title={relatedTable?.name ?? '请选择关联表'}
            primary={relatedTable?.fields?.find((field) => field.id === relatedFieldId)?.display_name ?? '关联字段'}
            fields={(relatedTable?.fields ?? []).slice(0, 5).map((field) => field.display_name)}
          />
          <div className="absolute bottom-5 left-1/2 flex -translate-x-1/2 gap-2">
            <Button
              variant="outline"
              className="bg-white"
              onClick={testRelation}
              disabled={working || tables.length < 2}
            >
              <WandSparkles />
              测试关联
            </Button>
            <Button
              className="bg-primary"
              onClick={saveRelation}
              disabled={working || !testResult}
            >
              <Save />
              保存关联
            </Button>
          </div>
        </Card>
        <Card className="border-0 bg-white ring-1 ring-slate-200/80">
          <CardHeader>
            <CardTitle>关联设置</CardTitle>
            <CardDescription>{mainTable?.name ?? '主表'} → {relatedTable?.name ?? '关联表'}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <FormRow label="主表字段">
              <NativeSelect className="w-full" value={mainFieldId ?? ''} onChange={(e) => { setMainFieldId(Number(e.target.value)); setTestResult(null); }}>
                {(mainTable?.fields ?? []).map((field) => <NativeSelectOption key={field.id} value={field.id}>{field.display_name}</NativeSelectOption>)}
              </NativeSelect>
            </FormRow>
            <FormRow label="关联表字段">
              <NativeSelect className="w-full" value={relatedFieldId ?? ''} onChange={(e) => { setRelatedFieldId(Number(e.target.value)); setTestResult(null); }}>
                {(relatedTable?.fields ?? []).map((field) => <NativeSelectOption key={field.id} value={field.id}>{field.display_name}</NativeSelectOption>)}
              </NativeSelect>
            </FormRow>
            <FormRow label="关系类型">
              <NativeSelect className="w-full" value={relationType} onChange={(e) => setRelationType(e.target.value)}>
                <NativeSelectOption value="one_to_one">一对一</NativeSelectOption>
                <NativeSelectOption value="one_to_many">一对多</NativeSelectOption>
                <NativeSelectOption value="many_to_one">多对一</NativeSelectOption>
              </NativeSelect>
            </FormRow>
            <FormRow label="关联方式">
              <NativeSelect className="w-full" value={joinType} onChange={(e) => setJoinType(e.target.value)}>
                <NativeSelectOption value="left">左关联</NativeSelectOption>
                <NativeSelectOption value="inner">内关联</NativeSelectOption>
              </NativeSelect>
            </FormRow>
            {testResult && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                <div className="flex items-center gap-2 text-xs font-semibold text-emerald-700">
                  <CheckCircle2 className="size-4" />
                  关联测试通过
                </div>
                <div className="mt-2 space-y-1 text-[11px] text-emerald-700/80">
                  <div className="flex justify-between">
                    <span>匹配率</span>
                    <strong>{testResult.match_rate}%</strong>
                  </div>
                  <div className="flex justify-between">
                    <span>预计结果行</span>
                    <strong>{testResult.matched_rows.toLocaleString('zh-CN')} / {testResult.total_rows.toLocaleString('zh-CN')}</strong>
                  </div>
                </div>
              </div>
            )}
            <div className="rounded-xl bg-amber-50 p-3 text-[11px] leading-5 text-amber-700">
              {tables.length < 2
                ? '至少需要导入两张数据表后才能建立关联。'
                : testResult?.duplicate_keys
                  ? `检测到 ${testResult.duplicate_keys} 个重复关联键，允许继续。请在统计时使用去重计数避免重复。`
                  : '重复值不会阻止关联，但保存前必须完成字段类型和匹配率检查。'}
            </div>
          </CardContent>
        </Card>
      </div>
    </>
  );
}

function RelationTable({
  title,
  primary,
  fields,
  className,
}: {
  title: string;
  primary: string;
  fields: string[];
  className?: string;
}) {
  return (
    <div
      className={`w-[230px] rounded-xl border border-blue-200 bg-white shadow-xl shadow-slate-200/70 ${className}`}
    >
      <div className="flex items-center gap-2 border-b border-slate-100 bg-blue-50 px-4 py-3">
        <Database className="size-4 text-primary" />
        <span className="text-sm font-semibold">{title}</span>
      </div>
      <div className="p-2 text-xs">
        <div className="flex items-center justify-between rounded-lg bg-amber-50 px-2 py-2 font-medium text-amber-700">
          <span>{primary}</span>
          <Badge className="bg-amber-100 text-[8px] text-amber-700 hover:bg-amber-100">
            关联键
          </Badge>
        </div>
        {fields.map((f) => (
          <div
            key={f}
            className="flex items-center justify-between px-2 py-2 text-slate-500"
          >
            <span>{f}</span>
            <span className="text-[9px] text-slate-300">Aa</span>
          </div>
        ))}
      </div>
    </div>
  );
}

const functionCatalog = [
  {
    code: 'SUM',
    name: '求和',
    summary: '把一个数值字段中的所有数字加起来',
    scene: '适合统计总金额、总数量、总时长',
    syntax: 'SUM(字段)',
    example: 'SUM(工单费用)',
    result: '100 + 200 + 300 = 600',
  },
  {
    code: 'AVG',
    name: '平均值',
    summary: '计算一个数值字段的平均结果',
    scene: '适合统计平均响应时长、平均费用',
    syntax: 'AVG(字段)',
    example: 'AVG(响应时长)',
    result: '(20 + 30 + 40) ÷ 3 = 30分钟',
  },
  {
    code: 'COUNT',
    name: '计数',
    summary: '统计有多少条非空数据记录',
    scene: '适合计算数据行数或有值记录数',
    syntax: 'COUNT(字段)',
    example: 'COUNT(工单流水号)',
    result: '3条工单记录 = 3',
  },
  {
    code: 'COUNT_DISTINCT',
    name: '去重计数',
    summary: '去掉重复内容后再统计数量',
    scene: '适合按唯一工单号、账号或号码统计',
    syntax: 'COUNT_DISTINCT(字段)',
    example: 'COUNT_DISTINCT(工单流水号)',
    result: 'A001、A001、A002 = 2个工单',
  },
  {
    code: 'MAX',
    name: '最大值',
    summary: '找出一个字段中最大的数字或最晚日期',
    scene: '适合查找最高费用、最长时长、最晚时间',
    syntax: 'MAX(字段)',
    example: 'MAX(响应时长)',
    result: '20、35、50分钟 = 50分钟',
  },
  {
    code: 'MIN',
    name: '最小值',
    summary: '找出一个字段中最小的数字或最早日期',
    scene: '适合查找最低费用、最短时长、最早时间',
    syntax: 'MIN(字段)',
    example: 'MIN(响应时长)',
    result: '20、35、50分钟 = 20分钟',
  },
  {
    code: 'IF',
    name: '条件判断',
    summary: '根据条件成立与否返回不同结果',
    scene: '适合判断是否超时、是否完成、是否达标',
    syntax: 'IF(条件, 成立结果, 不成立结果)',
    example: 'IF(归档时间 ≤ 完成时限, “及时”, “超时”)',
    result: '条件成立返回“及时”，否则返回“超时”',
  },
  {
    code: 'ROUND',
    name: '四舍五入',
    summary: '把数字保留到指定的小数位数',
    scene: '适合规范金额、比例和平均值的显示',
    syntax: 'ROUND(数字, 小数位数)',
    example: 'ROUND(94.827, 2)',
    result: '94.827 = 94.83',
  },
  {
    code: 'COALESCE',
    name: '空值替代',
    summary: '字段为空时，自动使用后面的备用值',
    scene: '适合未归档工单使用当前时间继续判断是否超时',
    syntax: 'COALESCE(字段, 备用值)',
    example: 'COALESCE(归档时间, NOW())',
    result: '有归档时间取归档时间，否则取当前时间',
  },
  {
    code: 'NOW',
    name: '当前时间',
    summary: '取得每次打开或刷新报表时的系统时间',
    scene: '适合动态计算尚未完成事项是否已经超时',
    syntax: 'NOW()',
    example: 'NOW() > 完成时限',
    result: '当前时间超过完成时限时返回“是”',
  },
  {
    code: 'DATEDIFF',
    name: '日期差',
    summary: '计算两个日期之间相差的天数',
    scene: '适合计算处理周期、在途天数或逾期天数',
    syntax: 'DATEDIFF(开始日期, 结束日期)',
    example: 'DATEDIFF(建单时间, 归档时间)',
    result: '9月1日到9月3日 = 2天',
  },
  {
    code: 'YEAR',
    name: '提取年份',
    summary: '从日期或日期时间中提取四位年份',
    scene: '适合按年度分组或筛选数据',
    syntax: 'YEAR(日期字段)',
    example: 'YEAR(建单时间)',
    result: '2026-09-10 = 2026',
  },
  {
    code: 'MONTH',
    name: '提取月份',
    summary: '从日期或日期时间中提取月份数字',
    scene: '适合按月份汇总业务数据',
    syntax: 'MONTH(日期字段)',
    example: 'MONTH(建单时间)',
    result: '2026-09-10 = 9',
  },
  {
    code: 'CONCAT',
    name: '文本拼接',
    summary: '把多个文本字段或固定文字连接起来',
    scene: '适合组合地市与区县、姓名与账号',
    syntax: 'CONCAT(文本1, 文本2)',
    example: 'CONCAT(地市, 区县)',
    result: '南昌市 + 东湖区 = 南昌市东湖区',
  },
  {
    code: 'TRIM',
    name: '去除空格',
    summary: '删除文本开头和结尾多余的空格',
    scene: '适合清理Excel中看不见但影响匹配的空格',
    syntax: 'TRIM(文本字段)',
    example: 'TRIM(工单状态)',
    result: '“ 已完成 ” = “已完成”',
  },
  {
    code: 'REPLACE',
    name: '文本替换',
    summary: '将文本中的指定内容替换为新的内容',
    scene: '适合统一不同写法或清理特殊字符',
    syntax: 'REPLACE(文本, 原内容, 新内容)',
    example: "REPLACE(联系电话, '-', '')",
    result: '138-0000-0000 = 13800000000',
  },
] as const;

const formulaFields = [
  '工单流水号',
  '地市',
  '区县',
  '建单时间',
  '归档时间',
  '完成时限',
  '工单状态',
  '有效完成时间',
];

type FormulaValidation = {
  status: 'dirty' | 'valid' | 'invalid';
  errors: string[];
};

function displayFormatCode(label: string) {
  if (label.startsWith('百分比')) return 'percent';
  if (label.startsWith('金额')) return 'currency';
  if (label.startsWith('日期时间')) return 'datetime';
  if (label.startsWith('日期')) return 'date';
  if (label.startsWith('时长')) return 'duration';
  if (label === '文本' || label === '是/否') return 'text';
  return 'number';
}

function FormulaScreen({
  navigate,
  flash,
}: {
  navigate: (p: PageKey) => void;
  flash: (s: string) => void;
}) {
  const [metricName, setMetricName] = useState('线下工单及时率');
  const [calculationLevel, setCalculationLevel] = useState('aggregate');
  const [formula, setFormula] = useState(
    'COUNT_DISTINCT(工单流水号, COALESCE(归档时间, NOW()) <= 完成时限) / COUNT_DISTINCT(工单流水号)',
  );
  const [displayFormat, setDisplayFormat] = useState('百分比（2位小数）');
  const [validation, setValidation] = useState<FormulaValidation>({
    status: 'valid',
    errors: [],
  });
  const [selectedFunction, setSelectedFunction] =
    useState<string>('COUNT_DISTINCT');
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [apiConfigured, setApiConfigured] = useState(false);
  const [apiUrl, setApiUrl] = useState('https://api.openai.com/v1');
  const [apiKey, setApiKey] = useState('');
  const [apiModel, setApiModel] = useState('gpt-5.4-mini');
  const [assistantAnswer, setAssistantAnswer] = useState('');
  const [working, setWorking] = useState(false);
  const [tables, setTables] = useState<DataTable[]>([]);
  const [tableId, setTableId] = useState(1);
  const [fields, setFields] = useState<string[]>(formulaFields);
  const [assistantPrompt, setAssistantPrompt] = useState(
    '计算所有工单中，在完成时限内归档的工单占比；未归档时使用当前时间。',
  );
  const currentFunction =
    functionCatalog.find((item) => item.code === selectedFunction) ??
    functionCatalog[0];
  const add = (token: string) => {
    const normalized = token === '÷' ? '/' : token === '×' ? '*' : token === '−' ? '-' : token === '≤' ? '<=' : token === '并且' ? 'AND' : token === '或者' ? 'OR' : token;
    setFormula((v) => `${v} ${normalized}`.trimStart());
    setValidation({ status: 'dirty', errors: [] });
  };

  useEffect(() => {
    api<DataTable[]>('/datasets').then((items) => {
      setTables(items);
      if (items[0]) setTableId(items[0].id);
    });
    api<{ base_url: string; model: string } | null>('/ai/config')
      .then((config) => {
        if (!config) return;
        setApiConfigured(true);
        setApiUrl(config.base_url);
        setApiModel(config.model);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!tableId) return;
    api<DataTable>(`/datasets/${tableId}`)
      .then((table) =>
        setFields((table.fields ?? []).map((field) => field.display_name)),
      )
      .catch(() => undefined);
  }, [tableId]);

  const runValidation = async () => {
    setWorking(true);
    try {
      const result = await api<{
        valid: boolean;
        errors: Array<{ message: string }>;
      }>('/formulas/validate', {
        method: 'POST',
        body: JSON.stringify({
          name: metricName,
          expression: formula,
          table_id: tableId,
          display_format: displayFormatCode(displayFormat),
          calculation_level: calculationLevel,
        }),
      });
      const nextValidation: FormulaValidation = {
        status: result.valid ? 'valid' : 'invalid',
        errors: result.errors.map((item) => item.message),
      };
      setValidation(nextValidation);
      flash(
        result.valid
          ? '服务端严格校验通过，可以安全保存'
          : `发现 ${result.errors.length} 个公式问题`,
      );
      return result.valid;
    } catch (reason) {
      setValidation({
        status: 'invalid',
        errors: [reason instanceof ApiError ? reason.message : '公式校验失败'],
      });
      return false;
    } finally {
      setWorking(false);
    }
  };

  const saveFormula = async () => {
    const valid = await runValidation();
    if (!valid) return;
    setWorking(true);
    try {
      await api('/formulas', {
        method: 'POST',
        body: JSON.stringify({
          name: metricName,
          expression: formula,
          table_id: tableId,
          display_format: displayFormatCode(displayFormat),
          calculation_level: calculationLevel,
        }),
      });
      flash('指标已保存到公式库');
      navigate('designer');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '指标保存失败');
    } finally {
      setWorking(false);
    }
  };

  const saveAiConfig = async () => {
    setWorking(true);
    try {
      await api('/ai/config', {
        method: 'PUT',
        body: JSON.stringify({
          provider: 'OpenAI兼容服务',
          base_url: apiUrl,
          model: apiModel,
          api_key: apiKey || undefined,
          enabled: true,
        }),
      });
      setApiConfigured(true);
      setApiKey('');
      flash('个人 API 已加密保存');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : 'API 配置保存失败');
    } finally {
      setWorking(false);
    }
  };

  const askAssistant = async () => {
    if (!apiConfigured) {
      flash('请先保存个人 API 配置');
      return;
    }
    setWorking(true);
    setAssistantAnswer('');
    try {
      const result = await api<{ answer: string; shared_data: string }>(
        '/ai/formula-advice',
        {
          method: 'POST',
          body: JSON.stringify({
            question: assistantPrompt,
            table_id: tableId,
            current_formula: formula,
          }),
        },
      );
      setAssistantAnswer(result.answer);
      flash('智能体已返回公式建议');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '智能助手调用失败');
    } finally {
      setWorking(false);
    }
  };
  return (
    <>
      <PageHeader
        title="公式设计器"
        description="新建指标：线下工单及时率"
        actions={
          <>
            <Button variant="outline" onClick={runValidation} disabled={working}>
              <CheckCircle2 />
              验证公式
            </Button>
            <Button variant="outline" onClick={() => setAssistantOpen(true)}>
              <Bot />
              智能公式助手
            </Button>
            <Button
              className="bg-primary"
              onClick={saveFormula}
              disabled={working}
            >
              <Save />
              保存指标
            </Button>
          </>
        }
      />
      <div className="grid gap-5 xl:grid-cols-[340px_minmax(0,1fr)_300px]">
        <Card className="border-0 bg-white ring-1 ring-slate-200/80">
          <CardHeader>
            <CardTitle>字段与函数</CardTitle>
            <CardDescription>中文说明与案例帮助你快速选择</CardDescription>
          </CardHeader>
          <CardContent>
            <Tabs defaultValue="fields">
              <TabsList className="w-full">
                <TabsTrigger value="fields">字段</TabsTrigger>
                <TabsTrigger value="functions">函数</TabsTrigger>
              </TabsList>
              <TabsContent value="fields" className="mt-3 space-y-1">
                <div className="mb-2 text-[11px] font-medium text-slate-400">
                  线下工单
                </div>
                {fields.map((f) => (
                  <button
                    key={f}
                    onClick={() => add(f)}
                    className="flex w-full items-center justify-between rounded-lg px-2 py-2 text-xs text-slate-600 hover:bg-blue-50 hover:text-primary"
                  >
                    <span>
                      <Columns3 className="mr-2 inline size-3.5" />
                      {f}
                    </span>
                    <Plus className="size-3" />
                  </button>
                ))}
                <div className="mb-2 mt-4 text-[11px] font-medium text-slate-400">
                  计算字段
                </div>
                <button
                  onClick={() => add('COALESCE(归档时间, NOW())')}
                  className="flex w-full items-center justify-between rounded-lg bg-violet-50 px-2 py-2 text-xs text-violet-700"
                >
                  <span>
                    <Braces className="mr-2 inline size-3.5" />
                    有效完成时间（归档时间为空取当前时间）
                  </span>
                  <Plus className="size-3" />
                </button>
              </TabsContent>
              <TabsContent value="functions" className="mt-3 space-y-2">
                <div className="mb-3 rounded-lg bg-blue-50 px-3 py-2 text-[11px] leading-5 text-blue-700">
                  <CircleHelp className="mr-1 inline size-3.5" />
                  先点击函数查看中文说明，理解后再插入公式。
                </div>
                {functionCatalog.map((item) => (
                  <button
                    key={item.code}
                    className={`w-full rounded-xl border p-3 text-left transition ${
                      selectedFunction === item.code
                        ? 'border-blue-300 bg-blue-50 ring-2 ring-blue-100'
                        : 'border-slate-200 hover:border-blue-200 hover:bg-slate-50'
                    }`}
                    onClick={() => setSelectedFunction(item.code)}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <span className="text-sm font-semibold text-slate-800">
                          {item.name}
                        </span>
                        <span className="ml-2 font-mono text-[10px] text-blue-600">
                          {item.code}
                        </span>
                      </div>
                      <ChevronRight className="size-3.5 text-slate-300" />
                    </div>
                    <p className="mt-1 text-[11px] leading-5 text-slate-500">
                      {item.summary}
                    </p>
                  </button>
                ))}
                <div className="mt-4 rounded-xl border border-blue-200 bg-white p-4 shadow-sm">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-sm font-semibold text-slate-900">
                        {currentFunction.name}
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] text-blue-600">
                        {currentFunction.code}
                      </div>
                    </div>
                    <Badge className="bg-blue-50 text-blue-700 hover:bg-blue-50">
                      新手示例
                    </Badge>
                  </div>
                  <p className="mt-3 text-[11px] leading-5 text-slate-500">
                    {currentFunction.scene}
                  </p>
                  <div className="mt-3 space-y-2 rounded-lg bg-slate-50 p-3">
                    <div>
                      <div className="text-[10px] text-slate-400">写法</div>
                      <code className="mt-1 block text-[11px] text-slate-700">
                        {currentFunction.syntax}
                      </code>
                    </div>
                    <div className="border-t border-slate-200 pt-2">
                      <div className="text-[10px] text-slate-400">案例</div>
                      <code className="mt-1 block break-all text-[11px] text-blue-700">
                        {currentFunction.example}
                      </code>
                    </div>
                    <div className="border-t border-slate-200 pt-2">
                      <div className="text-[10px] text-slate-400">计算结果</div>
                      <div className="mt-1 text-[11px] font-medium text-emerald-700">
                        {currentFunction.result}
                      </div>
                    </div>
                  </div>
                  <Button
                    className="mt-3 w-full bg-primary"
                    size="sm"
                    onClick={() => add(`${currentFunction.code}(`)}
                  >
                    <Plus />
                    插入“{currentFunction.name}”函数
                  </Button>
                </div>
              </TabsContent>
            </Tabs>
          </CardContent>
        </Card>
        <div className="space-y-5">
          <Card className="border-0 bg-white ring-1 ring-slate-200/80">
            <CardHeader>
              <CardTitle>指标信息</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <FormRow label="数据源">
                <NativeSelect
                  className="w-full"
                  value={tableId}
                  onChange={(event) => setTableId(Number(event.target.value))}
                >
                  {tables.map((table) => (
                    <NativeSelectOption key={table.id} value={table.id}>
                      {table.name}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </FormRow>
              <FormRow label="指标名称">
                <Input
                  value={metricName}
                  onChange={(event) => setMetricName(event.target.value)}
                />
              </FormRow>
              <FormRow label="计算层级">
                <NativeSelect
                  className="w-full"
                  value={calculationLevel}
                  onChange={(event) => {
                    setCalculationLevel(event.target.value);
                    setValidation({ status: 'dirty', errors: [] });
                  }}
                >
                  <NativeSelectOption value="aggregate">汇总指标</NativeSelectOption>
                  <NativeSelectOption value="row">逐行计算字段</NativeSelectOption>
                </NativeSelect>
              </FormRow>
              <FormRow label="显示格式">
                <NativeSelect
                  className="w-full"
                  value={displayFormat}
                  onChange={(event) => {
                    setDisplayFormat(event.target.value);
                    setValidation({ status: 'dirty', errors: [] });
                  }}
                >
                  <NativeSelectOption>百分比（2位小数）</NativeSelectOption>
                  <NativeSelectOption>百分比（整数）</NativeSelectOption>
                  <NativeSelectOption>数值（自动）</NativeSelectOption>
                  <NativeSelectOption>整数</NativeSelectOption>
                  <NativeSelectOption>小数（2位）</NativeSelectOption>
                  <NativeSelectOption>金额（人民币）</NativeSelectOption>
                  <NativeSelectOption>文本</NativeSelectOption>
                  <NativeSelectOption>日期（YYYY-MM-DD）</NativeSelectOption>
                  <NativeSelectOption>
                    日期时间（YYYY-MM-DD HH:mm）
                  </NativeSelectOption>
                  <NativeSelectOption>时长（小时/分钟）</NativeSelectOption>
                  <NativeSelectOption>是/否</NativeSelectOption>
                </NativeSelect>
              </FormRow>
            </CardContent>
          </Card>
          <Card className="border-0 bg-white ring-1 ring-slate-200/80">
            <CardHeader>
              <CardTitle>公式画布</CardTitle>
              <CardDescription>组合字段、条件、函数和运算符</CardDescription>
              <CardAction>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setFormula('');
                    setValidation({ status: 'dirty', errors: [] });
                  }}
                >
                  <Trash2 />
                  清空
                </Button>
              </CardAction>
            </CardHeader>
            <CardContent>
              <Textarea
                value={formula}
                onChange={(event) => {
                  setFormula(event.target.value);
                  setValidation({ status: 'dirty', errors: [] });
                }}
                className="min-h-[150px] resize-y bg-slate-50 p-4 font-mono text-sm leading-7"
                placeholder="从左侧选择字段或函数开始创建公式..."
                spellCheck={false}
              />
              <div className="mt-3 rounded-xl border border-violet-100 bg-violet-50/70 p-3">
                <div className="flex items-center gap-2 text-xs font-semibold text-violet-800">
                  <Sparkles className="size-3.5" />
                  这条公式在算什么？
                </div>
                <p className="mt-1.5 text-[11px] leading-5 text-violet-700">
                  符合“有效完成时间不晚于完成时限”的不重复工单数，除以全部不重复工单数，得到线下工单及时率。
                </p>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {[
                  '+',
                  '−',
                  '×',
                  '÷',
                  '(',
                  ')',
                  '≤',
                  '>',
                  '=',
                  '并且',
                  '或者',
                ].map((op) => (
                  <Button
                    key={op}
                    variant="outline"
                    size="sm"
                    onClick={() => add(op)}
                    className="min-w-9"
                  >
                    {op}
                  </Button>
                ))}
              </div>
              {validation.status === 'valid' ? (
                <div className="mt-4 flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
                  <CheckCircle2 className="size-4" />
                  校验通过：括号、函数、运算符和显示格式均符合规范
                </div>
              ) : validation.status === 'invalid' ? (
                <div className="mt-4 rounded-lg border border-red-100 bg-red-50 px-3 py-3 text-xs text-red-700">
                  <div className="flex items-center gap-2 font-semibold">
                    <AlertTriangle className="size-4" />
                    公式存在 {validation.errors.length} 个问题
                  </div>
                  <ul className="mt-2 space-y-1.5 pl-5 text-[11px] leading-5">
                    {validation.errors.map((error) => (
                      <li key={error} className="list-disc">
                        {error}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <div className="mt-4 flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-700">
                  <CircleHelp className="size-4" />
                  公式或显示格式已修改，请点击“验证公式”
                </div>
              )}
            </CardContent>
          </Card>
        </div>
        <Card className="border-0 bg-white ring-1 ring-slate-200/80">
          <CardHeader>
            <CardTitle>计算预览</CardTitle>
            <CardDescription>基于前 1,000 条样本数据</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="rounded-xl bg-[#123c78] p-5 text-white">
              <div className="text-xs text-blue-100/70">线下工单及时率</div>
              <div className="mt-2 text-4xl font-semibold">94.83%</div>
              <div className="mt-4 border-t border-white/10 pt-3 text-[11px] text-blue-100/70">
                及时 948 / 总数 1,000
              </div>
            </div>
            <div className="mt-4 space-y-3 text-xs">
              <PreviewLine label="数据源" value="线下工单" />
              <PreviewLine
                label="计算层级"
                value={calculationLevel === 'aggregate' ? '汇总/条件聚合' : '逐行计算'}
              />
              <PreviewLine label="除数为 0" value="显示 --" />
              <PreviewLine label="刷新策略" value="打开报表时" />
            </div>
            <div className="mt-5 rounded-xl border border-blue-100 bg-blue-50 p-3 text-[11px] leading-5 text-blue-700">
              “归档时间”为空时自动使用当前系统时间。
            </div>
            <div className="mt-4 rounded-xl border border-violet-200 bg-violet-50/70 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-violet-800">
                  <Bot className="size-4" />
                  智能公式助手
                </div>
                <Badge
                  className={
                    apiConfigured
                      ? 'bg-emerald-100 text-emerald-700 hover:bg-emerald-100'
                      : 'bg-white text-slate-500 hover:bg-white'
                  }
                >
                  {apiConfigured ? '个人API已连接' : '待配置'}
                </Badge>
              </div>
              <p className="mt-2 text-[11px] leading-5 text-violet-700">
                用自然语言描述指标，智能体会提供公式、中文解释和注意事项。
              </p>
              <Button
                variant="outline"
                size="sm"
                className="mt-3 w-full border-violet-200 bg-white text-violet-700"
                onClick={() => setAssistantOpen(true)}
              >
                <Sparkles />
                {apiConfigured ? '打开公式助手' : '配置个人API'}
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>
      <Dialog open={assistantOpen} onOpenChange={setAssistantOpen}>
        <DialogContent className="max-w-[720px]">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Bot className="size-5 text-violet-600" />
              智能公式助手与个人API
            </DialogTitle>
            <DialogDescription>
              每个账号可以使用自己的模型API，配置仅对当前账号生效。
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-5 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-4">
              <div className="mb-4 flex items-center gap-2 text-sm font-semibold">
                <KeyRound className="size-4 text-primary" />
                个人API设置
              </div>
              <div className="space-y-3">
                <FormRow label="服务商">
                  <NativeSelect
                    className="w-full"
                    defaultValue="OpenAI兼容接口"
                  >
                    <NativeSelectOption>OpenAI兼容接口</NativeSelectOption>
                    <NativeSelectOption>DeepSeek</NativeSelectOption>
                    <NativeSelectOption>通义千问</NativeSelectOption>
                    <NativeSelectOption>公司内部模型</NativeSelectOption>
                  </NativeSelect>
                </FormRow>
                <FormRow label="API地址">
                  <Input
                    value={apiUrl}
                    onChange={(event) => setApiUrl(event.target.value)}
                    placeholder="https://api.example.com/v1"
                  />
                </FormRow>
                <FormRow label="API Key">
                  <Input
                    type="password"
                    value={apiKey}
                    onChange={(event) => setApiKey(event.target.value)}
                    placeholder={
                      apiConfigured ? '留空表示继续使用已保存密钥' : '请输入个人 API Key'
                    }
                  />
                </FormRow>
                <FormRow label="模型名称">
                  <Input
                    value={apiModel}
                    onChange={(event) => setApiModel(event.target.value)}
                    placeholder="例如：company-model"
                  />
                </FormRow>
                <Button
                  variant="outline"
                  className="w-full"
                  disabled={working || !apiUrl || !apiModel}
                  onClick={saveAiConfig}
                >
                  <Save />
                  保存并测试连接
                </Button>
              </div>
              <div className="mt-3 rounded-lg bg-amber-50 p-2.5 text-[10px] leading-4 text-amber-700">
                密钥应由服务端加密保存，页面不会再次显示完整内容。默认不发送原始工单明细。
              </div>
            </div>
            <div className="rounded-xl border border-violet-200 bg-violet-50/40 p-4">
              <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-violet-900">
                <Lightbulb className="size-4 text-violet-600" />
                描述你想计算的指标
              </div>
              <Textarea
                value={assistantPrompt}
                onChange={(event) => setAssistantPrompt(event.target.value)}
                className="min-h-28 bg-white"
              />
              <div className="mt-3 rounded-lg bg-white p-3 ring-1 ring-violet-100">
                <div className="text-[10px] font-medium text-slate-400">
                  助手将提供
                </div>
                <ul className="mt-2 space-y-1.5 text-[11px] text-slate-600">
                  <li>• 可直接使用的公式</li>
                  <li>• 公式的中文逐步解释</li>
                  <li>• 空值、重复值和除数为0提醒</li>
                </ul>
              </div>
              {assistantAnswer && (
                <div className="mt-3 max-h-44 overflow-y-auto whitespace-pre-wrap rounded-lg border border-violet-100 bg-white p-3 text-[11px] leading-5 text-slate-700">
                  {assistantAnswer}
                </div>
              )}
              <Button
                className="mt-3 w-full bg-violet-600 hover:bg-violet-700"
                disabled={!assistantPrompt.trim() || working}
                onClick={askAssistant}
              >
                {working ? <RefreshCw className="animate-spin" /> : <Send />}
                {working ? '正在生成建议…' : '生成公式建议'}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

function DesignerScreen({
  navigate,
  flash,
}: {
  navigate: (p: PageKey) => void;
  flash: (s: string) => void;
}) {
  const [components, setComponents] = useState(['metric', 'trend', 'table']);
  const [selected, setSelected] = useState('trend');
  const [savedReportId, setSavedReportId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [formulaDefinitions, setFormulaDefinitions] = useState<
    Array<{ id: number; name: string }>
  >([
    { id: 1, name: '工单总数' },
    { id: 2, name: '线下工单超时数' },
    { id: 3, name: '线下工单及时率' },
  ]);

  useEffect(() => {
    api<Array<{ id: number; name: string }>>('/formulas?table_id=1')
      .then(setFormulaDefinitions)
      .catch(() => undefined);
  }, []);

  const reportConfig = () => {
    const byName = (name: string, fallback: number) =>
      formulaDefinitions.find((formula) => formula.name === name)?.id ?? fallback;
    const totalId = byName('工单总数', 1);
    const overdueId = byName('线下工单超时数', 2);
    const rateId = byName('线下工单及时率', 3);
    return {
      data_table_id: 1,
      global_filters: ['建单时间', '地市', '区县', '工单状态'],
      components: [
        { id: 'kpi-total', type: 'metric', title: '工单总数', formula_id: totalId, x: 0, y: 0, w: 3, h: 2 },
        { id: 'kpi-rate', type: 'metric', title: '线下工单及时率', formula_id: rateId, x: 3, y: 0, w: 3, h: 2 },
        { id: 'kpi-overdue', type: 'metric', title: '线下工单超时数', formula_id: overdueId, x: 6, y: 0, w: 3, h: 2 },
        { id: 'chart-city', type: 'bar', title: '各地市及时率', dimensions: ['地市'], formula_ids: [totalId, rateId, overdueId], x: 0, y: 2, w: 6, h: 4 },
        { id: 'table-month', type: 'table', title: '月度响应统计', dimensions: [{ field: '建单时间', granularity: 'month' }], formula_ids: [totalId, overdueId, rateId], x: 6, y: 2, w: 6, h: 4 },
      ],
      layout_component_count: components.length,
    };
  };

  const saveDraft = async () => {
    setBusy(true);
    try {
      const result = await api<{ id: number }>(
        savedReportId ? `/reports/${savedReportId}` : '/reports',
        {
          method: savedReportId ? 'PUT' : 'POST',
          body: JSON.stringify({
            name: '线下工单响应表（设计稿）',
            description: '通过可视化报表设计器创建',
            config: reportConfig(),
          }),
        },
      );
      setSavedReportId(result.id);
      flash('草稿及组件布局已保存');
      return result.id;
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '草稿保存失败');
      return null;
    } finally {
      setBusy(false);
    }
  };

  const publish = async () => {
    const id = savedReportId ?? (await saveDraft());
    if (!id) return;
    setBusy(true);
    try {
      await api(`/reports/${id}/publish`, { method: 'POST' });
      flash('报表已发布，普通用户将按部门权限查看');
      navigate('report');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '报表发布失败');
    } finally {
      setBusy(false);
    }
  };
  const addComponent = (type: string) => {
    setComponents([...components, `${type}-${components.length}`]);
    flash('已添加新组件');
  };
  return (
    <div className="-m-4 md:-m-7 xl:-m-8">
      <div className="flex min-h-[calc(100vh-72px)] flex-col">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-5 py-3">
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={() => navigate('dashboard')}
            >
              <ArrowLeft />
            </Button>
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold">
                线下工单响应表{' '}
                <Badge variant="outline" className="text-amber-700">
                  草稿
                </Badge>
              </div>
              <div className="text-[10px] text-slate-400">最后保存于 10:18</div>
            </div>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" onClick={saveDraft} disabled={busy}>
              <Save />
              保存
            </Button>
            <Button variant="outline" onClick={() => navigate('report')}>
              <Eye />
              预览
            </Button>
            <Button
              className="bg-primary"
              onClick={publish}
              disabled={busy}
            >
              发布报表
            </Button>
          </div>
        </div>
        <div className="grid flex-1 xl:grid-cols-[260px_minmax(0,1fr)_290px]">
          <aside className="border-r border-slate-200 bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <span className="text-xs font-semibold">数据字段</span>
              <Button variant="ghost" size="icon-xs">
                <Search />
              </Button>
            </div>
            <NativeSelect className="mb-4 w-full" defaultValue="线下工单">
              <NativeSelectOption>线下工单</NativeSelectOption>
            </NativeSelect>
            <div className="space-y-1">
              <div className="pb-1 text-[10px] font-semibold text-slate-400">
                维度
              </div>
              {['月份（建单时间）', '地市', '区县', '工单状态', '服务项目'].map(
                (f) => (
                  <FieldPill key={f} label={f} type="Aa" />
                ),
              )}
              <div className="pb-1 pt-4 text-[10px] font-semibold text-slate-400">
                指标
              </div>
              {['工单总数', '及时工单数', '超时工单数', '线下工单及时率'].map(
                (f) => (
                  <FieldPill key={f} label={f} type="∑" metric />
                ),
              )}
            </div>
            <Button
              variant="outline"
              className="mt-5 w-full"
              onClick={() => navigate('formula')}
            >
              <Plus />
              新建指标
            </Button>
          </aside>
          <section className="min-w-0 bg-[#edf1f6] p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs text-slate-500">画布 · 12列网格</div>
              <div className="flex gap-1 rounded-lg bg-white p-1 ring-1 ring-slate-200">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => addComponent('metric')}
                >
                  <Gauge />
                  指标卡
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => addComponent('chart')}
                >
                  <BarChart3 />
                  图表
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => addComponent('table')}
                >
                  <Table2 />
                  表格
                </Button>
              </div>
            </div>
            <div className="grid auto-rows-min gap-4 md:grid-cols-2">
              {components.map((c, i) => (
                <button
                  key={c}
                  onClick={() => setSelected(c)}
                  className={`relative min-w-0 rounded-xl bg-white p-4 text-left shadow-sm ring-2 transition ${selected === c ? 'ring-blue-400' : 'ring-transparent hover:ring-blue-200'} ${i === 2 ? 'md:col-span-2' : ''}`}
                >
                  <div className="absolute right-2 top-2 flex items-center gap-1 text-slate-300">
                    <GripVertical className="size-4" />
                    <MoreHorizontal className="size-4" />
                  </div>
                  {i === 0 ? (
                    <MiniMetric />
                  ) : i === 1 ? (
                    <MiniChart />
                  ) : i === 2 ? (
                    <MiniTable />
                  ) : (
                    <div className="grid min-h-32 place-items-center text-xs text-slate-400">
                      新组件 {i + 1}
                    </div>
                  )}
                </button>
              ))}
            </div>
          </section>
          <aside className="border-l border-slate-200 bg-white p-4">
            <div className="mb-4 text-sm font-semibold">组件设置</div>
            <Tabs defaultValue="data">
              <TabsList className="w-full">
                <TabsTrigger value="data">数据</TabsTrigger>
                <TabsTrigger value="style">样式</TabsTrigger>
              </TabsList>
              <TabsContent value="data" className="mt-4 space-y-4">
                <FormRow label="图表类型">
                  <NativeSelect className="w-full" defaultValue="折线图">
                    <NativeSelectOption>折线图</NativeSelectOption>
                    <NativeSelectOption>柱状图</NativeSelectOption>
                    <NativeSelectOption>条形图</NativeSelectOption>
                  </NativeSelect>
                </FormRow>
                <DropField label="维度" value="月份（建单时间）" />
                <DropField label="指标" value="工单总数" />
                <DropField label="对比指标" value="及时工单数" />
                <Button variant="outline" className="w-full">
                  <Filter />
                  添加组件筛选
                </Button>
              </TabsContent>
              <TabsContent value="style" className="mt-4 space-y-4">
                <FormRow label="组件标题">
                  <Input defaultValue="线下工单趋势" />
                </FormRow>
                <FormRow label="主题色">
                  <div className="flex gap-2">
                    {['#2475e9', '#14b8a6', '#8b5cf6', '#f59e0b'].map((c) => (
                      <button
                        key={c}
                        className="size-7 rounded-full ring-2 ring-white shadow"
                        style={{ background: c }}
                      />
                    ))}
                  </div>
                </FormRow>
                <label className="flex items-center justify-between text-xs">
                  显示图例
                  <Checkbox defaultChecked />
                </label>
                <label className="flex items-center justify-between text-xs">
                  显示数据标签
                  <Checkbox />
                </label>
              </TabsContent>
            </Tabs>
          </aside>
        </div>
      </div>
    </div>
  );
}

function ReportScreen({ flash }: { flash: (s: string) => void }) {
  const [drill, setDrill] = useState(false);
  const [drillCity, setDrillCity] = useState('');
  const [city, setCity] = useState('全部地市');
  const [county, setCounty] = useState('全部区县');
  const [workStatus, setWorkStatus] = useState('全部状态');
  const [month, setMonth] = useState('');
  const [cityOptions, setCityOptions] = useState<string[]>([]);
  const [countyOptions, setCountyOptions] = useState<string[]>([]);
  const [statusOptions, setStatusOptions] = useState<string[]>([]);
  const [reportId, setReportId] = useState<number | null>(null);
  const [reportData, setReportData] = useState<{
    name: string;
    status: string;
    updated_at: string;
    components: Array<{
      id: string;
      title: string;
      data: Array<Record<string, number | string | null>>;
      formats: Record<string, string>;
      error?: string | null;
    }>;
  } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api<Array<{ id: number }>>('/reports?status=published')
      .then((reports) => {
        if (reports[0]) setReportId(reports[0].id);
      })
      .catch((reason) =>
        flash(reason instanceof ApiError ? reason.message : '报表读取失败'),
      );
  }, []);

  useEffect(() => {
    Promise.all([
      api<string[]>('/datasets/1/values?field=' + encodeURIComponent('地市')),
      api<string[]>('/datasets/1/values?field=' + encodeURIComponent('工单状态')),
    ]).then(([cities, statuses]) => {
      setCityOptions(cities);
      setStatusOptions(statuses);
    }).catch(() => undefined);
  }, []);

  useEffect(() => {
    const suffix = city === '全部地市'
      ? ''
      : `&parent_field=${encodeURIComponent('地市')}&parent_value=${encodeURIComponent(city)}`;
    api<string[]>(`/datasets/1/values?field=${encodeURIComponent('区县')}${suffix}`)
      .then(setCountyOptions)
      .catch(() => setCountyOptions([]));
    setCounty('全部区县');
  }, [city]);

  const refreshReport = () => {
    if (!reportId) return;
    setLoading(true);
    const filters: Record<string, unknown> = {};
    if (city !== '全部地市') filters['地市'] = city;
    if (county !== '全部区县') filters['区县'] = county;
    if (workStatus !== '全部状态') filters['工单状态'] = workStatus;
    if (month) {
      const [year, monthNumber] = month.split('-').map(Number);
      filters['建单时间'] = {
        start: `${month}-01`,
        end: new Date(Date.UTC(year, monthNumber, 0)).toISOString().slice(0, 10) + ' 23:59:59',
      };
    }
    api<typeof reportData>(`/reports/${reportId}/query`, {
      method: 'POST',
      body: JSON.stringify(filters),
    })
      .then(setReportData)
      .catch((reason) =>
        flash(reason instanceof ApiError ? reason.message : '报表计算失败'),
      )
      .finally(() => setLoading(false));
  };

  useEffect(refreshReport, [reportId, city, county, workStatus, month]);

  const component = (id: string) =>
    reportData?.components.find((item) => item.id === id);
  const metricValue = (id: string, name: string) =>
    component(id)?.data[0]?.[name] ?? null;
  const total = Number(metricValue('kpi-total', '工单总数') ?? 0);
  const overdue = Number(metricValue('kpi-overdue', '线下工单超时数') ?? 0);
  const rate = metricValue('kpi-rate', '线下工单及时率');
  const timely = Math.max(0, total - overdue);
  const cityRows = (component('chart-city')?.data ?? []).map((row) => ({
    city: String(row['地市'] ?? '--'),
    total: Number(row['工单总数'] ?? 0),
    overdue: Number(row['线下工单超时数'] ?? 0),
    rate: Number(row['线下工单及时率'] ?? 0),
  }));
  const reportTrend = (component('table-month')?.data ?? []).map((row) => ({
    month: String(row['建单时间（月）'] ?? '--'),
    total: Number(row['工单总数'] ?? 0),
    overdue: Number(row['线下工单超时数'] ?? 0),
    rate: Number(row['线下工单及时率'] ?? 0) * 100,
  }));
  const monthOptions = Array.from({ length: 8 }, (_, index) => {
    const value = new Date();
    value.setMonth(value.getMonth() - index);
    return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}`;
  });
  return (
    <>
      <PageHeader
        title={reportData?.name ?? '报表查看'}
        description={
          reportData
            ? `已发布 · 数据更新于 ${new Date(reportData.updated_at).toLocaleString('zh-CN')} · 打开时重新计算`
            : '正在按当前账号权限计算报表…'
        }
        actions={
          <>
            <Button variant="outline" onClick={refreshReport} disabled={loading}>
              <RefreshCw />
              {loading ? '计算中…' : '刷新'}
            </Button>
            <Button
              className="bg-primary"
              onClick={async () => {
                if (!reportId) return;
                const filters: Record<string, unknown> = {};
                if (city !== '全部地市') filters['地市'] = city;
                if (county !== '全部区县') filters['区县'] = county;
                if (workStatus !== '全部状态') filters['工单状态'] = workStatus;
                if (month) {
                  const [year, monthNumber] = month.split('-').map(Number);
                  filters['建单时间'] = {
                    start: `${month}-01`,
                    end: new Date(Date.UTC(year, monthNumber, 0)).toISOString().slice(0, 10) + ' 23:59:59',
                  };
                }
                try {
                  await download(
                    `/reports/${reportId}/export?filters=${encodeURIComponent(JSON.stringify(filters))}`,
                    `${reportData?.name ?? '统计报表'}.xlsx`,
                  );
                  flash('统计报表 Excel 已导出');
                } catch (reason) {
                  flash(reason instanceof ApiError ? reason.message : '报表导出失败');
                }
              }}
            >
              <Download />
              导出
            </Button>
          </>
        }
      />
      <Card className="mb-5 border-0 bg-white ring-1 ring-slate-200/80">
        <CardContent className="flex flex-wrap items-end gap-3">
          <FormRow label="月份">
            <NativeSelect value={month} onChange={(e) => setMonth(e.target.value)} className="w-36">
              <NativeSelectOption value="">全部月份</NativeSelectOption>
              {monthOptions.map((item) => <NativeSelectOption key={item} value={item}>{item}</NativeSelectOption>)}
            </NativeSelect>
          </FormRow>
          <FormRow label="地市">
            <NativeSelect
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-36"
            >
              <NativeSelectOption>全部地市</NativeSelectOption>
              {cityOptions.map((cityName) => (
                <NativeSelectOption key={cityName}>{cityName}</NativeSelectOption>
              ))}
            </NativeSelect>
          </FormRow>
          <FormRow label="区县">
            <NativeSelect value={county} onChange={(e) => setCounty(e.target.value)} className="w-36">
              <NativeSelectOption>全部区县</NativeSelectOption>
              {countyOptions.map((countyName) => <NativeSelectOption key={countyName}>{countyName}</NativeSelectOption>)}
            </NativeSelect>
          </FormRow>
          <FormRow label="工单状态">
            <NativeSelect value={workStatus} onChange={(e) => setWorkStatus(e.target.value)} className="w-36">
              <NativeSelectOption>全部状态</NativeSelectOption>
              {statusOptions.map((statusName) => <NativeSelectOption key={statusName}>{statusName}</NativeSelectOption>)}
            </NativeSelect>
          </FormRow>
          <Button variant="outline">
            <ListFilter />
            更多筛选
          </Button>
          <Button variant="ghost" className="text-slate-500" onClick={() => { setMonth(''); setCity('全部地市'); setCounty('全部区县'); setWorkStatus('全部状态'); }}>
            重置
          </Button>
        </CardContent>
      </Card>
      <div className="mb-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="工单总数"
          value={total.toLocaleString('zh-CN')}
          trend="按当前筛选实时计算"
          icon={FolderKanban}
        />
        <KpiCard
          label="及时工单数"
          value={timely.toLocaleString('zh-CN')}
          trend="含未归档且未超时工单"
          icon={CheckCircle2}
        />
        <KpiCard
          label="超时工单数"
          value={overdue.toLocaleString('zh-CN')}
          trend="归档时间为空时取当前时间"
          icon={Clock3}
          negative
        />
        <KpiCard
          label="线下工单及时率"
          value={rate == null ? '--' : `${(Number(rate) * 100).toFixed(2)}%`}
          trend="除数为 0 时显示 --"
          icon={Gauge}
        />
      </div>
      <div className="mb-5 grid gap-5 xl:grid-cols-[1.4fr_0.8fr]">
        <Card className="border-0 bg-white ring-1 ring-slate-200/80">
          <CardHeader>
            <CardTitle>工单及时率趋势</CardTitle>
            <CardDescription>按建单月份统计</CardDescription>
            <CardAction>
              <Badge variant="outline">折线图</Badge>
            </CardAction>
          </CardHeader>
          <CardContent>
            <ChartContainer
              config={chartConfig}
              className="h-[280px] w-full aspect-auto"
            >
              <LineChart
                data={reportTrend}
                margin={{ left: 0, right: 12, top: 12 }}
              >
                <CartesianGrid vertical={false} strokeDasharray="4 4" />
                <XAxis dataKey="month" axisLine={false} tickLine={false} />
                <YAxis
                  domain={[88, 100]}
                  tickFormatter={(v) => `${v}%`}
                  axisLine={false}
                  tickLine={false}
                />
                <ChartTooltip content={<ChartTooltipContent />} />
                <Line
                  dataKey="rate"
                  type="monotone"
                  stroke="var(--color-rate)"
                  strokeWidth={2.5}
                  dot={{ r: 4, fill: '#fff', strokeWidth: 2 }}
                />
              </LineChart>
            </ChartContainer>
          </CardContent>
        </Card>
        <Card className="border-0 bg-white ring-1 ring-slate-200/80">
          <CardHeader>
            <CardTitle>工单时效构成</CardTitle>
            <CardDescription>当前筛选范围</CardDescription>
          </CardHeader>
          <CardContent>
            <ChartContainer
              config={chartConfig}
              className="mx-auto h-[260px] max-w-[300px] aspect-square"
            >
              <RechartsPieChart>
                <ChartTooltip content={<ChartTooltipContent hideLabel />} />
                <Pie
                  data={[
                    { name: '及时工单', value: timely, fill: '#2475e9' },
                    { name: '超时工单', value: overdue, fill: '#f59e0b' },
                  ]}
                  dataKey="value"
                  nameKey="name"
                  innerRadius={62}
                  outerRadius={92}
                  strokeWidth={3}
                >
                  {[0, 1].map((i) => (
                    <Cell key={i} />
                  ))}
                </Pie>
                <Legend />
              </RechartsPieChart>
            </ChartContainer>
          </CardContent>
        </Card>
      </div>
      <Card className="border-0 bg-white ring-1 ring-slate-200/80">
        <CardHeader>
          <CardTitle>分地市统计</CardTitle>
          <CardDescription>点击超时工单数查看对应原始明细</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto px-0">
          <table className="data-table min-w-[700px]">
            <thead>
              <tr>
                <th>地市</th>
                <th className="text-right">工单总数</th>
                <th className="text-right">及时工单</th>
                <th className="text-right">超时工单</th>
                <th className="text-right">及时率</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {cityRows.map((r) => (
                <tr key={r.city}>
                  <td className="font-medium text-slate-800">{r.city}</td>
                  <td className="text-right">{r.total.toLocaleString()}</td>
                  <td className="text-right">
                    {Math.max(0, r.total - r.overdue).toLocaleString()}
                  </td>
                  <td className="text-right">
                    <button
                      onClick={() => {
                        setDrillCity(r.city);
                        setDrill(true);
                      }}
                      className="font-medium text-amber-600 hover:underline"
                    >
                      {r.overdue}
                    </button>
                  </td>
                  <td className="text-right font-semibold text-primary">
                    {(r.rate * 100).toFixed(2)}%
                  </td>
                  <td>
                    <Badge
                      className={
                        r.rate * 100 >= 94
                          ? 'bg-emerald-50 text-emerald-700 hover:bg-emerald-50'
                          : 'bg-amber-50 text-amber-700 hover:bg-amber-50'
                      }
                    >
                      {r.rate * 100 >= 94
                        ? '达标'
                        : '需关注'}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
      <DrilldownDialog
        open={drill}
        setOpen={setDrill}
        flash={flash}
        city={drillCity}
      />
    </>
  );
}

function PermissionsScreen({ flash }: { flash: (s: string) => void }) {
  const [tab, setTab] = useState('users');
  const [open, setOpen] = useState(false);
  const [batchOpen, setBatchOpen] = useState(false);
  const [batchFile, setBatchFile] = useState<File | null>(null);
  const [batchErrors, setBatchErrors] = useState<Array<{ row: number; field: string; message: string }>>([]);
  const batchFileRef = useRef<HTMLInputElement | null>(null);
  const [editUser, setEditUser] = useState<Record<string, any> | null>(null);
  const [deleteUser, setDeleteUser] = useState<Record<string, any> | null>(null);
  const [editForm, setEditForm] = useState({
    username: '',
    display_name: '',
    password: '',
    role: 'viewer',
    department_id: '',
    city: '',
    status: 'active',
  });
  const [loading, setLoading] = useState(false);
  const [departments, setDepartments] = useState<Array<{ id: number; name: string }>>([]);
  const [users, setUsers] = useState<Array<Record<string, any>>>([]);
  const [tables, setTables] = useState<DataTable[]>([]);
  const [reports, setReports] = useState<Array<Record<string, any>>>([]);
  const [permissionData, setPermissionData] = useState<{
    table_permissions: Array<Record<string, any>>;
    report_permissions: Array<Record<string, any>>;
    payroll_permissions: Array<Record<string, any>>;
    full_table_ids: number[];
  }>({ table_permissions: [], report_permissions: [], payroll_permissions: [], full_table_ids: [] });
  const [form, setForm] = useState({
    kind: 'user',
    username: '',
    display_name: '',
    password: '',
    role: 'viewer',
    city: '',
    department_id: '',
    table_id: '',
    report_id: '',
    user_id: '',
    can_export: 'no',
    cities: '',
    counties: '',
    full_table: false,
    bound_city: false,
    bound_city_field: '',
    department_name: '',
  });

  const loadPermissions = () => {
    setLoading(true);
    Promise.all([
      api<Array<{ id: number; name: string }>>('/admin/departments'),
      api<Array<Record<string, any>>>('/admin/users'),
      api<DataTable[]>('/datasets'),
      api<Array<Record<string, any>>>('/reports'),
      api<typeof permissionData>('/admin/permissions'),
    ])
      .then(([departmentRows, userRows, tableRows, reportRows, grants]) => {
        setDepartments(departmentRows);
        setUsers(userRows);
        setTables(tableRows);
        setReports(reportRows);
        setPermissionData(grants);
      })
      .catch((reason) =>
        flash(reason instanceof ApiError ? reason.message : '权限数据读取失败'),
      )
      .finally(() => setLoading(false));
  };

  useEffect(loadPermissions, []);

  const closeBatchDialog = () => {
    setBatchOpen(false);
    setBatchFile(null);
    setBatchErrors([]);
    if (batchFileRef.current) batchFileRef.current.value = '';
  };

  const submitBatchAccounts = async () => {
    if (!batchFile) {
      setBatchErrors([{ row: 0, field: '文件', message: '请先选择填写完成的 Excel 模板' }]);
      return;
    }
    setLoading(true);
    setBatchErrors([]);
    try {
      const body = new FormData();
      body.append('file', batchFile);
      const result = await api<{
        created_count: number;
        accounts: Array<{
          username: string;
          display_name: string;
          initial_password: string;
          role_name: string;
          department_name: string;
          city: string;
        }>;
      }>('/admin/users/batch-import', { method: 'POST', body });
      const rows = result.accounts.map((account) => ({
        登录账号: account.username,
        姓名: account.display_name,
        初始密码: account.initial_password,
        角色: account.role_name,
        部门: account.department_name,
        绑定地市: account.city || '',
        登录提示: '首次登录后请立即修改密码',
      }));
      const worksheet = XLSX.utils.json_to_sheet(rows);
      worksheet['!cols'] = [
        { wch: 24 }, { wch: 18 }, { wch: 22 }, { wch: 18 },
        { wch: 22 }, { wch: 18 }, { wch: 30 },
      ];
      const workbook = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(workbook, worksheet, '账号开通结果');
      const dateText = new Date().toISOString().slice(0, 10).replaceAll('-', '');
      XLSX.writeFile(workbook, `批量开通账号结果_${dateText}.xlsx`);
      flash(`已成功开通 ${result.created_count} 个账号，开通结果表已下载`);
      closeBatchDialog();
      loadPermissions();
    } catch (reason) {
      if (reason instanceof ApiError) {
        const detail = reason.detail as { errors?: Array<{ row: number; field: string; message: string }> } | undefined;
        if (Array.isArray(detail?.errors)) setBatchErrors(detail.errors);
        else setBatchErrors([{ row: 0, field: '导入', message: reason.message }]);
      } else {
        setBatchErrors([{ row: 0, field: '导入', message: '批量开通失败，请稍后重试' }]);
      }
    } finally {
      setLoading(false);
    }
  };

  const submitConfig = async () => {
    setLoading(true);
    try {
      if (tab === 'users' && form.kind === 'department') {
        await api('/admin/departments', {
          method: 'POST',
          body: JSON.stringify({ name: form.department_name }),
        });
      } else if (tab === 'users') {
        await api('/admin/users', {
          method: 'POST',
          body: JSON.stringify({
            username: form.username,
            display_name: form.display_name,
            password: form.password,
            role: form.role,
            department_id: Number(form.department_id),
            city: form.role === 'city_uploader' ? form.city : null,
          }),
        });
      } else if (tab === 'payroll') {
        await api('/admin/permissions/payroll', {
          method: 'PUT',
          body: JSON.stringify({
            user_id: Number(form.user_id),
            enabled: true,
            can_export: form.can_export === 'yes',
          }),
        });
      } else if (tab === 'reports') {
        await api('/admin/permissions/report', {
          method: 'PUT',
          body: JSON.stringify({
            department_id: Number(form.department_id),
            report_id: Number(form.report_id),
            enabled: true,
          }),
        });
      } else {
        await api('/admin/permissions/table', {
          method: 'PUT',
          body: JSON.stringify({
            department_id: Number(form.department_id),
            table_id: Number(form.table_id),
            enabled: true,
            full_table: form.full_table,
            bound_city: form.bound_city,
            city_field: form.bound_city ? form.bound_city_field.trim() : !form.full_table && form.cities.trim() ? '地市' : null,
            cities: form.full_table || form.bound_city ? [] : form.cities.split(/[,，]/).map((v) => v.trim()).filter(Boolean),
            county_field: !form.full_table && !form.bound_city && form.counties.trim() ? '区县' : null,
            counties: form.full_table || form.bound_city ? [] : form.counties.split(/[,，]/).map((v) => v.trim()).filter(Boolean),
          }),
        });
      }
      flash('配置已保存并立即生效');
      setOpen(false);
      loadPermissions();
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '配置保存失败');
    } finally {
      setLoading(false);
    }
  };

  const roleName: Record<string, string> = { admin: '管理员', designer: '报表设计者', viewer: '普通查看者', city_uploader: '地市填报员', cutover_auditor: '割接审核员' };
  const tablePermissionRows = permissionData.table_permissions.map((row) => [
    row.table_name,
    row.department_name,
    row.scope_status === 'unconfigured' ? '待补充' : '允许',
    row.scope_status === 'full' ? '已批准全表'
      : row.scope_status === 'bound_city' ? '按账号绑定地市'
      : row.scope_status === 'restricted'
        ? `${row.cities.join('、')} / ${row.counties.join('、') || '授权地市全部区县'}`
        : '缺少有效行级授权',
    '编辑',
  ]);
  const editTablePermission = (index: number) => {
    const row = permissionData.table_permissions[index];
    if (!row) return;
    setForm({ ...form, department_id: String(row.department_id), table_id: String(row.table_id),
      cities: row.cities.join('、').replaceAll('、', '，'), counties: row.counties.join('，'),
      full_table: row.scope_status === 'full', bound_city: row.scope_status === 'bound_city',
      bound_city_field: row.city_field ?? '' });
    setOpen(true);
  };
  const revokeTablePermission = async (index: number) => {
    const row = permissionData.table_permissions[index];
    if (!row || !window.confirm(`撤销「${row.department_name}」对「${row.table_name}」的数据表权限？`)) return;
    try {
      await api('/admin/permissions/table', { method: 'PUT', body: JSON.stringify({
        department_id: row.department_id, table_id: row.table_id, enabled: false,
      }) });
      loadPermissions();
    } catch (error) {
      flash(error instanceof ApiError ? error.message : '撤销权限失败');
    }
  };
  const rows = tab === 'users'
    ? users.map((row) => [row.display_name, row.username, row.department_name, roleName[row.role] ?? row.role, row.city ?? '--', row.status === 'active' ? '启用' : '停用', '编辑'])
    : tab === 'tables'
      ? tablePermissionRows
      : tab === 'rows'
        ? permissionData.table_permissions.map((row) => [`${row.department_name}数据范围`, row.table_name, row.department_name, row.scope_status === 'full' ? '已批准全表' : row.scope_status === 'bound_city' ? '按账号绑定地市' : row.cities.join('、') || '待配置', row.scope_status === 'restricted' ? row.counties.join('、') || '授权地市全部区县' : '—', '编辑'])
        : tab === 'payroll'
          ? permissionData.payroll_permissions.map((row) => [row.display_name, row.username, row.department_name, '允许查看', row.can_export ? '允许导出' : '禁止导出', '撤销'])
          : permissionData.report_permissions.map((row) => [row.report_name, row.department_name, '已授权', '允许下钻', '允许导出', '撤销']);
  const headers = tab === 'users'
    ? ['姓名', '登录账号', '所属部门', '角色', '绑定地市', '状态', '操作']
    : tab === 'tables'
      ? ['数据表', '授权部门', '访问状态', '数据范围', '操作']
      : tab === 'rows'
        ? ['规则名称', '数据表', '授权部门', '地市范围', '区县范围', '操作']
        : tab === 'payroll'
          ? ['姓名', '登录账号', '所属部门', '查看权限', '导出权限', '操作']
          : ['报表名称', '授权部门', '状态', '下钻', '导出', '操作'];
  return (
    <>
      <PageHeader
        title="权限管理"
        description="按部门配置用户与数据权限，地市填报员账号同时绑定一个地市"
        actions={
          <div className="flex items-center gap-2">
            {tab === 'users' && (
              <Button variant="outline" onClick={() => setBatchOpen(true)}>
                <FileSpreadsheet />
                批量开通账号
              </Button>
            )}
            <Button
              className="bg-primary"
              onClick={() => setOpen(true)}
            >
              <Plus />
              新增配置
            </Button>
          </div>
        }
      />
      <Tabs value={tab} onValueChange={(v) => setTab(v as string)}>
        <TabsList variant="line" className="mb-5">
          <TabsTrigger value="users">
            <Users />
            用户与部门
          </TabsTrigger>
          <TabsTrigger value="tables">
            <Database />
            数据表权限
          </TabsTrigger>
          <TabsTrigger value="rows">
            <SlidersHorizontal />
            数据行权限
          </TabsTrigger>
          <TabsTrigger value="reports">
            <LayoutDashboard />
            报表权限
          </TabsTrigger>
          <TabsTrigger value="payroll">
            <ShieldAlert />
            薪酬专项权限
          </TabsTrigger>
        </TabsList>
        <TabsContent value="users">
          <PermissionTable
            headers={headers}
            rows={rows}
            loading={loading}
            flash={flash}
            onEdit={(rowIndex) => {
              const selectedUser = users[rowIndex];
              if (!selectedUser) return;
              setEditUser(selectedUser);
              setEditForm({
                username: selectedUser.username ?? '',
                display_name: selectedUser.display_name ?? '',
                password: '',
                role: selectedUser.role ?? 'viewer',
                department_id: String(selectedUser.department_id ?? ''),
                city: selectedUser.city ?? '',
                status: selectedUser.status ?? 'active',
              });
            }}
            onDelete={(rowIndex) => setDeleteUser(users[rowIndex] ?? null)}
          />
        </TabsContent>
        <TabsContent value="tables">
          <PermissionTable headers={headers} rows={rows} loading={loading} flash={flash}
            onEdit={editTablePermission} onDelete={(index) => void revokeTablePermission(index)} />
        </TabsContent>
        <TabsContent value="rows">
          <PermissionTable headers={headers} rows={rows} loading={loading} flash={flash}
            onEdit={editTablePermission} />
        </TabsContent>
        <TabsContent value="reports">
          <PermissionTable headers={headers} rows={rows} loading={loading} flash={flash} />
        </TabsContent>
        <TabsContent value="payroll">
          <PermissionTable headers={headers} rows={rows} loading={loading} flash={flash} />
        </TabsContent>
      </Tabs>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>新增{tab === 'users' ? '用户或部门' : tab === 'reports' ? '报表授权' : tab === 'payroll' ? '薪酬专项授权' : '数据权限'}</DialogTitle>
            <DialogDescription>配置保存后由服务端统一执行，页面查询、下钻和导出使用同一权限。</DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            {tab === 'users' && (
              <FormRow label="新增类型">
                <NativeSelect className="w-full" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
                  <NativeSelectOption value="user">用户账号</NativeSelectOption>
                  <NativeSelectOption value="department">部门</NativeSelectOption>
                </NativeSelect>
              </FormRow>
            )}
            {tab === 'users' && form.kind === 'department' ? (
              <FormRow label="部门名称">
                <Input value={form.department_name} onChange={(e) => setForm({ ...form, department_name: e.target.value })} placeholder="例如：综合支撑部" />
              </FormRow>
            ) : tab === 'users' ? (
              <>
                <FormRow label="姓名"><Input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></FormRow>
                <FormRow label="登录账号"><Input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></FormRow>
                <FormRow label="初始密码"><Input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="至少8位" /></FormRow>
                <FormRow label="角色"><NativeSelect className="w-full" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value, city: e.target.value === 'city_uploader' ? form.city : '' })}><NativeSelectOption value="admin">管理员</NativeSelectOption><NativeSelectOption value="designer">报表设计者</NativeSelectOption><NativeSelectOption value="viewer">普通查看者</NativeSelectOption><NativeSelectOption value="city_uploader">地市填报员</NativeSelectOption><NativeSelectOption value="cutover_auditor">割接审核员</NativeSelectOption></NativeSelect></FormRow>
                {form.role === 'city_uploader' && (
                  <FormRow label="绑定地市">
                    <NativeSelect className="w-full" value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })}>
                      <NativeSelectOption value="">请选择地市</NativeSelectOption>
                      {JIANGXI_CITIES.map((cityName) => <NativeSelectOption key={cityName} value={cityName}>{cityName}</NativeSelectOption>)}
                    </NativeSelect>
                    <p className="mt-1.5 text-[11px] leading-5 text-slate-500">账号仅能上传和查看该地市的薪酬数据，后续可由管理员修改。</p>
                  </FormRow>
                )}
              </>
            ) : null}
            {tab !== 'payroll' && !(tab === 'users' && form.kind === 'department') && (
              <FormRow label="授权部门"><NativeSelect className="w-full" value={form.department_id} onChange={(e) => setForm({ ...form, department_id: e.target.value })}><NativeSelectOption value="">请选择部门</NativeSelectOption>{departments.map((department) => <NativeSelectOption key={department.id} value={department.id}>{department.name}</NativeSelectOption>)}</NativeSelect></FormRow>
            )}
            {(tab === 'tables' || tab === 'rows') && (
              <>
                <FormRow label="数据表">
                  <NativeSelect className="w-full" value={form.table_id}
                    onChange={(e) => setForm({ ...form, table_id: e.target.value, full_table: false, bound_city: false, bound_city_field: '' })}>
                    <NativeSelectOption value="">请选择数据表</NativeSelectOption>
                    {tables.map((table) => <NativeSelectOption key={table.id} value={table.id}>{table.name}</NativeSelectOption>)}
                  </NativeSelect>
                </FormRow>
                {permissionData.full_table_ids?.includes(Number(form.table_id)) && (
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={form.full_table}
                      onChange={(e) => setForm({ ...form, full_table: e.target.checked, bound_city: false })} />
                    授权读取已批准的说明类全表
                  </label>
                )}
                {!form.full_table && <label className="flex items-center gap-2">
                  <input type="checkbox" checked={form.bound_city}
                    onChange={(e) => setForm({ ...form, bound_city: e.target.checked })} />
                  按账号绑定地市授权
                </label>}
                {form.bound_city && <FormRow label="数据表地市字段">
                  <Input value={form.bound_city_field} onChange={(e) => setForm({ ...form, bound_city_field: e.target.value })}
                    placeholder="例如：绑定地市" />
                </FormRow>}
                {!form.full_table && !form.bound_city && <>
                  <FormRow label="地市范围">
                    <Input value={form.cities} onChange={(e) => setForm({ ...form, cities: e.target.value })}
                      placeholder="必填，多个地市用逗号分隔" />
                  </FormRow>
                  <FormRow label="区县范围">
                    <Input value={form.counties} onChange={(e) => setForm({ ...form, counties: e.target.value })}
                      placeholder="选填，留空可访问授权地市的全部区县" />
                  </FormRow>
                </>}
              </>
            )}
            {tab === 'reports' && (
              <FormRow label="已发布报表"><NativeSelect className="w-full" value={form.report_id} onChange={(e) => setForm({ ...form, report_id: e.target.value })}><NativeSelectOption value="">请选择报表</NativeSelectOption>{reports.filter((report) => report.status === 'published').map((report) => <NativeSelectOption key={report.id} value={report.id}>{report.name}</NativeSelectOption>)}</NativeSelect></FormRow>
            )}
            {tab === 'payroll' && (
              <>
                <FormRow label="授权用户">
                  <NativeSelect className="w-full" value={form.user_id} onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
                    <NativeSelectOption value="">请选择普通查看者或报表设计者</NativeSelectOption>
                    {users.filter((item) => ['viewer', 'designer'].includes(item.role)).map((item) => <NativeSelectOption key={item.id} value={item.id}>{item.display_name}（{item.username}）</NativeSelectOption>)}
                  </NativeSelect>
                </FormRow>
                <FormRow label="附件导出">
                  <NativeSelect className="w-full" value={form.can_export} onChange={(e) => setForm({ ...form, can_export: e.target.value })}>
                    <NativeSelectOption value="no">只允许查看</NativeSelectOption>
                    <NativeSelectOption value="yes">允许查看并导出</NativeSelectOption>
                  </NativeSelect>
                </FormRow>
              </>
            )}
          </div>
          <DialogFooter><Button variant="outline" onClick={() => setOpen(false)}>取消</Button><Button className="bg-primary" onClick={submitConfig} disabled={loading || (tab === 'users' && form.role === 'city_uploader' && !form.city) || (tab === 'payroll' && !form.user_id)}>{loading ? '保存中…' : '保存配置'}</Button></DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={batchOpen} onOpenChange={(value) => !value && closeBatchDialog()}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[680px]">
          <DialogHeader>
            <DialogTitle>批量开通账号</DialogTitle>
            <DialogDescription>
              下载最新模板并填写账号信息，上传后系统会先校验全部数据；只有整份文件无误才会一次性开通。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="font-medium text-slate-900">第一步：下载 Excel 模板</div>
                  <p className="mt-1 text-xs leading-5 text-slate-600">
                    模板包含角色、部门和江西地市下拉选项，单次最多开通500个账号。
                  </p>
                </div>
                <Button
                  variant="outline"
                  className="shrink-0 bg-white"
                  onClick={() => download('/admin/users/batch-template', '批量开通账号模板.xlsx')}
                >
                  <Download />
                  下载模板
                </Button>
              </div>
            </div>

            <div>
              <div className="mb-2 font-medium text-slate-900">第二步：上传填写完成的模板</div>
              <button
                type="button"
                className="flex min-h-36 w-full flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 px-4 py-6 text-center transition hover:border-primary hover:bg-blue-50/50"
                onClick={() => batchFileRef.current?.click()}
              >
                <UploadCloud className="mb-2 size-8 text-primary" />
                <span className="font-medium text-slate-800">
                  {batchFile?.name || '点击选择批量账号模板'}
                </span>
                <span className="mt-1 text-xs text-slate-500">仅支持 .xlsx，文件不超过10MB</span>
              </button>
              <input
                ref={batchFileRef}
                type="file"
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="sr-only"
                onChange={(event) => {
                  setBatchFile(event.target.files?.[0] || null);
                  setBatchErrors([]);
                }}
              />
            </div>

            {batchErrors.length > 0 && (
              <div className="rounded-xl border border-red-200 bg-red-50 p-4">
                <div className="flex items-center gap-2 font-medium text-red-700">
                  <AlertTriangle className="size-4" />
                  模板校验未通过（{batchErrors.length}项）
                </div>
                <div className="mt-2 max-h-44 space-y-1 overflow-y-auto text-xs leading-5 text-red-700">
                  {batchErrors.map((error, index) => (
                    <div key={`${error.row}-${error.field}-${index}`}>
                      {error.row > 0 ? `第${error.row}行 · ` : ''}{error.field}：{error.message}
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-800">
              开通成功后会自动下载结果表，其中包含每个账号独立生成的初始密码。请妥善保管并分别发送给账号本人；系统不会保存明文密码。
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={closeBatchDialog}>取消</Button>
            <Button className="bg-primary" disabled={loading || !batchFile} onClick={submitBatchAccounts}>
              <Users />
              {loading ? '校验并开通中…' : '校验并批量开通'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={Boolean(editUser)} onOpenChange={(value) => !value && setEditUser(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[540px]">
          <DialogHeader>
            <DialogTitle>编辑账号信息</DialogTitle>
            <DialogDescription>
              可修改账号的基本信息、角色、部门、状态和登录密码，保存后立即生效。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <FormRow label="姓名">
              <Input value={editForm.display_name} onChange={(event) => setEditForm({ ...editForm, display_name: event.target.value })} />
            </FormRow>
            <FormRow label="登录账号">
              <Input value={editForm.username} onChange={(event) => setEditForm({ ...editForm, username: event.target.value })} />
            </FormRow>
            <FormRow label="重置密码（可选）">
              <Input type="password" value={editForm.password} onChange={(event) => setEditForm({ ...editForm, password: event.target.value })} placeholder="不修改请留空；新密码至少8位" />
            </FormRow>
            <FormRow label="角色">
              <NativeSelect className="w-full" value={editForm.role} onChange={(event) => setEditForm({ ...editForm, role: event.target.value, city: event.target.value === 'city_uploader' ? editForm.city : '' })}>
                <NativeSelectOption value="admin">管理员</NativeSelectOption>
                <NativeSelectOption value="designer">报表设计者</NativeSelectOption>
                <NativeSelectOption value="viewer">普通查看者</NativeSelectOption>
                <NativeSelectOption value="city_uploader">地市填报员</NativeSelectOption>
                <NativeSelectOption value="cutover_auditor">割接审核员</NativeSelectOption>
              </NativeSelect>
            </FormRow>
            <FormRow label="所属部门">
              <NativeSelect className="w-full" value={editForm.department_id} onChange={(event) => setEditForm({ ...editForm, department_id: event.target.value })}>
                <NativeSelectOption value="">请选择部门</NativeSelectOption>
                {departments.map((department) => <NativeSelectOption key={department.id} value={department.id}>{department.name}</NativeSelectOption>)}
              </NativeSelect>
            </FormRow>
            {editForm.role === 'city_uploader' && (
              <FormRow label="绑定地市">
                <NativeSelect className="w-full" value={editForm.city} onChange={(event) => setEditForm({ ...editForm, city: event.target.value })}>
                  <NativeSelectOption value="">请选择地市</NativeSelectOption>
                  {JIANGXI_CITIES.map((cityName) => <NativeSelectOption key={cityName} value={cityName}>{cityName}</NativeSelectOption>)}
                </NativeSelect>
              </FormRow>
            )}
            <FormRow label="账号状态">
              <NativeSelect className="w-full" value={editForm.status} onChange={(event) => setEditForm({ ...editForm, status: event.target.value })}>
                <NativeSelectOption value="active">启用</NativeSelectOption>
                <NativeSelectOption value="disabled">停用</NativeSelectOption>
              </NativeSelect>
            </FormRow>
          </div>
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-800">
            修改角色、部门或地市会影响该账号下次请求时的数据访问范围；历史操作日志不会被修改。
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditUser(null)}>取消</Button>
            <Button
              className="bg-primary"
              disabled={loading || !editForm.username.trim() || !editForm.display_name.trim() || !editForm.department_id || (editForm.role === 'city_uploader' && !editForm.city) || (!!editForm.password && editForm.password.length < 8)}
              onClick={async () => {
                if (!editUser) return;
                setLoading(true);
                try {
                  await api(`/admin/users/${editUser.id}`, {
                    method: 'PUT',
                    body: JSON.stringify({
                      username: editForm.username,
                      display_name: editForm.display_name,
                      password: editForm.password || null,
                      role: editForm.role,
                      department_id: Number(editForm.department_id),
                      city: editForm.role === 'city_uploader' ? editForm.city : null,
                      status: editForm.status,
                    }),
                  });
                  flash(`账号“${editForm.display_name}”已更新`);
                  setEditUser(null);
                  loadPermissions();
                } catch (reason) {
                  flash(reason instanceof ApiError ? reason.message : '账号信息修改失败');
                } finally {
                  setLoading(false);
                }
              }}
            >
              <Save />
              {loading ? '保存中…' : '保存修改'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={Boolean(deleteUser)} onOpenChange={(value) => !value && setDeleteUser(null)}>
        <DialogContent className="sm:max-w-[460px]">
          <DialogHeader>
            <DialogTitle>确认删除账号</DialogTitle>
            <DialogDescription>
              删除后“{deleteUser?.display_name}（{deleteUser?.username}）”将立即无法登录，且不会再出现在账号列表中。
            </DialogDescription>
          </DialogHeader>
          <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-3 text-sm leading-6 text-red-700">
            账号权限和个人API配置将被清除；为满足审计要求，历史操作日志仍会保留。
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteUser(null)}>取消</Button>
            <Button
              className="bg-red-600 text-white hover:bg-red-700"
              disabled={loading}
              onClick={async () => {
                if (!deleteUser) return;
                setLoading(true);
                try {
                  await api(`/admin/users/${deleteUser.id}`, { method: 'DELETE' });
                  flash(`账号“${deleteUser.display_name}”已删除`);
                  setDeleteUser(null);
                  loadPermissions();
                } catch (reason) {
                  flash(reason instanceof ApiError ? reason.message : '账号删除失败');
                } finally {
                  setLoading(false);
                }
              }}
            >
              <Trash2 />
              {loading ? '删除中…' : '确认删除'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function PermissionTable({
  headers,
  rows,
  loading,
  flash,
  onEdit,
  onDelete,
}: {
  headers: string[];
  rows: any[][];
  loading: boolean;
  flash: (s: string) => void;
  onEdit?: (rowIndex: number) => void;
  onDelete?: (rowIndex: number) => void;
}) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const totalPages = Math.max(1, Math.ceil(rows.length / pageSize));
  const visibleRows = rows.slice((page - 1) * pageSize, page * pageSize);

  useEffect(() => {
    setPage((current) => Math.min(current, totalPages));
  }, [totalPages]);

  return (
    <Card className="border-0 bg-white ring-1 ring-slate-200/80">
      <CardContent>
        <div className="mb-4 flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
            <Input className="h-9 pl-9" placeholder="搜索名称、部门或权限" />
          </div>
          <NativeSelect className="w-36">
            <NativeSelectOption>全部部门</NativeSelectOption>
            <NativeSelectOption>数据管理部</NativeSelectOption>
            <NativeSelectOption>网络运营部</NativeSelectOption>
          </NativeSelect>
          <Button variant="outline">
            <Filter />
            筛选
          </Button>
        </div>
        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="data-table min-w-[760px]">
            <thead>
              <tr>
                {headers.map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visibleRows.map((r, i) => {
                const rowIndex = (page - 1) * pageSize + i;
                return (
                <tr key={`${r[0]}-${rowIndex}`}>
                  {r.map((v, j) => (
                    <td key={j}>
                      {j === 0 ? (
                        <div className="font-medium text-slate-800">{v}</div>
                      ) : j === r.length - 1 ? (
                        <div className="flex items-center gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => onEdit ? onEdit(rowIndex) : flash(`正在编辑：${r[0]}`)}
                          >
                            <Pencil />
                            编辑
                          </Button>
                          {onDelete && (
                            <Button
                              variant="ghost"
                              size="sm"
                              className="text-red-600 hover:bg-red-50 hover:text-red-700"
                              onClick={() => onDelete(rowIndex)}
                            >
                              <Trash2 />
                              删除
                            </Button>
                          )}
                        </div>
                      ) : v === '启用' || v === '已发布' || v === '允许' ? (
                        <StatusBadge status={v} />
                      ) : (
                        v
                      )}
                    </td>
                  ))}
                </tr>
              )})}
              {!loading && rows.length === 0 && <tr><td colSpan={headers.length} className="py-12 text-center text-slate-400">暂无配置</td></tr>}
            </tbody>
          </table>
        </div>
        <TablePagination
          page={page}
          pageSize={pageSize}
          total={rows.length}
          onPageChange={setPage}
          onPageSizeChange={(value) => {
            setPageSize(value);
            setPage(1);
          }}
        />
      </CardContent>
    </Card>
  );
}

type DataAccessEvent = {
  id: number;
  request_id: string;
  created_at: string;
  user_id: number | null;
  role: string | null;
  department_id: number | null;
  operation: string;
  object_id: string | null;
  status: number;
  phase: string;
  row_count: number | null;
  details: {
    month?: string;
    regions?: [string, string, string][];
    sheets?: Record<string, number>;
    object_counts?: Record<string, number>;
    flags?: string[];
    sent_bytes?: number;
  };
};

function DataAccessLog() {
  const [query, setQuery] = useState({ user: '', request: '' });
  const [user, setUser] = useState('');
  const [requestId, setRequestId] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState<{ rows: DataAccessEvent[]; total: number } | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (query.user) params.set('user_id', query.user);
    if (query.request) params.set('request_id', query.request);
    api<{ rows: DataAccessEvent[]; total: number }>(`/admin/data-access/events?${params}`, {
      signal: controller.signal, cache: 'no-store',
    }).then((result) => {
      if (!controller.signal.aborted) setData(result);
    }).catch((reason) => {
      if (!controller.signal.aborted) setError(reason instanceof ApiError ? reason.message : '访问审计读取失败');
    });
    return () => controller.abort();
  }, [query, page, pageSize, revision]);

  const phaseLabel: Record<string, string> = {
    response: '读取', rejected: '未交付', generated: '已生成',
    delivery_started: '开始传输', delivery_complete: '服务端传输结束',
    delivery_interrupted: '传输中断', delivery_denied: '交付前拒绝',
    approved: '临时额度获批', revoked: '临时额度撤销',
  };
  const filter = (nextUser: string, nextRequest: string) => {
    setData(null);
    setError('');
    setPage(1);
    setQuery({ user: nextUser.trim(), request: nextRequest.trim() });
  };

  return (
    <Card className="border-0 bg-white ring-1 ring-slate-200/80">
      <CardContent className="space-y-4">
        <form className="flex flex-wrap items-center gap-2" onSubmit={(event) => {
          event.preventDefault();
          filter(user, requestId);
        }}>
          <Input className="w-40" aria-label="账号编号" placeholder="账号编号" inputMode="numeric"
            pattern="[0-9]+" value={user} onChange={(event) => setUser(event.target.value)} />
          <Input className="w-72" aria-label="请求编号" placeholder="请求编号"
            pattern="[0-9a-f]{32}" value={requestId} onChange={(event) => setRequestId(event.target.value)} />
          <Button type="submit" variant="outline">查询</Button>
          <Button type="button" variant="ghost" onClick={() => { setError(''); setRevision((value) => value + 1); }}>刷新</Button>
        </form>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        <div className="overflow-x-auto">
          <table className="data-table min-w-[960px]">
            <thead><tr><th>时间</th><th>账号 / 部门</th><th>操作 / 请求编号</th><th>状态</th><th>行数</th><th>范围及用量</th></tr></thead>
            <tbody>
              {data?.rows.map((row) => {
                const regions = row.details.regions?.map((region) => region.filter(Boolean).join(' ')) ?? [];
                return (
                  <tr key={row.id}>
                    <td>{new Date(row.created_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' })}</td>
                    <td>{row.user_id ?? '—'} / {row.department_id ?? '—'}
                      <div className="text-xs text-slate-500">{row.role}</div></td>
                    <td>{row.operation}{row.object_id && ` #${row.object_id}`}
                      <button type="button" className="block font-mono text-xs text-primary underline" onClick={() => {
                        setRequestId(row.request_id);
                        filter(user, row.request_id);
                      }}>{row.request_id}</button></td>
                    <td>{phaseLabel[row.phase] ?? row.phase} · {row.status}</td>
                    <td>{row.row_count ?? '—'}</td>
                    <td className="min-w-48">
                      {row.details.month && <div>{row.details.month}</div>}
                      {regions.length > 0 && <details>
                        <summary className="cursor-pointer">{regions.length} 个地域月份组合</summary>
                        <div className="max-h-40 overflow-y-auto text-xs">{regions.join('、')}</div>
                      </details>}
                      {Object.entries(row.details.sheets ?? {}).map(([name, count]) => (
                        <div key={name} className="text-xs">{name} {count} 行</div>
                      ))}
                      {row.details.sent_bytes != null && <div>{row.details.sent_bytes.toLocaleString('zh-CN')} 字节</div>}
                      {!!row.details.flags?.length && <div className="text-xs text-amber-700">{row.details.flags.join('、')}</div>}
                    </td>
                  </tr>
                );
              })}
              {!data?.rows.length && <tr><td colSpan={6} className="text-center text-slate-500">
                {data ? '暂无匹配记录' : error ? '读取失败' : '正在读取'}
              </td></tr>}
            </tbody>
          </table>
        </div>
        <TablePagination page={page} pageSize={pageSize} total={data?.total ?? 0}
          onPageChange={setPage} onPageSizeChange={(next) => { setPageSize(next); setPage(1); }} />
      </CardContent>
    </Card>
  );
}

function SystemScreen({ flash }: { flash: (message: string) => void }) {
  const [tab, setTab] = useState('logs');
  const [logs, setLogs] = useState<Array<Record<string, unknown>>>([]);
  const [recycle, setRecycle] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [logPage, setLogPage] = useState(1);
  const [logPageSize, setLogPageSize] = useState(10);
  const [recyclePage, setRecyclePage] = useState(1);
  const [recyclePageSize, setRecyclePageSize] = useState(10);

  const load = () => {
    setLoading(true);
    Promise.all([
      api<{ rows: Array<Record<string, unknown>> }>('/admin/audit-logs?page_size=100'),
      api<Array<Record<string, unknown>>>('/admin/recycle-bin'),
    ])
      .then(([auditResult, recycleResult]) => {
        setLogs(auditResult.rows);
        setRecycle(recycleResult);
      })
      .catch((reason) =>
        flash(reason instanceof ApiError ? reason.message : '系统记录读取失败'),
      )
      .finally(() => setLoading(false));
  };

  useEffect(load, []);

  const visibleLogs = logs.slice((logPage - 1) * logPageSize, logPage * logPageSize);
  const visibleRecycle = recycle.slice(
    (recyclePage - 1) * recyclePageSize,
    recyclePage * recyclePageSize,
  );

  useEffect(() => {
    setLogPage((current) => Math.min(current, Math.max(1, Math.ceil(logs.length / logPageSize))));
  }, [logs.length, logPageSize]);

  useEffect(() => {
    setRecyclePage((current) => Math.min(current, Math.max(1, Math.ceil(recycle.length / recyclePageSize))));
  }, [recycle.length, recyclePageSize]);

  const restore = async (id: number) => {
    try {
      await api(`/admin/recycle-bin/${id}/restore`, { method: 'POST' });
      flash('对象已从回收站恢复');
      load();
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '恢复失败');
    }
  };

  return (
    <>
      <PageHeader
        title="系统管理"
        description="查看操作和数据访问记录，管理30天回收站"
        actions={<Button variant="outline" onClick={load} disabled={loading}><RefreshCw />刷新</Button>}
      />
      <Tabs value={tab} onValueChange={(value) => setTab(value as string)}>
        <TabsList variant="line" className="mb-5">
          <TabsTrigger value="logs"><ListFilter />操作日志</TabsTrigger>
          <TabsTrigger value="data-access"><ShieldAlert />数据访问审计</TabsTrigger>
          <TabsTrigger value="recycle"><Trash2 />回收站</TabsTrigger>
        </TabsList>
        <TabsContent value="data-access"><DataAccessLog /></TabsContent>
        <TabsContent value="logs">
          <Card className="border-0 bg-white ring-1 ring-slate-200/80">
            <CardContent className="px-0">
              <div className="overflow-x-auto">
                <table className="data-table min-w-[900px]">
                  <thead><tr><th>时间</th><th>操作人</th><th>部门</th><th>动作</th><th>对象</th><th>结果</th><th>摘要</th></tr></thead>
                  <tbody>
                    {visibleLogs.map((row) => <tr key={String(row.id)}><td>{new Date(String(row.created_at)).toLocaleString('zh-CN')}</td><td>{String(row.display_name ?? '系统')}</td><td>{String(row.department_name ?? '--')}</td><td className="font-mono text-xs">{String(row.action)}</td><td>{String(row.object_type)} #{String(row.object_id ?? '--')}</td><td><StatusBadge status={row.result === 'success' ? '成功' : '失败'} /></td><td>{String(row.summary ?? '--')}</td></tr>)}
                    {!loading && !logs.length && <tr><td colSpan={7} className="py-12 text-center text-slate-400">暂无操作日志</td></tr>}
                  </tbody>
                </table>
              </div>
              <div className="px-4 pb-4">
                <TablePagination
                  page={logPage}
                  pageSize={logPageSize}
                  total={logs.length}
                  onPageChange={setLogPage}
                  onPageSizeChange={(value) => {
                    setLogPageSize(value);
                    setLogPage(1);
                  }}
                />
              </div>
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="recycle">
          <Card className="border-0 bg-white ring-1 ring-slate-200/80">
            <CardContent className="px-0">
              <div className="overflow-x-auto">
                <table className="data-table min-w-[760px]">
                  <thead><tr><th>名称</th><th>类型</th><th>删除人</th><th>删除时间</th><th>自动清理时间</th><th>操作</th></tr></thead>
                  <tbody>
                    {visibleRecycle.map((row) => <tr key={String(row.id)}><td className="font-medium text-slate-800">{String(row.object_name)}</td><td>{row.object_type === 'report' ? '统计报表' : '数据表'}</td><td>{String(row.deleted_by_name ?? '--')}</td><td>{new Date(String(row.deleted_at)).toLocaleString('zh-CN')}</td><td>{new Date(String(row.expires_at)).toLocaleString('zh-CN')}</td><td><Button variant="outline" size="sm" onClick={() => restore(Number(row.id))}>恢复</Button></td></tr>)}
                    {!loading && !recycle.length && <tr><td colSpan={6} className="py-12 text-center text-slate-400">回收站为空</td></tr>}
                  </tbody>
                </table>
              </div>
              <div className="px-4 pb-4">
                <TablePagination
                  page={recyclePage}
                  pageSize={recyclePageSize}
                  total={recycle.length}
                  onPageChange={setRecyclePage}
                  onPageSizeChange={(value) => {
                    setRecyclePageSize(value);
                    setRecyclePage(1);
                  }}
                />
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </>
  );
}

function StatusBadge({ status }: { status: string }) {
  const style = ['已发布', '启用', '及时', '允许', '成功'].includes(status)
    ? 'bg-emerald-50 text-emerald-700 hover:bg-emerald-50'
    : ['超时', '禁止'].includes(status)
      ? 'bg-red-50 text-red-700 hover:bg-red-50'
      : ['处理中', '草稿'].includes(status)
        ? 'bg-amber-50 text-amber-700 hover:bg-amber-50'
        : 'bg-slate-100 text-slate-600 hover:bg-slate-100';
  return <Badge className={style}>{status}</Badge>;
}

function TablePagination({
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
}) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const start = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const end = Math.min(page * pageSize, total);

  return (
    <div className="mt-4 flex flex-col gap-3 text-sm text-slate-500 sm:flex-row sm:items-center sm:justify-between">
      <span>显示第 {start}–{end} 条，共 {total.toLocaleString('zh-CN')} 条</span>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs">每页</span>
        <NativeSelect
          aria-label="每页显示条数"
          className="h-9 w-24 bg-white"
          value={String(pageSize)}
          onChange={(event) => onPageSizeChange(Number(event.target.value))}
        >
          {[10, 20, 50, 100].map((size) => (
            <NativeSelectOption key={size} value={String(size)}>{size}条</NativeSelectOption>
          ))}
        </NativeSelect>
        <Button
          variant="outline"
          size="sm"
          disabled={page <= 1}
          onClick={() => onPageChange(Math.max(1, page - 1))}
        >
          <ChevronLeft />
          上一页
        </Button>
        <span className="min-w-16 text-center text-xs font-medium text-slate-700">{page} / {totalPages}</span>
        <Button
          variant="outline"
          size="sm"
          disabled={page >= totalPages}
          onClick={() => onPageChange(Math.min(totalPages, page + 1))}
        >
          下一页
          <ChevronRight />
        </Button>
      </div>
    </div>
  );
}

function FormRow({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs font-medium text-slate-600">
        {label}
      </span>
      {children}
    </label>
  );
}
function PreviewLine({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between border-b border-slate-100 pb-2">
      <span className="text-slate-500">{label}</span>
      <strong className="font-medium">{value}</strong>
    </div>
  );
}
function FieldPill({
  label,
  type,
  metric,
}: {
  label: string;
  type: string;
  metric?: boolean;
}) {
  return (
    <button
      className={`flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-xs hover:bg-slate-50 ${metric ? 'text-blue-700' : 'text-slate-600'}`}
    >
      <GripVertical className="size-3 text-slate-300" />
      <span
        className={`grid size-5 place-items-center rounded text-[9px] ${metric ? 'bg-blue-50 text-blue-600' : 'bg-slate-100 text-slate-500'}`}
      >
        {type}
      </span>
      <span className="truncate">{label}</span>
    </button>
  );
}
function DropField({ label, value }: { label: string; value: string }) {
  return (
    <FormRow label={label}>
      <div className="flex items-center justify-between rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-700">
        <span>{value}</span>
        <X className="size-3" />
      </div>
    </FormRow>
  );
}

function MiniMetric() {
  return (
    <div>
      <div className="text-xs text-slate-500">线下工单及时率</div>
      <div className="mt-3 text-3xl font-semibold text-slate-950">94.83%</div>
      <div className="mt-2 text-[10px] text-emerald-600">较上月 +1.42%</div>
    </div>
  );
}
function MiniChart() {
  return (
    <div>
      <div className="mb-2 text-xs font-medium">线下工单趋势</div>
      <ChartContainer config={chartConfig} className="h-28 w-full aspect-auto">
        <AreaChart data={trendData}>
          <Area
            dataKey="timely"
            type="monotone"
            stroke="#2475e9"
            fill="#eaf2ff"
            strokeWidth={2}
          />
        </AreaChart>
      </ChartContainer>
    </div>
  );
}
function MiniTable() {
  return (
    <div>
      <div className="mb-3 text-xs font-medium">分地市统计</div>
      <div className="grid grid-cols-4 border-b border-slate-100 pb-2 text-[10px] text-slate-400">
        <span>地市</span>
        <span className="text-right">总数</span>
        <span className="text-right">超时</span>
        <span className="text-right">及时率</span>
      </div>
      {cityData.slice(0, 3).map((r) => (
        <div key={r.city} className="grid grid-cols-4 py-2 text-[10px]">
          <span>{r.city}</span>
          <span className="text-right">{r.total}</span>
          <span className="text-right text-amber-600">{r.overdue}</span>
          <span className="text-right text-primary">{r.rate}</span>
        </div>
      ))}
    </div>
  );
}

function KpiCard({
  label,
  value,
  trend,
  icon: Icon,
  negative,
}: {
  label: string;
  value: string;
  trend: string;
  icon: LucideIcon;
  negative?: boolean;
}) {
  return (
    <Card className="border-0 bg-white ring-1 ring-slate-200/80">
      <CardContent>
        <div className="flex items-center justify-between">
          <div className="text-xs text-slate-500">{label}</div>
          <span className="grid size-8 place-items-center rounded-lg bg-blue-50 text-primary">
            <Icon className="size-4" />
          </span>
        </div>
        <div className="mt-2 text-2xl font-semibold tracking-tight">
          {value}
        </div>
        <div
          className={`mt-2 text-[11px] ${negative ? 'text-emerald-600' : 'text-blue-600'}`}
        >
          {trend}
        </div>
      </CardContent>
    </Card>
  );
}

function DrilldownDialog({
  open,
  setOpen,
  flash,
  city,
}: {
  open: boolean;
  setOpen: (v: boolean) => void;
  flash: (s: string) => void;
  city: string;
}) {
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  useEffect(() => {
    if (!open || !city) return;
    setLoading(true);
    setPage(1);
    const filters = encodeURIComponent(
      JSON.stringify({ 地市: city, 是否超时: '是' }),
    );
    api<{ rows: Array<Record<string, unknown>> }>(
      `/datasets/1/rows?page=1&page_size=100&filters=${filters}`,
    )
      .then((data) => setRows(data.rows))
      .catch((reason) =>
        flash(reason instanceof ApiError ? reason.message : '下钻明细读取失败'),
      )
      .finally(() => setLoading(false));
  }, [open, city]);

  const visibleRows = rows.slice((page - 1) * pageSize, page * pageSize);

  const exportDrilldown = async () => {
    const filters = encodeURIComponent(
      JSON.stringify({ 地市: city, 是否超时: '是' }),
    );
    try {
      await download(
        `/datasets/1/export?filters=${filters}`,
        `${city}超时工单明细.xlsx`,
      );
      flash('下钻明细 Excel 已导出');
    } catch (reason) {
      flash(reason instanceof ApiError ? reason.message : '明细导出失败');
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-[900px]">
        <DialogHeader>
          <DialogTitle>超时工单明细 · {city}</DialogTitle>
          <DialogDescription>
            筛选条件：2026年9月 · 超时工单 · 当前权限范围
          </DialogDescription>
        </DialogHeader>
        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="data-table min-w-[760px]">
            <thead>
              <tr>
                <th>工单流水号</th>
                <th>区县</th>
                <th>建单时间</th>
                <th>完成时限</th>
                <th>有效完成时间</th>
              </tr>
            </thead>
            <tbody>
              {visibleRows.map((row) => (
                  <tr key={String(row._row_id)}>
                    <td className="font-mono text-xs text-primary">{String(row['工单流水号'] ?? '--')}</td>
                    <td>{String(row['区县'] ?? '--')}</td>
                    <td>{String(row['建单时间'] ?? '--')}</td>
                    <td>{String(row['完成时限'] ?? '--')}</td>
                    <td>{String(row['归档时间'] ?? '当前系统时间')}</td>
                  </tr>
                ))}
              {!loading && rows.length === 0 && <tr><td colSpan={5} className="py-10 text-center text-slate-400">没有符合条件的明细</td></tr>}
            </tbody>
          </table>
        </div>
        <TablePagination
          page={page}
          pageSize={pageSize}
          total={rows.length}
          onPageChange={setPage}
          onPageSizeChange={(value) => {
            setPageSize(value);
            setPage(1);
          }}
        />
        <DialogFooter>
          <Button variant="outline" onClick={exportDrilldown}>
            <Download />
            导出当前明细
          </Button>
          <Button className="bg-primary" onClick={() => setOpen(false)}>
            完成
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
