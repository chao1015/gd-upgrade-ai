import clsx from 'clsx'
import { type ReactNode, useEffect } from 'react'
import { createPortal } from 'react-dom'

export const cx = clsx

export function Icon({ d, className }: { d: string; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cx('h-4 w-4 shrink-0', className)}
    >
      <path d={d} />
    </svg>
  )
}

export const ICONS = {
  home: 'M3 10.5 12 3l9 7.5M5 9.5V21h14V9.5',
  book: 'M4 5.5A1.5 1.5 0 0 1 5.5 4H10v16H5.5A1.5 1.5 0 0 1 4 18.5zM20 5.5A1.5 1.5 0 0 0 18.5 4H14v16h4.5A1.5 1.5 0 0 0 20 18.5z',
  list: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
  target: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
  paper: 'M7 3h7l4 4v14H7zM14 3v4h4M9.5 12h6M9.5 16h4',
  flag: 'M5 21V4h9l-1 3 1 3H5',
  repeat: 'M4 10a8 8 0 0 1 13.5-4.5L21 9M21 4v5h-5M20 14a8 8 0 0 1-13.5 4.5L3 15M3 20v-5h5',
  chart: 'M4 20V10M10 20V4M16 20v-7M22 20H2',
  gear: 'M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4',
  plus: 'M12 5v14M5 12h14',
  check: 'M20 6 9 17l-5-5',
  x: 'M18 6 6 18M6 6l12 12',
  arrowLeft: 'M15 18l-6-6 6-6',
  arrowRight: 'M9 6l6 6-6 6',
  trash: 'M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13',
  edit: 'M4 20h4L20 8l-4-4L4 16v4z',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2',
  calendar: 'M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zM4 10h16M8 3v4M16 3v4',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3',
  play: 'M7 4l13 8-13 8z',
  flame: 'M12 3c3 4 5 6 5 9a5 5 0 0 1-10 0c0-1.5.7-2.8 1.6-4',
  moon: 'M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z',
  sun: 'M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19',
  vocab: 'M5 18 10 6l5 12M7 14h6M16 8h4M18 8v10',
  sparkle: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  camera: 'M4 8h3l1.5-2h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z',
  send: 'M4 12l16-8-6 8 6 8z',
  image: 'M4 5h16v14H4zM4 15l4-4 4 4 3-3 5 5M9 9.5a1 1 0 1 0 0-2 1 1 0 0 0 0 2z',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
  logout: 'M10 17l5-5-5-5M15 12H3M14 3h5a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1h-5',
  shield: 'M12 3 4 6v6c0 5 3.4 8.5 8 9 4.6-.5 8-4 8-9V6z',
  folder: 'M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z',
  external: 'M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5',
  swap: 'M7 4 3 8l4 4M3 8h15M17 20l4-4-4-4M21 16H6',
}

export function Card({
  className,
  children,
  ...rest
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cx('card p-4', className)} {...rest}>
      {children}
    </div>
  )
}

export function SectionTitle({
  title,
  desc,
  right,
}: {
  title: string
  desc?: string
  right?: ReactNode
}) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
      <div className="min-w-0">
        <h2 className="text-[15px] font-medium leading-tight">{title}</h2>
        {desc && <p className="mt-1 text-[12px] text-sub">{desc}</p>}
      </div>
      {right}
    </div>
  )
}

export function Empty({ text, action }: { text: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl2 border border-dashed border-line px-4 py-10 text-center">
      <p className="text-[13px] text-sub">{text}</p>
      {action}
    </div>
  )
}

export function Progress({
  value,
  className,
  tone = 'brand',
}: {
  value: number
  className?: string
  tone?: 'brand' | 'ok' | 'warn' | 'danger'
}) {
  const pct = Math.max(0, Math.min(1, value)) * 100
  const bg = { brand: 'bg-brand', ok: 'bg-ok', warn: 'bg-warn', danger: 'bg-danger' }[tone]
  return (
    <div className={cx('h-1.5 w-full overflow-hidden rounded-full bg-raise', className)}>
      <div className={cx('h-full rounded-full transition-all', bg)} style={{ width: `${pct}%` }} />
    </div>
  )
}

export function Stat({
  label,
  value,
  unit,
  hint,
  tone,
}: {
  label: string
  value: ReactNode
  unit?: string
  hint?: string
  tone?: 'ok' | 'warn' | 'danger'
}) {
  const toneCls =
    tone === 'ok' ? 'text-ok' : tone === 'warn' ? 'text-warn' : tone === 'danger' ? 'text-danger' : ''
  return (
    <div>
      <p className="text-[12px] text-sub">{label}</p>
      <p className={cx('mt-1 text-[22px] font-medium leading-none', toneCls)}>
        {value}
        {unit && <span className="ml-1 text-[12px] font-normal text-sub">{unit}</span>}
      </p>
      {hint && <p className="mt-1.5 text-[11px] text-sub">{hint}</p>}
    </div>
  )
}

export function Modal({
  open,
  onClose,
  title,
  children,
  width = 560,
  placement = 'center',
}: {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  width?: number
  /** center：居中弹窗；top-right：右上角浮层（更显眼、不遮挡主内容） */
  placement?: 'center' | 'top-right'
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null
  return createPortal(
    <div
      className={cx(
        'fixed inset-0 z-50 flex items-start overflow-y-auto bg-black/35 p-4',
        placement === 'top-right' ? 'justify-end md:p-5' : 'justify-center md:p-8',
      )}
      onMouseDown={onClose}
    >
      <div
        className={cx(
          'w-full rounded-xl2 border border-line bg-surface shadow-xl',
          placement === 'top-right' && 'md:mt-1',
        )}
        style={{ maxWidth: width }}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <h3 className="text-[14px] font-medium">{title}</h3>
          <button className="btn-ghost rounded p-1 hover:bg-raise" onClick={onClose} aria-label="关闭">
            <Icon d={ICONS.x} />
          </button>
        </div>
        <div className="max-h-[72vh] overflow-y-auto p-4">{children}</div>
      </div>
    </div>,
    document.body,
  )
}

export function Loader({ text = '加载中…' }: { text?: string }) {
  return <p className="py-10 text-center text-[13px] text-sub">{text}</p>
}

export function ErrorBar({ message }: { message: string }) {
  if (!message) return null
  return (
    <div className="mb-3 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-[12px] text-danger">
      {message}
    </div>
  )
}

export const SUBJECT_COLORS: Record<string, string> = {
  red: '#d44c47',
  blue: '#2383e2',
  amber: '#c07a12',
  teal: '#0f8a5f',
  purple: '#8a5cf5',
  pink: '#d6409f',
  gray: '#73726e',
  green: '#0f8a5f',
}

export function subjectColor(color?: string | null) {
  return SUBJECT_COLORS[color || 'blue'] || '#2383e2'
}
