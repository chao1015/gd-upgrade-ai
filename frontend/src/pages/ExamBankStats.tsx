import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/auth'
import { api } from '../api/client'
import { examBankApi } from '../api/examBank'
import type { Subject } from '../api/types'
import { Card, Empty, ErrorBar, Loader, Progress, SectionTitle } from '../components/ui'

const TYPE_LABELS: Record<string, string> = {
  single: '单选',
  multiple: '多选',
  judge: '判断',
  fill: '填空',
  code: '编程',
  subjective: '解答/计算',
}

export default function ExamBankStats() {
  const navigate = useNavigate()
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [subjectId, setSubjectId] = useState('')
  const [yearFrom, setYearFrom] = useState('')
  const [yearTo, setYearTo] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [data, setData] = useState<Record<string, any> | null>(null)

  useEffect(() => {
    authApi
      .status()
      .then((s) => {
        const ok = s.user?.role === 'admin'
        setIsAdmin(ok)
        if (!ok) setLoading(false)
      })
      .catch((e: Error) => {
        setError(e.message)
        setLoading(false)
      })
    api
      .get<Subject[]>('/subjects')
      .then((subs) => {
        setSubjects(subs)
        if (subs.length && !subjectId) setSubjectId(String(subs[0].id))
      })
      .catch(() => undefined)
  }, [])

  const load = useCallback(async () => {
    if (!subjectId) return
    try {
      setError('')
      const params: Record<string, unknown> = { subject_id: subjectId }
      if (yearFrom) params.year_from = yearFrom
      if (yearTo) params.year_to = yearTo
      const [overview, nodes, types, difficulty, trend, sources, pilot] = await Promise.all([
        examBankApi.statsOverview(params),
        examBankApi.statsNodes(params),
        examBankApi.statsTypes(params),
        examBankApi.statsDifficulty(params),
        examBankApi.statsTrend(params),
        examBankApi.statsSources(params),
        examBankApi.statsPilot({ subject_id: subjectId }),
      ])
      setData({ overview, nodes, types, difficulty, trend, sources, pilot })
    } catch (e) {
      setError((e as Error).message)
    }
  }, [subjectId, yearFrom, yearTo])

  useEffect(() => {
    if (isAdmin !== true || !subjectId) return
    load().finally(() => setLoading(false))
  }, [isAdmin, subjectId, load])

  if (isAdmin === false) return <Empty text="仅管理员可访问真题分析" />
  if (loading) return <Loader />

  const ov = data?.overview
  const nodes = data?.nodes
  const types = data?.types
  const diff = data?.difficulty
  const trend = data?.trend
  const sources = data?.sources
  const pilot = data?.pilot

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn" onClick={() => navigate('/exam-bank')}>
          返回真题资料库
        </button>
        <span className="text-[12px] text-sub">
          官方真题统计只含「已发布 official 卷 + 已审核通过且答案来源为原文/人工」的题目；试点卷、模拟题、存量未标注题全部排除
        </span>
      </div>
      <ErrorBar message={error} />

      <div className="flex flex-wrap items-center gap-2">
        <select className="input w-auto" value={subjectId} onChange={(e) => setSubjectId(e.target.value)}>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <input
          className="input w-24"
          placeholder="起始年份"
          inputMode="numeric"
          value={yearFrom}
          onChange={(e) => setYearFrom(e.target.value)}
        />
        <input
          className="input w-24"
          placeholder="截止年份"
          inputMode="numeric"
          value={yearTo}
          onChange={(e) => setYearTo(e.target.value)}
        />
        <button className="btn" onClick={() => load()}>
          查询
        </button>
      </div>

      <SectionTitle title="官方真题总览" desc={ov?.definitions?.caliber || '官方口径'} />
      <Card className="space-y-2">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div>
            <p className="text-[11px] text-sub">官方口径题量</p>
            <p className="text-[22px] font-semibold text-brand">{ov?.question_count ?? 0}</p>
          </div>
          <div>
            <p className="text-[11px] text-sub">总分合计</p>
            <p className="text-[22px] font-semibold">{ov?.total_score ?? 0}</p>
          </div>
          <div>
            <p className="text-[11px] text-sub">平均难度</p>
            <p className="text-[22px] font-semibold">{ov?.avg_difficulty ?? '—'}</p>
          </div>
          <div>
            <p className="text-[11px] text-sub">覆盖年份</p>
            <p className="text-[14px] font-medium">{(ov?.years || []).join('、') || '—'}</p>
          </div>
        </div>
        {ov?.definitions?.excluded && (
          <p className="text-[11px] leading-relaxed text-sub">{ov.definitions.excluded}</p>
        )}
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="space-y-2">
          <p className="text-[13px] font-medium">考点频率 TOP（3 级知识点）</p>
          {(nodes?.nodes || []).slice(0, 15).map((n: any) => (
            <div key={n.node_id} className="space-y-0.5">
              <div className="flex justify-between text-[12px]">
                <span>
                  {n.title}
                  <span className="ml-1 text-[11px] text-sub">（{n.chapter_title} / {n.module_title}）</span>
                </span>
                <span className="text-sub">
                  {n.count} 题 · {n.score} 分 · {(n.ratio * 100).toFixed(1)}%
                </span>
              </div>
              <Progress value={Number(n.ratio) || 0} tone="brand" />
            </div>
          ))}
          {(nodes?.nodes || []).length === 0 && <p className="text-[12px] text-sub">暂无考点数据（题目需关联知识点）</p>}
          {nodes?.definition && <p className="pt-1 text-[11px] text-sub">{nodes.definition}</p>}
        </Card>

        <Card className="space-y-2">
          <p className="text-[13px] font-medium">题型分布</p>
          {(types?.items || []).map((t: any) => (
            <div key={t.type} className="flex items-center justify-between text-[12px]">
              <span>{TYPE_LABELS[t.type] || t.type}</span>
              <span className="text-sub">
                {t.count} 题 · {t.score} 分 · {(t.ratio * 100).toFixed(1)}%
              </span>
            </div>
          ))}
          {(types?.items || []).length === 0 && <p className="text-[12px] text-sub">暂无数据</p>}
        </Card>

        <Card className="space-y-2">
          <p className="text-[13px] font-medium">难度分布（1–5）</p>
          {(diff?.items || []).map((d: any) => (
            <div key={d.difficulty} className="space-y-0.5">
              <div className="flex justify-between text-[12px]">
                <span>难度 {d.difficulty}</span>
                <span className="text-sub">
                  {d.count} 题 · {(d.ratio * 100).toFixed(1)}%
                </span>
              </div>
              <Progress value={Number(d.ratio) || 0} tone="warn" />
            </div>
          ))}
        </Card>

        <Card className="space-y-2">
          <p className="text-[13px] font-medium">年份趋势</p>
          <div className="overflow-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="text-sub">
                <tr className="border-b border-line">
                  <th className="py-1 pr-3">年份</th>
                  <th className="pr-3">题量</th>
                  <th className="pr-3">总分</th>
                  <th>题型构成</th>
                </tr>
              </thead>
              <tbody>
                {(trend?.items || []).map((it: any) => (
                  <tr key={it.year} className="border-b border-line/60">
                    <td className="py-1 pr-3">{it.year}</td>
                    <td className="pr-3">{it.question_count}</td>
                    <td className="pr-3">{it.total_score}</td>
                    <td>
                      {Object.entries(it.types || {})
                        .map(([k, v]) => `${TYPE_LABELS[k] || k}×${v}`)
                        .join('、')}
                    </td>
                  </tr>
                ))}
                {(trend?.items || []).length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-2 text-sub">
                      暂无数据
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      <SectionTitle title="来源对比（各自独立计算，不合并进官方口径）" desc={sources?.note || ''} />
      <Card className="overflow-auto">
        <table className="w-full text-left text-[12px]">
          <thead className="text-sub">
            <tr className="border-b border-line">
              <th className="py-1.5 pr-3">来源分组</th>
              <th className="pr-3">题量</th>
              <th className="pr-3">总分</th>
              <th>平均难度</th>
            </tr>
          </thead>
          <tbody>
            {(sources?.groups || []).map((g: any) => (
              <tr key={String(g.source_type)} className="border-b border-line/60">
                <td className="py-1.5 pr-3">{g.label}</td>
                <td className="pr-3">{g.question_count}</td>
                <td className="pr-3">{g.total_score}</td>
                <td>{g.avg_difficulty ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <SectionTitle title="试点数据（未发布，不计入官方统计）" desc={pilot?.note || ''} />
      <Card className="space-y-2">
        <div className="flex flex-wrap gap-x-4 text-[12px] text-sub">
          <span>试点卷 {pilot?.paper_count ?? 0} 份</span>
          <span>已审通过题 {pilot?.approved_questions ?? 0}</span>
          <span>已转正题 {pilot?.questions ?? 0}</span>
          <span>普通用户可见：0（试点态 is_active=False）</span>
        </div>
        <table className="w-full text-left text-[12px]">
          <thead className="text-sub">
            <tr className="border-b border-line">
              <th className="py-1 pr-3">试卷</th>
              <th className="pr-3">年份</th>
              <th className="pr-3">科目</th>
              <th className="pr-3">来源</th>
              <th className="pr-3">已审通过</th>
              <th>已转正</th>
            </tr>
          </thead>
          <tbody>
            {(pilot?.items || []).map((p: any) => (
              <tr key={p.paper_id} className="border-b border-line/60">
                <td className="py-1 pr-3">{p.title}</td>
                <td className="pr-3">{p.year ?? '—'}</td>
                <td className="pr-3">{p.subject_name || `#${p.subject_id}`}</td>
                <td className="pr-3">{p.paper_kind}</td>
                <td className="pr-3">{p.approved_candidates}</td>
                <td>{p.questions}</td>
              </tr>
            ))}
            {(pilot?.items || []).length === 0 && (
              <tr>
                <td colSpan={6} className="py-2 text-sub">
                  暂无试点卷
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </Card>
    </div>
  )
}
