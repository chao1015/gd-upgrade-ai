import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { authApi } from '../api/auth'
import { api } from '../api/client'
import type { AppConfig } from '../api/types'
import UserMenu from './UserMenu'
import { cx, ICONS, Icon } from './ui'

const NAV = [
  { to: '/', label: '仪表盘', icon: ICONS.home, end: true },
  { to: '/plan', label: '学习计划', icon: ICONS.calendar },
  { to: '/knowledge', label: '知识点', icon: ICONS.book },
  { to: '/questions', label: '题库', icon: ICONS.list },
  { to: '/ai/ocr', label: '图片识题', icon: ICONS.camera },
  { to: '/practice', label: '刷题', icon: ICONS.target },
  { to: '/exam', label: '模拟考试', icon: ICONS.paper },
  { to: '/mistakes', label: '错题本', icon: ICONS.flag },
  { to: '/vocab', label: '英语单词', icon: ICONS.vocab },
  { to: '/review', label: '复习', icon: ICONS.repeat },
  { to: '/materials', label: '网盘资料', icon: ICONS.folder },
  { to: '/exam-bank', label: '真题资料库', icon: ICONS.shield, adminOnly: true },
  { to: '/exam-bank/quality', label: '真题质量核验', icon: ICONS.target, adminOnly: true },
  { to: '/exam-bank/stats', label: '真题分析', icon: ICONS.chart, adminOnly: true },
  { to: '/stats', label: '数据', icon: ICONS.chart },
  { to: '/settings', label: '设置', icon: ICONS.gear },
]

function useDaysLeft() {
  const [days, setDays] = useState<number | null>(null)
  useEffect(() => {
    api
      .get<AppConfig>('/config')
      .then((c) => {
        const raw = c.exam?.date
        if (!raw) return
        const target = new Date(`${raw}T00:00:00`).getTime()
        setDays(Math.ceil((target - Date.now()) / 86400000))
      })
      .catch(() => undefined)
  }, [])
  return days
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-3 py-4">
      <div className="flex h-7 w-7 items-center justify-center rounded-md bg-brand text-[13px] font-medium text-white">
        升
      </div>
      <div className="leading-tight">
        <p className="text-[13px] font-medium">备考系统</p>
        <p className="text-[11px] text-sub">2027 广东专升本</p>
      </div>
    </div>
  )
}

export default function Layout() {
  const [open, setOpen] = useState(false)
  const [theme, setTheme] = useState(
    () => (localStorage.getItem('zb-theme') === 'dark' ? 'dark' : 'light'),
  )
  const [isAdmin, setIsAdmin] = useState(false)
  const days = useDaysLeft()
  const location = useLocation()

  useEffect(() => setOpen(false), [location.pathname])

  useEffect(() => {
    authApi
      .status()
      .then((s) => setIsAdmin(s.user?.role === 'admin'))
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('zb-theme', theme)
    window.dispatchEvent(new Event('zb-theme-change'))
  }, [theme])

  const navList = (
    <nav className="flex flex-col gap-0.5 px-2">
      {NAV.filter((item) => !item.adminOnly || isAdmin).map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          className={({ isActive }) =>
            cx(
              'flex items-center gap-2.5 rounded-md px-2.5 py-[7px] text-[13px] transition-colors',
              isActive ? 'bg-raise font-medium text-ink' : 'text-sub hover:bg-raise hover:text-ink',
            )
          }
        >
          <Icon d={item.icon} />
          {item.label}
        </NavLink>
      ))}
    </nav>
  )

  const footer = (
    <div className="mt-auto space-y-2 border-t border-line px-3 py-3">
      {days !== null && (
        <div className="rounded-lg bg-raise px-2.5 py-2">
          <p className="text-[11px] text-sub">距离考试</p>
          <p className="text-[15px] font-medium leading-tight">
            {days > 0 ? `${days} 天` : days === 0 ? '就是今天' : '已结束'}
          </p>
        </div>
      )}
      <button
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-[12px] text-sub hover:bg-raise"
        onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
      >
        <Icon d={theme === 'dark' ? ICONS.sun : ICONS.moon} />
        {theme === 'dark' ? '浅色模式' : '深色模式'}
      </button>
      <UserMenu />
    </div>
  )

  return (
    <div className="flex min-h-full">
      <aside className="sticky top-0 hidden h-screen w-[218px] shrink-0 flex-col border-r border-line md:flex">
        <Brand />
        {navList}
        {footer}
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 md:hidden" onClick={() => setOpen(false)}>
          <div className="absolute inset-0 bg-black/35" />
          <div
            className="relative flex h-full w-[240px] flex-col border-r border-line bg-app"
            onClick={(e) => e.stopPropagation()}
          >
            <Brand />
            {navList}
            {footer}
          </div>
        </div>
      )}

      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-app/90 px-3 py-2.5 backdrop-blur md:hidden">
          <button
            className="rounded-md p-1.5 hover:bg-raise"
            onClick={() => setOpen(true)}
            aria-label="打开菜单"
          >
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6">
              <path d="M4 7h16M4 12h16M4 17h16" strokeLinecap="round" />
            </svg>
          </button>
          <span className="text-[13px] font-medium">专升本 AI 备考</span>
          {days !== null && (
            <span className="ml-auto text-[12px] text-sub">{days > 0 ? `还有 ${days} 天` : '考试日'}</span>
          )}
        </header>

        <main className="mx-auto w-full max-w-[1120px] px-3.5 py-4 md:px-8 md:py-7">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
