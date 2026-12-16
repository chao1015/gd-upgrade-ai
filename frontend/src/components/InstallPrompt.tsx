import { useEffect, useRef, useState } from 'react'
import { ICONS, Icon } from './ui'

/**
 * PWA 安装引导（底部浮条）：
 * - 安卓 Chrome / Edge / 桌面 Chrome：监听 beforeinstallprompt，拿到可用的安装事件后弹出「安装」按钮，
 *   点击直接触发浏览器原生安装框；
 * - iOS Safari：没有 beforeinstallprompt，改为提示「分享 → 添加到主屏幕」；
 * - 微信内置浏览器：不能安装 PWA，提示「在默认浏览器中打开」；
 * - 已在独立窗口（已安装）或 7 天内点过「以后再说」时不再出现。
 */
interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform?: string }>
}

type Mode = 'prompt' | 'ios' | 'ios-other' | 'wechat' | null

const DISMISS_KEY = 'zb-install-dismissed-at'
const INSTALLED_KEY = 'zb-installed'
const SNOOZE_MS = 7 * 24 * 3600 * 1000

function isStandalone(): boolean {
  return (
    window.matchMedia('(display-mode: standalone)').matches ||
    (window.navigator as Navigator & { standalone?: boolean }).standalone === true
  )
}

export default function InstallPrompt() {
  const [mode, setMode] = useState<Mode>(null)
  const [visible, setVisible] = useState(false)
  const deferredRef = useRef<BeforeInstallPromptEvent | null>(null)

  useEffect(() => {
    if (isStandalone()) return
    if (localStorage.getItem(INSTALLED_KEY) === '1') return
    const dismissedAt = Number(localStorage.getItem(DISMISS_KEY) || 0)
    if (dismissedAt && Date.now() - dismissedAt < SNOOZE_MS) return

    const ua = navigator.userAgent || ''
    const wechat = /MicroMessenger/i.test(ua)
    const ios =
      /iPad|iPhone|iPod/.test(ua) ||
      (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
    const iosSafari =
      ios && /Safari/i.test(ua) && !/CriOS|FxiOS|EdgiOS|OPiOS|MicroMessenger/i.test(ua)

    const onPrompt = (e: Event) => {
      e.preventDefault()
      deferredRef.current = e as BeforeInstallPromptEvent
      if (wechat) return
      setMode('prompt')
      setVisible(true)
    }
    const onInstalled = () => {
      localStorage.setItem(INSTALLED_KEY, '1')
      deferredRef.current = null
      setVisible(false)
      setMode(null)
    }
    window.addEventListener('beforeinstallprompt', onPrompt)
    window.addEventListener('appinstalled', onInstalled)

    let timer: number | undefined
    if (wechat) {
      timer = window.setTimeout(() => {
        setMode('wechat')
        setVisible(true)
      }, 1500)
    } else if (ios) {
      timer = window.setTimeout(() => {
        setMode(iosSafari ? 'ios' : 'ios-other')
        setVisible(true)
      }, 1500)
    }

    return () => {
      if (timer) window.clearTimeout(timer)
      window.removeEventListener('beforeinstallprompt', onPrompt)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  const dismiss = () => {
    setVisible(false)
    setMode(null)
    try {
      localStorage.setItem(DISMISS_KEY, String(Date.now()))
    } catch {
      /* 隐私模式下 localStorage 可能不可写，忽略 */
    }
  }

  const install = async () => {
    const ev = deferredRef.current
    if (!ev) {
      dismiss()
      return
    }
    try {
      await ev.prompt()
      const choice = await ev.userChoice
      deferredRef.current = null
      if (choice.outcome === 'accepted') {
        localStorage.setItem(INSTALLED_KEY, '1')
        setVisible(false)
        setMode(null)
      } else {
        dismiss()
      }
    } catch {
      dismiss()
    }
  }

  if (!visible || !mode) return null

  const shareIcon = (
    <svg
      viewBox="0 0 24 24"
      className="mx-0.5 inline h-3.5 w-3.5 align-[-3px]"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 15V3m0 0L8 7m4-4 4 4M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7" />
    </svg>
  )

  const title =
    mode === 'prompt'
      ? '把「专升本备考」装到桌面'
      : mode === 'ios'
        ? '安装到主屏幕'
        : mode === 'ios-other'
          ? '请用 Safari 打开本页'
          : '在浏览器中打开可安装到桌面'

  const desc =
    mode === 'prompt' ? (
      '像 App 一样全屏打开，不用每次输网址'
    ) : mode === 'ios' ? (
      <>
        点底部 {shareIcon} 分享按钮 → 选「添加到主屏幕」
      </>
    ) : mode === 'ios-other' ? (
      'iOS 仅 Safari 支持添加到主屏幕，请复制网址到 Safari 打开'
    ) : (
      '点右上角 ··· → 选择「在默认浏览器中打开」'
    )

  return (
    <div
      className="pointer-events-none fixed inset-x-0 bottom-0 z-50 flex justify-center px-3"
      style={{ paddingBottom: 'max(12px, env(safe-area-inset-bottom))' }}
      role="dialog"
      aria-label="安装应用提示"
    >
      <div className="pointer-events-auto flex w-full max-w-[540px] items-center gap-3 rounded-xl2 border border-line bg-surface p-3 shadow-xl">
        <img
          src="/icons/icon-192.png"
          alt=""
          className="h-11 w-11 shrink-0 rounded-[10px]"
          width={44}
          height={44}
        />
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-medium leading-snug text-ink">{title}</p>
          <p className="mt-0.5 text-[11px] leading-snug text-sub">{desc}</p>
        </div>

        {mode === 'prompt' && (
          <button className="btn btn-primary shrink-0 px-3.5 py-2 text-[13px]" onClick={install}>
            安装
          </button>
        )}

        {mode === 'prompt' ? (
          <button
            className="shrink-0 rounded-md p-1.5 text-sub hover:bg-raise"
            onClick={dismiss}
            aria-label="以后再说"
          >
            <Icon d={ICONS.x} />
          </button>
        ) : (
          <button className="btn shrink-0 px-3 py-1.5" onClick={dismiss}>
            知道了
          </button>
        )}
      </div>
    </div>
  )
}
