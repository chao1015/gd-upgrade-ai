import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/auth'
import type { AuthUser } from '../api/auth'
import { notifyAuthChanged } from './Gate'
import { Icon, ICONS, Modal } from './ui'

/** 侧栏底部的账号卡片：点击展开菜单（切换账号 / 管理后台 / 改密 / 退出）。 */
export default function UserMenu() {
  const navigate = useNavigate()
  const [user, setUser] = useState<AuthUser | null>(null)
  const [accounts, setAccounts] = useState<AuthUser[]>([])
  const [open, setOpen] = useState(false)
  const [pwdOpen, setPwdOpen] = useState(false)
  const [switchOpen, setSwitchOpen] = useState(false)
  const [switchError, setSwitchError] = useState('')
  const [switchingId, setSwitchingId] = useState<number | null>(null)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [next2, setNext2] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => {
    authApi
      .status()
      .then((s) => {
        setUser(s.user)
        setAccounts(s.accounts || [])
      })
      .catch(() => undefined)
  }

  useEffect(() => {
    load()
  }, [])

  const logout = async () => {
    await authApi.logout().catch(() => undefined)
    setOpen(false)
    notifyAuthChanged()
  }

  /** 登录其他账号：退出当前会话回到登录页（本机已登录过的账号仍保留，可随时切回）。 */
  const loginAnother = async () => {
    setSwitchOpen(false)
    setSwitchError('')
    await authApi.logout().catch(() => undefined)
    notifyAuthChanged()
  }

  const switchTo = async (id: number) => {
    if (switchingId !== null) return
    setSwitchingId(id)
    setSwitchError('')
    try {
      await authApi.switchAccount(id)
      setSwitchOpen(false)
      notifyAuthChanged()
      // 整页刷新：丢掉上一个账号在页面里的所有缓存状态
      window.location.reload()
    } catch (e) {
      setSwitchError((e as Error).message)
      load() // 已失效的账号会被服务端自动从本机列表剔除
      setSwitchingId(null)
    }
  }

  const changePwd = async () => {
    if (!current || !next || next !== next2 || busy) return
    setBusy(true)
    setError('')
    try {
      await authApi.changePassword(current, next)
      setPwdOpen(false)
      setCurrent('')
      setNext('')
      setNext2('')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const isAdmin = user?.role === 'admin'
  const others = accounts.filter((a) => a.id !== user?.id)

  return (
    <>
      <div className="relative">
        {open && (
          <>
            <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
            <div className="absolute bottom-full left-0 z-50 mb-1 w-full overflow-hidden rounded-lg border border-line bg-app py-1 shadow-lg">
              {isAdmin && (
                <button
                  className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] hover:bg-raise"
                  onClick={() => {
                    setOpen(false)
                    navigate('/admin')
                  }}
                >
                  <Icon d={ICONS.shield} />
                  管理后台
                </button>
              )}
              <button
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] hover:bg-raise"
                onClick={() => {
                  setOpen(false)
                  setSwitchError('')
                  setSwitchOpen(true)
                  load()
                }}
              >
                <Icon d={ICONS.swap} />
                切换账号
              </button>
              <button
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] hover:bg-raise"
                onClick={() => {
                  setOpen(false)
                  setPwdOpen(true)
                }}
              >
                <Icon d={ICONS.gear} />
                修改密码
              </button>
              <button
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-[12px] text-danger hover:bg-raise"
                onClick={logout}
              >
                <Icon d={ICONS.logout} />
                退出登录
              </button>
            </div>
          </>
        )}
        <button
          className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-raise"
          onClick={() => setOpen((v) => !v)}
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand text-[11px] text-white">
            {(user?.nickname || user?.username || '?').slice(0, 1).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1 leading-tight">
            <span className="block truncate text-[12px]">{user?.nickname || user?.username || '账号'}</span>
            {isAdmin && <span className="block text-[10px] text-sub">管理员</span>}
          </span>
          <Icon d={ICONS.user} />
        </button>
      </div>

      <Modal open={pwdOpen} onClose={() => setPwdOpen(false)} title="修改密码">
        <div className="space-y-3">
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
              value={next2}
              onChange={(e) => setNext2(e.target.value)}
            />
            {next2 && next !== next2 && <p className="mt-1 text-[11px] text-danger">两次密码不一致</p>}
          </div>
          {error && <p className="rounded-lg bg-danger/10 px-3 py-2 text-[12px] text-danger">{error}</p>}
          <button
            className="btn btn-primary w-full"
            disabled={!current || !next || next !== next2 || busy}
            onClick={changePwd}
          >
            {busy ? '保存中…' : '保存新密码'}
          </button>
        </div>
      </Modal>

      <Modal
        open={switchOpen}
        onClose={() => setSwitchOpen(false)}
        title="切换账号"
        width={420}
        placement="top-right"
      >
        <div className="space-y-3">
          <p className="text-[12px] text-sub">本机登录过的账号可以直接切换，不用重新输入密码。</p>
          <div className="space-y-1">
            {accounts.map((a) => {
              const isCurrent = a.id === user?.id
              return (
                <div
                  key={a.id}
                  className="flex items-center gap-2 rounded-lg border border-line px-3 py-2"
                >
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand text-[11px] text-white">
                    {(a.nickname || a.username).slice(0, 1).toUpperCase()}
                  </span>
                  <span className="min-w-0 flex-1 leading-tight">
                    <span className="block truncate text-[13px]">{a.nickname || a.username}</span>
                    <span className="block text-[11px] text-sub">
                      @{a.username}
                      {a.role === 'admin' ? ' · 管理员' : ''}
                    </span>
                  </span>
                  {isCurrent ? (
                    <span className="text-[11px] text-sub">当前账号</span>
                  ) : (
                    <button
                      className="btn text-[12px]"
                      disabled={switchingId !== null}
                      onClick={() => switchTo(a.id)}
                    >
                      {switchingId === a.id ? '切换中…' : '切换'}
                    </button>
                  )}
                </div>
              )
            })}
            {others.length === 0 && (
              <p className="rounded-lg bg-raise px-3 py-2 text-[12px] leading-relaxed text-sub">
                本机还没有其他登录过的账号。点下方「登录其他账号」登录后，以后就能在两个账号之间一键切换。
              </p>
            )}
          </div>
          {switchError && (
            <p className="rounded-lg bg-danger/10 px-3 py-2 text-[12px] text-danger">{switchError}</p>
          )}
          <button
            className="btn w-full text-[12px]"
            disabled={switchingId !== null}
            onClick={loginAnother}
          >
            登录其他账号
          </button>
        </div>
      </Modal>
    </>
  )
}
