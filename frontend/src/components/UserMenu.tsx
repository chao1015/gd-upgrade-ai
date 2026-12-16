import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/auth'
import type { AuthUser } from '../api/auth'
import { notifyAuthChanged } from './Gate'
import { Icon, ICONS, Modal } from './ui'

/** 侧栏底部的账号卡片：点击展开菜单（退出 / 改密 / 管理后台）。 */
export default function UserMenu() {
  const navigate = useNavigate()
  const [user, setUser] = useState<AuthUser | null>(null)
  const [open, setOpen] = useState(false)
  const [pwdOpen, setPwdOpen] = useState(false)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [next2, setNext2] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    authApi.me().then(setUser).catch(() => undefined)
  }, [])

  const logout = async () => {
    await authApi.logout().catch(() => undefined)
    setOpen(false)
    notifyAuthChanged()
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
    </>
  )
}
