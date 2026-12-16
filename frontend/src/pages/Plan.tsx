import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, qs } from '../api/client'
import type { MonthView, PlanDay, PlanTask, PlanWeek, Subject } from '../api/types'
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

const WEEKDAY = ['一', '二', '三', '四', '五', '六', '日']

const TYPE_LABEL: Record<string, string> = {
  review: '复习',
  mistake: '错题',
  learn: '学习',
  practice: '刷题',
}

const TYPE_TONE: Record<string, string> = {
  review: 'bg-warn/12 text-warn',
  mistake: 'bg-danger/12 text-danger',
  learn: 'bg-brand/12 text-brand',
  practice: 'bg-ok/12 text-ok',
}

function todayIso() {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function mondayOf(iso: string) {
  const d = new Date(`${iso}T00:00:00`)
  const shift = (d.getDay() + 6) % 7
  d.setDate(d.getDate() - shift)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function shiftDate(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00`)
  d.setDate(d.getDate() + days)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function fmtDay(iso: string) {
  const d = new Date(`${iso}T00:00:00`)
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日`
}

function clock(sec: number) {
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function monthIso() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

function shiftMonth(month: string, delta: number) {
  const [y, m] = month.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

export default function Plan() {
  const [week, setWeek] = useState<PlanWeek | null>(null)
  const [day, setDay] = useState<PlanDay | null>(null)
  const [selected, setSelected] = useState(todayIso())
  const [weekStart, setWeekStart] = useState(mondayOf(todayIso()))
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [addOpen, setAddOpen] = useState(false)
  const [editId, setEditId] = useState<number | null>(null)
  const [editValue, setEditValue] = useState('')
  const [view, setView] = useState<'day' | 'month'>(() =>
    new URLSearchParams(window.location.search).get('view') === 'month' ? 'month' : 'day',
  )
  const [month, setMonth] = useState(monthIso())
  const [monthData, setMonthData] = useState<MonthView | null>(null)
  const [, forceTick] = useState(0)
  const loadedAt = useRef(Date.now())
  const nav = useNavigate()

  const loadWeek = useCallback(
    (start: string) => {
      api
        .get<PlanWeek>(`/plans/week${qs({ start })}`)
        .then(setWeek)
        .catch((e: Error) => setError(e.message))
    },
    [],
  )

  const loadDay = useCallback((iso: string) => {
    api
      .get<PlanDay>(`/plans/today${qs({ day: iso })}`)
      .then((d) => {
        loadedAt.current = Date.now()
        setDay(d)
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  const loadMonth = useCallback((m: string) => {
    api
      .get<MonthView>(`/plans/monthly${qs({ month: m })}`)
      .then(setMonthData)
      .catch((e: Error) => setError(e.message))
  }, [])

  useEffect(() => {
    api.get<Subject[]>('/subjects').then(setSubjects).catch(() => undefined)
  }, [])

  useEffect(() => {
    if (view !== 'month') return
    setError('')
    loadMonth(month)
  }, [view, month, loadMonth])

  // 有任务正在计时时每秒刷一次显示；没有计时就不开定时器，省电
  useEffect(() => {
    const running = day?.tasks.some((t) => t.timer_started_at)
    if (!running) return
    const id = window.setInterval(() => forceTick((v) => v + 1), 1000)
    return () => window.clearInterval(id)
  }, [day])

  const elapsedOf = (t: PlanTask) => {
    if (!t.timer_started_at) return 0
    return t.timer_elapsed_sec + Math.floor((Date.now() - loadedAt.current) / 1000)
  }

  const startTimer = async (t: PlanTask) => {
    setBusy(true)
    setError('')
    try {
      await api.post(`/plans/tasks/${t.id}/timer/start`)
      loadedAt.current = Date.now()
      loadDay(selected)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const stopTimer = async (t: PlanTask) => {
    setBusy(true)
    try {
      await api.post(`/plans/tasks/${t.id}/timer/stop`)
      loadDay(selected)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    setError('')
    loadWeek(weekStart)
  }, [weekStart, loadWeek])

  useEffect(() => {
    loadDay(selected)
  }, [selected, loadDay])

  const weekMap = useMemo(() => {
    const map = new Map<string, PlanDay>()
    week?.days.forEach((d) => map.set(d.date, d))
    return map
  }, [week])

  const refresh = () => {
    loadWeek(weekStart)
    loadDay(selected)
  }

  const regenerate = async () => {
    if (day && day.tasks.some((t) => t.status === 'pending')) {
      const ok = window.confirm(
        `重新规划会丢掉 ${day.date} 还没完成的任务，并按最新掌握度重排。继续吗？`,
      )
      if (!ok) return
    }
    setBusy(true)
    setError('')
    try {
      await api.post('/plans/generate', { start: selected, days: 1, rebuild: true })
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const complete = async (task: PlanTask) => {
    setBusy(true)
    setError('')
    try {
      await api.post(`/plans/tasks/${task.id}/complete`, {})
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const undo = async (task: PlanTask) => {
    setBusy(true)
    try {
      await api.patch(`/plans/tasks/${task.id}`, { status: 'pending' })
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const remove = async (task: PlanTask) => {
    if (!window.confirm(`删除任务「${task.title}」？`)) return
    setBusy(true)
    try {
      await api.del(`/plans/tasks/${task.id}`)
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const saveMinutes = async (task: PlanTask) => {
    const num = Number(editValue)
    if (!Number.isFinite(num) || num < 5) {
      setEditId(null)
      return
    }
    setBusy(true)
    try {
      await api.patch(`/plans/tasks/${task.id}`, { target_minutes: Math.round(num) })
      setEditId(null)
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const jump = (task: PlanTask) => {
    if (task.task_type === 'review') return nav('/review')
    if (task.task_type === 'mistake') return nav('/mistakes')
    if (task.subject_id) {
      const params: Record<string, string | number> = { subject_id: task.subject_id }
      if (task.node_id) params.node_id = task.node_id
      return nav(`/practice${qs(params)}`)
    }
    return nav('/practice')
  }

  const days = week?.days || []
  const summary = day?.summary
  const isToday = selected === todayIso()

  return (
    <div className="space-y-5 pb-16">
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div className="min-w-0">
          <h1 className="text-[20px] font-medium leading-tight">学习计划</h1>
          <p className="mt-1 text-[12px] text-sub">
            按掌握度缺口和距考天数自动排；没做完的会顺延，逾期 7 天以上自动放弃
          </p>
        </div>
        <div className="flex shrink-0 gap-2">
          <button className="btn" onClick={() => setAddOpen(true)}>
            <Icon d={ICONS.plus} className="h-3.5 w-3.5" /> 手动加一条
          </button>
          <button className="btn btn-primary" onClick={regenerate} disabled={busy}>
            <Icon d={ICONS.repeat} className="h-3.5 w-3.5" /> 重新规划
          </button>
        </div>
      </div>

      <ErrorBar message={error} />

      <div className="flex w-fit items-center gap-0.5 rounded-lg bg-raise p-0.5">
        {[
          { v: 'day' as const, t: '今日 / 本周' },
          { v: 'month' as const, t: '本月' },
        ].map((b) => (
          <button
            key={b.v}
            onClick={() => setView(b.v)}
            className={cx(
              'rounded-md px-3 py-1 text-[12px] transition-colors',
              view === b.v ? 'bg-surface font-medium text-ink shadow-sm' : 'text-sub hover:text-ink',
            )}
          >
            {b.t}
          </button>
        ))}
      </div>

      {view === 'day' && (
        <>
      <Card>
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <button
              className="btn-ghost rounded p-1 hover:bg-raise"
              onClick={() => setWeekStart(shiftDate(weekStart, -7))}
              aria-label="上一周"
            >
              <Icon d={ICONS.arrowLeft} className="h-3.5 w-3.5" />
            </button>
            <span className="text-[12.5px] text-sub">
              {fmtDay(weekStart)} – {fmtDay(shiftDate(weekStart, 6))}
            </span>
            <button
              className="btn-ghost rounded p-1 hover:bg-raise"
              onClick={() => setWeekStart(shiftDate(weekStart, 7))}
              aria-label="下一周"
            >
              <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
            </button>
          </div>
          {week && (
            <span className="text-[11.5px] text-sub">
              本周已完成 {week.done_minutes} / {week.total_minutes} 分钟
            </span>
          )}
        </div>

        <div className="grid grid-cols-7 gap-1.5">
          {days.map((d, i) => {
            const active = d.date === selected
            const s = d.summary
            const full = s.total > 0 && s.done >= s.total
            return (
              <button
                key={d.date}
                onClick={() => setSelected(d.date)}
                className={cx(
                  'flex flex-col items-center rounded-lg border px-1 py-2 transition-colors',
                  active
                    ? 'border-brand bg-brand/8 text-ink'
                    : 'border-line hover:bg-raise text-sub',
                )}
              >
                <span className="text-[11px]">周{WEEKDAY[i]}</span>
                <span className={cx('mt-0.5 text-[13px]', active && 'font-medium')}>
                  {Number(d.date.slice(-2))}
                </span>
                <span
                  className={cx(
                    'mt-1 h-1.5 w-1.5 rounded-full',
                    full ? 'bg-ok' : s.total > 0 ? 'bg-brand/50' : 'bg-transparent',
                  )}
                />
              </button>
            )
          })}
          {days.length === 0 && <div className="col-span-7 py-4 text-center text-[12px] text-sub">本周还没有安排</div>}
        </div>
      </Card>

      {!day ? (
        <Loader />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <Card>
              <SectionTitle
                title={isToday ? '今日任务' : `${fmtDay(selected)} 的任务`}
                desc={day.advice}
                right={
                  summary && summary.total > 0 ? (
                    <span className="shrink-0 text-[12px] text-sub">
                      {summary.done}/{summary.total} 项 · {summary.done_minutes}/
                      {summary.total_minutes} 分钟
                    </span>
                  ) : undefined
                }
              />
              {summary && summary.total > 0 && (
                <div className="mb-4">
                  <Progress value={summary.progress} tone={summary.progress >= 1 ? 'ok' : 'brand'} />
                </div>
              )}

              {day.tasks.length === 0 ? (
                <Empty
                  text="这天没有安排。点「重新规划」让它按掌握度生成，或者手动加一条。"
                />
              ) : (
                <ul className="space-y-2">
                  {day.tasks.map((t) => {
                    const done = t.status === 'done' || t.status === 'done_late'
                    const dead = t.status === 'skipped' || t.status === 'dropped'
                    return (
                      <li
                        key={t.id}
                        className={cx(
                          'group flex items-start gap-2.5 rounded-lg border border-line px-3 py-2.5',
                          done && 'bg-raise/60',
                        )}
                      >
                        <button
                          onClick={() => (done ? undo(t) : complete(t))}
                          disabled={busy || t.status === 'dropped'}
                          title={done ? '撤销完成' : '标记完成'}
                          className={cx(
                            'mt-0.5 flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded border transition-colors',
                            done
                              ? 'border-ok bg-ok text-white'
                              : 'border-line text-transparent hover:border-ok',
                          )}
                        >
                          <Icon d={ICONS.check} className="h-3 w-3" />
                        </button>

                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={cx(
                                'rounded px-1.5 py-0.5 text-[10.5px] font-medium',
                                TYPE_TONE[t.task_type] || 'bg-raise text-sub',
                              )}
                            >
                              {TYPE_LABEL[t.task_type] || t.task_type}
                            </span>
                            <button
                              className={cx(
                                'min-w-0 break-words text-left text-[13px] leading-snug hover:underline',
                                (done || dead) && 'text-sub line-through',
                              )}
                              onClick={() => jump(t)}
                            >
                              {t.title}
                            </button>
                            {t.carry_over_from && (
                              <span className="rounded bg-warn/12 px-1.5 py-0.5 text-[10.5px] text-warn">
                                从 {fmtDay(t.carry_over_from)} 顺延
                              </span>
                            )}
                            {t.status === 'skipped' && (
                              <span className="text-[10.5px] text-sub">已跳过</span>
                            )}
                            {t.status === 'dropped' && (
                              <span className="text-[10.5px] text-sub">已放弃</span>
                            )}
                          </div>
                          {t.note && <p className="mt-1 text-[11px] text-sub">{t.note}</p>}
                        </div>

                        <div className="flex shrink-0 items-center gap-1">
                          {!done &&
                            !dead &&
                            (t.timer_started_at ? (
                              <button
                                onClick={() => stopTimer(t)}
                                disabled={busy}
                                className="flex items-center gap-1 rounded bg-warn/12 px-1.5 py-0.5 text-[11px] tabular-nums text-warn"
                                title="点击停止计时（不会标记完成）"
                              >
                                <span className="h-1.5 w-1.5 rounded-full bg-warn" />
                                {clock(elapsedOf(t))}
                              </button>
                            ) : (
                              <button
                                onClick={() => startTimer(t)}
                                disabled={busy}
                                className="rounded px-1.5 py-0.5 text-[11px] text-sub hover:bg-raise hover:text-ink"
                                title="开始计时，完成后按真实耗时记账"
                              >
                                计时
                              </button>
                            ))}
                          {editId === t.id ? (
                            <input
                              autoFocus
                              type="number"
                              className="input w-16 px-1.5 py-0.5 text-[11.5px]"
                              value={editValue}
                              onChange={(e) => setEditValue(e.target.value)}
                              onBlur={() => saveMinutes(t)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') saveMinutes(t)
                                if (e.key === 'Escape') setEditId(null)
                              }}
                            />
                          ) : (
                            <button
                              className="whitespace-nowrap text-[11px] text-sub hover:text-ink"
                              onClick={() => {
                                setEditId(t.id)
                                setEditValue(String(t.target_minutes))
                              }}
                              title="点击修改预计时长"
                            >
                              {done ? `${t.actual_minutes}` : `${t.target_minutes}`} 分钟
                            </button>
                          )}
                          <button
                            className="rounded p-1 text-sub opacity-0 transition-opacity hover:bg-raise hover:text-danger group-hover:opacity-100"
                            onClick={() => remove(t)}
                            title="删除任务"
                          >
                            <Icon d={ICONS.trash} className="h-3 w-3" />
                          </button>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
            </Card>
          </div>

          <div className="space-y-4">
            <Card>
              <SectionTitle title={summary && summary.total > 0 ? '完成情况' : '从这里开始'} />
              {!summary || summary.total === 0 ? (
                <ol className="space-y-2.5 text-[12px] leading-relaxed text-sub">
                  <li>
                    <span className="mr-1.5 text-ink">1.</span>
                    去「知识点」把知识树建起来 —— 计划是按知识点掌握度算的，没有知识点就排不出东西
                  </li>
                  <li>
                    <span className="mr-1.5 text-ink">2.</span>
                    去「题库」导入或录入题目 —— 没有题，掌握度和正确率永远不动
                  </li>
                  <li>
                    <span className="mr-1.5 text-ink">3.</span>
                    回到这页点「重新规划」，任务就出来了
                  </li>
                </ol>
              ) : (
                <div className="space-y-3">
                  <div className="flex items-baseline justify-between">
                    <span className="text-[12px] text-sub">任务完成率</span>
                    <span className="text-[18px] font-medium">
                      {Math.round(summary.progress * 100)}
                      <span className="ml-0.5 text-[12px] font-normal text-sub">%</span>
                    </span>
                  </div>
                  <div className="flex items-baseline justify-between">
                    <span className="text-[12px] text-sub">预计用时</span>
                    <span className="text-[13px]">{summary.total_minutes} 分钟</span>
                  </div>
                  <div className="flex items-baseline justify-between">
                    <span className="text-[12px] text-sub">已完成时长</span>
                    <span className="text-[13px]">{summary.done_minutes} 分钟</span>
                  </div>
                  <p className="rounded-lg bg-raise p-2.5 text-[11px] leading-relaxed text-sub">
                    勾选任务会同时写入学习时长，仪表盘的「今日学习」会立刻变化。
                    学习类任务完成后，对应知识点会被推入复习队列，明天再来一次。
                  </p>
                </div>
              )}
            </Card>

            <Card>
              <SectionTitle title="科目分布" desc="按掌握度缺口 × 考试权重分配" />
              <ul className="space-y-2.5">
                {subjects.map((s) => {
                  const mins = day?.tasks
                    .filter((t) => t.subject_id === s.id)
                    .reduce((sum, t) => sum + t.target_minutes, 0)
                  return (
                    <li key={s.id} className="flex items-center gap-2 text-[12.5px]">
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ background: subjectColor(s.color) }}
                      />
                      <span className="min-w-0 flex-1 truncate">{s.name}</span>
                      <span className="shrink-0 text-[11.5px] text-sub">
                        {mins ? `${mins} 分钟` : '未分配'}
                      </span>
                    </li>
                  )
                })}
                {subjects.length === 0 && <p className="text-[12px] text-sub">还没有科目</p>}
              </ul>
            </Card>
          </div>
        </div>
      )}
        </>
      )}

      {view === 'month' &&
        (monthData ? (
          <MonthPanel
            data={monthData}
            month={month}
            onShift={(d) => setMonth(shiftMonth(month, d))}
            onToday={() => setMonth(monthIso())}
          />
        ) : (
          <Loader />
        ))}

      <AddTaskModal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        subjects={subjects}
        planDate={selected}
        onCreated={() => {
          setAddOpen(false)
          refresh()
        }}
      />
    </div>
  )
}

function AddTaskModal({
  open,
  onClose,
  subjects,
  planDate,
  onCreated,
}: {
  open: boolean
  onClose: () => void
  subjects: Subject[]
  planDate: string
  onCreated: () => void
}) {
  const [title, setTitle] = useState('')
  const [subjectId, setSubjectId] = useState<string>('')
  const [taskType, setTaskType] = useState('learn')
  const [minutes, setMinutes] = useState('30')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (open) {
      setTitle('')
      setMinutes('30')
      setError('')
      setTaskType('learn')
    }
  }, [open])

  const submit = async () => {
    if (!title.trim()) {
      setError('写个标题吧')
      return
    }
    setBusy(true)
    setError('')
    try {
      await api.post('/plans/tasks', {
        plan_date: planDate,
        title: title.trim(),
        subject_id: subjectId ? Number(subjectId) : null,
        task_type: taskType,
        target_minutes: Math.max(5, Number(minutes) || 30),
      })
      onCreated()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={`给 ${fmtDay(planDate)} 加一条任务`} width={460}>
      <div className="space-y-3">
        <ErrorBar message={error} />
        <label className="block">
          <span className="mb-1 block text-[12px] text-sub">做什么</span>
          <input
            className="input"
            value={title}
            placeholder="例如：背 50 个高频词 / 二刷不定积分错题"
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">
            <span className="mb-1 block text-[12px] text-sub">科目</span>
            <select
              className="input"
              value={subjectId}
              onChange={(e) => setSubjectId(e.target.value)}
            >
              <option value="">不指定</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-[12px] text-sub">类型</span>
            <select className="input" value={taskType} onChange={(e) => setTaskType(e.target.value)}>
              <option value="learn">学习</option>
              <option value="review">复习</option>
              <option value="mistake">错题</option>
              <option value="practice">刷题</option>
            </select>
          </label>
        </div>
        <label className="block">
          <span className="mb-1 block text-[12px] text-sub">预计时长（分钟）</span>
          <input
            className="input"
            type="number"
            min={5}
            max={600}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
          />
        </label>
        <div className="flex justify-end gap-2 pt-1">
          <button className="btn" onClick={onClose}>
            取消
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={busy}>
            添加
          </button>
        </div>
      </div>
    </Modal>
  )
}

function heatClass(minutes: number) {
  if (minutes <= 0) return 'bg-raise text-sub'
  if (minutes < 30) return 'bg-brand/20 text-ink'
  if (minutes < 60) return 'bg-brand/40 text-ink'
  if (minutes < 120) return 'bg-brand/65 text-white'
  return 'bg-brand/90 text-white'
}

function fmtHours(minutes: number) {
  if (minutes < 60) return <>{minutes} 分钟</>
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return (
    <>
      {h} 小时{m ? ` ${m} 分` : ''}
    </>
  )
}

function MonthPanel({
  data,
  month,
  onShift,
  onToday,
}: {
  data: MonthView
  month: string
  onShift: (delta: number) => void
  onToday: () => void
}) {
  const [year, mon] = month.split('-')
  const lead = data.days[0]?.weekday ?? 0
  const m = data.milestone
  const t = data.totals
  const maxMinutes = Math.max(1, ...data.days.map((d) => d.study_minutes))
  const planTotal = data.by_subject.reduce((s, x) => s + x.plan_minutes, 0)

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <button
              className="btn-ghost rounded p-1 hover:bg-raise"
              onClick={() => onShift(-1)}
              aria-label="上个月"
            >
              <Icon d={ICONS.arrowLeft} className="h-3.5 w-3.5" />
            </button>
            <span className="text-[13px] font-medium">
              {year} 年 {Number(mon)} 月
            </span>
            <button
              className="btn-ghost rounded p-1 hover:bg-raise"
              onClick={() => onShift(1)}
              aria-label="下个月"
            >
              <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
            </button>
          </div>
          <button className="text-[12px] text-brand" onClick={onToday}>
            回到本月
          </button>
        </div>

        <div className="grid grid-cols-7 gap-1 text-center text-[10.5px] text-sub">
          {['一', '二', '三', '四', '五', '六', '日'].map((w) => (
            <span key={w}>{w}</span>
          ))}
        </div>
        <div className="mt-1 grid grid-cols-7 gap-1">
          {Array.from({ length: lead }).map((_, i) => (
            <span key={`pad-${i}`} />
          ))}
          {data.days.map((d) => (
            <div
              key={d.date}
              title={`${d.date} · 学习 ${d.study_minutes} 分钟 · 任务 ${d.done_count}/${d.task_count}`}
              className={cx(
                'flex h-11 flex-col items-center justify-center rounded-md text-[11px] leading-tight md:h-12',
                heatClass(d.study_minutes),
                d.is_today && 'ring-2 ring-brand',
                d.is_exam_day && 'ring-2 ring-danger',
              )}
            >
              <span className={cx(d.is_weekend && !d.study_minutes && 'text-warn')}>{d.day}</span>
              {d.task_count > 0 && (
                <span className="text-[9px] opacity-70">
                  {d.done_count}/{d.task_count}
                </span>
              )}
            </div>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px] text-sub">
          <span>颜色越深 = 当天学得越久（最深 {maxMinutes} 分钟）</span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded ring-2 ring-brand" />
            今天
          </span>
          {data.days.some((d) => d.is_exam_day) && (
            <span className="flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded ring-2 ring-danger" />
              考试日
            </span>
          )}
        </div>
      </Card>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card>
          <p className="text-[12px] text-sub">本月学习</p>
          <p className="mt-1 text-[20px] font-medium leading-none">
            {fmtHours(t.study_minutes)}
          </p>
          <p className="mt-1.5 text-[11px] text-sub">学习 {t.active_days} 天</p>
        </Card>
        <Card>
          <p className="text-[12px] text-sub">任务完成</p>
          <p className="mt-1 text-[20px] font-medium leading-none">
            {t.done_count}
            <span className="text-[12px] font-normal text-sub">/{t.task_count}</span>
          </p>
          <p className="mt-1.5 text-[11px] text-sub">完成率 {Math.round(t.completion * 100)}%</p>
        </Card>
        <Card>
          <p className="text-[12px] text-sub">距考试</p>
          <p className="mt-1 text-[20px] font-medium leading-none">{m.days_left} 天</p>
          <p className="mt-1.5 text-[11px] text-sub">约 {m.weeks_left} 周</p>
        </Card>
        <Card>
          <p className="text-[12px] text-sub">每周要拿下</p>
          <p
            className={cx(
              'mt-1 text-[20px] font-medium leading-none',
              !m.feasible && 'text-danger',
            )}
          >
            {m.need_per_week}
            <span className="ml-1 text-[12px] font-normal text-sub">个知识点</span>
          </p>
          <p className="mt-1.5 text-[11px] text-sub">还没到掌握线的有 {m.leaf_remaining} 个</p>
        </Card>
      </div>

      <Card>
        <SectionTitle title="这个月的时间账" desc="计划是按掌握度排的，实际学没学要看右边的真实时长" />
        <p className="mb-3 rounded-lg bg-raise p-2.5 text-[12px] leading-relaxed">{data.advice}</p>
        <ul className="space-y-2">
          {data.by_subject.length === 0 && (
            <li className="text-[12px] text-sub">本月还没记录任何学习时间</li>
          )}
          {data.by_subject.map((s) => (
            <li key={String(s.subject_id)}>
              <div className="flex items-center gap-2 text-[12px]">
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ background: subjectColor(s.color) }}
                />
                <span className="min-w-0 flex-1 truncate">{s.name}</span>
                <span className="shrink-0 text-sub">
                  计划 {s.plan_minutes} 分 · 实际 {s.study_minutes} 分
                </span>
              </div>
              <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-raise">
                <div
                  className="h-full rounded-full"
                  style={{
                    width: `${planTotal ? Math.round((s.plan_minutes / planTotal) * 100) : 0}%`,
                    background: subjectColor(s.color),
                  }}
                />
              </div>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}
