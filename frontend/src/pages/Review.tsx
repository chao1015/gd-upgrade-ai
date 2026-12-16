import { useEffect, useState } from 'react'
import { api, qs } from '../api/client'
import type { ReviewItem, Subject } from '../api/types'
import {
  Card,
  cx,
  Empty,
  ErrorBar,
  Loader,
  Progress,
  SectionTitle,
  subjectColor,
} from '../components/ui'

const RATINGS = [
  { r: 0, label: '完全不会', tone: 'danger', hint: '回到 1 天后' },
  { r: 1, label: '勉强想起', tone: 'warn', hint: '间隔小幅拉长' },
  { r: 2, label: '记得住', tone: 'brand', hint: '按难度系数拉长' },
  { r: 3, label: '很熟', tone: 'ok', hint: '间隔再乘 1.3' },
]

const STATE_LABEL: Record<string, string> = {
  new: '新卡',
  learning: '学习中',
  review: '复习中',
  relearning: '重学',
}

function fmtInterval(days: number) {
  if (days <= 0) return '今天'
  if (days < 1) return `${Math.max(1, Math.round(days * 24 * 60))} 分钟`
  if (days < 30) return `${Math.round(days)} 天`
  return `${Math.round(days / 30)} 个月`
}

export default function Review() {
  const [items, setItems] = useState<ReviewItem[]>([])
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [subjectId, setSubjectId] = useState<number | null>(null)
  const [index, setIndex] = useState(0)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [lastMsg, setLastMsg] = useState('')
  const [done, setDone] = useState(0)
  const [startTotal, setStartTotal] = useState(0)

  const load = () => {
    api
      .get<ReviewItem[]>(`/review/due${qs({ limit: 60, subject_id: subjectId })}`)
      .then((list) => {
        setItems(list)
        setIndex(0)
        setStartTotal((prev) => (prev === 0 ? list.length : prev))
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    api.get<Subject[]>('/subjects').then(setSubjects).catch(() => undefined)
  }, [])

  useEffect(load, [subjectId])

  const rate = async (rating: number) => {
    const item = items[index]
    if (!item) return
    try {
      const updated = await api.post<ReviewItem>(`/review/${item.id}/rate`, {
        rating,
        time_spent_ms: 0,
      })
      setLastMsg(
        rating === 0
          ? `「${updated.title.slice(0, 20)}」下次 ${fmtInterval(updated.interval_days)} 后再来`
          : `「${updated.title.slice(0, 20)}」下次 ${fmtInterval(updated.interval_days)} 后复习`,
      )
      setDone((d) => d + 1)
      const rest = items.filter((_, i) => i !== index)
      setItems(rest)
      setIndex((i) => Math.max(0, Math.min(i, rest.length - 1)))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const map: Record<string, number> = { '1': 0, '2': 1, '3': 2, '4': 3 }
      if (e.key in map) void rate(map[e.key])
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  if (loading) return <Loader />

  const current = items[index]
  const progress = startTotal ? done / startTotal : 0

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="今日复习"
        desc="按 SM-2 间隔重复排的。答错的知识点会缩短间隔，连续答对会拉长。键盘 1/2/3/4 可评分。"
        right={
          <select
            className="input w-auto"
            value={subjectId ?? ''}
            onChange={(e) => setSubjectId(e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">全部科目</option>
            {subjects.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        }
      />

      {startTotal > 0 && (
        <div>
          <div className="mb-1 flex justify-between text-[11px] text-sub">
            <span>
              已完成 {done} / {startTotal}
            </span>
            <span>剩余 {items.length}</span>
          </div>
          <Progress value={progress} tone={items.length === 0 ? 'ok' : 'brand'} />
        </div>
      )}

      {!current ? (
        <Empty
          text={
            done > 0
              ? `清完了 ${done} 张卡。今天没有更多到期内容。`
              : '今天没有到期的复习。答错题或学新知识点后会自动排进来。'
          }
        />
      ) : (
        <Card className="space-y-4">
          <div className="flex items-center gap-2 text-[11px] text-sub">
            <span
              className="inline-block h-1.5 w-1.5 rounded-full"
              style={{
                background: subjectColor(subjects.find((s) => s.id === current.subject_id)?.color),
              }}
            />
            <span>{subjects.find((s) => s.id === current.subject_id)?.name}</span>
            <span className="chip">{current.item_type === 'kp' ? '知识点' : '错题'}</span>
            <span className="chip">{STATE_LABEL[current.state] || current.state}</span>
            {current.reps > 0 && <span>已复习 {current.reps} 次</span>}
            {current.lapses > 0 && <span className="text-danger">遗忘 {current.lapses} 次</span>}
          </div>

          <div>
            <p className="text-[16px] font-medium leading-relaxed">{current.title}</p>
            <p className="mt-1 text-[12px] text-sub">{current.subtitle}</p>
          </div>

          <div className="rounded-lg bg-raise p-3 text-[12px] text-sub">
            先自己回想一遍：这个概念是什么、和哪些知识点相关、容易错在哪。想不起来就直接选「完全不会」，比硬猜有用。
          </div>

          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            {RATINGS.map((r) => (
              <button
                key={r.r}
                onClick={() => rate(r.r)}
                className={cx(
                  'flex flex-col items-start gap-0.5 rounded-lg border border-line px-3 py-2 text-left transition-colors hover:bg-raise',
                )}
              >
                <span className="text-[13px]">
                  <span className="mr-1 text-[11px] text-sub">{r.r + 1}</span>
                  {r.label}
                </span>
                <span className="text-[10.5px] text-sub">{r.hint}</span>
              </button>
            ))}
          </div>

          {lastMsg && <p className="text-[11.5px] text-ok">{lastMsg}</p>}

          <div className="flex items-center justify-between border-t border-line pt-3 text-[11.5px] text-sub">
            <span>
              今天计划复习 {startTotal} 张，已完成 {done} 张
            </span>
            <div className="flex gap-2">
              <button
                className="btn py-1 text-[12px]"
                onClick={() => setIndex(Math.max(0, index - 1))}
                disabled={index === 0}
              >
                上一张
              </button>
              <button
                className="btn py-1 text-[12px]"
                onClick={() => setIndex(Math.min(items.length - 1, index + 1))}
                disabled={index >= items.length - 1}
              >
                下一张
              </button>
            </div>
          </div>
        </Card>
      )}
    </div>
  )
}
