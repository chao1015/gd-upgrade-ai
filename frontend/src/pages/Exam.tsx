import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, qs } from '../api/client'
import type { ExamDetail, ExamMeta, ExamReport, Subject, SuggestItem } from '../api/types'
import Markdown from '../components/Markdown'
import {
  Card,
  cx,
  Empty,
  ErrorBar,
  Icon,
  ICONS,
  Loader,
  Modal,
  Progress,
  SectionTitle,
  subjectColor,
} from '../components/ui'

const TYPE_LABEL: Record<string, string> = {
  single: '单选',
  multiple: '多选',
  judge: '判断',
  fill: '填空',
  code: '编程',
  subjective: '主观',
}

type Phase = 'list' | 'setup' | 'running' | 'result'

function clock(sec: number): string {
  const s = Math.max(0, sec)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = s % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(ss).padStart(2, '0')}`
  return `${m}:${String(ss).padStart(2, '0')}`
}

function fmtDate(raw?: string | null): string {
  if (!raw) return '—'
  const d = new Date(raw)
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(
    d.getMinutes(),
  ).padStart(2, '0')}`
}

export default function Exam() {
  const [phase, setPhase] = useState<Phase>('list')
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [history, setHistory] = useState<ExamMeta[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  // 组卷
  const [subjectId, setSubjectId] = useState<number | null>(null)
  const [items, setItems] = useState<SuggestItem[]>([])
  const [notes, setNotes] = useState<string[]>([])
  const [fullScore, setFullScore] = useState(100)
  const [duration, setDuration] = useState(120)

  // 考试中
  const [exam, setExam] = useState<ExamDetail | null>(null)
  const [answers, setAnswers] = useState<Record<number, string>>({})
  const [left, setLeft] = useState<number | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [cardOpen, setCardOpen] = useState(false)
  const [report, setReport] = useState<ExamReport | null>(null)
  const timers = useRef<Record<number, number>>({})
  const submitting = useRef(false)
  const tabInit = useRef(false)
  const refs = useRef<Record<number, HTMLDivElement | null>>({})
  const [params, setParams] = useSearchParams()

  // ?tab=setup 直接进组卷页，刷新和分享链接都不会掉回列表
  useEffect(() => {
    if (tabInit.current) return
    if (params.get('tab') === 'setup') {
      tabInit.current = true
      setPhase('setup')
    }
  }, [params])

  const loadHistory = useCallback(() => {
    api
      .get<ExamMeta[]>('/exams?limit=30')
      .then(setHistory)
      .catch((e: Error) => setError(e.message))
  }, [])

  useEffect(() => {
    api
      .get<Subject[]>('/subjects')
      .then((list) => {
        setSubjects(list)
        // ?subject=4 可以直接落到某个科目，从科目页跳过来时用得上
        const want = Number(new URLSearchParams(window.location.search).get('subject'))
        const hit = want ? list.find((s) => s.id === want) : undefined
        if (hit) setSubjectId(hit.id)
        else if (list.length) setSubjectId(list[0].id)
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
    loadHistory()
  }, [loadHistory])

  // 刷新 / 从历史进入进行中的试卷
  useEffect(() => {
    const id = params.get('id')
    if (!id) return
    api
      .get<ExamDetail>(`/exams/${id}`)
      .then((d) => {
        if (d.status === 'ongoing') {
          enterRunning(d)
        } else if (d.status === 'graded') {
          setExam(d)
          setReport(d.report || null)
          setPhase('result')
        } else {
          setError('这张卷还没开始或已作废')
        }
      })
      .catch((e: Error) => setError(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params])

  const enterRunning = (d: ExamDetail) => {
    setExam(d)
    setReport(null)
    const init: Record<number, string> = {}
    d.items.forEach((it) => {
      init[it.question_id] = it.user_answer || ''
    })
    setAnswers(init)
    setLeft(d.seconds_left ?? d.duration_min * 60)
    setPhase('running')
    setParams({ id: String(d.id) }, { replace: true })
  }

  const loadSuggest = async (sid: number) => {
    setBusy(true)
    setError('')
    try {
      const s = await api.get<{
        subject_full_score: number
        duration_min: number
        items: SuggestItem[]
        notes: string[]
      }>(`/exams/suggest${qs({ subject_id: sid })}`)
      setItems(s.items)
      setNotes(s.notes)
      setFullScore(s.subject_full_score)
      setDuration(s.duration_min)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (phase === 'setup' && subjectId) void loadSuggest(subjectId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, subjectId])

  const paperTotal = useMemo(
    () => items.reduce((sum, i) => sum + i.count * i.per_score, 0),
    [items],
  )
  const paperCount = useMemo(() => items.reduce((sum, i) => sum + i.count, 0), [items])

  const scaleToFull = () => {
    if (!paperTotal) return
    const k = fullScore / paperTotal
    setItems((prev) =>
      prev.map((i) => ({ ...i, per_score: Math.max(0.5, Math.round(i.per_score * k * 2) / 2) })),
    )
  }

  const createExam = async () => {
    if (!subjectId) return
    const blueprint = items
      .filter((i) => i.count > 0)
      .map((i) => ({ type: i.type, count: i.count, per_score: i.per_score }))
    if (!blueprint.length) {
      setError('至少要选一种题型')
      return
    }
    setBusy(true)
    setError('')
    try {
      const created = await api.post<ExamMeta>('/exams', {
        subject_id: subjectId,
        duration_min: duration,
        blueprint,
      })
      await api.post(`/exams/${created.id}/start`)
      const started = await api.get<ExamDetail>(`/exams/${created.id}`)
      enterRunning(started)
      loadHistory()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const resume = async (meta: ExamMeta) => {
    setError('')
    try {
      if (meta.status === 'draft') {
        await api.post(`/exams/${meta.id}/start`)
        const d = await api.get<ExamDetail>(`/exams/${meta.id}`)
        enterRunning(d)
        return
      }
      const d = await api.get<ExamDetail>(`/exams/${meta.id}`)
      if (d.status === 'ongoing') enterRunning(d)
      else if (d.status === 'graded') {
        setExam(d)
        setReport(d.report || null)
        setPhase('result')
        setParams({ id: String(d.id) }, { replace: true })
      }
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const persist = (qid: number, value: string) => {
    if (!exam) return
    const prev = timers.current[qid]
    if (prev) window.clearTimeout(prev)
    timers.current[qid] = window.setTimeout(() => {
      api
        .post(`/exams/${exam.id}/answer`, { question_id: qid, answer: value })
        .catch((e: Error) => setError(e.message))
    }, 500)
  }

  const setAnswer = (qid: number, value: string) => {
    setAnswers((prev) => ({ ...prev, [qid]: value }))
    persist(qid, value)
  }

  const doSubmit = useCallback(async () => {
    if (!exam || submitting.current) return
    submitting.current = true
    setBusy(true)
    setError('')
    try {
      // 交卷前把还没落库的答案刷一遍，别让最后几秒白答
      await Promise.all(
        Object.entries(answers).map(([qid, value]) =>
          api
            .post(`/exams/${exam.id}/answer`, { question_id: Number(qid), answer: value })
            .catch(() => undefined),
        ),
      )
      const done = await api.post<ExamDetail>(`/exams/${exam.id}/submit`)
      setExam(done)
      setReport(done.report || null)
      setPhase('result')
      setLeft(null)
      loadHistory()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      submitting.current = false
      setBusy(false)
      setConfirmOpen(false)
    }
  }, [exam, answers, loadHistory])

  useEffect(() => {
    if (phase !== 'running' || left === null) return
    if (left <= 0) {
      void doSubmit()
      return
    }
    const t = window.setTimeout(() => setLeft((v) => (v === null ? null : v - 1)), 1000)
    return () => window.clearTimeout(t)
  }, [phase, left, doSubmit])

  const rateSubjective = async (qid: number, rating: number) => {
    if (!exam) return
    try {
      const d = await api.post<ExamDetail>(`/exams/${exam.id}/subjective`, {
        question_id: qid,
        rating,
      })
      setExam(d)
      setReport(d.report || null)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const backToList = () => {
    setPhase('list')
    setExam(null)
    setReport(null)
    setParams({}, { replace: true })
    loadHistory()
  }

  const answeredCount = exam
    ? exam.items.filter((it) => (answers[it.question_id] || '').trim()).length
    : 0

  if (loading) return <Loader />

  // ---------------------------------------------------------------- 列表
  if (phase === 'list') {
    return (
      <div className="space-y-4">
        <ErrorBar message={error} />
        <SectionTitle
          title="模拟考试"
          desc="整卷限时，交卷才判分。练的是时间分配和心态，不是刷题量。"
          right={
            <button className="btn btn-primary" onClick={() => setPhase('setup')}>
              <Icon d={ICONS.plus} className="h-3.5 w-3.5" /> 组新卷
            </button>
          }
        />

        {history.length === 0 ? (
          <Empty
            text="还没考过。第一次先按题库现有的题型分布组一套，把节奏找出来。"
            action={
              <button className="btn btn-primary" onClick={() => setPhase('setup')}>
                组一套
              </button>
            }
          />
        ) : (
          <div className="space-y-2">
            {history.map((e) => {
              const rate = e.total_score ? Math.round((e.score / e.total_score) * 1000) / 10 : 0
              const passed = e.status === 'graded'
              return (
                <Card
                  key={e.id}
                  className="flex flex-wrap items-center gap-3 hover:border-line/80"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13px] font-medium">{e.title}</p>
                    <p className="mt-0.5 text-[11px] text-sub">
                      {e.question_count} 题 · 满分 {e.total_score} · {e.duration_min} 分钟 ·{' '}
                      {fmtDate(e.submitted_at || e.started_at || e.created_at)}
                    </p>
                  </div>
                  {passed ? (
                    <div className="text-right">
                      <p className="text-[15px] font-medium">
                        {e.score}
                        <span className="text-[11px] font-normal text-sub">/{e.total_score}</span>
                      </p>
                      <p className="text-[11px] text-sub">得分率 {rate}%</p>
                    </div>
                  ) : (
                    <span className="chip">
                      {e.status === 'ongoing' ? '进行中' : e.status === 'draft' ? '未开始' : '已作废'}
                    </span>
                  )}
                  <button className="btn" onClick={() => void resume(e)}>
                    {passed ? '看报告' : '继续'}
                  </button>
                </Card>
              )
            })}
          </div>
        )}
      </div>
    )
  }

  // ---------------------------------------------------------------- 组卷
  if (phase === 'setup') {
    return (
      <div className="space-y-4">
        <ErrorBar message={error} />
        <SectionTitle
          title="组卷"
          desc="结构按你题库的实际分布给建议。想按真题卷面练，就把题数和分值照真题改一次。"
          right={
            <button className="btn" onClick={() => setPhase('list')}>
              返回
            </button>
          }
        />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card className="space-y-4 lg:col-span-2">
            <div>
              <label className="label">科目</label>
              <div className="flex flex-wrap gap-1.5">
                {subjects.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => setSubjectId(s.id)}
                    className={cx(
                      'rounded-md border px-2.5 py-1 text-[12px]',
                      subjectId === s.id
                        ? 'border-brand bg-brandsoft text-brand'
                        : 'border-line text-sub hover:bg-raise',
                    )}
                  >
                    <span
                      className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full align-middle"
                      style={{ background: subjectColor(s.color) }}
                    />
                    {s.name}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label className="label mb-0">试卷结构</label>
                <button
                  className="text-[12px] text-brand"
                  onClick={() => subjectId && void loadSuggest(subjectId)}
                >
                  重新建议
                </button>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[420px] text-[12px]">
                  <thead>
                    <tr className="text-left text-sub">
                      <th className="pb-1.5 font-normal">题型</th>
                      <th className="pb-1.5 font-normal">题库可用</th>
                      <th className="pb-1.5 font-normal">题数</th>
                      <th className="pb-1.5 font-normal">每题分值</th>
                      <th className="pb-1.5 text-right font-normal">小计</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((it, i) => (
                      <tr key={it.type} className="border-t border-line">
                        <td className="py-1.5">{it.label}</td>
                        <td className="py-1.5 text-sub">{it.available}</td>
                        <td className="py-1.5">
                          <input
                            type="number"
                            min={0}
                            max={it.available}
                            className="input h-7 w-16 px-2 py-0"
                            value={it.count}
                            onChange={(ev) =>
                              setItems((prev) =>
                                prev.map((x, k) =>
                                  k === i
                                    ? {
                                        ...x,
                                        count: Math.max(
                                          0,
                                          Math.min(it.available, Number(ev.target.value) || 0),
                                        ),
                                      }
                                    : x,
                                ),
                              )
                            }
                          />
                        </td>
                        <td className="py-1.5">
                          <input
                            type="number"
                            min={0.5}
                            step={0.5}
                            className="input h-7 w-16 px-2 py-0"
                            value={it.per_score}
                            onChange={(ev) =>
                              setItems((prev) =>
                                prev.map((x, k) =>
                                  k === i
                                    ? { ...x, per_score: Number(ev.target.value) || 0 }
                                    : x,
                                ),
                              )
                            }
                          />
                        </td>
                        <td className="py-1.5 text-right">{it.count * it.per_score}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 rounded-lg bg-raise px-3 py-2">
              <div className="text-[12px]">
                <span className="text-sub">本卷 </span>
                <span className="font-medium">{paperCount}</span>
                <span className="text-sub"> 题，卷面 </span>
                <span className="font-medium">{paperTotal}</span>
                <span className="text-sub"> 分</span>
              </div>
              <div className="text-[12px] text-sub">
                科目满分 {fullScore} 分
                {Math.abs(paperTotal - fullScore) >= 0.5 && (
                  <span className="ml-1 text-warn">（不一致）</span>
                )}
              </div>
              <button
                className="ml-auto btn h-7 px-2 text-[12px]"
                onClick={scaleToFull}
                disabled={!paperTotal}
              >
                按满分缩放分值
              </button>
            </div>

            <div>
              <label className="label">限时（分钟）</label>
              <input
                type="number"
                min={5}
                max={300}
                className="input max-w-[160px]"
                value={duration}
                onChange={(e) => setDuration(Number(e.target.value) || 120)}
              />
              <p className="mt-1 text-[11px] text-sub">
                默认取科目的考试时长。真实考试就是这个时长，别为了做完而加时间。
              </p>
            </div>

            <button
              className="btn btn-primary w-full"
              onClick={createExam}
              disabled={busy || !subjectId || paperCount === 0}
            >
              {busy ? '组卷中…' : '开始考试'}
            </button>
          </Card>

          <Card className="space-y-2">
            <SectionTitle title="这份卷子怎么来的" />
            <ul className="space-y-1.5 text-[12px] leading-relaxed text-sub">
              {notes.map((n, i) => (
                <li key={i}>· {n}</li>
              ))}
            </ul>
            <div className="mt-3 border-t border-line pt-2">
              <p className="mb-1 text-[11px] text-sub">考试期间</p>
              <ul className="space-y-1 text-[12px] text-sub">
                <li>· 答案随时可改，交卷前不提示对错</li>
                <li>· 编程题不给试运行，和真考一致</li>
                <li>· 倒计时归零自动交卷</li>
              </ul>
            </div>
          </Card>
        </div>
      </div>
    )
  }

  // ---------------------------------------------------------------- 考试中
  if (phase === 'running' && exam) {
    const questions = exam.items.filter((i) => i.question)
    return (
      <div className="space-y-3">
        <div className="sticky top-0 z-20 -mx-3.5 flex flex-wrap items-center gap-2 border-b border-line bg-app/95 px-3.5 py-2 backdrop-blur md:-mx-8 md:px-8">
          <span
            className={cx(
              'flex items-center gap-1 text-[13px] font-medium tabular-nums',
              left !== null && left <= 300 ? 'text-danger' : '',
            )}
          >
            <Icon d={ICONS.clock} className="h-3.5 w-3.5" />
            {left === null ? '--:--' : clock(left)}
          </span>
          <span className="text-[12px] text-sub">
            已答 {answeredCount}/{questions.length}
          </span>
          <div className="ml-auto flex items-center gap-2">
            <button className="btn h-7 px-2 text-[12px] lg:hidden" onClick={() => setCardOpen(true)}>
              答题卡
            </button>
            <button className="btn btn-primary h-7 px-2.5 text-[12px]" onClick={() => setConfirmOpen(true)}>
              交卷
            </button>
          </div>
        </div>

        <Progress value={questions.length ? answeredCount / questions.length : 0} />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_190px]">
          <div className="space-y-3">
            {questions.map((it, idx) => {
              const q = it.question!
              const value = answers[it.question_id] || ''
              const options = Array.isArray(q.options) ? q.options : []
              const isMulti = q.type === 'multiple'
              return (
                <div
                  key={it.question_id}
                  ref={(el) => {
                    refs.current[it.question_id] = el
                  }}
                  className="card p-4"
                >
                  <div className="mb-2 flex items-center gap-2 text-[11px] text-sub">
                    <span className="font-medium text-ink">第 {idx + 1} 题</span>
                    <span className="chip">{TYPE_LABEL[q.type] || q.type}</span>
                    <span>{it.score} 分</span>
                    {value.trim() && <span className="ml-auto text-ok">已答</span>}
                  </div>
                  <Markdown className="text-[14px] leading-relaxed">{q.stem}</Markdown>

                  {['single', 'multiple', 'judge'].includes(q.type) && (
                    <div className="mt-3 space-y-1.5">
                      {options.map((o) => {
                        const chosen = isMulti ? value.split('').includes(o.key) : value === o.key
                        return (
                          <button
                            key={o.key}
                            onClick={() => {
                              if (isMulti) {
                                const set = new Set(value.split('').filter(Boolean))
                                if (set.has(o.key)) set.delete(o.key)
                                else set.add(o.key)
                                setAnswer(it.question_id, [...set].sort().join(''))
                              } else {
                                setAnswer(it.question_id, o.key)
                              }
                            }}
                            className={cx(
                              'flex w-full items-start gap-2.5 rounded-lg border px-3 py-2 text-left text-[13px]',
                              chosen ? 'border-brand bg-brandsoft' : 'border-line hover:bg-raise',
                            )}
                          >
                            <span
                              className={cx(
                                'mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded text-[11px]',
                                chosen ? 'bg-brand text-white' : 'bg-raise text-sub',
                              )}
                            >
                              {o.key}
                            </span>
                            <span className="flex-1 leading-relaxed">{o.text}</span>
                          </button>
                        )
                      })}
                    </div>
                  )}

                  {q.type === 'fill' && (
                    <input
                      className="input mt-3"
                      placeholder="输入答案"
                      value={value}
                      onChange={(e) => setAnswer(it.question_id, e.target.value)}
                    />
                  )}

                  {q.type === 'code' && (
                    <textarea
                      className="input mt-3 min-h-[200px] font-mono text-[12.5px] leading-relaxed"
                      placeholder={'#include <stdio.h>\n\nint main(void) {\n    return 0;\n}'}
                      value={value}
                      onChange={(e) => setAnswer(it.question_id, e.target.value)}
                    />
                  )}

                  {q.type === 'subjective' && (
                    <textarea
                      className="input mt-3 min-h-[130px]"
                      placeholder="写下你的答案，交卷后自评"
                      value={value}
                      onChange={(e) => setAnswer(it.question_id, e.target.value)}
                    />
                  )}
                </div>
              )
            })}
            <button className="btn btn-primary w-full" onClick={() => setConfirmOpen(true)}>
              交卷
            </button>
          </div>

          <div className="hidden lg:block">
            <div className="card sticky top-14 p-3">
              <p className="mb-2 text-[11px] text-sub">答题卡</p>
              <div className="grid grid-cols-5 gap-1">
                {questions.map((it, idx) => {
                  const done = (answers[it.question_id] || '').trim()
                  return (
                    <button
                      key={it.question_id}
                      onClick={() =>
                        refs.current[it.question_id]?.scrollIntoView({
                          behavior: 'smooth',
                          block: 'center',
                        })
                      }
                      className={cx(
                        'h-7 rounded text-[11px]',
                        done ? 'bg-brand text-white' : 'bg-raise text-sub hover:bg-line',
                      )}
                    >
                      {idx + 1}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>
        </div>

        <Modal open={cardOpen} onClose={() => setCardOpen(false)} title="答题卡">
          <div className="grid grid-cols-6 gap-1.5">
            {questions.map((it, idx) => {
              const done = (answers[it.question_id] || '').trim()
              return (
                <button
                  key={it.question_id}
                  onClick={() => {
                    setCardOpen(false)
                    setTimeout(
                      () =>
                        refs.current[it.question_id]?.scrollIntoView({
                          behavior: 'smooth',
                          block: 'center',
                        }),
                      60,
                    )
                  }}
                  className={cx(
                    'h-8 rounded text-[12px]',
                    done ? 'bg-brand text-white' : 'bg-raise text-sub',
                  )}
                >
                  {idx + 1}
                </button>
              )
            })}
          </div>
        </Modal>

        <Modal open={confirmOpen} onClose={() => setConfirmOpen(false)} title="确认交卷？">
          <p className="text-[13px] leading-relaxed">
            已答 {answeredCount}/{questions.length} 题，
            还有 <span className="font-medium">{questions.length - answeredCount}</span> 题空着。
            交卷后不能再改。
          </p>
          <ErrorBar message={error} />
          <div className="mt-4 flex justify-end gap-2">
            <button className="btn" onClick={() => setConfirmOpen(false)}>
              继续答
            </button>
            <button className="btn btn-primary" onClick={() => void doSubmit()} disabled={busy}>
              {busy ? '判分中…' : '确认交卷'}
            </button>
          </div>
        </Modal>
      </div>
    )
  }

  // ---------------------------------------------------------------- 报告
  if (phase === 'result' && exam) {
    const r = report
    if (!r) return <Loader />
    const over = r.duration_sec > r.duration_limit_sec
    return (
      <div className="space-y-4">
        <SectionTitle
          title="考试报告"
          desc={exam.title}
          right={
            <div className="flex gap-2">
              <button className="btn" onClick={backToList}>
                全部记录
              </button>
              <button className="btn btn-primary" onClick={() => setPhase('setup')}>
                再考一套
              </button>
            </div>
          }
        />

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Card>
            <p className="text-[12px] text-sub">得分</p>
            <p className="mt-1 text-[24px] font-medium leading-none">
              {r.score}
              <span className="ml-1 text-[12px] font-normal text-sub">/ {r.total_score}</span>
            </p>
            <p className="mt-1.5 text-[11px] text-sub">得分率 {r.rate}%</p>
          </Card>
          <Card>
            <p className="text-[12px] text-sub">正确</p>
            <p className="mt-1 text-[24px] font-medium leading-none">{r.correct_count}</p>
            <p className="mt-1.5 text-[11px] text-sub">
              共 {r.question_count} 题，答了 {r.answered_count} 题
            </p>
          </Card>
          <Card>
            <p className="text-[12px] text-sub">用时</p>
            <p className={cx('mt-1 text-[24px] font-medium leading-none', over && 'text-danger')}>
              {clock(r.duration_sec)}
            </p>
            <p className="mt-1.5 text-[11px] text-sub">
              限时 {clock(r.duration_limit_sec)}
              {r.overtime && ' · 超时交卷'}
            </p>
          </Card>
          <Card>
            <p className="text-[12px] text-sub">对比上次</p>
            {r.compare ? (
              <>
                <p
                  className={cx(
                    'mt-1 text-[24px] font-medium leading-none',
                    r.compare.delta > 0 ? 'text-ok' : r.compare.delta < 0 ? 'text-danger' : '',
                  )}
                >
                  {r.compare.delta > 0 ? '+' : ''}
                  {r.compare.delta}
                  <span className="ml-1 text-[12px] font-normal text-sub">分</span>
                </p>
                <p className="mt-1.5 truncate text-[11px] text-sub">{r.compare.title}</p>
              </>
            ) : (
              <p className="mt-1 text-[13px] text-sub">这是这个科目的第一套</p>
            )}
          </Card>
        </div>

        <Card>
          <p className="text-[13px] leading-relaxed">{r.advice}</p>
        </Card>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card>
            <SectionTitle title="各题型得分" />
            <div className="space-y-2.5">
              {r.by_type.map((t) => {
                const pct = t.full_score ? t.score / t.full_score : 0
                return (
                  <div key={t.type}>
                    <div className="mb-1 flex items-center justify-between text-[12px]">
                      <span>
                        {t.label}
                        <span className="ml-1.5 text-sub">
                          {t.correct}/{t.count} 对
                        </span>
                      </span>
                      <span className={cx('tabular-nums', pct < 0.6 && 'text-danger')}>
                        {t.score}/{t.full_score}
                      </span>
                    </div>
                    <Progress value={pct} tone={pct >= 0.8 ? 'ok' : pct >= 0.6 ? 'brand' : 'danger'} />
                  </div>
                )
              })}
            </div>
          </Card>

          <Card>
            <SectionTitle title="错得最多的知识点" desc="按这套卷里的失分排的" />
            {r.by_node.filter((n) => n.wrong > 0).length === 0 ? (
              <p className="text-[12px] text-sub">没有错题。</p>
            ) : (
              <div className="space-y-2">
                {r.by_node
                  .filter((n) => n.wrong > 0)
                  .slice(0, 6)
                  .map((n) => (
                    <div key={n.node_id} className="flex items-center gap-2 text-[12px]">
                      <span className="min-w-0 flex-1 truncate">{n.title}</span>
                      <span className="shrink-0 text-danger">错 {n.wrong}</span>
                      <span className="shrink-0 text-sub">
                        失 {Math.round((n.full_score - n.score) * 10) / 10} 分
                      </span>
                    </div>
                  ))}
              </div>
            )}
          </Card>
        </div>

        {r.pending_subjective > 0 && (
          <Card>
            <SectionTitle
              title={`还有 ${r.pending_subjective} 道主观题没判`}
              desc="自评之后总分才算准。不会 / 半会 / 会，分别按 0 / 50% / 100% 给分。"
            />
            <div className="space-y-2">
              {exam.items
                .filter((it) => it.question?.type === 'subjective')
                .map((it) => {
                  const rated = exam.reveal?.find((x) => x.question_id === it.question_id)
                  return (
                    <div key={it.question_id} className="rounded-lg border border-line p-2.5">
                      <Markdown className="text-[12.5px]">{it.question?.stem || ''}</Markdown>
                      <p className="mt-1 whitespace-pre-wrap text-[12px] text-sub">
                        你写的：{it.user_answer || answers[it.question_id] || '（空）'}
                      </p>
                      <div className="mt-2 flex items-center gap-1.5">
                        {[
                          { v: 0, t: '不会' },
                          { v: 1, t: '半会' },
                          { v: 2, t: '会' },
                        ].map((b) => (
                          <button
                            key={b.v}
                            className="btn h-7 px-2 text-[12px]"
                            onClick={() => void rateSubjective(it.question_id, b.v)}
                          >
                            {b.t}
                          </button>
                        ))}
                        <span className="ml-auto text-[11px] text-sub">
                          本题 {rated ? `${rated.score_awarded}/${rated.score} 分` : `${it.score} 分`}
                        </span>
                      </div>
                    </div>
                  )
                })}
            </div>
          </Card>
        )}

        <Card>
          <SectionTitle title="错题清单" desc="已经进了错题本和复习队列" />
          {r.wrong_items.length === 0 ? (
            <p className="text-[12px] text-sub">全对。</p>
          ) : (
            <div className="space-y-3">
              {r.wrong_items.map((w, i) => (
                <div key={w.question_id} className="border-b border-line pb-3 last:border-0 last:pb-0">
                  <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-sub">
                    <span>第 {i + 1} 道 · {w.label}</span>
                    <span className="text-danger">丢 {w.score_lost} 分</span>
                  </div>
                  <Markdown className="text-[13px]">{w.stem}</Markdown>
                  <p className="mt-1 text-[12px]">
                    <span className="text-sub">你的答案：</span>
                    <span className="text-danger">{w.user_answer || '（空）'}</span>
                    <span className="ml-3 text-sub">正确答案：</span>
                    <span className="text-ok">{w.answer}</span>
                  </p>
                  {w.analysis && (
                    <div className="mt-1.5 rounded-lg bg-raise p-2.5">
                      <Markdown className="text-[12.5px]">{w.analysis}</Markdown>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    )
  }

  return <Loader />
}
