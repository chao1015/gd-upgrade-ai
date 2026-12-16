export async function uploadFile<T>(path: string, file: File): Promise<T> {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch('/api' + path, { method: 'POST', body: fd })
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent('zb:unauthorized'))
  }
  if (!res.ok) {
    let msg = `上传失败（${res.status}）`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') msg = data.detail
      else if (Array.isArray(data.detail))
        msg = data.detail.map((d: { msg?: string }) => d.msg ?? '').filter(Boolean).join('；')
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  return (await res.json()) as T
}

export function speakWord(text: string, audioUrl?: string | null) {
  if (audioUrl) {
    try {
      const audio = new Audio(audioUrl)
      audio.play().catch(() => synth(text))
      return
    } catch {
      /* fallthrough */
    }
  }
  synth(text)
}

function synth(text: string) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return
  try {
    const u = new SpeechSynthesisUtterance(text)
    u.lang = 'en-US'
    u.rate = 0.9
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(u)
  } catch {
    /* ignore */
  }
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}
