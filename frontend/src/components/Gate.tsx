import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { authApi } from '../api/auth'
import type { AuthStatus } from '../api/auth'

/** 通知全应用：账号状态变了（登录/注册/退出/改密后调用）。 */
export function notifyAuthChanged() {
  window.dispatchEvent(new Event('zb:auth-change'))
}

/**
 * 账号门禁层：没登录时只渲染登录/注册卡片，不挂载任何业务页面。
 * 这样即使有人拿到链接，DOM 里也没有学习数据。
 * - 系统还没有任何账号：只能「创建管理员账号」（第一个注册者即管理员）
 * - 已有账号：登录 / 注册新账号
 */
export default function Gate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus | null>(null)
  const [offline, setOffline] = useState('')

  const check = useCallback(() => {
    authApi
      .status()
      .then((s) => {
        setStatus(s)
        setOffline('')
      })
      .catch((e: Error) => setOffline(e.message))
  }, [])

  useEffect(() => {
    check()
  }, [check])

  // 任何接口返回 401（票据过期 / 退出）都退回门禁页
  useEffect(() => {
    const onUnauthorized = () => setStatus((s) => (s ? { ...s, authed: false, user: null } : s))
    const onAuthChanged = () => check()
    window.addEventListener('zb:unauthorized', onUnauthorized)
    window.addEventListener('zb:auth-change', onAuthChanged)
    return () => {
      window.removeEventListener('zb:unauthorized', onUnauthorized)
      window.removeEventListener('zb:auth-change', onAuthChanged)
    }
  }, [check])

  if (offline) return <BootScreen text={`连不上后端：${offline}`} />
  if (!status) return <BootScreen text="正在加载…" />

  if (status.authed) return <>{children}</>

  return <AuthScreen status={status} onPass={check} />
}

function BootScreen({ text }: { text: string }) {
  return (
    <div className="flex min-h-screen items-center justify-center px-6">
      <p className="text-[13px] text-sub">{text}</p>
    </div>
  )
}

function AuthScreen({ status, onPass }: { status: AuthStatus; onPass: () => void }) {
  // 系统还没有账号时强制走注册（且第一个人会成为管理员），不给登录入口
  const [mode, setMode] = useState<'login' | 'register'>(status.has_users ? 'login' : 'register')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [password2, setPassword2] = useState('')
  const [nickname, setNickname] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submitting = mode === 'login'
    ? !username.trim() || !password
    : !username.trim() || !password || password !== password2

  const submit = async () => {
    if (submitting || busy) return
    setBusy(true)
    setError('')
    try {
      if (mode === 'register') {
        await authApi.register(username.trim(), password, nickname.trim() || undefined)
      } else {
        await authApi.login(username.trim(), password)
      }
      notifyAuthChanged()
      onPass()
    } catch (e) {
      setError((e as Error).message)
      if (mode === 'login') setPassword('')
    } finally {
      setBusy(false)
    }
  }

  const firstRun = !status.has_users

  return (
    <div className="flex min-h-screen items-center justify-center px-5 py-10">
      <div className="w-full max-w-[360px]">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-ink text-[15px] font-medium text-white">
            升
          </div>
          <h1 className="text-[17px] font-medium leading-snug">2027 专升本备考系统</h1>
          <p className="mt-1 text-[12px] text-sub">
            {firstRun ? '首次使用，请创建管理员账号' : '登录后继续你的备考'}
          </p>
        </div>

        <div className="card space-y-3">
          <div>
            <label className="label">用户名</label>
            <input
              className="input"
              autoComplete="username"
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && submit()}
              placeholder="2–32 个字符"
            />
          </div>

          {mode === 'register' && (
            <div>
              <label className="label">昵称（可选）</label>
              <input
                className="input"
                value={nickname}
                onChange={(e) => setNickname(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && submit()}
                placeholder="例如：小明"
              />
            </div>
          )}

          <div>
            <label className="label">密码</label>
            <input
              className="input"
              type="password"
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && submit()}
              placeholder="至少 8 位"
            />
          </div>

          {mode === 'register' && (
            <div>
              <label className="label">确认密码</label>
              <input
                className="input"
                type="password"
                autoComplete="new-password"
                value={password2}
                onChange={(e) => setPassword2(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && submit()}
                placeholder="再输一次密码"
              />
              {password2 && password !== password2 && (
                <p className="mt-1 text-[11px] text-danger">两次密码不一致</p>
              )}
            </div>
          )}

          {error && (
            <p className="rounded-lg bg-danger/10 px-3 py-2 text-[12px] text-danger">{error}</p>
          )}

          <button className="btn btn-primary w-full" disabled={submitting || busy} onClick={submit}>
            {busy ? '请稍候…' : mode === 'register' ? (firstRun ? '创建管理员账号' : '注册并进入') : '登录'}
          </button>

          {!firstRun && (
            <p className="text-center text-[12px] text-sub">
              {mode === 'login' ? '还没有账号？' : '已有账号？'}
              <button
                className="ml-1 text-brand underline-offset-2 hover:underline"
                onClick={() => {
                  setMode(mode === 'login' ? 'register' : 'login')
                  setError('')
                  setPassword('')
                  setPassword2('')
                }}
              >
                {mode === 'login' ? '注册新账号' : '去登录'}
              </button>
            </p>
          )}

          <p className="text-[11px] leading-relaxed text-sub">
            每个账号的日期、任务、题库、单词和错题各自独立，互不影响；管理员统一维护的内容所有账号共享。
          </p>
        </div>
      </div>
    </div>
  )
}
