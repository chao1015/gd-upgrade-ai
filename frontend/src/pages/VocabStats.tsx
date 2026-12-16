import type { EChartsOption } from 'echarts'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, qs } from '../api/client'
import type { VocabDaily, VocabStatsOverview } from '../api/types'
import Chart from '../components/Chart'
import VocabTabs from '../components/VocabTabs'
import {
  Card,
  ErrorBar,
  Loader,
  Progress,
  SectionTitle,
  Stat,
  subjectColor,
} from '../components/ui'

const PALETTE = ['#2383e2', '#0f8a5f', '#c07a12', '#8a5cf5', '#d6409f', '#d44c47']

export default function VocabStats() {
  const [overview, setOverview] = useState<VocabStatsOverview | null>(null)
  const [daily, setDaily] = useState<VocabDaily | null>(null)
  const [days, setDays] = useState(30)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [dailyNew, setDailyNew] = useState(20)
  const [dailyReview, setDailyReview] = useState(50)
  const [savingSettings, setSavingSettings] = useState(false)
  const [savedTip, setSavedTip] = useState('')

  useEffect(() => {
    api
      .get<{ daily_new: number; daily_review: number }>('/vocab/settings')
      .then((s) => {
        setDailyNew(s.daily_new)
        setDailyReview(s.daily_review)
      })
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    setLoading(true)
    Promise.all([
      api.get<VocabStatsOverview>('/vocab/stats/overview'),
      api.get<VocabDaily>(`/vocab/stats/daily${qs({ days })}`),
    ])
      .then(([ov, dl]) => {
        setOverview(ov)
        setDaily(dl)
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }, [days])

  const saveSettings = async () => {
    setSavingSettings(true)
    setError('')
    setSavedTip('')
    try {
      const res = await api.put<{ daily_new: number; daily_review: number }>('/vocab/settings', {
        daily_new: dailyNew,
        daily_review: dailyReview,
      })
      setDailyNew(res.daily_new)
      setDailyReview(res.daily_review)
      setSavedTip('已保存')
      window.setTimeout(() => setSavedTip(''), 2500)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSavingSettings(false)
    }
  }

  const items = daily?.items || []

  const trendOption: EChartsOption = {
    tooltip: { trigger: 'axis' },
    legend: { data: ['新学', '复习'], top: 0, itemWidth: 10, itemHeight: 10 },
    xAxis: { type: 'category', data: items.map((d) => d.date.slice(5)), axisTick: { show: false } },
    yAxis: { type: 'value', name: '词', nameTextStyle: { fontSize: 10 }, minInterval: 1 },
    series: [
      {
        type: 'bar',
        name: '新学',
        stack: 'total',
        data: items.map((d) => d.new_count),
        itemStyle: { color: PALETTE[0], borderRadius: [0, 0, 0, 0] },
        barMaxWidth: 18,
      },
      {
        type: 'bar',
        name: '复习',
        stack: 'total',
        data: items.map((d) => d.review_count),
        itemStyle: { color: PALETTE[1], borderRadius: [3, 3, 0, 0] },
        barMaxWidth: 18,
      },
    ],
  }

  const accuracyOption: EChartsOption = {
    tooltip: { trigger: 'axis' },
    legend: { data: ['作答数', '正确率'], top: 0, itemWidth: 10, itemHeight: 10 },
    xAxis: { type: 'category', data: items.map((d) => d.date.slice(5)), axisTick: { show: false } },
    yAxis: [
      { type: 'value', name: '词', nameTextStyle: { fontSize: 10 }, minInterval: 1 },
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
        name: '作答数',
        data: items.map((d) => d.total),
        itemStyle: { color: PALETTE[0], borderRadius: [3, 3, 0, 0] },
        barMaxWidth: 16,
      },
      {
        type: 'line',
        name: '正确率',
        yAxisIndex: 1,
        smooth: true,
        connectNulls: true,
        symbolSize: 5,
        data: items.map((d) => d.accuracy),
        lineStyle: { color: PALETTE[2], width: 1.8 },
        itemStyle: { color: PALETTE[2] },
      },
    ],
  }

  const statePieOption: EChartsOption = {
    tooltip: { trigger: 'item', formatter: '{b}: {c} 词 ({d}%)' },
    legend: { bottom: 0, itemWidth: 8, itemHeight: 8 },
    series: [
      {
        type: 'pie',
        radius: ['42%', '68%'],
        center: ['50%', '44%'],
        label: { show: false },
        avoidLabelOverlap: true,
        data: [
          { name: '未学习', value: overview?.state_dist.new || 0, itemStyle: { color: '#9a9a96' } },
          { name: '学习中', value: overview?.state_dist.learning || 0, itemStyle: { color: PALETTE[2] } },
          { name: '复习中', value: overview?.state_dist.review || 0, itemStyle: { color: PALETTE[0] } },
          { name: '已掌握', value: overview?.state_dist.mastered || 0, itemStyle: { color: PALETTE[1] } },
        ],
      },
    ],
  }

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="词汇学习统计"
        desc="累计学习、掌握进度、正确率与每日节奏 —— 数据全部来自答题记录与复习计划。"
      />
      <VocabTabs />

      {loading && !overview ? (
        <Loader />
      ) : !overview ? (
        <Card>暂无统计数据</Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Card>
              <Stat
                label="累计学习单词"
                value={overview.learned_words}
                unit={`/ ${overview.total_words}`}
                hint={`未学习 ${overview.state_dist.new} 词`}
              />
            </Card>
            <Card>
              <Stat
                label="已掌握单词"
                value={overview.mastered_words}
                tone="ok"
                hint={`学习中 ${overview.learning_words} · 复习中 ${overview.review_words}`}
              />
            </Card>
            <Card>
              <Stat
                label="待复习单词"
                value={overview.due_words}
                tone="warn"
                hint={`其中逾期 ${overview.overdue_words} 词`}
              />
            </Card>
            <Card>
              <Stat
                label="错词数量"
                value={overview.mistake_words}
                tone="danger"
                hint={`收藏 ${overview.favorite_words} 词`}
              />
            </Card>
            <Card>
              <Stat
                label="单词记忆正确率"
                value={`${Math.round(overview.accuracy * 100)}%`}
                hint={`累计作答 ${overview.total_reviews} 次，答对 ${overview.total_correct} 次`}
              />
            </Card>
            <Card>
              <Stat
                label="连续学习天数"
                value={overview.streak_days}
                unit="天"
                hint={`今日作答 ${overview.today_total} 次，正确率 ${Math.round(overview.today_accuracy * 100)}%`}
              />
            </Card>
            <Card>
              <Stat
                label="今日新学"
                value={overview.today_new}
                unit="词"
                hint={`每日目标额度见下方设置`}
              />
            </Card>
            <Card>
              <Stat
                label="今日复习"
                value={overview.today_review}
                unit="词"
                hint="非首次学习均计入复习"
              />
            </Card>
          </div>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14px] font-medium">每日学习趋势</h3>
              <div className="flex gap-1">
                {[7, 30, 90].map((d) => (
                  <button
                    key={d}
                    className={days === d ? 'btn btn-primary px-2 py-1 text-[12px]' : 'btn px-2 py-1 text-[12px]'}
                    onClick={() => setDays(d)}
                  >
                    近 {d} 天
                  </button>
                ))}
              </div>
            </div>
            <Chart option={trendOption} height={260} />
          </Card>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card className="space-y-2">
              <h3 className="text-[14px] font-medium">正确率趋势</h3>
              <Chart option={accuracyOption} height={260} />
            </Card>
            <Card className="space-y-2">
              <h3 className="text-[14px] font-medium">单词状态分布</h3>
              <Chart option={statePieOption} height={260} />
            </Card>
          </div>

          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14px] font-medium">各词书完成进度</h3>
              <Link to="/vocab" className="text-[12px] text-brand hover:underline">
                管理词书 →
              </Link>
            </div>
            {overview.books.length === 0 ? (
              <p className="text-[13px] text-sub">还没有词书。</p>
            ) : (
              <div className="space-y-3">
                {overview.books.map((b) => (
                  <div key={b.id} className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ background: subjectColor(b.color) }}
                      />
                      <span className="text-[13px] font-medium">{b.name}</span>
                      <span className="text-[12px] text-sub">
                        已掌握 {b.mastered_count} / {b.word_count} 词 · 学习中 {b.learning_count} · 待复习{' '}
                        {b.due_count} · 今日新学 {b.today_new}
                      </span>
                      <span className="ml-auto text-[12px] font-medium">
                        {Math.round(b.progress * 100)}%
                      </span>
                    </div>
                    <Progress value={b.progress} />
                  </div>
                ))}
              </div>
            )}
          </Card>
        </>
      )}

      <Card className="space-y-3">
        <h3 className="text-[14px] font-medium">每日学习额度</h3>
        <p className="text-[12px] text-sub">
          「今日新学」限制每天首次学习的单词数量，「今日复习」限制每天复习到期单词的数量；修改后对后续学习队列生效。
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="label">每日新学单词数量</label>
            <input
              type="number"
              min={0}
              max={500}
              className="input w-[120px]"
              value={dailyNew}
              onChange={(e) => setDailyNew(Number(e.target.value))}
            />
          </div>
          <div>
            <label className="label">每日复习数量</label>
            <input
              type="number"
              min={0}
              max={2000}
              className="input w-[120px]"
              value={dailyReview}
              onChange={(e) => setDailyReview(Number(e.target.value))}
            />
          </div>
          <button className="btn btn-primary" disabled={savingSettings} onClick={saveSettings}>
            {savingSettings ? '保存中…' : '保存设置'}
          </button>
          {savedTip && <span className="text-[12px] text-ok">{savedTip}</span>}
        </div>
      </Card>
    </div>
  )
}
