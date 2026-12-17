import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/auth'
import { examBankApi, type ExamPaper, type QualityReview } from '../api/examBank'
import { Card, cx, Empty, ErrorBar, Loader, SectionTitle } from '../components/ui'

const VERDICTS: [string, string][] = [
  ['correct', '完全正确'],
  ['partial', '部分正确'],
  ['wrong', '错误'],
]

function pct(v: number | null | undefined) {
  if (v === null || v === undefined) return '—'
  return `${(v * 100).toFixed(1)}%`
}

function interval(low: number | null | undefined, high: number | null | undefined, lowSample?: boolean) {
  if (low === null || low === undefined || high === null || high === undefined) return '—'
  return `[${(low * 100).toFixed(1)}%, ${(high * 100).toFixed(1)}%]${lowSample ? '（样本<30，仅供参考）' : ''}`
}

function RevisionCards({ block }: { block: any }) {
  const labels: Record<string, string> = { stem: '题干', options: '选项', answer: '答案' }
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
      {['stem', 'options', 'answer'].map((f) => {
        const it = block?.[f]
        if (!it) return null
        return (
          <div key={f} className="rounded-lg border border-line p-3">
            <p className="text-[12px] font-medium">{labels[f]} · 审核修订率</p>
            <p className="mt-1 text-[20px] font-semibold text-brand">{pct(it.accuracy)}</p>
            <p className="text-[11px] text-sub">审核口径准确率（=1-修订率）</p>
            <p className="mt-1 text-[11px] text-sub">
              AI 有输出 {it.ai_output} 题 · 被修改 {it.changed} 题 · 修订率 {pct(it.revision_rate)}
            </p>
            <p className="text-[11px] text-sub">
              准确率 95% Wilson 区间：{interval(it.accuracy_wilson_low, it.accuracy_wilson_high, it.low_sample)}
            </p>
            {it.missing > 0 && <p className="text-[11px] text-warn">AI 未输出 {it.missing} 题（不计入修订率分母）</p>}
          </div>
        )
      })}
    </div>
  )
}

function SamplingCards({ sampling }: { sampling: any }) {
  const labels: Record<string, string> = { stem: '题干', options: '选项', answer: '答案' }
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {['stem', 'options', 'answer'].map((f) => {
          const it = sampling?.fields?.[f]
          if (!it) return null
          const c = it.counts || {}
          return (
            <div key={f} className="rounded-lg border border-line p-3">
              <p className="text-[12px] font-medium">{labels[f]} · 抽样核验（已核验 {sampling.reviewed} 题）</p>
              <p className="mt-1 text-[20px] font-semibold text-ok">{pct(it.strict_accuracy?.rate)}</p>
              <p className="text-[11px] text-sub">
                严格正确率 = correct / (correct+partial+wrong)，n={it.strict_accuracy?.n ?? 0}
              </p>
              <p className="text-[11px] text-sub">
                95% Wilson 区间：{interval(it.strict_accuracy?.wilson_low, it.strict_accuracy?.wilson_high, it.strict_accuracy?.low_sample)}
              </p>
              <div className="mt-1 flex flex-wrap gap-1 text-[11px]">
                <span className="chip">对 {c.correct ?? 0}</span>
                <span className="chip">部分 {c.partial ?? 0}</span>
                <span className="chip">错 {c.wrong ?? 0}</span>
                <span className="chip text-sub">na {c.na ?? 0}</span>
              </div>
              <p className="mt-1 text-[11px] text-sub">
                加权得分（点估计，不适用置信区间）：{it.weighted_score?.score === null || it.weighted_score?.score === undefined ? '—' : it.weighted_score.score}
              </p>
            </div>
          )
        })}
      </div>
      <div className="rounded-lg border border-line p-3 text-[12px]">
        <span className="font-medium">题级全对率</span>：{pct(sampling?.all_correct_rate?.rate)}（{sampling?.all_correct_rate?.correct ?? 0}/{sampling?.all_correct_rate?.n ?? 0}）
        <span className="ml-2 text-[11px] text-sub">
          95% Wilson 区间：{interval(sampling?.all_correct_rate?.wilson_low, sampling?.all_correct_rate?.wilson_high, sampling?.all_correct_rate?.low_sample)}
        </span>
      </div>
    </div>
  )
}

const VERDICT_LABELS: Record<string, string> = {
  correct: '完全正确',
  partial: '部分正确',
  wrong: '错误',
  na: '不适用',
}

export default function ExamBankQuality() {
  const navigate = useNavigate()
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [stats, setStats] = useState<Record<string, any> | null>(null)
  const [reviews, setReviews] = useState<QualityReview[]>([])
  const [papers, setPapers] = useState<ExamPaper[]>([])
  const [paperFilter, setPaperFilter] = useState('')
  const [reviewStatus, setReviewStatus] = useState('pending')
  const [drafts, setDrafts] = useState<Record<number, { stem: string; options: string; answer: string; note: string }>>({})
  const [saving, setSaving] = useState<number | null>(null)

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
  }, [])

  const load = useCallback(async () => {
    try {
      setError('')
      const [st, rs, ps] = await Promise.all([
        examBankApi.qualityStats({ paper_id: paperFilter || undefined }),
        examBankApi.qualityReviews({ status: reviewStatus || undefined, paper_id: paperFilter || undefined }),
        examBankApi.list({ size: 100 }),
      ])
      setStats(st)
      setReviews(rs.items)
      setPapers(ps.items)
    } catch (e) {
      setError((e as Error).message)
    }
  }, [paperFilter, reviewStatus])

  useEffect(() => {
    if (isAdmin !== true) return
    load().finally(() => setLoading(false))
  }, [isAdmin, load])

  const draftOf = (r: QualityReview) =>
    drafts[r.id] || {
      stem: 'correct',
      options: r.candidate_question_type === 'single' || r.candidate_question_type === 'multiple' ? 'correct' : 'na',
      answer: 'correct',
      note: '',
    }

  const setDraft = (r: QualityReview, patch: Partial<{ stem: string; options: string; answer: string; note: string }>) => {
    setDrafts((prev) => ({ ...prev, [r.id]: { ...draftOf(r), ...patch } }))
  }

  const submit = async (r: QualityReview) => {
    const d = draftOf(r)
    setSaving(r.id)
    setError('')
    setMsg('')
    try {
      const hasOptions = r.candidate_question_type === 'single' || r.candidate_question_type === 'multiple'
      await examBankApi.submitReview(r.id, {
        stem: d.stem,
        options: hasOptions ? d.options : undefined,
        answer: d.answer,
        note: d.note.trim() || undefined,
      })
      setMsg(`已提交候选 #${r.candidate_id} 的核验结论`)
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(null)
    }
  }

  if (isAdmin === false) return <Empty text="仅管理员可访问 AI 解析质量与核验" />
  if (loading) return <Loader />

  const summary = stats?.summary
  const groups = stats?.groups

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn" onClick={() => navigate('/exam-bank')}>
          返回真题资料库
        </button>
        <span className="text-[12px] text-sub">AI 解析质量与人工抽样核验 · 准确率只用于质量度量，不参与自动改题或自动转正</span>
      </div>
      <ErrorBar message={error} />
      {msg && (
        <div className="rounded-lg border border-ok/40 bg-ok/10 px-3 py-2 text-[12px] text-ok">{msg}</div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <select className="input w-auto" value={paperFilter} onChange={(e) => setPaperFilter(e.target.value)}>
          <option value="">全部试卷</option>
          {papers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title}
            </option>
          ))}
        </select>
        <span className="flex-1" />
        <button className="btn" onClick={() => load()}>
          刷新
        </button>
      </div>

      <SectionTitle
        title="口径 A：审核修订率（全量自动、零额外人工）"
        desc="比较 AI 原始快照与审核后最终字段（归一化忽略空白/标点/选项顺序）；修订率为二项比例，附 Wilson 95% 区间"
      />
      <Card className="space-y-3">
        {summary ? (
          <>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-sub">
              <span>候选题 {summary.candidates}</span>
              <span>已审核 {summary.reviewed}</span>
              <span>通过 {summary.approved_count}</span>
              <span>忽略 {summary.rejected_count}</span>
              <span>待审 {summary.pending_count}</span>
              <span>重复 {summary.duplicate_count}</span>
              <span>已替代（不计入）{summary.superseded_count}</span>
            </div>
            <RevisionCards block={summary.revision} />
          </>
        ) : (
          <Empty text="暂无数据" />
        )}
      </Card>

      <SectionTitle
        title="口径 B：人工抽样核验（质量校准）"
        desc="严格正确率（二项比例 + Wilson）；加权得分仅点估计、不配区间；题级全对率（二项比例 + Wilson）"
      />
      <Card className="space-y-3">{summary && <SamplingCards sampling={summary.sampling} />}</Card>

      <SectionTitle title="待核验抽样" desc="按原文核对题干/选项/答案，三分类判分并提交；核验记录只增不删" />
      <div className="flex flex-wrap gap-1.5">
        {[
          ['pending', '待核验'],
          ['done', '已核验'],
          ['', '全部'],
        ].map(([v, l]) => (
          <button
            key={v}
            className={cx(
              'rounded-full border px-2.5 py-0.5 text-[12px]',
              reviewStatus === v ? 'border-brand/50 text-brand' : 'border-line text-sub hover:text-ink',
            )}
            onClick={() => setReviewStatus(v)}
          >
            {l}
          </button>
        ))}
      </div>
      {reviews.length === 0 ? (
        <Empty text="当前筛选下没有抽样核验记录；可在审核工作台顶部点「抽样核验」生成" />
      ) : (
        <div className="space-y-3">
          {reviews.map((r) => {
            const d = draftOf(r)
            const done = r.status === 'done'
            return (
              <Card key={r.id} className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="chip">批次 {r.sample_batch_no}</span>
                  <span className="chip">候选 #{r.candidate_id}</span>
                  {r.candidate_seq && <span className="chip">第 {r.candidate_seq} 题</span>}
                  <span className={cx('chip', done ? 'border-ok/40 text-ok' : 'border-warn/40 text-warn')}>
                    {done ? '已核验' : '待核验'}
                  </span>
                  <span className="flex-1" />
                  {r.question_id && (
                    <button className="btn" onClick={() => navigate(`/exam-bank/papers/${r.paper_id}/review`)}>
                      去工作台
                    </button>
                  )}
                </div>
                <p className="whitespace-pre-wrap text-[13px] leading-relaxed">{r.candidate_stem || '（无题干）'}</p>
                {done ? (
                  <div className="flex flex-wrap gap-2 text-[12px] text-sub">
                    {Object.entries(r.verdict || {})
                      .filter(([k]) => k !== 'note')
                      .map(([k, v]) => (
                        <span key={k} className="chip">
                          {k === 'stem' ? '题干' : k === 'options' ? '选项' : '答案'}：{VERDICT_LABELS[String(v)] || String(v)}
                        </span>
                      ))}
                    {r.verdict?.note && <span>备注：{r.verdict.note}</span>}
                  </div>
                ) : (
                  <div className="space-y-2 rounded-lg border border-line p-2.5">
                    <div className="flex flex-wrap gap-3">
                      {[
                        ['stem', '题干'],
                        ['options', '选项（无选项选不适用）'],
                        ['answer', '答案'],
                      ].map(([field, label]) => (
                        <label key={field} className="text-[12px] text-sub">
                          {label}
                          <select
                            className="input ml-2 w-auto"
                            value={(d as any)[field]}
                            onChange={(e) => setDraft(r, { [field]: e.target.value } as any)}
                          >
                            {[...VERDICTS, ['na', '不适用（na）']].map(([v, l]) => (
                              <option key={v} value={v}>
                                {l}
                              </option>
                            ))}
                          </select>
                        </label>
                      ))}
                    </div>
                    <input
                      className="input w-full"
                      placeholder="备注（可选）"
                      value={d.note}
                      onChange={(e) => setDraft(r, { note: e.target.value })}
                    />
                    <div className="flex justify-end">
                      <button className="btn btn-primary" disabled={saving === r.id} onClick={() => submit(r)}>
                        {saving === r.id ? '提交中…' : '提交核验'}
                      </button>
                    </div>
                  </div>
                )}
              </Card>
            )
          })}
        </div>
      )}

      <SectionTitle title="按解析批次 / 模型 / 提示词版本对比" desc="同卷不同批次可横向对比严格正确率、加权得分与修订率" />
      <Card className="overflow-auto">
        <table className="w-full text-left text-[12px]">
          <thead className="text-sub">
            <tr className="border-b border-line">
              <th className="py-1.5 pr-3">批次（试卷 · 批次 · 模型 · 提示词）</th>
              <th className="pr-3">候选</th>
              <th className="pr-3">已审</th>
              <th className="pr-3">题干准确率</th>
              <th className="pr-3">抽样严格正确率（题干）</th>
              <th className="pr-3">加权得分（题干）</th>
              <th>已核验</th>
            </tr>
          </thead>
          <tbody>
            {(groups?.batches || []).map((g: any) => (
              <tr key={g.key} className="border-b border-line/60">
                <td className="py-1.5 pr-3">
                  {g.paper_title} · #{g.batch_no} · {g.model_id || '默认'} · {g.prompt_version}
                  {g.purpose === 'model_change' || g.purpose === 'prompt_change' ? (
                    <span className="chip ml-1 border-brand/40 text-brand">对比批次</span>
                  ) : null}
                </td>
                <td className="pr-3">{g.candidates}</td>
                <td className="pr-3">{g.reviewed}</td>
                <td className="pr-3">{pct(g.revision?.stem?.accuracy)}</td>
                <td className="pr-3">{pct(g.sampling?.fields?.stem?.strict_accuracy?.rate)}</td>
                <td className="pr-3">{g.sampling?.fields?.stem?.weighted_score?.score ?? '—'}</td>
                <td>{g.sampling?.reviewed ?? 0}</td>
              </tr>
            ))}
            {(groups?.batches || []).length === 0 && (
              <tr>
                <td colSpan={7} className="py-2 text-sub">暂无批次数据</td>
              </tr>
            )}
          </tbody>
        </table>
      </Card>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card className="space-y-2">
          <p className="text-[12px] font-medium">按模型</p>
          {(groups?.models || []).map((g: any) => (
            <p key={g.key} className="text-[12px] text-sub">
              {g.model_id || '默认'}：候选 {g.candidates} · 已审 {g.reviewed} · 题干准确率 {pct(g.revision?.stem?.accuracy)}
            </p>
          ))}
          {(groups?.models || []).length === 0 && <p className="text-[12px] text-sub">暂无</p>}
        </Card>
        <Card className="space-y-2">
          <p className="text-[12px] font-medium">置信度校准</p>
          {(stats?.confidence || []).map((c: any) => (
            <p key={c.confidence} className="text-[12px] text-sub">
              {c.confidence}：候选 {c.candidates} · 通过率 {pct(c.approval_rate)} · 题干准确率 {pct(c.revision?.stem?.accuracy)} · 抽验 {c.sampling?.reviewed ?? 0}
            </p>
          ))}
          {(stats?.confidence || []).length === 0 && <p className="text-[12px] text-sub">暂无</p>}
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card className="space-y-2">
          <p className="text-[12px] font-medium">复核标记分布（指导 prompt 改进）</p>
          <div className="flex flex-wrap gap-1.5">
            {(stats?.flags || []).map((f: any) => (
              <span key={f.flag} className="chip border-warn/40 text-warn">
                {f.flag} × {f.count}
              </span>
            ))}
            {(stats?.flags || []).length === 0 && <span className="text-[12px] text-sub">暂无</span>}
          </div>
        </Card>
        <Card className="space-y-2">
          <p className="text-[12px] font-medium">指标口径说明（原样展示）</p>
          <p className="whitespace-pre-wrap text-[11px] leading-relaxed text-sub">
            {stats?.definitions
              ? Object.entries(stats.definitions)
                  .map(([k, v]) => `· ${k}: ${v}`)
                  .join('\n')
              : '—'}
          </p>
        </Card>
      </div>
    </div>
  )
}
