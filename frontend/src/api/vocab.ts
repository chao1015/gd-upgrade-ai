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

/**
 * 打乱一轮背词队列：先按 word_id 去重（保留首次出现），再用 Fisher-Yates 洗牌。
 *
 * - 去重保证「每个单词只出现一次」，返回全部去重条目保证「全部覆盖」；
 * - 只改变顺序，不改动条目内容或数量，因此答题进度（按 word_id 提交）不受影响；
 * - 纯函数：不修改传入数组，调用方可放心用于状态更新。
 */
export function shuffleQueue<T extends { word_id: number }>(items: T[]): T[] {
  const unique: T[] = []
  const seen = new Set<number>()
  for (const item of items) {
    if (seen.has(item.word_id)) continue
    seen.add(item.word_id)
    unique.push(item)
  }
  for (let i = unique.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1))
    const tmp = unique[i]
    unique[i] = unique[j]
    unique[j] = tmp
  }
  return unique
}
