import { useEffect, useState } from 'react'
import { aiApi } from '../api/ai'
import { api } from '../api/client'
import type {
  AiCustomModel,
  AiCustomModelPreset,
  AiCustomModelsResponse,
  AiModelsResponse,
  AiThinkingLevel,
  AiUsageResponse,
  AppConfig,
  BackupItem,
} from '../api/types'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/auth'
import type { AdminUserItem, AuthStatus } from '../api/auth'
import { Card, cx, ErrorBar, Icon, ICONS, Loader, SectionTitle } from '../components/ui'

const PURPOSE_LABEL: Record<string, string> = {
  solve: '智能解题',
  followup: '连续追问',
  mistake: '错题分析',
  ocr: '图片识题',
  chat: '其他对话',
  vocab: '单词助手',
}

const THINKING_OPTIONS: { value: AiThinkingLevel; label: string }[] = [
  { value: 'off', label: '关闭思考（最快）' },
  { value: 'fast', label: '快速' },
  { value: 'standard', label: '标准' },
  { value: 'deep', label: '深度（最慢）' },
]

interface Health {
  status: string
  db: string
  version: string
  gcc: boolean
  frontend_built: boolean
  ai_configured: boolean
}

export default function Settings() {
  const [config, setConfig] = useState<AppConfig | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')

  const [exam, setExam] = useState({ date: '', name: '', total_score: 500 })
  const [goal, setGoal] = useState({
    daily_minutes_weekday: 180,
    daily_minutes_weekend: 300,
    target_school: '',
  })
  const [multipleMode, setMultipleMode] = useState('strict')

  const navigate = useNavigate()
  const [auth, setAuth] = useState<AuthStatus | null>(null)
  const [pwdCur, setPwdCur] = useState('')
  const [pwdNew, setPwdNew] = useState('')
  const [pwdNew2, setPwdNew2] = useState('')
  const [pwdMsg, setPwdMsg] = useState('')
  const [pwdBusy, setPwdBusy] = useState(false)
  const [lan, setLan] = useState<{ lan_ip: string; url: string; reachable: boolean } | null>(null)
  // 导入 / 删除自定义模型后，AI 配置卡片需要重新拉一次模型清单
  const [importTick, setImportTick] = useState(0)

  useEffect(() => {
    api
      .get<AppConfig>('/config')
      .then((c) => {
        setConfig(c)
        setExam({
          date: c.exam.date || '',
          name: c.exam.name || '',
          total_score: Number(c.exam.total_score || 500),
        })
        setGoal({
          daily_minutes_weekday: Number(c.goal.daily_minutes_weekday || 180),
          daily_minutes_weekend: Number(c.goal.daily_minutes_weekend || 300),
          target_school: c.goal.target_school || '',
        })
        setMultipleMode(c.grading.multiple_mode || 'strict')
      })
      .catch((e: Error) => setError(e.message))
    api.get<Health>('/health').then(setHealth).catch(() => undefined)
    api.get<AuthStatus>('/auth/status').then(setAuth).catch(() => undefined)
    api
      .get<{ lan_ip: string; url: string; reachable: boolean }>('/system/lan')
      .then(setLan)
      .catch(() => undefined)
  }, [])

  const savePassword = async () => {
    if (pwdNew.length < 8) {
      setPwdMsg('新密码至少 8 位')
      return
    }
    if (pwdNew !== pwdNew2) {
      setPwdMsg('两次新密码不一致')
      return
    }
    setPwdBusy(true)
    setPwdMsg('')
    try {
      await authApi.changePassword(pwdCur, pwdNew)
      setPwdCur('')
      setPwdNew('')
      setPwdNew2('')
      setPwdMsg('密码已修改，其他设备请用新密码登录')
    } catch (e) {
      setPwdMsg((e as Error).message)
    } finally {
      setPwdBusy(false)
    }
  }

  const save = async () => {
    setSaved('')
    try {
      const c = await api.put<AppConfig>('/config', {
        exam,
        goal,
        grading: { multiple_mode: multipleMode },
      })
      setConfig(c)
      setSaved('已保存')
      setTimeout(() => setSaved(''), 2500)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  if (!config) return error ? <ErrorBar message={error} /> : <Loader />

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle title="设置" desc="考试信息与目标。AI 密钥只走服务端环境变量，网页里改不了。" />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="space-y-3">
          <SectionTitle title="考试信息" desc="日期改了，全站倒计时和计划都会跟着变" />
          <div>
            <label className="label">考试日期</label>
            <input
              type="date"
              className="input"
              value={exam.date}
              onChange={(e) => setExam({ ...exam, date: e.target.value })}
            />
            <p className="mt-1 text-[11px] text-sub">
              2027 年广东普通专升本统一考试为 2027 年 3 月 27 日至 28 日（粤招办普〔2026〕48 号）
            </p>
          </div>
          <div>
            <label className="label">考试名称</label>
            <input
              className="input"
              value={exam.name}
              onChange={(e) => setExam({ ...exam, name: e.target.value })}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="label">总分</label>
              <input
                type="number"
                className="input"
                value={exam.total_score}
                onChange={(e) => setExam({ ...exam, total_score: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="label">目标院校（记录用）</label>
              <input
                className="input"
                placeholder="如 韩山师范学院"
                value={goal.target_school}
                onChange={(e) => setGoal({ ...goal, target_school: e.target.value })}
              />
            </div>
          </div>
        </Card>

        <Card className="space-y-3">
          <SectionTitle title="每日目标与判分" desc="计划按这几个数分配时间" />
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="label">工作日（分钟）</label>
              <input
                type="number"
                className="input"
                value={goal.daily_minutes_weekday}
                onChange={(e) =>
                  setGoal({ ...goal, daily_minutes_weekday: Number(e.target.value) })
                }
              />
            </div>
            <div>
              <label className="label">周末（分钟）</label>
              <input
                type="number"
                className="input"
                value={goal.daily_minutes_weekend}
                onChange={(e) =>
                  setGoal({ ...goal, daily_minutes_weekend: Number(e.target.value) })
                }
              />
            </div>
          </div>
          <div>
            <label className="label">多选题判分</label>
            <select
              className="input"
              value={multipleMode}
              onChange={(e) => setMultipleMode(e.target.value)}
            >
              <option value="strict">全对才得分（推荐，接近真实考试）</option>
              <option value="partial">漏选得一半，错选不得分</option>
            </select>
          </div>
          <div className="flex items-center gap-3 pt-1">
            <button className="btn btn-primary" onClick={save}>
              保存设置
            </button>
            {saved && <span className="text-[12px] text-ok">{saved}</span>}
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="space-y-3">
          <SectionTitle
            title="AI 配置"
            desc="选择默认/备用/视觉模型与每日额度。密钥不落前端：.env 里的走环境变量，自己导入的走加密落库。"
          />
          <AiSettingsBody
            refreshKey={importTick}
            onModelsChanged={() => setImportTick((t) => t + 1)}
          />
        </Card>

        <Card className="space-y-3">
          <SectionTitle
            title="导入自己的 API"
            desc="填地址 + 密钥 + 模型名即可用。支持 DeepSeek、通义千问、Kimi、智谱、Claude、Ollama 等。"
          />
          <ImportApiCard onChanged={() => setImportTick((t) => t + 1)} />
        </Card>

        <Card className="space-y-3">
          <SectionTitle title="系统状态" />
          <div className="space-y-1.5 text-[12.5px]">
            <p className="flex items-center justify-between border-b border-line pb-1.5">
              <span className="text-sub">服务</span>
              <span className={health?.status === 'ok' ? 'text-ok' : 'text-danger'}>
                {health?.status || '未知'} · v{health?.version}
              </span>
            </p>
            <p className="flex items-center justify-between border-b border-line pb-1.5">
              <span className="text-sub">数据库</span>
              <span>{health?.db === 'ok' ? '正常' : '异常'}</span>
            </p>
            <p className="flex items-center justify-between border-b border-line pb-1.5">
              <span className="text-sub">C 编译器（编程题）</span>
              <span className={health?.gcc ? 'text-ok' : 'text-warn'}>
                {health?.gcc ? (
                  <span className="inline-flex items-center gap-1">
                    <Icon d={ICONS.check} className="h-3.5 w-3.5" /> 可用
                  </span>
                ) : (
                  '未检测到 gcc'
                )}
              </span>
            </p>
            <p className="flex items-center justify-between">
              <span className="text-sub">前端构建产物</span>
              <span>{health?.frontend_built ? '已构建' : '未构建（开发模式）'}</span>
            </p>
          </div>
          <div className="rounded-lg bg-raise p-3 text-[11.5px] text-sub">
            同一 WiFi：手机浏览器打开
            <span className="mx-1 font-mono text-ink">http://电脑IP:8000</span>
            即可。手机用流量见右侧说明。
          </div>
        </Card>
      </div>

      {auth?.user?.role === 'admin' && <BackupCard />}
      {auth?.user?.role === 'admin' && <UserManageCard currentUserId={auth.user.id} />}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="space-y-3">
          <SectionTitle
            title="账号与安全"
            desc="每个账号的日期、任务、题库和单词各自独立，互不影响"
          />
          <p className="flex items-center justify-between border-b border-line pb-1.5 text-[12.5px]">
            <span className="text-sub">当前账号</span>
            <span className="font-medium text-ink">
              {auth?.user?.nickname || auth?.user?.username || '—'}
              {auth?.user?.role === 'admin' && (
                <span className="ml-1.5 rounded bg-brand/10 px-1.5 py-0.5 text-[10px] text-brand">
                  管理员
                </span>
              )}
            </span>
          </p>

          <div>
            <label className="label">当前密码</label>
            <input
              className="input"
              type="password"
              autoComplete="current-password"
              value={pwdCur}
              onChange={(e) => setPwdCur(e.target.value)}
              placeholder="修改密码需要验证"
            />
          </div>
          <div>
            <label className="label">新密码（至少 8 位）</label>
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={pwdNew}
              onChange={(e) => setPwdNew(e.target.value)}
            />
          </div>
          <div>
            <label className="label">确认新密码</label>
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={pwdNew2}
              onChange={(e) => setPwdNew2(e.target.value)}
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              className="btn btn-primary"
              onClick={savePassword}
              disabled={pwdBusy || !pwdCur || !pwdNew || pwdNew !== pwdNew2}
            >
              {pwdBusy ? '保存中…' : '修改密码'}
            </button>
            {auth?.user?.role === 'admin' && (
              <button className="btn" onClick={() => navigate('/admin')}>
                管理后台
              </button>
            )}
            {pwdMsg && <span className="text-[12px] text-sub">{pwdMsg}</span>}
          </div>

          <p className="text-[11px] leading-relaxed text-sub">
            密码只保存加盐哈希，库里看不到明文。改密后其他设备需用新密码重新登录。
            管理员在管理后台统一维护题库、知识点和词书，所有账号都能使用。
          </p>
        </Card>

        <Card className="space-y-3">
          <SectionTitle title="手机怎么打开" desc="手机用流量也分两种情况，别急着装隧道" />

          {lan?.reachable ? (
            <div className="flex items-center gap-4 rounded-lg bg-raise p-3">
              <img
                src={`/api/system/qr?text=${encodeURIComponent(lan.url)}`}
                alt="扫码打开"
                className="h-[100px] w-[100px] shrink-0 rounded-md bg-white p-1"
              />
              <div className="min-w-0 text-[12px]">
                <p className="font-mono text-[12.5px] text-ink">{lan.url}</p>
                <p className="mt-1 leading-relaxed text-sub">
                  手机扫码直接打开，不用手敲 IP。
                  <br />
                  这个地址只在<b className="text-ink">同一局域网</b>下有效。
                </p>
              </div>
            </div>
          ) : (
            <p className="rounded-lg bg-raise p-3 text-[12px] text-sub">
              没检测到局域网网卡，请确认已连上 WiFi。
            </p>
          )}

          <div className="space-y-2 text-[12.5px]">
            <p className="text-sub">
              <span className="mr-1.5 font-medium text-ink">情况 1｜电脑就在身边</span>
              打开手机热点，让电脑连这个热点，扫码即可。
              <b className="text-ink">热点下的手机和电脑是局域网互通，不走流量、不花钱、不用隧道。</b>
            </p>
            <p className="text-sub">
              <span className="mr-1.5 font-medium text-ink">情况 2｜人在外面，电脑在家开着</span>
              才需要把服务接出去：双击
              <span className="mx-1 font-mono text-ink">share.bat</span>
              拿一个临时公网地址（每次变、关窗即断）；或两端装 Tailscale，地址固定更省心。
            </p>
          </div>

          <p className="rounded-lg bg-raise p-2.5 text-[11.5px] leading-relaxed text-sub">
            手机用流量访问时，每个设备都需要用自己的账号登录。详见{' '}
            <span className="font-mono text-ink">docs/03-外网访问与安全.md</span>。
          </p>
        </Card>
      </div>
    </div>
  )
}

function fmtTs(v: string | null): string {
  if (!v) return '—'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-CN', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function UserManageCard({ currentUserId }: { currentUserId: number }) {
  const [users, setUsers] = useState<AdminUserItem[]>([])
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [newPwd, setNewPwd] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)

  const load = () => {
    authApi
      .listUsers()
      .then((r) => setUsers(r.users))
      .catch((e: Error) => setError(e.message))
  }

  useEffect(load, [])

  const submitReset = async (u: AdminUserItem) => {
    if (newPwd.length < 8) {
      setMsg('新密码至少 8 位')
      return
    }
    setBusyId(u.id)
    setMsg('')
    try {
      await authApi.resetUserPassword(u.id, newPwd)
      setMsg(`已重置 ${u.username} 的密码，对方需要用新密码重新登录`)
      setEditing(null)
      setNewPwd('')
    } catch (e) {
      setMsg((e as Error).message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <Card className="space-y-3">
      <SectionTitle
        title="用户管理"
        desc="查看已注册账号并重置密码；密码只存加盐哈希，管理员也无法查看原密码"
      />
      <ErrorBar message={error} />
      {msg && <p className="text-[12px] text-sub">{msg}</p>}
      {users.length === 0 ? (
        <p className="text-[12px] text-sub">还没有注册账号。</p>
      ) : (
        <ul className="space-y-2">
          {users.map((u) => (
            <li key={u.id} className="border-b border-line pb-2 text-[12px] last:border-0 last:pb-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{u.username}</span>
                {u.nickname && u.nickname !== u.username && (
                  <span className="text-sub">{u.nickname}</span>
                )}
                <span className="chip">{u.role === 'admin' ? '管理员' : '普通账号'}</span>
                {!u.is_active && <span className="chip">已停用</span>}
                <span className="flex-1" />
                {u.id !== currentUserId && editing !== u.id && (
                  <button
                    className="btn text-[11px]"
                    onClick={() => {
                      setEditing(u.id)
                      setNewPwd('')
                      setMsg('')
                    }}
                  >
                    重置密码
                  </button>
                )}
                {u.id === currentUserId && <span className="text-[11px] text-sub">当前账号</span>}
              </div>
              <p className="mt-1 text-[11px] text-sub">
                注册 {fmtTs(u.created_at)} · 最近登录 {fmtTs(u.last_login_at)}
              </p>
              {editing === u.id && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <input
                    className="input max-w-[220px] flex-1"
                    type="text"
                    autoComplete="off"
                    placeholder="输入新密码（至少 8 位）"
                    value={newPwd}
                    onChange={(e) => setNewPwd(e.target.value)}
                  />
                  <button
                    className="btn btn-primary text-[11px]"
                    disabled={busyId === u.id}
                    onClick={() => submitReset(u)}
                  >
                    {busyId === u.id ? '重置中…' : '确认重置'}
                  </button>
                  <button
                    className="btn text-[11px]"
                    onClick={() => {
                      setEditing(null)
                      setNewPwd('')
                    }}
                  >
                    取消
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="rounded-lg bg-raise p-2.5 text-[11.5px] leading-relaxed text-sub">
        管理员只能查看账号、昵称、角色、注册与最近登录时间，看不到密码明文，也不能代登录。重置密码后，对方在所有设备上的旧登录会自动失效，需用新密码重新登录。
      </p>
    </Card>
  )
}

function BackupCard() {
  const [items, setItems] = useState<BackupItem[]>([])
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => {
    api
      .get<{ items: BackupItem[] }>('/system/backups')
      .then((r) => setItems(r.items))
      .catch(() => undefined)
  }

  useEffect(load, [])

  const make = async () => {
    setBusy(true)
    setMsg('')
    try {
      const r = await api.post<{ ok: boolean; message: string }>('/system/backup')
      setMsg(r.message)
      load()
    } catch (e) {
      setMsg((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const kb = (n: number) => (n >= 1024 * 1024 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.round(n / 1024)} KB`)

  return (
    <Card className="space-y-3">
      <SectionTitle
        title="数据备份"
        desc="每天自动备份一份，保留最近 7 份；手动备份保留 20 份。备份在 backend/data/backups/"
        right={
          <button className="btn" onClick={make} disabled={busy}>
            {busy ? '备份中…' : '立即备份'}
          </button>
        }
      />
      {msg && <p className="text-[12px] text-sub">{msg}</p>}
      {items.length === 0 ? (
        <p className="text-[12px] text-sub">还没有备份。首次备份会在下次启动服务时自动生成。</p>
      ) : (
        <ul className="space-y-1.5">
          {items.slice(0, 6).map((b) => (
            <li
              key={b.name}
              className="flex items-center gap-2 border-b border-line pb-1.5 text-[12px] last:border-0 last:pb-0"
            >
              <span className="chip">{b.kind === 'manual' ? '手动' : '自动'}</span>
              <span className="min-w-0 flex-1 truncate font-mono text-[11.5px]">{b.name}</span>
              <span className="shrink-0 text-sub">{kb(b.size)}</span>
              <span className="hidden shrink-0 text-sub sm:inline">
                {b.created_at.replace('T', ' ').slice(5, 16)}
              </span>
              <a className="shrink-0 text-brand" href={`/api/system/backups/${b.name}`} download>
                下载
              </a>
            </li>
          ))}
        </ul>
      )}
      <p className="rounded-lg bg-raise p-2.5 text-[11.5px] leading-relaxed text-sub">
        恢复方式：停掉服务，把选中的备份文件改名成 <span className="font-mono text-ink">app.db</span>{' '}
        覆盖 <span className="font-mono text-ink">backend/data/app.db</span>，同时删掉{' '}
        <span className="font-mono text-ink">app.db-wal</span> 和{' '}
        <span className="font-mono text-ink">app.db-shm</span>，再启动。数据只有这一份，别在服务运行时覆盖。
      </p>
    </Card>
  )
}

function AiSettingsBody({
  onModelsChanged,
  refreshKey = 0,
}: {
  onModelsChanged?: () => void
  refreshKey?: number
}) {
  const [info, setInfo] = useState<AiModelsResponse | null>(null)
  const [usage, setUsage] = useState<AiUsageResponse | null>(null)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [saving, setSaving] = useState(false)
  const [probing, setProbing] = useState(false)
  const [probeMsg, setProbeMsg] = useState('')
  const [draft, setDraft] = useState({
    default_model: '',
    vision_model: '',
    fallback_models: [] as string[],
    daily_token_limit: '0',
    daily_cost_limit: '0',
    thinking_level: 'standard' as AiThinkingLevel,
    model_thinking_levels: {} as Record<string, AiThinkingLevel>,
  })

  const apply = (r: AiModelsResponse) => {
    setInfo(r)
    setDraft({
      default_model: r.default_model || '',
      vision_model: r.vision_model || '',
      fallback_models: r.fallback_models || [],
      daily_token_limit: String(r.limits.daily_token_limit ?? 0),
      daily_cost_limit: String(r.limits.daily_cost_limit ?? 0),
      thinking_level: r.thinking_level || 'standard',
      model_thinking_levels: r.model_thinking_levels || {},
    })
  }

  const refresh = () => {
    aiApi
      .models()
      .then(apply)
      .catch((e: Error) => setError(e.message))
    aiApi
      .usage(7)
      .then(setUsage)
      .catch(() => undefined)
  }

  useEffect(refresh, [])

  // 自定义模型有增删时，父组件会让 refreshKey 变化，这里重新拉清单
  useEffect(refresh, [refreshKey])

  const save = async (reset = false) => {
    setSaving(true)
    setMsg('')
    setError('')
    try {
      const r = reset
        ? await aiApi.updateSettings({
            default_model: null,
            vision_model: null,
            fallback_models: null,
            daily_token_limit: null,
            daily_cost_limit: null,
            thinking_level: null,
            model_thinking_levels: null,
          })
        : await aiApi.updateSettings({
            default_model: draft.default_model || null,
            vision_model: draft.vision_model || null,
            fallback_models: draft.fallback_models,
            daily_token_limit: Math.max(0, Math.round(Number(draft.daily_token_limit) || 0)),
            daily_cost_limit: Math.max(0, Number(draft.daily_cost_limit) || 0),
            thinking_level: draft.thinking_level,
            model_thinking_levels: draft.model_thinking_levels,
          })
      apply(r)
      setMsg(reset ? '已恢复为 .env 中的默认配置' : '已保存，立即生效')
      aiApi
        .usage(7)
        .then(setUsage)
        .catch(() => undefined)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const probe = async () => {
    setProbing(true)
    setProbeMsg('')
    try {
      const res = await api.post<{ ok: boolean; model: string; latency_ms: number; message: string }>(
        '/config/ai/probe',
      )
      setProbeMsg(
        res.ok ? `连接正常：${res.model}，${res.latency_ms}ms` : `连接失败：${res.message}`,
      )
    } catch (e) {
      setProbeMsg((e as Error).message)
    } finally {
      setProbing(false)
    }
  }

  if (!info) return error ? <ErrorBar message={error} /> : <p className="text-[12px] text-sub">正在读取模型配置…</p>

  const over = info.runtime_overrides
  const hasOverride =
    !!over.default_model ||
    (over.fallback_models && over.fallback_models.length > 0) ||
    !!over.vision_model ||
    over.daily_token_limit !== null ||
    over.daily_cost_limit !== null ||
    !!over.thinking_level ||
    (!!over.model_thinking_levels && Object.keys(over.model_thinking_levels).length > 0)
  const visionChoices = info.models.filter((m) => m.vision && m.configured)

  return (
    <>
      <ErrorBar message={error} />
      {msg && <p className="text-[12px] text-ok">{msg}</p>}

      {!info.configured && (
        <div className="space-y-1.5 rounded-lg bg-raise p-3 text-[11.5px] leading-relaxed text-sub">
          <p className="font-medium text-ink">还没有可用的模型</p>
          <p>
            在 <span className="font-mono text-ink">backend/.env</span> 里配置（改完重启服务）：
          </p>
          <pre className="overflow-x-auto rounded bg-app p-2 font-mono text-[10.5px] leading-relaxed text-ink">{`AI_MODELS=[{"id":"deepseek","label":"DeepSeek","provider":"openai_compatible","base_url":"https://api.deepseek.com/v1","model":"deepseek-chat","api_key_env":"DEEPSEEK_API_KEY","price_in":0.001,"price_out":0.002},{"id":"qwen-vl","label":"通义千问 VL","provider":"openai_compatible","base_url":"https://dashscope.aliyuncs.com/compatible-mode/v1","model":"qwen-vl-plus","api_key_env":"DASHSCOPE_API_KEY","vision":true,"price_in":0.003,"price_out":0.006}]
AI_DEFAULT_MODEL=deepseek
AI_FALLBACK_MODELS=qwen-vl
DEEPSEEK_API_KEY=sk-xxxx
DASHSCOPE_API_KEY=sk-xxxx`}</pre>
          <p>
            也可以沿用旧写法 <span className="font-mono text-ink">AI_API_KEY / AI_BASE_URL / AI_MODEL</span>
            （单模型，纯文本）。密钥只放在后端环境变量里，前端拿不到。
          </p>
        </div>
      )}

      {info.models.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-[12px]">
            <thead>
              <tr>
                <th className="th">模型</th>
                <th className="th">服务商 / 模型名</th>
                <th className="th w-[54px]">视觉</th>
                <th className="th w-[78px]">密钥</th>
                <th className="th w-[110px]">元 / 千 tokens</th>
                <th className="th w-[128px]">思考快慢</th>
              </tr>
            </thead>
            <tbody>
              {info.models.map((m) => (
                <tr key={m.id}>
                  <td className="td">
                    <span className="font-medium">{m.label}</span>
                    {m.is_default && <span className="chip ml-1 text-[10px] text-brand">默认</span>}
                    {m.custom && <span className="chip ml-1 text-[10px] text-sub">自导入</span>}
                  </td>
                  <td className="td text-sub">
                    <span className="font-mono text-[11px]">{m.provider}</span>
                    <span className="mx-1">·</span>
                    <span className="font-mono text-[11px]">{m.model}</span>
                  </td>
                  <td className="td">{m.vision ? '支持' : '—'}</td>
                  <td className="td">
                    {m.custom ? (
                      <span className="font-mono text-[10.5px] text-ok">{m.key_masked || '已配置'}</span>
                    ) : m.configured ? (
                      <span className="text-ok">已配置</span>
                    ) : (
                      <span className="text-warn">缺密钥</span>
                    )}
                  </td>
                  <td className="td text-sub">
                    {m.price_in} / {m.price_out}
                  </td>
                  <td className="td">
                    <select
                      className="input text-[11px]"
                      value={draft.model_thinking_levels[m.id] || ''}
                      onChange={(e) => {
                        const v = e.target.value as AiThinkingLevel | ''
                        const next = { ...draft.model_thinking_levels }
                        if (v) next[m.id] = v
                        else delete next[m.id]
                        setDraft({ ...draft, model_thinking_levels: next })
                      }}
                    >
                      <option value="">跟随全局</option>
                      {THINKING_OPTIONS.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="label">思考快慢（全局默认，上面每个模型可单独覆盖）</label>
          <select
            className="input"
            value={draft.thinking_level}
            onChange={(e) => setDraft({ ...draft, thinking_level: e.target.value as AiThinkingLevel })}
          >
            {THINKING_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-end pb-1">
          <p className="text-[11px] leading-relaxed text-sub">
            对智谱 GLM / DeepSeek 生效，其他厂商自动忽略。档位越靠前响应越快、深度略降；
            智谱 GLM-5.3 系列强制思考，按「关闭/快速→low、标准→high、深度→max」映射。
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="label">默认模型</label>
          <select
            className="input"
            value={draft.default_model}
            onChange={(e) => setDraft({ ...draft, default_model: e.target.value })}
          >
            {info.models.map((m) => (
              <option key={m.id} value={m.id} disabled={!m.configured}>
                {m.label}（{m.model}）{m.configured ? '' : ' · 缺密钥'}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label">图片识题视觉模型</label>
          <select
            className="input"
            value={draft.vision_model}
            onChange={(e) => setDraft({ ...draft, vision_model: e.target.value })}
          >
            <option value="">不使用（仅本地 OCR 提取文字）</option>
            {visionChoices.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}（{m.model}）
              </option>
            ))}
          </select>
        </div>
      </div>

      <div>
        <label className="label">备用模型（默认模型失败时按勾选顺序依次尝试，可多选）</label>
        <div className="flex flex-wrap gap-1.5">
          {info.models.map((m) => {
            const on = draft.fallback_models.includes(m.id)
            return (
              <label
                key={m.id}
                className={cx(
                  'flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 text-[12px]',
                  on
                    ? 'border-brand bg-brandsoft text-brand'
                    : 'border-line text-sub hover:bg-raise',
                )}
              >
                <input
                  type="checkbox"
                  checked={on}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      fallback_models: e.target.checked
                        ? [...draft.fallback_models, m.id]
                        : draft.fallback_models.filter((x) => x !== m.id),
                    })
                  }
                />
                {m.label}
                {!m.configured ? '（缺密钥）' : ''}
              </label>
            )
          })}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="label">每日 Token 上限（0 = 不限制）</label>
          <input
            type="number"
            min={0}
            className="input"
            value={draft.daily_token_limit}
            onChange={(e) => setDraft({ ...draft, daily_token_limit: e.target.value })}
          />
        </div>
        <div>
          <label className="label">每日费用上限（元，0 = 不限制）</label>
          <input
            type="number"
            min={0}
            step="0.5"
            className="input"
            value={draft.daily_cost_limit}
            onChange={(e) => setDraft({ ...draft, daily_cost_limit: e.target.value })}
          />
        </div>
      </div>
      <p className="text-[11px] leading-relaxed text-sub">
        超过每日上限后，所有 AI 调用（解题、追问、错题分析、图片识题）会被拒绝并提示明天再来；0 表示不限制。
        {hasOverride && (
          <span className="ml-1 text-warn">当前有网页覆盖项（存数据库），会优先于 .env。</span>
        )}
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <button className="btn btn-primary" onClick={() => save(false)} disabled={saving}>
          {saving ? '保存中…' : '保存 AI 设置'}
        </button>
        <button className="btn" onClick={() => save(true)} disabled={saving}>
          恢复 .env 默认
        </button>
        <button className="btn" onClick={probe} disabled={probing}>
          {probing ? '测试中…' : '测试连通性'}
        </button>
        <button className="btn btn-ghost px-1.5 py-1" title="刷新" onClick={refresh}>
          <Icon d={ICONS.repeat} className="h-3.5 w-3.5" />
        </button>
      </div>
      {probeMsg && <p className="text-[11.5px] text-sub">{probeMsg}</p>}

      {usage && (
        <div className="space-y-1.5 rounded-lg bg-raise p-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px]">
            <span className="font-medium">今日调用</span>
            <span>
              <b>{usage.today.calls}</b> 次
            </span>
            <span>
              <b>{usage.today.tokens.toLocaleString()}</b> tokens
            </span>
            <span>
              估算 <b>¥{usage.today.cost.toFixed(3)}</b>
            </span>
            {usage.today.errors > 0 && <span className="text-danger">失败 {usage.today.errors} 次</span>}
            {usage.limits.daily_token_limit > 0 && (
              <span className="text-sub">
                / 上限 {usage.limits.daily_token_limit.toLocaleString()} tokens
              </span>
            )}
            {usage.limits.daily_cost_limit > 0 && (
              <span className="text-sub">/ 上限 ¥{usage.limits.daily_cost_limit}</span>
            )}
          </div>
          <p className="text-[11.5px] text-sub">
            最近 7 天：{usage.breakdown.total.calls} 次 ·{' '}
            {usage.breakdown.total.tokens.toLocaleString()} tokens · 约 ¥
            {usage.breakdown.total.cost.toFixed(3)}
          </p>
          {usage.breakdown.by_purpose.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {usage.breakdown.by_purpose.map((p) => (
                <span key={p.key} className="chip text-[11px]">
                  {PURPOSE_LABEL[p.key] || p.key} {p.calls} 次 · {p.tokens.toLocaleString()} t
                </span>
              ))}
            </div>
          )}
          {usage.breakdown.by_model.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {usage.breakdown.by_model.map((p) => (
                <span key={p.key} className="chip text-[11px]">
                  {p.key} · {p.calls} 次 · ¥{p.cost.toFixed(3)}
                </span>
              ))}
            </div>
          )}
          <p className="text-[11px] leading-relaxed text-sub">{usage.note}</p>
        </div>
      )}
    </>
  )
}

/**
 * 「导入自己的 API」：填地址 + 密钥 + 模型名即可用。
 * 密钥由后端加密后落库，前端只拿得到掩码（sk-1***abcd），永不回显明文。
 */
function ImportApiCard({ onChanged }: { onChanged: () => void }) {
  const [info, setInfo] = useState<AiCustomModelsResponse | null>(null)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [probingId, setProbingId] = useState<number | null>(null)
  const [probeMsg, setProbeMsg] = useState<Record<number, string>>({})
  const [editingId, setEditingId] = useState<number | null>(null)
  const [form, setForm] = useState({
    label: '',
    provider: 'openai_compatible',
    base_url: '',
    model: '',
    api_key: '',
    vision: false,
    price_in: '0',
    price_out: '0',
  })

  const load = () => {
    aiApi
      .customModels()
      .then(setInfo)
      .catch((e: Error) => setError(e.message))
  }

  useEffect(load, [])

  const applyPreset = (p: AiCustomModelPreset) => {
    setForm((f) => ({
      ...f,
      label: p.label,
      provider: p.provider,
      base_url: p.base_url,
      model: p.model,
      vision: !!p.vision,
    }))
    setMsg('')
  }

  const submit = async () => {
    setError('')
    setMsg('')
    if (!form.base_url.trim()) return setError('请填写接口地址')
    if (!form.model.trim()) return setError('请填写模型名')
    if (!form.api_key.trim()) return setError('请填写 API Key')
    setBusy(true)
    try {
      const payload = {
        label: form.label.trim(),
        provider: form.provider,
        base_url: form.base_url.trim(),
        model: form.model.trim(),
        api_key: form.api_key.trim(),
        vision: form.vision,
        price_in: Math.max(0, Number(form.price_in) || 0),
        price_out: Math.max(0, Number(form.price_out) || 0),
      }
      if (editingId) {
        await aiApi.updateCustomModel(editingId, payload)
        setMsg('已更新，重命名/密钥已生效')
      } else {
        await aiApi.createCustomModel(payload)
        setMsg('导入成功。可在上面的「默认模型 / 备用模型 / 视觉模型」里选用它')
      }
      setForm({
        label: '',
        provider: 'openai_compatible',
        base_url: '',
        model: '',
        api_key: '',
        vision: false,
        price_in: '0',
        price_out: '0',
      })
      setEditingId(null)
      load()
      onChanged()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const startEdit = (m: AiCustomModel) => {
    setEditingId(m.id)
    setForm({
      label: m.label,
      provider: m.provider,
      base_url: m.base_url,
      model: m.model,
      api_key: '',
      vision: m.vision,
      price_in: String(m.price_in),
      price_out: String(m.price_out),
    })
    setMsg('')
    setError('')
    window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' })
  }

  const remove = async (m: AiCustomModel) => {
    if (!window.confirm(`确定删除「${m.label}」？该模型的密钥会一并清除。`)) return
    setError('')
    try {
      await aiApi.deleteCustomModel(m.id)
      if (editingId === m.id) setEditingId(null)
      setMsg('已删除')
      load()
      onChanged()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const probe = async (m: AiCustomModel) => {
    setProbingId(m.id)
    try {
      const r = await aiApi.probeCustomModel(m.id)
      setProbeMsg((p) => ({
        ...p,
        [m.id]: r.ok ? `连接正常（${r.latency_ms}ms）` : `连接失败：${r.message}`,
      }))
    } catch (e) {
      setProbeMsg((p) => ({ ...p, [m.id]: (e as Error).message }))
    } finally {
      setProbingId(null)
    }
  }

  const items = info?.items ?? []

  return (
    <>
      <ErrorBar message={error} />
      {msg && <p className="text-[12px] text-ok">{msg}</p>}

      {info && !info.encryption && (
        <p className="rounded-md bg-warn/10 p-2 text-[11.5px] leading-relaxed text-warn">
          当前环境缺少 cryptography 组件，密钥只能临时放在内存里（重启后需要重新导入）。
          建议执行：<span className="font-mono">pip install cryptography</span>
        </p>
      )}

      {info && info.presets.length > 0 && (
        <div>
          <label className="label">快速选择服务商（自动填好地址和模型名，只需补密钥）</label>
          <div className="flex flex-wrap gap-1.5">
            {info.presets.map((p) => (
              <button
                key={p.id}
                type="button"
                className="chip hover:bg-raise"
                onClick={() => applyPreset(p)}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label className="label">接口地址（Base URL）</label>
          <input
            className="input"
            placeholder="https://api.deepseek.com/v1"
            value={form.base_url}
            onChange={(e) => setForm({ ...form, base_url: e.target.value })}
          />
        </div>
        <div>
          <label className="label">模型名</label>
          <input
            className="input"
            placeholder="deepseek-chat"
            value={form.model}
            onChange={(e) => setForm({ ...form, model: e.target.value })}
          />
        </div>
        <div>
          <label className="label">显示名称（选填）</label>
          <input
            className="input"
            placeholder="我的 DeepSeek"
            value={form.label}
            onChange={(e) => setForm({ ...form, label: e.target.value })}
          />
        </div>
        <div>
          <label className="label">接口类型</label>
          <select
            className="input"
            value={form.provider}
            onChange={(e) => setForm({ ...form, provider: e.target.value })}
          >
            {(info?.providers ?? [{ value: 'openai_compatible', label: 'OpenAI 兼容' }]).map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div>
        <label className="label">API Key</label>
        <input
          className="input font-mono text-[12px]"
          type="password"
          autoComplete="off"
          placeholder={editingId ? '留空表示不更换密钥' : 'sk-...'}
          value={form.api_key}
          onChange={(e) => setForm({ ...form, api_key: e.target.value })}
        />
        <p className="mt-1 text-[11px] leading-relaxed text-sub">
          密钥在提交后由后端加密落库，前端与接口都不会再返回明文，只会显示
          <span className="font-mono"> {'sk-1****abcd'}</span> 这样的掩码。
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div>
          <label className="label">输入单价（元/千 tokens，选填）</label>
          <input
            type="number"
            min={0}
            step="0.001"
            className="input"
            value={form.price_in}
            onChange={(e) => setForm({ ...form, price_in: e.target.value })}
          />
        </div>
        <div>
          <label className="label">输出单价（元/千 tokens，选填）</label>
          <input
            type="number"
            min={0}
            step="0.001"
            className="input"
            value={form.price_out}
            onChange={(e) => setForm({ ...form, price_out: e.target.value })}
          />
        </div>
        <div className="flex items-end">
          <label className="flex cursor-pointer items-center gap-2 pb-2 text-[12.5px]">
            <input
              type="checkbox"
              checked={form.vision}
              onChange={(e) => setForm({ ...form, vision: e.target.checked })}
            />
            支持图片识别（视觉模型）
          </label>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button className="btn btn-primary" onClick={submit} disabled={busy}>
          {busy ? '提交中…' : editingId ? '保存修改' : '导入这个 API'}
        </button>
        {editingId && (
          <button
            className="btn"
            onClick={() => {
              setEditingId(null)
              setForm({
                label: '',
                provider: 'openai_compatible',
                base_url: '',
                model: '',
                api_key: '',
                vision: false,
                price_in: '0',
                price_out: '0',
              })
            }}
          >
            取消编辑
          </button>
        )}
      </div>

      {items.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-[12px]">
            <thead>
              <tr>
                <th className="th">名称 / 模型</th>
                <th className="th">地址</th>
                <th className="th w-[110px]">密钥</th>
                <th className="th w-[64px]">视觉</th>
                <th className="th w-[150px]">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((m) => (
                <tr key={m.id}>
                  <td className="td">
                    <div className="font-medium">{m.label || m.model}</div>
                    <div className="font-mono text-[10.5px] text-sub">{m.model}</div>
                  </td>
                  <td className="td max-w-[220px] truncate font-mono text-[10.5px] text-sub">
                    {m.base_url}
                  </td>
                  <td className="td">
                    {m.has_key ? (
                      <span className="font-mono text-[10.5px] text-ok">{m.key_masked}</span>
                    ) : (
                      <span className="text-warn">无密钥</span>
                    )}
                  </td>
                  <td className="td">{m.vision ? '支持' : '—'}</td>
                  <td className="td">
                    <div className="flex flex-wrap items-center gap-1">
                      <button
                        className="btn btn-ghost px-1.5 py-1"
                        title="测试连通性"
                        onClick={() => probe(m)}
                        disabled={probingId === m.id}
                      >
                        <Icon d={ICONS.repeat} className="h-3.5 w-3.5" />
                      </button>
                      <button
                        className="btn btn-ghost px-1.5 py-1"
                        title="编辑"
                        onClick={() => startEdit(m)}
                      >
                        <Icon d={ICONS.edit} className="h-3.5 w-3.5" />
                      </button>
                      <button
                        className="btn btn-ghost px-1.5 py-1"
                        title="删除"
                        onClick={() => remove(m)}
                      >
                        <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    {probeMsg[m.id] && (
                      <p
                        className={`mt-1 text-[10.5px] ${
                          probeMsg[m.id].startsWith('连接正常') ? 'text-ok' : 'text-danger'
                        }`}
                      >
                        {probeMsg[m.id]}
                      </p>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
