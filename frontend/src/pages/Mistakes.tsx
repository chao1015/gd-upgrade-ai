import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { type AiPanelContext } from '../api/ai'
import { api, qs } from '../api/client'
import type { MistakeItem, Session, Subject } from '../api/types'
import AiPanel from '../components/AiPanel'
import {
  Card,
  cx,
  Empty,
  ErrorBar,
  Icon,
  ICONS,
  Loader,
  SectionTitle,
  subjectColor,
} from '../components/ui'

const REASONS = ['概念不清', '计算失误', '审题错误', '记忆混淆', '选项看错', '时间不够', '蒙的']

export default function Mistakes() {
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [subjectId, setSubjectId] = useState<number | null>(null)
  const [status, setStatus] = useState('open')
  const [keyword, setKeyword] = useState('')
  const [data, setData] = useState<{ total: number; items: MistakeItem[] }>({
    total: 0,
    items: [],
  })
  const [picked, setPicked] = useState<number[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiCtx, setAiCtx] = useState<AiPanelContext | null>(null)
  const nav = useNavigate()

  useEffect(() => {
    api.get<Subject[]>('/subjects').then(setSubjects).catch(() => undefined)
  }, [])

  const load = () => {
    api
      .get<{ total: number; items: MistakeItem[] }>(
        `/mistakes${qs({ status, subject_id: subjectId, keyword })}`,
      )
      .then((res) => {
        setData(res)
        setPicked([])
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(load, [status, subjectId, keyword])

  const patch = async (id: number, body: Record<string, unknown>) => {
    try {
      await api.patch(`/mistakes/${id}`, body)
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const retry = async (ids: number[]) => {
    if (!ids.length) return
    setBusy(true)
    setError('')
    try {
      const s = await api.post<Session>('/practice/sessions', {
        mode: 'mistake_retry',
        title: '错题重做',
        question_ids: ids,
        count: ids.length,
        order: 'random',
      })
      nav(`/practice?session=${s.id}`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (loading) return <Loader />

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="错题本"
        desc="答错自动收录。标记「已解决」要确认自己真的会了，不是记住了选项。"
        right={
          <button
            className="btn btn-primary"
            disabled={!picked.length || busy}
            onClick={() => retry(picked)}
          >
            重做选中（{picked.length}）
          </button>
        }
      />

      <Card className="flex flex-wrap items-center gap-2 py-2.5">
        <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">待解决</option>
          <option value="resolved">已解决</option>
          <option value="all">全部</option>
        </select>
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
        <input
          className="input min-w-[160px] flex-1"
          placeholder="搜索题干"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
        />
        <span className="text-[12px] text-sub">{data.total} 条</span>
      </Card>

      {data.items.length === 0 ? (
        <Empty
          text={
            status === 'open'
              ? '没有待解决的错题。保持住。'
              : '这里还没有记录。答错的题会自动进来。'
          }
        />
      ) : (
        <div className="space-y-2">
          {data.items.map((m) => (
            <Card key={m.id} className="space-y-2">
              <div className="flex items-start gap-3">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={picked.includes(m.question_id)}
                  onChange={(e) =>
                    setPicked(
                      e.target.checked
                        ? [...picked, m.question_id]
                        : picked.filter((x) => x !== m.question_id),
                    )
                  }
                />
                <div className="min-w-0 flex-1">
                  <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-sub">
                    <span
                      className="inline-block h-1.5 w-1.5 rounded-full"
                      style={{
                        background: subjectColor(
                          subjects.find((s) => s.id === m.subject_id)?.color,
                        ),
                      }}
                    />
                    <span>{subjects.find((s) => s.id === m.subject_id)?.name || '科目'}</span>
                    <span>· 错过 {m.wrong_count} 次</span>
                    <span>· {new Date(m.last_wrong_at).toLocaleDateString('zh-CN')}</span>
                    {m.status === 'resolved' && <span className="chip text-ok">已解决</span>}
                  </div>
                  <p className="text-[13px] leading-relaxed">{m.question?.stem}</p>
                  {m.last_wrong_answer && (
                    <p className="mt-1 text-[11.5px] text-danger">
                      上次错答：{m.last_wrong_answer || '（空）'}
                    </p>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <select
                      className="input w-auto py-1 text-[12px]"
                      value={m.error_reason || ''}
                      onChange={(e) => patch(m.id, { error_reason: e.target.value })}
                    >
                      <option value="">标记错误原因</option>
                      {REASONS.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                    <button className="btn py-1 text-[12px]" onClick={() => retry([m.question_id])}>
                      重做这题
                    </button>
                    <button
                      className="btn py-1 text-[12px] text-brand"
                      onClick={() => {
                        setAiCtx({
                          mode: 'mistake',
                          mistakeId: m.id,
                          hint: m.question?.stem?.slice(0, 90),
                        })
                        setAiOpen(true)
                      }}
                    >
                      <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" /> AI 错因分析
                    </button>
                    {m.status === 'open' ? (
                      <button
                        className="btn py-1 text-[12px] text-ok"
                        onClick={() => patch(m.id, { status: 'resolved' })}
                      >
                        标记已解决
                      </button>
                    ) : (
                      <button
                        className="btn py-1 text-[12px]"
                        onClick={() => patch(m.id, { status: 'open' })}
                      >
                        重新打开
                      </button>
                    )}
                    <button
                      className="btn btn-ghost px-1.5 py-1 text-danger"
                      onClick={async () => {
                        if (!confirm('从错题本移除？题目本身不会被删除。')) return
                        await api.del(`/mistakes/${m.id}`)
                        load()
                      }}
                    >
                      <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}

      <AiPanel
        open={aiOpen}
        context={aiCtx}
        onClose={() => setAiOpen(false)}
        onDone={load}
      />
    </div>
  )
}
