import type { EChartsOption } from 'echarts'
import { useEffect, useMemo, useState } from 'react'
import { api, qs } from '../api/client'
import type { Stats as StatsData, Subject } from '../api/types'
import Chart from '../components/Chart'
import {
  Card,
  Empty,
  ErrorBar,
  Loader,
  Progress,
  SectionTitle,
  subjectColor,
} from '../components/ui'

const PALETTE = ['#2383e2', '#0f8a5f', '#c07a12', '#8a5cf5', '#d6409f', '#d44c47']

export default function Stats() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState<StatsData | null>(null)
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.get<Subject[]>('/subjects').then(setSubjects).catch(() => undefined)
  }, [])

  useEffect(() => {
    setLoading(true)
    api
      .get<StatsData>(`/stats/overview${qs({ days })}`)
      .then(setData)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }, [days])

  const subjectName = useMemo(() => {
    const map = new Map(subjects.map((s) => [s.id, s.name]))
    return (id: number) => map.get(id) || `科目${id}`
  }, [subjects])

  const totalMinutes = data?.trend.reduce((s, d) => s + d.minutes, 0) || 0
  const totalQuestions = data?.trend.reduce((s, d) => s + d.questions, 0) || 0
  const totalCorrect = data?.trend.reduce((s, d) => s + d.correct, 0) || 0
  const avgPerDay = data ? Math.round(totalMinutes / Math.max(1, data.trend.length)) : 0

  const minutesOption: EChartsOption = {
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      data: data?.trend.map((d) => d.date.slice(5)) || [],
      axisTick: { show: false },
    },
    yAxis: { type: 'value', name: '分钟', nameTextStyle: { fontSize: 10 } },
    series: [
      {
        type: 'bar',
        name: '学习时长',
        data: data?.trend.map((d) => d.minutes) || [],
        itemStyle: { color: PALETTE[0], borderRadius: [3, 3, 0, 0] },
        barMaxWidth: 16,
      },
    ],
  }

  const accuracyOption: EChartsOption = {
    tooltip: { trigger: 'axis' },
    legend: { data: ['做题数', '正确率'], top: 0, itemWidth: 10, itemHeight: 10 },
    xAxis: {
      type: 'category',
      data: data?.trend.map((d) => d.date.slice(5)) || [],
      axisTick: { show: false },
    },
    yAxis: [
      { type: 'value', name: '题', nameTextStyle: { fontSize: 10 } },
      {
        type: 'value',
        name: '正确率',
        min: 0,
        max: 1,
        axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` },
        nameTextStyle: { fontSize: 10 },
      },
    ],
    series: [
      {
        type: 'bar',
        name: '做题数',
        data: data?.trend.map((d) => d.questions) || [],
        itemStyle: { color: PALETTE[1], borderRadius: [3, 3, 0, 0] },
        barMaxWidth: 16,
      },
      {
        type: 'line',
        name: '正确率',
        yAxisIndex: 1,
        smooth: true,
        symbolSize: 4,
        data:
          data?.trend.map((d) => (d.questions ? Number((d.correct / d.questions).toFixed(3)) : null)) ||
          [],
        lineStyle: { color: PALETTE[2], width: 1.6 },
        itemStyle: { color: PALETTE[2] },
      },
    ],
  }

  const subjectPieOption: EChartsOption = {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 分钟 ({d}%)' },
    legend: { bottom: 0, itemWidth: 8, itemHeight: 8, type: 'scroll' },
    series: [
      {
        type: 'pie',
        radius: ['42%', '68%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        label: { show: false },
        data:
          data?.subject_minutes.map((s, i) => ({
            name: subjectName(s.subject_id),
            value: s.minutes,
            itemStyle: { color: PALETTE[i % PALETTE.length] },
          })) || [],
      },
    ],
  }

  const masteryOption: EChartsOption = {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 72, right: 24, top: 12, bottom: 16, containLabel: true },
    xAxis: { type: 'value' },
    yAxis: {
      type: 'category',
      data: (data?.mastery_distribution || []).filter((m) => m.count > 0).map((m) => m.status),
      axisTick: { show: false },
    },
    series: [
      {
        type: 'bar',
        data: (data?.mastery_distribution || [])
          .filter((m) => m.count > 0)
          .map((m, i) => ({
            value: m.count,
            itemStyle: { color: PALETTE[i % PALETTE.length], borderRadius: [0, 3, 3, 0] },
          })),
        barMaxWidth: 16,
        label: { show: true, position: 'right', fontSize: 10 },
      },
    ],
  }

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="学习数据"
        desc="全部来自真实作答与计时记录，没有手填的漂亮数字。"
        right={
          <div className="flex gap-1">
            {[7, 30, 90].map((d) => (
              <button
                key={d}
                className={`btn py-1 text-[12px] ${days === d ? 'border-brand bg-brandsoft text-brand' : ''}`}
                onClick={() => setDays(d)}
              >
                {d} 天
              </button>
            ))}
          </div>
        }
      />

      {loading || !data ? (
        <Loader />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Card>
              <p className="text-[12px] text-sub">累计学习</p>
              <p className="mt-1 text-[20px] font-medium">
                {(totalMinutes / 60).toFixed(1)}
                <span className="ml-1 text-[12px] font-normal text-sub">小时</span>
              </p>
              <p className="mt-1 text-[11px] text-sub">日均 {avgPerDay} 分钟</p>
            </Card>
            <Card>
              <p className="text-[12px] text-sub">累计做题</p>
              <p className="mt-1 text-[20px] font-medium">
                {totalQuestions}
                <span className="ml-1 text-[12px] font-normal text-sub">题</span>
              </p>
              <p className="mt-1 text-[11px] text-sub">
                日均 {(totalQuestions / Math.max(1, data.trend.length)).toFixed(1)} 题
              </p>
            </Card>
            <Card>
              <p className="text-[12px] text-sub">整体正确率</p>
              <p className="mt-1 text-[20px] font-medium">
                {totalQuestions ? `${((totalCorrect / totalQuestions) * 100).toFixed(0)}%` : '—'}
              </p>
              <p className="mt-1 text-[11px] text-sub">
                {totalQuestions ? `${totalCorrect}/${totalQuestions}` : '还没作答'}
              </p>
            </Card>
            <Card>
              <p className="text-[12px] text-sub">反复错的知识点</p>
              <p className="mt-1 text-[20px] font-medium">{data.repeated_mistake_nodes.length}</p>
              <p className="mt-1 text-[11px] text-sub">按累计错次排的</p>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <SectionTitle title="学习时长趋势" desc={`最近 ${days} 天，单位分钟`} />
              <Chart option={minutesOption} height={220} />
            </Card>
            <Card>
              <SectionTitle title="做题量与正确率" desc="柱是题量，线是当天正确率" />
              <Chart option={accuracyOption} height={220} />
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <SectionTitle title="各科目时间占比" desc="你嘴上说重视数学，数据会打脸" />
              {(data.subject_minutes.length || 0) === 0 ? (
                <Empty text="还没有学习时长记录" />
              ) : (
                <Chart option={subjectPieOption} height={240} />
              )}
            </Card>
            <Card>
              <SectionTitle title="知识点掌握分布" desc="只有第三级知识点参与统计" />
              {data.mastery_distribution.every((m) => m.count === 0) ? (
                <Empty text="还没有知识点" />
              ) : (
                <Chart option={masteryOption} height={240} />
              )}
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <SectionTitle title="最该补的知识点" desc="按掌握度低、重要度高排序" />
              {data.weak_nodes.length === 0 ? (
                <Empty text="还没有知识点数据" />
              ) : (
                <ul className="space-y-2.5">
                  {data.weak_nodes.map((n) => (
                    <li key={n.node_id}>
                      <div className="mb-1 flex items-center justify-between text-[12.5px]">
                        <span className="truncate">
                          <span className="mr-1.5 text-[10px] text-sub">
                            {'★'.repeat(n.importance)}
                          </span>
                          {n.title}
                        </span>
                        <span className="shrink-0 text-[11px] text-sub">
                          {n.mastery.toFixed(1)}/4
                        </span>
                      </div>
                      <Progress
                        value={n.mastery / 4}
                        tone={n.mastery < 1 ? 'danger' : n.mastery < 2.4 ? 'warn' : 'ok'}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card>
              <SectionTitle title="反复出错的地方" desc="错题按知识点聚合，错得越多越靠前" />
              {data.repeated_mistake_nodes.length === 0 ? (
                <Empty text="还没有错题记录" />
              ) : (
                <ul className="space-y-2">
                  {data.repeated_mistake_nodes.map((n) => (
                    <li
                      key={n.node_id}
                      className="flex items-center justify-between border-b border-line pb-1.5 text-[12.5px] last:border-0"
                    >
                      <span className="truncate">{n.title}</span>
                      <span className="shrink-0 text-[11px] text-danger">
                        {n.mistake_count} 道 · 共错 {n.wrong_total} 次
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <Card>
            <SectionTitle title="各科目正确率" />
            {data.subject_accuracy.length === 0 ? (
              <Empty text={`最近 ${days} 天没有作答记录`} />
            ) : (
              <div className="space-y-3">
                {data.subject_accuracy.map((s) => {
                  const sub = subjects.find((x) => x.id === s.subject_id)
                  return (
                    <div key={s.subject_id}>
                      <div className="mb-1 flex justify-between text-[12px]">
                        <span className="flex items-center gap-1.5">
                          <span
                            className="h-2 w-2 rounded-full"
                            style={{ background: subjectColor(sub?.color) }}
                          />
                          {subjectName(s.subject_id)}
                        </span>
                        <span className="text-sub">
                          {s.correct}/{s.questions} ·{' '}
                          {s.accuracy === null ? '—' : `${(s.accuracy * 100).toFixed(0)}%`}
                        </span>
                      </div>
                      <Progress value={s.accuracy ?? 0} />
                    </div>
                  )
                })}
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  )
}
