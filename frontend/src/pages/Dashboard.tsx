import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { Dashboard as DashboardData, PlanDay, PlanTask } from '../api/types'
import {
  Card,
  cx,
  Empty,
  ErrorBar,
  Icon,
  ICONS,
  Loader,
  Progress,
  SectionTitle,
  Stat,
  subjectColor,
} from '../components/ui'

function greeting() {
  const h = new Date().getHours()
  if (h < 6) return '夜深了'
  if (h < 12) return '早上好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
}

export default function Dashboard() {
  const [data, setData] = useState<DashboardData | null>(null)
  const [plan, setPlan] = useState<PlanDay | null>(null)
  const [error, setError] = useState('')
  const nav = useNavigate()

  const load = () => {
    api
      .get<DashboardData>('/stats/dashboard')
      .then(setData)
      .catch((e: Error) => setError(e.message))
    // 首页打开时顺带确保今天的计划已生成（后端只在零任务时才生成）
    api
      .get<PlanDay>('/plans/today')
      .then(setPlan)
      .catch(() => undefined)
  }

  const toggleTask = async (task: PlanTask) => {
    const done = task.status === 'done' || task.status === 'done_late'
    try {
      if (done) await api.patch(`/plans/tasks/${task.id}`, { status: 'pending' })
      else await api.post(`/plans/tasks/${task.id}/complete`, {})
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  useEffect(load, [])

  if (!data) return error ? <ErrorBar message={error} /> : <Loader />

  const dayProgress = data.today_goal_minutes
    ? data.today_minutes / data.today_goal_minutes
    : 0

  return (
    <div className="space-y-5">
      <ErrorBar message={error} />

      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-[12px] text-sub">
            {new Date().toLocaleDateString('zh-CN', {
              month: 'long',
              day: 'numeric',
              weekday: 'long',
            })}
          </p>
          <h1 className="mt-1 text-[20px] font-medium leading-tight">
            {greeting()}，今天学点什么？
          </h1>
        </div>
        <div className="flex gap-2">
          <button className="btn btn-primary flex-1 md:flex-none" onClick={() => nav('/practice')}>
            <Icon d={ICONS.play} className="h-3.5 w-3.5" /> 开始刷题
          </button>
          <button className="btn flex-1 md:flex-none" onClick={() => nav('/review')}>
            <Icon d={ICONS.repeat} className="h-3.5 w-3.5" /> 待复习 {data.review_due}
          </button>
        </div>
      </div>

      {/* 平板竖屏（768–1023）侧栏一出现，内容区只剩 ~550px，
          三列会把倒计时卡压到 170px、文字全折行。所以三列推迟到 lg。 */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card className="flex items-center gap-4 bg-gradient-to-br from-brand/5 to-transparent">
          <div className="flex-1">
            <p className="text-[12px] text-sub">距离 {data.exam_date} 考试</p>
            <p className="mt-1 flex items-baseline gap-1">
              <span className="text-[34px] font-medium leading-none">
                {data.days_left > 0 ? data.days_left : 0}
              </span>
              <span className="text-[12px] text-sub">天</span>
            </p>
            <p className="mt-2 text-[11px] text-sub">
              {data.days_left > 0
                ? `按每天 ${data.today_goal_minutes} 分钟，还剩约 ${Math.round((data.days_left * data.today_goal_minutes) / 60)} 小时`
                : '今天是考试日，稳住'}
            </p>
          </div>
          <div className="flex flex-col items-center gap-1 text-sub">
            <Icon d={ICONS.flame} className="h-5 w-5" />
            <span className="text-[11px]">连续 {data.streak_days} 天</span>
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <div className="grid grid-cols-2 gap-y-4 lg:grid-cols-4">
            <Stat
              label="今日学习"
              value={data.today_minutes}
              unit="分钟"
              hint={`目标 ${data.today_goal_minutes} 分钟`}
            />
            <Stat label="本周累计" value={Math.round(data.week_minutes)} unit="分钟" />
            <Stat
              label="今日做题"
              value={data.today_questions}
              unit="题"
              hint={
                data.today_accuracy === null
                  ? '还没有作答'
                  : `正确率 ${(data.today_accuracy * 100).toFixed(0)}%`
              }
            />
            <Stat
              label="待解决错题"
              value={data.mistake_open}
              unit="道"
              tone={data.mistake_open > 0 ? 'warn' : undefined}
            />
          </div>
          <div className="mt-4">
            <div className="mb-1.5 flex items-center justify-between text-[11px] text-sub">
              <span>今日完成度</span>
              <span>{Math.round(Math.min(1, dayProgress) * 100)}%</span>
            </div>
            <Progress value={dayProgress} tone={dayProgress >= 1 ? 'ok' : 'brand'} />
          </div>
        </Card>
      </div>

      {!data.has_data && (
        <Card className="border-dashed">
          <SectionTitle title="三步开始用" desc="现在库里还没有数据，按顺序做完就能完整跑起来" />
          <ol className="space-y-2 text-[13px]">
            <li className="flex gap-2">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-raise text-[11px]">
                1
              </span>
              <span>
                到 <Link className="text-brand" to="/knowledge">知识点</Link>{' '}
                里按官方大纲建模块和章节（三级结构，一级模块 → 二级章节 → 知识点）
              </span>
            </li>
            <li className="flex gap-2">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-raise text-[11px]">
                2
              </span>
              <span>
                到 <Link className="text-brand" to="/questions">题库</Link>{' '}
                导入或手录题目，每道题挂上知识点
              </span>
            </li>
            <li className="flex gap-2">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-raise text-[11px]">
                3
              </span>
              <span>
                到 <Link className="text-brand" to="/practice">刷题</Link>{' '}
                按科目或知识点组卷，答错自动进错题本和复习队列
              </span>
            </li>
          </ol>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <SectionTitle
            title="各科目进度"
            desc="掌握率按知识点的掌握度加权，不是按学习时长糊出来的"
          />
          <div className="space-y-3">
            {data.subject_progress.map((s) => (
              <div key={s.subject_id}>
                <div className="mb-1 flex items-center justify-between gap-2 text-[12px]">
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span
                      className="h-2 w-2 shrink-0 rounded-full"
                      style={{ background: subjectColor(s.color) }}
                    />
                    <span className="min-w-0 flex-1 truncate">{s.name}</span>
                    <span className="shrink-0 text-[11px] text-sub">
                      {s.node_mastered}/{s.node_total}
                    </span>
                  </span>
                  <span className="hidden shrink-0 whitespace-nowrap text-[11px] text-sub sm:inline">
                    {s.accuracy_7d === null
                      ? '近 7 天未练'
                      : `正确率 ${(s.accuracy_7d * 100).toFixed(0)}%`}
                  </span>
                </div>
                <Progress value={s.mastery_ratio} />
              </div>
            ))}
            {data.subject_progress.length === 0 && <Empty text="还没有科目" />}
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <SectionTitle
            title="待复习"
            desc="按间隔重复排的，逾期越久越靠前"
            right={
              <Link to="/review" className="text-[12px] text-brand">
                全部
              </Link>
            }
          />
          {data.due_reviews.length === 0 ? (
            <Empty text="今天没有到期复习。答错题或学新知识点后会自动排进来。" />
          ) : (
            <ul className="space-y-2">
              {data.due_reviews.map((r) => (
                <li key={r.id} className="flex items-start gap-2 border-b border-line pb-2 last:border-0">
                  <span
                    className={cx(
                      'mt-1 h-1.5 w-1.5 shrink-0 rounded-full',
                      r.item_type === 'kp' ? 'bg-brand' : 'bg-danger',
                    )}
                  />
                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-2 text-[13px] leading-snug">{r.title}</p>
                    <p className="mt-0.5 text-[11px] text-sub">
                      {r.item_type === 'kp' ? '知识点' : '错题'} · 间隔{' '}
                      {r.interval_days <= 0
                        ? '今天'
                        : r.interval_days < 1
                          ? `${Math.max(1, Math.round(r.interval_days * 24 * 60))} 分钟`
                          : `${Math.round(r.interval_days)} 天`}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 items-start">
        <Card>
          <SectionTitle
            title="最近错题"
            right={
              <Link to="/mistakes" className="text-[12px] text-brand">
                错题本
              </Link>
            }
          />
          {data.recent_mistakes.length === 0 ? (
            <Empty text="还没有错题。刷题答错会自动进来。" />
          ) : (
            <ul className="space-y-2">
              {data.recent_mistakes.map((m) => (
                <li key={m.id} className="border-b border-line pb-2 last:border-0">
                  <p className="line-clamp-2 text-[13px] leading-snug">{m.stem}</p>
                  <p className="mt-0.5 text-[11px] text-sub">
                    错过 {m.wrong_count} 次
                    {m.error_reason ? ` · ${m.error_reason}` : ''}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card>
          <SectionTitle
            title="今日任务"
            desc={
              plan && plan.tasks.length > 0
                ? `今天 ${plan.summary.total} 项 · 约 ${plan.summary.total_minutes} 分钟，勾掉即完成`
                : '按掌握度缺口自动排'
            }
            right={
              <Link to="/plan" className="shrink-0 text-[12px] text-brand hover:underline">
                全部 →
              </Link>
            }
          />
          {!plan || plan.tasks.length === 0 ? (
            <div className="space-y-2">
              <p className="text-[12px] text-sub">今天还没有安排。</p>
              <div className="flex gap-2">
                <button className="btn btn-primary" onClick={() => nav('/plan')}>
                  去排今日计划
                </button>
                <button className="btn" onClick={() => nav('/practice')}>
                  直接刷题
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="mb-3 flex items-center gap-3">
                <Progress
                  value={plan.summary.progress}
                  tone={plan.summary.progress >= 1 ? 'ok' : 'brand'}
                  className="flex-1"
                />
                <span className="shrink-0 text-[11.5px] text-sub">
                  {plan.summary.done}/{plan.summary.total} 项
                </span>
              </div>
              <ul className="space-y-1.5">
                {plan.tasks.slice(0, 6).map((t) => {
                  const done = t.status === 'done' || t.status === 'done_late'
                  return (
                    <li key={t.id} className="flex items-start gap-2 text-[13px]">
                      <button
                        onClick={() => toggleTask(t)}
                        className={cx(
                          'mt-0.5 flex h-[16px] w-[16px] shrink-0 items-center justify-center rounded border transition-colors',
                          done
                            ? 'border-ok bg-ok text-white'
                            : 'border-line text-transparent hover:border-ok',
                        )}
                        aria-label={done ? '撤销完成' : '标记完成'}
                      >
                        <Icon d={ICONS.check} className="h-2.5 w-2.5" />
                      </button>
                      <span
                        className={cx(
                          'min-w-0 flex-1 leading-snug',
                          done && 'text-sub line-through',
                        )}
                      >
                        {t.title}
                      </span>
                      <span className="shrink-0 whitespace-nowrap text-[11px] text-sub">
                        {t.target_minutes}′
                      </span>
                    </li>
                  )
                })}
              </ul>
              {plan.tasks.length > 6 && (
                <Link
                  to="/plan"
                  className="mt-2 block text-[11.5px] text-sub hover:text-ink"
                >
                  还有 {plan.tasks.length - 6} 项…
                </Link>
              )}
            </>
          )}
        </Card>
      </div>
    </div>
  )
}
