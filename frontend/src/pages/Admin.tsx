import { useCallback, useEffect, useMemo, useState } from 'react'
import { cx, ErrorBar, Loader } from '../components/ui'

interface AdminStatus {
  configured: boolean
  authed: boolean
  username: string | null
}

type DeviceKind = 'phone' | 'tablet' | 'desktop' | 'script'

interface DeviceItem {
  device_id: string
  label: string
  kind: DeviceKind
  browser: string
  browsers: string[]
  os: string
  ips: string[]
  requests: number
  days: number
  first_seen: string
  last_seen: string
  online: boolean
  last_seen_ago: number
}

interface DailyItem {
  date: string
  devices: number
  requests: number
}

interface Overview {
  days: number
  today: string
  generated_at: string
  summary: {
    devices_today: number
    devices_window: number
    requests_today: number
    active_last_hour: number
    online: number
    blocked_today: number
  }
  daily: DailyItem[]
  devices: DeviceItem[]
}

const KIND_LABEL: Record<DeviceKind, string> = {
  phone: '手机',
  tablet: '平板',
  desktop: '电脑',
  script: '脚本',
}

class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function adminCall<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch('/api' + path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
  })
  if (!res.ok) {
    let msg = `请求失败（${res.status}）`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') msg = data.detail
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg)
  }
  return (await res.json()) as T
}

function relTime(sec: number): string {
  if (sec < 60) return '刚刚'
  if (sec < 3600) return `${Math.floor(sec / 60)} 分钟前`
  if (sec < 86400) return `${Math.floor(sec / 3600)} 小时前`
  return `${Math.floor(sec / 86400)} 天前`
}

function fmt(iso: string): string {
  const d = new Date(iso)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

/**
 * 管理员端：账号登录 + 设备访问统计。
 * 路由在 Gate（账号门禁）之外，只认管理员 Cookie，与普通账号登录互不影响。
 */
export default function Admin() {
  const [status, setStatus] = useState<AdminStatus | null>(null)
  const [offline, setOffline] = useState('')

  const loadStatus = useCallback(() => {
    adminCall<AdminStatus>('/admin/status')
      .then(setStatus)
      .catch((e: Error) => setOffline(e.message))
  }, [])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  if (offline && !status) {
    return (
      <div className="flex min-h-screen items-center justify-center px-6">
        <p className="text-[13px] text-sub">连不上后端：{offline}</p>
      </div>
    )
  }
  if (!status) {
    return (
      <div className="flex min-h-screen items-center justify-center px-6">
        <p className="text-[13px] text-sub">正在加载…</p>
      </div>
    )
  }
  if (!status.authed) {
    return <AdminLogin configured={status.configured} onPass={loadStatus} />
  }
  return <AdminDashboard username={status.username || 'admin'} onLogout={loadStatus} />
}

function AdminLogin({ configured, onPass }: { configured: boolean; onPass: () => void }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    if (!username.trim() || !password || busy) return
    setBusy(true)
    setError('')
    try {
      await adminCall('/admin/login', {
        method: 'POST',
        body: JSON.stringify({ username: username.trim(), password }),
      })
      onPass()
    } catch (e) {
      setError((e as Error).message)
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-5 py-10">
      <div className="w-full max-w-[360px]">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-ink text-[15px] font-medium text-white">
            管
          </div>
          <h1 className="text-[17px] font-medium leading-snug">管理员登录</h1>
          <p className="mt-1 text-[12px] text-sub">仅用于查看设备访问统计与管理员设置</p>
        </div>

        <div className="card space-y-3 p-4">
          {!configured && (
            <div className="rounded-lg bg-warn/10 px-3 py-2 text-[12px] leading-relaxed text-warn">
              还没有设置管理员账号。请在服务器上运行：
              <div className="mt-1 break-all font-mono text-[11px] text-ink">
                cd /opt/zb2027 && docker compose exec app python scripts/set_admin.py admin
              </div>
            </div>
          )}

          <div>
            <label className="label">管理员账号</label>
            <input
              className="input"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin"
            />
          </div>
          <div>
            <label className="label">密码</label>
            <input
              className="input"
              type="password"
              autoComplete="current-password"
              autoFocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') submit()
              }}
              placeholder="••••••••"
            />
          </div>

          {error && (
            <p className="rounded-lg bg-danger/10 px-3 py-2 text-[12px] text-danger">{error}</p>
          )}

          <button
            className="btn btn-primary w-full"
            disabled={busy || !configured || !password}
            onClick={submit}
          >
            {busy ? '验证中…' : '登录'}
          </button>

          <p className="text-[11px] leading-relaxed text-sub">
            管理员账号与备考系统的访问口令相互独立，不能互相登录。
          </p>
        </div>
      </div>
    </div>
  )
}

function AdminDashboard({ username, onLogout }: { username: string; onLogout: () => void }) {
  const [days, setDays] = useState(7)
  const [data, setData] = useState<Overview | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [showScripts, setShowScripts] = useState(false)
  const [showPwd, setShowPwd] = useState(false)

  const load = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true)
      try {
        const res = await adminCall<Overview>(`/admin/overview?days=${days}`)
        setData(res)
        setError('')
      } catch (e) {
        const err = e as ApiError
        if (err.status === 401) {
          onLogout()
          return
        }
        setError(err.message)
      } finally {
        if (!silent) setLoading(false)
      }
    },
    [days, onLogout],
  )

  useEffect(() => {
    load()
  }, [load])

  // 30 秒自动刷新，页面开着就能看到「谁在用」
  useEffect(() => {
    const t = window.setInterval(() => load(true), 30_000)
    return () => window.clearInterval(t)
  }, [load])

  const logout = async () => {
    try {
      await adminCall('/admin/logout', { method: 'POST' })
    } catch {
      /* ignore */
    }
    onLogout()
  }

  const devices = useMemo(() => {
    if (!data) return []
    return data.devices.filter((d) => showScripts || d.kind !== 'script')
  }, [data, showScripts])

  const maxDevices = useMemo(
    () => Math.max(1, ...(data?.daily.map((d) => d.devices) || [1])),
    [data],
  )

  return (
    <div className="min-h-screen bg-app">
      <div className="mx-auto max-w-[900px] px-4 py-5 sm:px-6 sm:py-7">
        <div className="mb-4 flex items-center gap-3">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-ink text-[13px] font-medium text-white">
            管
          </div>
          <div className="min-w-0 flex-1 leading-tight">
            <p className="text-[15px] font-medium">访问统计</p>
            <p className="text-[11px] text-sub">管理员 · {username}</p>
          </div>
          <button className="btn btn-ghost text-[12px]" onClick={() => load()}>
            刷新
          </button>
          <button className="btn text-[12px]" onClick={logout}>
            退出
          </button>
        </div>

        {error && <ErrorBar message={error} />}

        {!data && loading ? (
          <Loader text="正在读取访问记录…" />
        ) : data ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <SummaryCard
                label="当前在线"
                value={data.summary.online}
                unit="台"
                hint={`最近 5 分钟有请求`}
                dot={data.summary.online > 0}
              />
              <SummaryCard
                label="今日设备"
                value={data.summary.devices_today}
                unit="台"
                hint={`近 ${data.days} 天共 ${data.summary.devices_window} 台`}
              />
              <SummaryCard
                label="今日请求"
                value={data.summary.requests_today}
                unit="次"
                hint={
                  data.summary.blocked_today > 0
                    ? `拦截未授权 ${data.summary.blocked_today} 次`
                    : '无拦截记录'
                }
              />
              <SummaryCard
                label="最近 1 小时活跃"
                value={data.summary.active_last_hour}
                unit="台"
                hint={`更新于 ${fmt(data.generated_at)}`}
              />
            </div>

            <section className="card p-4">
              <div className="mb-3 flex items-center gap-2">
                <p className="flex-1 text-[13px] font-medium">每日访问设备</p>
                {[7, 14, 31].map((d) => (
                  <button
                    key={d}
                    className={cx(
                      'rounded-md px-2 py-0.5 text-[11px] transition-colors',
                      days === d ? 'bg-brandsoft text-brand' : 'text-sub hover:bg-raise',
                    )}
                    onClick={() => setDays(d)}
                  >
                    {d} 天
                  </button>
                ))}
              </div>
              <div className="flex h-36 items-end gap-1 sm:gap-1.5">
                {data.daily.map((d) => {
                  const h = Math.round((d.devices / maxDevices) * 100)
                  const showLabel = days <= 7 || Number(d.date.slice(8)) % 5 === 0 || d.date === data.today
                  return (
                    <div
                      key={d.date}
                      className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1"
                      title={`${d.date}　设备 ${d.devices} 台 · 请求 ${d.requests} 次`}
                    >
                      <span className="text-[10px] leading-none text-sub">
                        {d.devices > 0 ? d.devices : ''}
                      </span>
                      <div
                        className={cx(
                          'w-full max-w-[28px] rounded-t-[3px] transition-all',
                          d.devices > 0 ? 'bg-brand' : 'bg-raise',
                        )}
                        style={{ height: d.devices > 0 ? `${Math.max(6, h)}%` : '3px' }}
                      />
                      <span className="text-[9px] leading-none text-sub sm:text-[10px]">
                        {showLabel ? (days <= 7 ? d.date.slice(5) : d.date.slice(8)) : ''}
                      </span>
                    </div>
                  )
                })}
              </div>
            </section>

            <section className="card overflow-hidden">
              <div className="flex items-center gap-2 border-b border-line px-4 py-3">
                <p className="flex-1 text-[13px] font-medium">
                  设备列表
                  <span className="ml-1.5 text-[12px] font-normal text-sub">{devices.length}</span>
                </p>
                <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-sub">
                  <input
                    type="checkbox"
                    checked={showScripts}
                    onChange={(e) => setShowScripts(e.target.checked)}
                  />
                  显示脚本 / 未知客户端
                </label>
              </div>

              {devices.length === 0 ? (
                <p className="px-4 py-8 text-center text-[12px] text-sub">
                  这段时间还没有访问记录
                </p>
              ) : (
                <ul className="divide-y divide-line">
                  {devices.map((d) => (
                    <li key={d.device_id} className="flex items-start gap-3 px-4 py-3">
                      <span
                        className={cx(
                          'mt-1.5 h-2 w-2 shrink-0 rounded-full',
                          d.kind === 'script'
                            ? 'bg-line'
                            : d.online
                              ? 'bg-ok'
                              : d.last_seen_ago < 3600
                                ? 'bg-warn'
                                : 'bg-line',
                        )}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[13px] font-medium">{d.label}</span>
                          <span className="chip">{KIND_LABEL[d.kind]}</span>
                        </div>
                        <p className="mt-0.5 truncate font-mono text-[11px] text-sub">
                          {d.ips.join(' · ')}
                        </p>
                        {d.kind !== 'script' && d.browsers.length > 0 && (
                          <p className="mt-0.5 truncate text-[11px] text-sub">
                            浏览器：{d.browsers.join(' · ')}
                          </p>
                        )}
                        <p className="mt-0.5 text-[11px] text-sub">
                          首次 {fmt(d.first_seen)} · 最近 {fmt(d.last_seen)}
                        </p>
                      </div>
                      <div className="shrink-0 text-right">
                        <p className="text-[12px]">
                          {d.requests} <span className="text-sub">次请求</span>
                        </p>
                        <p
                          className={cx(
                            'mt-0.5 text-[11px]',
                            d.online ? 'text-ok' : 'text-sub',
                          )}
                        >
                          {d.online ? '在线' : relTime(d.last_seen_ago)}
                        </p>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="card p-4">
              <div className="flex items-center gap-2">
                <p className="flex-1 text-[13px] font-medium">管理员账号</p>
                <button className="btn text-[12px]" onClick={() => setShowPwd((v) => !v)}>
                  {showPwd ? '收起' : '修改密码'}
                </button>
              </div>
              {showPwd && <ChangePassword onDone={() => setShowPwd(false)} />}
            </section>

            <p className="pb-4 text-center text-[11px] leading-relaxed text-sub">
              设备按「IP + 设备型号」合并：同一台设备切换浏览器（如 Chrome、Edge、
              微信内置浏览器）仍算 1 台；同一台设备换网络（WiFi 与流量）会算作不同设备。访问记录保留 180 天，不含请求内容与任何密钥。
            </p>
          </div>
        ) : null}
      </div>
    </div>
  )
}

function SummaryCard({
  label,
  value,
  unit,
  hint,
  dot,
}: {
  label: string
  value: number
  unit: string
  hint?: string
  dot?: boolean
}) {
  return (
    <div className="card p-3.5">
      <p className="flex items-center gap-1.5 text-[12px] text-sub">
        {dot && <span className="h-1.5 w-1.5 rounded-full bg-ok" />}
        {label}
      </p>
      <p className="mt-1.5 text-[24px] font-medium leading-none">
        {value}
        <span className="ml-1 text-[12px] font-normal text-sub">{unit}</span>
      </p>
      {hint && <p className="mt-1.5 text-[11px] text-sub">{hint}</p>}
    </div>
  )
}

function ChangePassword({ onDone }: { onDone: () => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState('')
  const [ok, setOk] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    setError('')
    setOk('')
    if (next.length < 8) {
      setError('新密码至少 8 位')
      return
    }
    if (next !== confirm) {
      setError('两次输入的新密码不一致')
      return
    }
    setBusy(true)
    try {
      await adminCall('/admin/password', {
        method: 'POST',
        body: JSON.stringify({ current_password: current, new_password: next }),
      })
      setOk('密码已修改，其他设备上的管理员登录已失效')
      setCurrent('')
      setNext('')
      setConfirm('')
      window.setTimeout(onDone, 1500)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mt-3 space-y-2.5 border-t border-line pt-3">
      <div className="grid gap-2.5 sm:grid-cols-3">
        <div>
          <label className="label">当前密码</label>
          <input
            className="input"
            type="password"
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </div>
        <div>
          <label className="label">新密码（至少 8 位）</label>
          <input
            className="input"
            type="password"
            autoComplete="new-password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
        </div>
        <div>
          <label className="label">确认新密码</label>
          <input
            className="input"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />
        </div>
      </div>
      {error && <p className="text-[12px] text-danger">{error}</p>}
      {ok && <p className="text-[12px] text-ok">{ok}</p>}
      <button
        className="btn btn-primary text-[12px]"
        disabled={busy || !current || !next || !confirm}
        onClick={submit}
      >
        {busy ? '提交中…' : '保存新密码'}
      </button>
    </div>
  )
}
