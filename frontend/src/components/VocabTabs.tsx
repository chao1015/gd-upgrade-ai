import { NavLink } from 'react-router-dom'
import { cx } from './ui'

const TABS = [
  { to: '/vocab', label: '词书管理', end: true },
  { to: '/vocab/study', label: '背单词' },
  { to: '/vocab/mistakes', label: '错词本' },
  { to: '/vocab/reading', label: '阅读训练' },
  { to: '/vocab/stats', label: '学习统计' },
]

export default function VocabTabs() {
  return (
    <div className="mb-4 flex flex-wrap gap-1 border-b border-line pb-1.5">
      {TABS.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end}
          className={({ isActive }) =>
            cx(
              'rounded-md px-3 py-1.5 text-[13px] transition-colors',
              isActive ? 'bg-brandsoft font-medium text-brand' : 'text-sub hover:bg-raise hover:text-ink',
            )
          }
        >
          {t.label}
        </NavLink>
      ))}
    </div>
  )
}
