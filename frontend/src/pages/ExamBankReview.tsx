import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { authApi } from '../api/auth'
import {
  ANSWER_ORIGIN_LABELS,
  BATCH_PURPOSE_LABELS,
  BATCH_STATUS_LABELS,
  COPYRIGHT_LABELS,
  CANDIDATE_STATUS_LABELS,
  EXTRACT_METHOD_LABELS,
  type Candidate,
  type CandidateDetail,
  type CandidateOption,
  type ParseBatch,
  type ParseStatus,
  type PaperPage,
  PAPER_KIND_LABELS,
  PAPER_STATUS_LABELS,
  QUESTION_TYPE_LABELS,
  REVISION_ACTION_LABELS,
  examBankApi,
  type ExamPaper,
  type SimilarResult,
  type TraceData,
} from '../api/examBank'
import {
  Card,
  cx,
  Empty,
  ErrorBar,
  Icon,
  ICONS,
  Loader,
  Modal,
  SectionTitle,
} from '../components/ui'

const PAGE_SIZE = 20

const STATUS_TONE: Record<string, string> = {
  pending: 'border-brand/40 text-brand',
  needs_review: 'border-warn/40 text-warn',
  approved: 'border-ok/40 text-ok',
  rejected: 'border-line text-sub',
  duplicate: 'border-danger/40 text-danger',
  superseded: 'border-line text-sub',
}

const ORIGIN_TONE: Record<string, string> = {
  official: 'border-ok/50 bg-ok/10 text-ok',
  manual: 'border-brand/50 bg-brand/10 text-brand',
  inferred: 'border-warn/50 bg-warn/10 text-warn',
  missing: 'border-line bg-raise text-sub',
}


interface EditForm {
  seq: string
  section: string
  question_type: string
  stem: string
  options: CandidateOption[]
  analysis: string
  score: string
  difficulty: string
  node_ids: string
}

function fmtTime(s: string | null | undefined) {
  if (!s) return '—'
  try {
    return new Date(s).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return s
  }
}

function toEditForm(c: CandidateDetail): EditForm {
  return {
    seq: c.seq || '',
    section: c.section || '',
    question_type: c.question_type || 'unknown',
    stem: c.stem || '',
    options: (c.options || []).map((o) => ({ key: o.key, text: o.text })),
    analysis: c.analysis || '',
    score: c.score === null || c.score === undefined ? '' : String(c.score),
    difficulty: c.difficulty === null || c.difficulty === undefined ? '' : String(c.difficulty),
    node_ids: (c.node_ids || []).join(','),
  }
}

export default function ExamBankReview() {
  const { id } = useParams()
  const paperId = Number(id)
  const navigate = useNavigate()

  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  const [paper, setPaper] = useState<ExamPaper | null>(null)
  const [status, setStatus] = useState<ParseStatus | null>(null)
  const [batches, setBatches] = useState<ParseBatch[]>([])
  const [pages, setPages] = useState<PaperPage[]>([])
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState('')
  const [showHistory, setShowHistory] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const [activeFileId, setActiveFileId] = useState<number | null>(null)
  const [activePageNo, setActivePageNo] = useState<number | null>(null)

  const [parseOpen, setParseOpen] = useState(false)
  const [parseReason, setParseReason] = useState('')
  const [parseError, setParseError] = useState('')

  const [editing, setEditing] = useState<CandidateDetail | null>(null)
  const [editForm, setEditForm] = useState<EditForm | null>(null)
  const [editError, setEditError] = useState('')
  const [saving, setSaving] = useState(false)

  const [rejecting, setRejecting] = useState<Candidate | null>(null)
  const [rejectReason, setRejectReason] = useState('')
  const [rejectError, setRejectError] = useState('')

  // 阶段三：核定答案 / 通过（含相似重复 force）/ 相似对比 / 溯源 / 批量通过 / 抽样
  const [resolving, setResolving] = useState<Candidate | null>(null)
  const [resolveAnswer, setResolveAnswer] = useState('')
  const [resolveNote, setResolveNote] = useState('')
  const [resolveError, setResolveError] = useState('')
  const [similarData, setSimilarData] = useState<SimilarResult | null>(null)
  const [similarTitle, setSimilarTitle] = useState('')
  const [approving, setApproving] = useState<Candidate | null>(null)
  const [approveReason, setApproveReason] = useState('')
  const [approveError, setApproveError] = useState('')
  const [approveSimilar, setApproveSimilar] = useState<SimilarResult | null>(null)
  const [approveNoAnswer, setApproveNoAnswer] = useState(false)
  const [approveNote, setApproveNote] = useState('')
  const [trace, setTrace] = useState<TraceData | null>(null)
  const [traceTitle, setTraceTitle] = useState('')
  const [sampleOpen, setSampleOpen] = useState(false)
  const [sampleMode, setSampleMode] = useState<'default' | 'n'>('default')
  const [sampleN, setSampleN] = useState('5')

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

  const loadCandidates = useCallback(async () => {
    if (!paperId || Number.isNaN(paperId)) return
    const data = await examBankApi.candidates({
      paper_id: paperId,
      status: statusFilter || undefined,
      include_history: showHistory ? 'true' : undefined,
      page,
      size: PAGE_SIZE,
    })
    setCandidates(data.items)
    setTotal(data.total)
  }, [paperId, statusFilter, showHistory, page])

  const loadMeta = useCallback(async () => {
    if (!paperId || Number.isNaN(paperId)) return
    const [p, st, bs, pg] = await Promise.all([
      examBankApi.get(paperId),
      examBankApi.parseStatus(paperId),
      examBankApi.batches(paperId),
      examBankApi.pages(paperId),
    ])
    setPaper(p)
    setStatus(st)
    setBatches(bs.items)
    setPages(pg.items)
  }, [paperId])

  const refreshAll = useCallback(async () => {
    try {
      setError('')
      await Promise.all([loadMeta(), loadCandidates()])
    } catch (e) {
      setError((e as Error).message)
    }
  }, [loadMeta, loadCandidates])

  useEffect(() => {
    if (isAdmin !== true) return
    refreshAll().finally(() => setLoading(false))
  }, [isAdmin, refreshAll])

  // 解析进行中：每 2 秒轮询，完成后自动刷新候选与原文
  useEffect(() => {
    if (status?.running !== true) return
    const timer = window.setInterval(() => {
      refreshAll()
    }, 2000)
    return () => window.clearInterval(timer)
  }, [status?.running, refreshAll])

  const filesWithPages = useMemo(() => {
    const map = new Map<number, PaperPage[]>()
    pages.forEach((p) => {
      const arr = map.get(p.file_id) || []
      arr.push(p)
      map.set(p.file_id, arr)
    })
    return Array.from(map.entries()).map(([fileId, list]) => ({
      fileId,
      pages: list.sort((a, b) => a.page_no - b.page_no),
      file: paper?.files?.find((f) => f.id === fileId),
    }))
  }, [pages, paper])

  useEffect(() => {
    if (!filesWithPages.length) return
    const current = filesWithPages.find((f) => f.fileId === activeFileId)
    if (!current) {
      setActiveFileId(filesWithPages[0].fileId)
      setActivePageNo(filesWithPages[0].pages[0]?.page_no ?? null)
    } else if (!current.pages.some((p) => p.page_no === activePageNo)) {
      setActivePageNo(current.pages[0]?.page_no ?? null)
    }
  }, [filesWithPages, activeFileId, activePageNo])

  const activeFile = filesWithPages.find((f) => f.fileId === activeFileId) || filesWithPages[0]
  const activePage = activeFile?.pages.find((p) => p.page_no === activePageNo) || activeFile?.pages[0]

  const hasSucceeded = Boolean(status?.current_batch)
  const running = status?.running === true

  const triggerParse = async (mode: 'initial' | 'retry' | 'reparse', reason?: string) => {
    setBusy(true)
    setParseError('')
    setMsg('')
    try {
      const res = await examBankApi.startParse(paperId, {
        mode,
        reason: reason || undefined,
      })
      setMsg(`已创建解析批次 #${res.batch.batch_no}（${BATCH_PURPOSE_LABELS[res.batch.purpose] || res.batch.purpose}），正在后台执行…`)
      setParseOpen(false)
      setParseReason('')
      await refreshAll()
    } catch (e) {
      setParseError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const onParseClick = () => {
    if (running || busy) return
    setParseError('')
    if (hasSucceeded) {
      setParseReason('')
      setParseOpen(true)
      return
    }
    const latest = status?.latest_batch
    const mode = latest && latest.status === 'failed' ? 'retry' : 'initial'
    triggerParse(mode)
  }

  const openEdit = async (c: Candidate) => {
    setEditError('')
    try {
      const detail = await examBankApi.candidate(c.id)
      setEditing(detail)
      setEditForm(toEditForm(detail))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const saveEdit = async () => {
    if (!editing || !editForm) return
    setSaving(true)
    setEditError('')
    try {
      const nodeIds = editForm.node_ids
        .split(/[,，\s]+/)
        .map((s) => s.trim())
        .filter(Boolean)
        .map(Number)
        .filter((n) => Number.isFinite(n))
      const body: Record<string, unknown> = {
        seq: editForm.seq.trim() || null,
        section: editForm.section.trim() || null,
        question_type: editForm.question_type,
        stem: editForm.stem.trim(),
        options: editForm.options
          .filter((o) => o.key.trim() || o.text.trim())
          .map((o) => ({ key: o.key.trim(), text: o.text.trim() })),
        analysis: editForm.analysis.trim() || null,
        score: editForm.score.trim() === '' ? null : Number(editForm.score),
        difficulty: editForm.difficulty === '' ? null : Number(editForm.difficulty),
        node_ids: nodeIds,
      }
      await examBankApi.updateCandidate(editing.id, body)
      setEditing(null)
      setEditForm(null)
      setMsg('已保存候选题修改，并写入修订记录')
      await loadCandidates()
    } catch (e) {
      setEditError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const confirmReject = async () => {
    if (!rejecting) return
    setSaving(true)
    setRejectError('')
    try {
      await examBankApi.rejectCandidate(rejecting.id, rejectReason.trim() || undefined)
      setRejecting(null)
      setRejectReason('')
      setMsg('已忽略该候选题（记录保留，可审计）')
      await loadCandidates()
    } catch (e) {
      setRejectError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const openResolve = (c: Candidate) => {
    setResolveError('')
    setResolveAnswer(c.answer || c.ai_suggested_answer || '')
    setResolveNote('')
    setResolving(c)
  }

  const confirmResolve = async () => {
    if (!resolving) return
    if (!resolveNote.trim()) return setResolveError('请填写核定依据')
    if (!resolveAnswer.trim()) return setResolveError('核定答案不能为空')
    setSaving(true)
    setResolveError('')
    try {
      await examBankApi.resolveAnswer(resolving.id, {
        answer: resolveAnswer.trim(),
        note: resolveNote.trim(),
      })
      setResolving(null)
      setMsg('已核定答案（来源记为「管理员核定」，并写入修订记录）')
      await loadCandidates()
    } catch (e) {
      setResolveError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const openSimilar = async (c: Candidate) => {
    setError('')
    try {
      const data = await examBankApi.similarCandidate(c.id)
      setSimilarData(data)
      setSimilarTitle(`候选 #${c.id} · 第 ${c.seq || '?'} 题`)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const openTrace = async (c: Candidate) => {
    setError('')
    try {
      const data = await examBankApi.traceCandidate(c.id)
      setTrace(data)
      setTraceTitle(`候选 #${c.id} · 第 ${c.seq || '?'} 题`)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const doApprove = async (c: Candidate, body: { force?: boolean; reason?: string; no_official_answer?: boolean; note?: string } = {}) => {
    setSaving(true)
    setApproveError('')
    try {
      const res = await examBankApi.approveCandidate(c.id, body)
      setApproving(null)
      setApproveReason('')
      setApproveSimilar(null)
      setApproveNoAnswer(false)
      setApproveNote('')
      setMsg(`${res.message}（题目 #${res.question_id}）`)
      await refreshAll()
      return true
    } catch (e) {
      setApproveError((e as Error).message)
      return false
    } finally {
      setSaving(false)
    }
  }

  const onApproveClick = async (c: Candidate) => {
    if (running || saving) return
    setApproveError('')
    setApproveReason('')
    setApproveNoAnswer(false)
    setApproveNote('')
    setApproveSimilar(null)
    // 先查相似题：近似重复需要管理员确认并填写理由（force），精确重复直接拒绝
    try {
      const sim = await examBankApi.similarCandidate(c.id)
      if (sim.exact.length > 0) {
        setSimilarData(sim)
        setSimilarTitle(`候选 #${c.id} · 第 ${c.seq || '?'} 题（精确重复，不可转正）`)
        return
      }
      if (sim.similar.length > 0) {
        setApproveSimilar(sim)
        setApproving(c)
        return
      }
    } catch {
      /* 相似查询失败不阻断，交后端强校验 */
    }
    await doApprove(c, {})
  }

  const confirmForceApprove = async () => {
    if (!approving) return
    if (!approveReason.trim()) return setApproveError('忽略相似重复必须填写理由')
    await doApprove(approving, { force: true, reason: approveReason.trim() })
  }

  const confirmNoAnswerApprove = async () => {
    if (!approving) return
    if (!approveNote.trim()) return setApproveError('主观题无标准答案必须填写备注')
    await doApprove(approving, { no_official_answer: true, note: approveNote.trim() })
  }

  const batchApprove = async () => {
    if (
      !window.confirm(
        '确定批量通过当前生效批次中「无复核标记、非重复、答案完整（原文/已核定）」的候选题吗？被跳过的题会列在结果里。',
      )
    )
      return
    setBusy(true)
    setError('')
    setMsg('')
    try {
      const res = await examBankApi.approveClean(paperId)
      setMsg(
        `批量通过完成：成功转正 ${res.approved_count} 题` +
          (res.skipped_count ? `，跳过 ${res.skipped_count} 题（${res.skipped.slice(0, 3).map((s) => `#${s.candidate_id}: ${s.reasons.join('/')}`).join('；')}）` : ''),
      )
      await refreshAll()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doSample = async () => {
    setSaving(true)
    setError('')
    try {
      const body = sampleMode === 'n' ? { n: Number(sampleN) || 5 } : {}
      const res = await examBankApi.samplePaper(paperId, body)
      setSampleOpen(false)
      setMsg(`已生成抽样核验批次 ${res.sample_batch_no}：从 ${res.total_approved} 题中抽取 ${res.sampled} 题，请到「质量与核验」页完成核验`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))

  if (isAdmin === false) {
    return <Empty text="仅管理员可访问真题资料库审核工作台" />
  }
  if (loading) return <Loader />

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn" onClick={() => navigate('/exam-bank')}>
          <Icon d={ICONS.arrowLeft} className="mr-1 inline h-3.5 w-3.5" />
          返回真题资料库
        </button>
        <span className="text-[12px] text-sub">管理员审核工作台 · 候选题只进入待审池，未经确认不会进入正式题库</span>
      </div>

      <ErrorBar message={error} />
      {msg && (
        <div className="rounded-lg border border-ok/40 bg-ok/10 px-3 py-2 text-[12px] text-ok">
          {msg}
        </div>
      )}

      {paper && status && (
        <Card className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="chip">{PAPER_KIND_LABELS[paper.paper_kind]}</span>
            <span className="chip">{COPYRIGHT_LABELS[paper.copyright_status]}</span>
            <span className="chip">{PAPER_STATUS_LABELS[paper.status] || paper.status}</span>
            <span className="chip">发布状态：{paper.publish_status === 'published' ? '已发布' : '试点中（未发布，普通用户不可见）'}</span>
            <span className="flex-1" />
            <button
              className="btn btn-primary"
              disabled={running || busy || paper.status === 'archived' || paper.copyright_status === 'restricted'}
              onClick={onParseClick}
            >
              {running
                ? `解析中（批次 #${status.latest_batch?.batch_no ?? '…'}）`
                : hasSucceeded
                  ? '重新解析'
                  : status.latest_batch?.status === 'failed'
                    ? '重试解析'
                    : '开始解析'}
            </button>
            <button
              className="btn"
              disabled={running || busy || paper.approved_count >= paper.question_count}
              onClick={batchApprove}
              title="仅通过当前批次中无复核标记、非重复、答案完整的候选题"
            >
              批量通过干净题
            </button>
            <button
              className="btn"
              disabled={running || busy || paper.approved_count === 0}
              onClick={() => {
                setSampleN(String(Math.max(5, Math.ceil(paper.approved_count * 0.1))))
                setSampleOpen(true)
              }}
            >
              抽样核验
            </button>
          </div>
          <div>
            <h2 className="text-[15px] font-medium leading-snug">{paper.title}</h2>
            <p className="mt-1 text-[12px] text-sub">
              {paper.subject_name || `科目 #${paper.subject_id}`}
              {paper.year ? ` · ${paper.year} 年` : ''}
              {' · '}当前批次 #{status.current_batch?.batch_no ?? '—'}
              {status.current_batch ? `（模型 ${status.current_batch.model_id || '默认'} · 提示词 ${status.current_batch.prompt_version}）` : ''}
              {' · '}候选题 {paper.question_count} · 已转正 {paper.approved_count} · 批次 {batches.length}
            </p>
            {paper.source_note && (
              <p className="mt-1 whitespace-pre-wrap text-[11px] text-sub">来源：{paper.source_note}</p>
            )}
          </div>
          {running && (
            <p className="text-[12px] text-warn">
              后台正在提取原文并调用 AI 拆题，期间本卷候选审核操作会被冻结；完成后页面会自动刷新。
            </p>
          )}
          {!running && status.latest_batch?.status === 'failed' && (
            <div className="rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-[12px] text-danger">
              批次 #{status.latest_batch.batch_no} 解析失败：{status.latest_batch.error || '未知错误'}
              {status.current_batch ? '（旧生效批次保持不变）' : ''}
            </div>
          )}
          {status.current_batch?.stats && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-sub">
              <span>已完成于 {fmtTime(status.current_batch.finished_at)}</span>
              <span>
                {(() => {
                  const st = status.current_batch?.stats as
                    | { candidates?: { built?: number; dropped?: number; parsed_items?: number }; extract?: { pages?: number; vision_pages?: number } }
                    | null
                  const c = st?.candidates
                  const ex = st?.extract
                  return `AI 输出 ${c?.parsed_items ?? 0} 项 → 生成候选 ${c?.built ?? 0}（丢弃 ${c?.dropped ?? 0}）；原文 ${ex?.pages ?? 0} 页（视觉转写 ${ex?.vision_pages ?? 0} 页）`
                })()}
              </span>
            </div>
          )}
          {batches.length > 0 && (
            <div className="flex flex-wrap gap-2 border-t border-line pt-2">
              {batches.map((b) => (
                <span
                  key={b.id}
                  className={cx(
                    'chip',
                    b.is_current ? 'border-brand/40 text-brand' : 'text-sub',
                    b.status === 'failed' && 'border-danger/40 text-danger',
                  )}
                  title={b.error || b.trigger_reason || ''}
                >
                  #{b.batch_no} {BATCH_PURPOSE_LABELS[b.purpose] || b.purpose} ·{' '}
                  {BATCH_STATUS_LABELS[b.status] || b.status}
                  {b.is_current ? ' · 当前' : ''}
                </span>
              ))}
            </div>
          )}
        </Card>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 左：原文 */}
        <div className="space-y-3">
          <SectionTitle
            title="原文证据"
            desc="原文只增不改；扫描页/图片由视觉模型转写，转写结果同样留档"
          />
          {!filesWithPages.length ? (
            <Empty text="还没有原文页：请先点击「开始解析」提取原始文件文字" />
          ) : (
            <Card className="space-y-3">
              <div className="flex flex-wrap gap-2">
                {filesWithPages.map((f) => (
                  <button
                    key={f.fileId}
                    className={cx(
                      'chip',
                      activeFile?.fileId === f.fileId
                        ? 'border-brand/50 text-brand'
                        : 'text-sub hover:text-ink',
                    )}
                    onClick={() => {
                      setActiveFileId(f.fileId)
                      setActivePageNo(f.pages[0]?.page_no ?? null)
                    }}
                    title={f.file?.filename}
                  >
                    {f.file?.role === 'answer' ? '答案卷' : '题目卷'} ·{' '}
                    {(f.file?.filename || `文件 #${f.fileId}`).slice(0, 22)}
                    {f.file?.filename && f.file.filename.length > 22 ? '…' : ''}
                  </button>
                ))}
              </div>
              {activeFile && (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    {activeFile.pages.map((p) => (
                      <button
                        key={p.id}
                        className={cx(
                          'rounded border px-2 py-0.5 text-[12px]',
                          activePage?.page_no === p.page_no
                            ? 'border-brand/50 text-brand'
                            : 'border-line text-sub hover:text-ink',
                        )}
                        onClick={() => setActivePageNo(p.page_no)}
                      >
                        第 {p.page_no} 页
                      </button>
                    ))}
                    <span className="flex-1" />
                    {activeFile.file && (
                      <a
                        className="text-[12px] text-brand underline"
                        href={`/api/exam-bank/files/${activeFile.file.id}?inline=1`}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        打开原始文件
                      </a>
                    )}
                  </div>
                  {activePage && (
                    <>
                      <div className="flex flex-wrap gap-2 text-[11px] text-sub">
                        <span className="chip">
                          {EXTRACT_METHOD_LABELS[activePage.extract_method] || activePage.extract_method}
                        </span>
                        <span>{activePage.char_count} 字符</span>
                        <span>{activePage.created_at ? `提取于 ${fmtTime(activePage.created_at)}` : ''}</span>
                      </div>
                      <pre className="max-h-[56vh] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-raise p-3 text-[12px] leading-relaxed">
                        {activePage.text_content || '（本页未提取到文字）'}
                      </pre>
                    </>
                  )}
                </>
              )}
            </Card>
          )}
        </div>

        {/* 右：候选题 */}
        <div className="space-y-3">
          <SectionTitle
            title="候选题审核"
            desc="编辑/核定答案/通过都会写入修订记录；通过后转正为正式题目（试点卷默认不向普通用户开放）"
            right={
              <label className="flex items-center gap-1.5 text-[12px] text-sub">
                <input
                  type="checkbox"
                  checked={showHistory}
                  onChange={(e) => {
                    setShowHistory(e.target.checked)
                    setPage(1)
                  }}
                />
                查看历史批次
              </label>
            }
          />
          <div className="flex flex-wrap gap-1.5">
            {[
              ['', '全部'],
              ['pending', '待审核'],
              ['needs_review', '待核对'],
              ['duplicate', '重复'],
              ['approved', '已通过'],
              ['rejected', '已忽略'],
              ['superseded', '历史批次（只读）'],
            ].map(([value, label]) => (
              <button
                key={value}
                className={cx(
                  'rounded-full border px-2.5 py-0.5 text-[12px]',
                  statusFilter === value
                    ? 'border-brand/50 text-brand'
                    : 'border-line text-sub hover:text-ink',
                )}
                onClick={() => {
                  setStatusFilter(value)
                  setPage(1)
                }}
              >
                {label}
              </button>
            ))}
            <span className="flex-1" />
            <button className="btn" onClick={() => refreshAll()} disabled={running}>
              刷新
            </button>
          </div>

          {candidates.length === 0 ? (
            <Empty text="当前筛选下没有候选题；若尚未解析请先点击「开始解析」" />
          ) : (
            <div className="space-y-3">
              {candidates.map((c) => {
                const flags = c.review_flags || []
                const readonly = c.status === 'superseded'
                return (
                  <Card key={c.id} className="space-y-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[13px] font-medium">
                        第 {c.seq || '?'} 题
                      </span>
                      <span className="chip">{QUESTION_TYPE_LABELS[c.question_type] || c.question_type}</span>
                      <span className={cx('chip', STATUS_TONE[c.status] || 'text-sub')}>
                        {CANDIDATE_STATUS_LABELS[c.status] || c.status}
                      </span>
                      {!c.batch_is_current && <span className="chip text-sub">批次 #{c.batch_no}（历史）</span>}
                      <span className="flex-1" />
                      <span className="text-[11px] text-sub">
                        分值 {c.score ?? '—'} · 难度 {c.difficulty ?? '—'} · 置信度 {c.confidence}
                      </span>
                    </div>
                    {flags.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {flags.map((f) => (
                          <span key={f} className="chip border-warn/40 text-warn">
                            {f}
                          </span>
                        ))}
                      </div>
                    )}
                    {c.section && <p className="text-[11px] text-sub">{c.section}</p>}
                    <p className="whitespace-pre-wrap text-[13px] leading-relaxed">{c.stem}</p>
                    {c.options && c.options.length > 0 && (
                      <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
                        {c.options.map((o) => (
                          <div key={o.key} className="text-[12px] text-sub">
                            <span className="mr-1 font-medium text-ink">{o.key}.</span>
                            {o.text}
                          </div>
                        ))}
                      </div>
                    )}
                    <div className={cx('rounded-lg border px-2.5 py-2 text-[12px]', ORIGIN_TONE[c.answer_origin] || ORIGIN_TONE.missing)}>
                      <div className="font-medium">
                        {ANSWER_ORIGIN_LABELS[c.answer_origin] || c.answer_origin}
                        {c.answer ? `：${c.answer}` : ''}
                      </div>
                      {(c.answer_origin === 'official' || c.answer_origin === 'manual') && (
                        <p className="mt-0.5 text-[11px] opacity-80">
                          {c.answer_origin === 'manual' ? '管理员核定' : '出处'}：文件 #{c.answer_file_id ?? '—'} 第 {c.answer_page_no ?? '—'} 页
                          {c.answer_raw_text ? ` · 原文片段「${c.answer_raw_text}」` : ''}
                          {c.answer_origin === 'manual' && !c.answer_file_id ? '（未标注原文出处）' : ''}
                        </p>
                      )}
                      {c.answer_origin === 'manual' && c.ai_suggested_answer && c.ai_suggested_answer !== c.answer && (
                        <p className="mt-0.5 text-[11px] opacity-80">AI 原建议：{c.ai_suggested_answer}（非官方）</p>
                      )}
                      {c.answer_origin === 'inferred' && (
                        <p className="mt-0.5 text-[11px] opacity-80">
                          AI 推测答案（非官方，仅参考，绝不会写入正式题库）
                          {c.ai_suggested_answer ? `：${c.ai_suggested_answer}` : ''}
                        </p>
                      )}
                      {c.answer_origin === 'missing' && (
                        <p className="mt-0.5 text-[11px] opacity-80">
                          原文未找到答案出处；不会编造答案，请待人工核定
                        </p>
                      )}
                    </div>
                    {c.analysis && (
                      <p className="whitespace-pre-wrap text-[12px] leading-relaxed text-sub">
                        解析（{c.analysis_origin === 'official' ? '原文' : c.analysis_origin === 'manual' ? '人工' : 'AI 辅助'}）：
                        {c.analysis}
                      </p>
                    )}
                    <div className="space-y-1 rounded-lg border border-line px-2.5 py-2 text-[11px] text-sub">
                      <p>
                        题面证据：文件 #{c.stem_file_id ?? '—'} 第 {c.stem_page_no ?? '—'} 页
                        {c.raw_text ? ` · 原文片段「${c.raw_text}」` : ' · 缺少原文片段'}
                      </p>
                      <p>知识点 id：{c.node_ids && c.node_ids.length ? c.node_ids.join('、') : '未标注'}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2">
                      <button
                        className="btn"
                        disabled={readonly || c.status === 'rejected' || c.status === 'approved' || running}
                        onClick={() => openEdit(c)}
                      >
                        <Icon d={ICONS.edit} className="mr-1 inline h-3.5 w-3.5" />
                        编辑
                      </button>
                      <button
                        className="btn"
                        disabled={readonly || c.status === 'rejected' || c.status === 'approved' || running}
                        onClick={() => openResolve(c)}
                        title="人工核定答案（来源记为管理员核定，必须填写依据）"
                      >
                        核定答案
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={
                          readonly ||
                          running ||
                          saving ||
                          c.status === 'rejected' ||
                          c.status === 'approved' ||
                          c.status === 'duplicate'
                        }
                        onClick={() => onApproveClick(c)}
                        title="审核通过并转正为正式题目（pilot 卷普通用户不可见）"
                      >
                        通过
                      </button>
                      <button
                        className="btn"
                        disabled={readonly || c.status === 'rejected' || c.status === 'approved' || running}
                        onClick={() => {
                          setRejectError('')
                          setRejectReason('')
                          setRejecting(c)
                        }}
                      >
                        忽略
                      </button>
                      <button className="btn" onClick={() => openSimilar(c)}>
                        相似题
                      </button>
                      <button className="btn" onClick={() => openTrace(c)}>
                        溯源
                      </button>
                      <span className="flex-1" />
                      <span className="text-[11px] text-sub">候选 #{c.id} · 批次 #{c.batch_no}</span>
                    </div>
                  </Card>
                )
              })}
            </div>
          )}

          {pageCount > 1 && (
            <div className="flex items-center justify-center gap-3 text-[12px] text-sub">
              <button className="btn" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>
                上一页
              </button>
              <span>
                第 {page} / {pageCount} 页（共 {total} 题）
              </span>
              <button className="btn" disabled={page >= pageCount} onClick={() => setPage((p) => p + 1)}>
                下一页
              </button>
            </div>
          )}
        </div>
      </div>

      {/* 重新解析：必须填写原因 */}
      <Modal open={parseOpen} onClose={() => !busy && setParseOpen(false)} title="重新解析（新批次）" width={520}>
        <div className="space-y-3">
          <p className="text-[12px] leading-relaxed text-sub">
            重新解析会新建一个解析批次并生成新的候选题；旧批次中<strong>未通过</strong>的候选会被标记为「已替代（只读）」，
            旧原文、AI 快照与人工修订记录保持不变；已转正题目不会被撤销。
          </p>
          <ErrorBar message={parseError} />
          <label className="block">
            <span className="mb-1 block text-[12px] text-sub">重新解析原因 *（记入批次与审计）</span>
            <textarea
              className="input min-h-[70px] w-full"
              placeholder="如：调整提示词后重跑 / 更换视觉模型 / 修复答案卷识别"
              value={parseReason}
              onChange={(e) => setParseReason(e.target.value)}
            />
          </label>
          <div className="flex justify-end gap-2">
            <button className="btn" disabled={busy} onClick={() => setParseOpen(false)}>
              取消
            </button>
            <button
              className="btn btn-primary"
              disabled={busy || !parseReason.trim()}
              onClick={() => triggerParse('reparse', parseReason.trim())}
            >
              {busy ? '提交中…' : '开始重新解析'}
            </button>
          </div>
        </div>
      </Modal>

      {/* 编辑候选题 */}
      <Modal
        open={editing !== null}
        onClose={() => !saving && (setEditing(null), setEditForm(null))}
        title={editing ? `编辑候选题 · 第 ${editing.seq || '?'} 题（候选 #${editing.id}）` : '编辑候选题'}
        width={720}
      >
        {editing && editForm && (
          <div className="space-y-3">
            <div className="rounded-lg border border-line bg-raise px-3 py-2 text-[11px] leading-relaxed text-sub">
              <p>
                答案来源：{ANSWER_ORIGIN_LABELS[editing.answer_origin] || editing.answer_origin}
                {editing.answer ? `（${editing.answer}）` : ''}
                {editing.answer_origin === 'inferred' && editing.ai_suggested_answer
                  ? ` · AI 推测：${editing.ai_suggested_answer}（非官方）`
                  : ''}
              </p>
              <p className="mt-0.5">
                本表单不修改答案与 AI 原始快照（快照用于准确率统计与追溯，永不被编辑覆盖）；答案请在卡片上点「核定答案」。
              </p>
            </div>
            <ErrorBar message={editError} />
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <label className="block">
                <span className="mb-1 block text-[12px] text-sub">题号</span>
                <input
                  className="input w-full"
                  value={editForm.seq}
                  onChange={(e) => setEditForm({ ...editForm, seq: e.target.value })}
                />
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] text-sub">题型</span>
                <select
                  className="input w-full"
                  value={editForm.question_type}
                  onChange={(e) => setEditForm({ ...editForm, question_type: e.target.value })}
                >
                  {Object.entries(QUESTION_TYPE_LABELS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] text-sub">分值</span>
                <input
                  className="input w-full"
                  inputMode="decimal"
                  value={editForm.score}
                  onChange={(e) => setEditForm({ ...editForm, score: e.target.value })}
                />
              </label>
              <label className="block">
                <span className="mb-1 block text-[12px] text-sub">难度（1–5）</span>
                <select
                  className="input w-full"
                  value={editForm.difficulty}
                  onChange={(e) => setEditForm({ ...editForm, difficulty: e.target.value })}
                >
                  <option value="">未标注</option>
                  {[1, 2, 3, 4, 5].map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">所属大题/章节</span>
              <input
                className="input w-full"
                value={editForm.section}
                onChange={(e) => setEditForm({ ...editForm, section: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">题干 *</span>
              <textarea
                className="input min-h-[90px] w-full"
                value={editForm.stem}
                onChange={(e) => setEditForm({ ...editForm, stem: e.target.value })}
              />
            </label>
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[12px] text-sub">选项（非选择题可留空）</span>
                <button
                  className="btn"
                  onClick={() =>
                    setEditForm({
                      ...editForm,
                      options: [...editForm.options, { key: '', text: '' }],
                    })
                  }
                >
                  <Icon d={ICONS.plus} className="mr-1 inline h-3.5 w-3.5" />
                  添加选项
                </button>
              </div>
              {editForm.options.map((o, idx) => (
                <div key={idx} className="flex items-center gap-2">
                  <input
                    className="input w-14"
                    placeholder="A"
                    value={o.key}
                    onChange={(e) => {
                      const next = editForm.options.map((x, i) =>
                        i === idx ? { ...x, key: e.target.value } : x,
                      )
                      setEditForm({ ...editForm, options: next })
                    }}
                  />
                  <input
                    className="input flex-1"
                    placeholder="选项内容"
                    value={o.text}
                    onChange={(e) => {
                      const next = editForm.options.map((x, i) =>
                        i === idx ? { ...x, text: e.target.value } : x,
                      )
                      setEditForm({ ...editForm, options: next })
                    }}
                  />
                  <button
                    className="btn-ghost rounded px-2 py-1 text-sub hover:text-danger"
                    onClick={() =>
                      setEditForm({
                        ...editForm,
                        options: editForm.options.filter((_, i) => i !== idx),
                      })
                    }
                  >
                    <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">解析（人工编辑后将标记为「人工」）</span>
              <textarea
                className="input min-h-[70px] w-full"
                value={editForm.analysis}
                onChange={(e) => setEditForm({ ...editForm, analysis: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">知识点 id（逗号分隔，须属于本科目）</span>
              <input
                className="input w-full"
                placeholder="如：12,15"
                value={editForm.node_ids}
                onChange={(e) => setEditForm({ ...editForm, node_ids: e.target.value })}
              />
            </label>
            {editing.revisions.length > 0 && (
              <div className="rounded-lg border border-line p-2.5">
                <p className="mb-1.5 text-[12px] font-medium">修订/审核记录（只增不删）</p>
                <div className="max-h-40 space-y-1.5 overflow-auto">
                  {editing.revisions.map((rv) => (
                    <div key={rv.id} className="text-[11px] leading-relaxed text-sub">
                      <span className="text-ink">{REVISION_ACTION_LABELS[rv.action] || rv.action}</span>
                      {' · '}
                      {rv.actor_name || '系统'}
                      {' · '}
                      {fmtTime(rv.created_at)}
                      {rv.note ? ` · ${rv.note}` : ''}
                      {rv.diff && (
                        <span>
                          {' · 变更字段：'}
                          {Object.keys(rv.diff).join('、')}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button
                className="btn"
                disabled={saving}
                onClick={() => {
                  setEditing(null)
                  setEditForm(null)
                }}
              >
                取消
              </button>
              <button className="btn btn-primary" disabled={saving || !editForm.stem.trim()} onClick={saveEdit}>
                {saving ? '保存中…' : '保存修改'}
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* 忽略候选题 */}
      <Modal
        open={rejecting !== null}
        onClose={() => !saving && setRejecting(null)}
        title={rejecting ? `忽略候选题 · 第 ${rejecting.seq || '?'} 题（候选 #${rejecting.id}）` : '忽略候选题'}
        width={480}
      >
        {rejecting && (
          <div className="space-y-3">
            <p className="text-[12px] leading-relaxed text-sub">
              忽略后该候选不会进入正式题库，记录仍保留在数据库与修订审计中（不删除）。
            </p>
            <ErrorBar message={rejectError} />
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">忽略原因（可选，记入审计）</span>
              <textarea
                className="input min-h-[60px] w-full"
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
              />
            </label>
            <div className="flex justify-end gap-2">
              <button className="btn" disabled={saving} onClick={() => setRejecting(null)}>
                取消
              </button>
              <button className="btn btn-primary" disabled={saving} onClick={confirmReject}>
                {saving ? '提交中…' : '确认忽略'}
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* 核定答案 */}
      <Modal
        open={resolving !== null}
        onClose={() => !saving && setResolving(null)}
        title={resolving ? `核定答案 · 第 ${resolving.seq || '?'} 题（候选 #${resolving.id}）` : '核定答案'}
        width={520}
      >
        {resolving && (
          <div className="space-y-3">
            <div className="rounded-lg border border-line bg-raise px-3 py-2 text-[11px] leading-relaxed text-sub">
              <p>题干：{(resolving.stem || '').slice(0, 120)}{(resolving.stem || '').length > 120 ? '…' : ''}</p>
              {resolving.options && resolving.options.length > 0 && (
                <p className="mt-1">
                  {resolving.options.map((o) => `${o.key}. ${o.text}`).join('  ')}
                </p>
              )}
              <p className="mt-1">
                当前答案来源：{ANSWER_ORIGIN_LABELS[resolving.answer_origin] || resolving.answer_origin}
                {resolving.ai_suggested_answer ? ` · AI 推测：${resolving.ai_suggested_answer}（非官方）` : ''}
              </p>
            </div>
            <ErrorBar message={resolveError} />
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">核定答案 *</span>
              <input
                className="input w-full"
                value={resolveAnswer}
                onChange={(e) => setResolveAnswer(e.target.value)}
                placeholder="如：A / ABC / 计算题答案文本"
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">核定依据 *（记为 manual，写入修订审计）</span>
              <textarea
                className="input min-h-[70px] w-full"
                placeholder="如：核对答案卷第 2 页第 3 题；或按评分标准推导"
                value={resolveNote}
                onChange={(e) => setResolveNote(e.target.value)}
              />
            </label>
            <div className="flex justify-end gap-2">
              <button className="btn" disabled={saving} onClick={() => setResolving(null)}>
                取消
              </button>
              <button className="btn btn-primary" disabled={saving} onClick={confirmResolve}>
                {saving ? '保存中…' : '确认核定'}
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* 通过：相似重复需 force + 理由 / 主观题无标答 */}
      <Modal
        open={approving !== null}
        onClose={() => !saving && setApproving(null)}
        title={approving ? `审核通过 · 第 ${approving.seq || '?'} 题（候选 #${approving.id}）` : '审核通过'}
        width={620}
      >
        {approving && (
          <div className="space-y-3">
            {approveSimilar && approveSimilar.similar.length > 0 && (
              <div className="space-y-2">
                <div className="rounded-lg border border-warn/40 bg-warn/5 px-3 py-2 text-[12px] text-warn">
                  该题与已有题目/候选相似，确认不是重复题后填写理由可强制通过（force=true）。
                </div>
                <div className="max-h-48 space-y-2 overflow-auto rounded-lg border border-line p-2">
                  {approveSimilar.similar.map((it) => (
                    <div key={`${it.kind}-${it.id}`} className="text-[12px] leading-relaxed">
                      <span className="chip mr-1">{it.origin || (it.kind === 'question' ? '题库' : '候选')}</span>
                      <span className="text-sub">
                        {it.source || `试卷 #${it.paper_id ?? '—'}`} · 相似度 {(it.similarity * 100).toFixed(1)}%
                      </span>
                      <p className="mt-0.5 text-ink">{it.stem}</p>
                    </div>
                  ))}
                </div>
                <label className="block">
                  <span className="mb-1 block text-[12px] text-sub">忽略相似重复的理由 *</span>
                  <textarea
                    className="input min-h-[60px] w-full"
                    value={approveReason}
                    onChange={(e) => setApproveReason(e.target.value)}
                  />
                </label>
                <ErrorBar message={approveError} />
                <div className="flex justify-end gap-2">
                  <button className="btn" disabled={saving} onClick={() => setApproving(null)}>
                    取消
                  </button>
                  <button className="btn btn-primary" disabled={saving} onClick={confirmForceApprove}>
                    {saving ? '提交中…' : '确认忽略相似并转正'}
                  </button>
                </div>
              </div>
            )}
            {(!approveSimilar || approveSimilar.similar.length === 0) && (
              <div className="space-y-3">
                <p className="text-[12px] leading-relaxed text-sub">
                  {approving.answer_origin !== 'official' && approving.answer_origin !== 'manual' ? (
                    <>
                      该题答案来源为「{ANSWER_ORIGIN_LABELS[approving.answer_origin] || approving.answer_origin}」，
                      不能直接转正。请返回卡片先点「核定答案」；若为主观/编程/填空题且确无标准答案，可在此勾选并填写备注。
                    </>
                  ) : (
                    '确认审核通过并转正为正式题目？'
                  )}
                </p>
                {['subjective', 'code', 'fill'].includes(approving.question_type) &&
                  approving.answer_origin !== 'official' &&
                  approving.answer_origin !== 'manual' && (
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-[12px]">
                        <input
                          type="checkbox"
                          checked={approveNoAnswer}
                          onChange={(e) => setApproveNoAnswer(e.target.checked)}
                        />
                        主观题无标准答案（显式确认，记为 manual）
                      </label>
                      <textarea
                        className="input min-h-[60px] w-full"
                        placeholder="备注 *：说明无标准答案的依据"
                        value={approveNote}
                        onChange={(e) => setApproveNote(e.target.value)}
                      />
                    </div>
                  )}
                <ErrorBar message={approveError} />
                <div className="flex justify-end gap-2">
                  <button className="btn" disabled={saving} onClick={() => setApproving(null)}>
                    取消
                  </button>
                  {['subjective', 'code', 'fill'].includes(approving.question_type) &&
                  approving.answer_origin !== 'official' &&
                  approving.answer_origin !== 'manual' ? (
                    <button
                      className="btn btn-primary"
                      disabled={saving || !approveNoAnswer}
                      onClick={confirmNoAnswerApprove}
                    >
                      {saving ? '提交中…' : '确认无标答并通过'}
                    </button>
                  ) : (
                    <button
                      className="btn btn-primary"
                      disabled={saving}
                      onClick={() => doApprove(approving, {})}
                    >
                      {saving ? '提交中…' : '确认通过并转正'}
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* 相似题对比 */}
      <Modal open={similarData !== null} onClose={() => setSimilarData(null)} title={`相似/重复题 · ${similarTitle}`} width={640}>
        {similarData && (
          <div className="space-y-3">
            <p className="text-[12px] text-sub">
              阈值：SimHash 汉明距离 ≤ {similarData.thresholds?.hamming ?? '—'} 且 3-gram Jaccard ≥ {similarData.thresholds?.jaccard ?? '—'}；
              精确重复（归一化题干完全一致）不可转正。
            </p>
            {similarData.exact.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[12px] font-medium text-danger">精确重复（{similarData.exact.length}）</p>
                {similarData.exact.map((it) => (
                  <div key={`exact-${it.kind}-${it.id}`} className="rounded-lg border border-danger/40 bg-danger/5 p-2 text-[12px]">
                    <span className="chip mr-1">{it.origin || it.kind}</span>
                    <span className="text-sub">{it.source || `试卷 #${it.paper_id ?? '—'}`}</span>
                    <p className="mt-1">{it.stem}</p>
                  </div>
                ))}
              </div>
            )}
            {similarData.similar.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[12px] font-medium text-warn">近似重复（{similarData.similar.length}）</p>
                {similarData.similar.map((it) => (
                  <div key={`sim-${it.kind}-${it.id}`} className="rounded-lg border border-warn/40 p-2 text-[12px]">
                    <span className="chip mr-1">{it.origin || it.kind}</span>
                    <span className="text-sub">
                      {it.source || `试卷 #${it.paper_id ?? '—'}`} · 相似度 {(it.similarity * 100).toFixed(1)}% · 汉明 {it.hamming}
                    </span>
                    <p className="mt-1">{it.stem}</p>
                  </div>
                ))}
              </div>
            )}
            {similarData.exact.length === 0 && similarData.similar.length === 0 && (
              <Empty text="未发现重复或相似题目" />
            )}
          </div>
        )}
      </Modal>

      {/* 溯源 */}
      <Modal open={trace !== null} onClose={() => setTrace(null)} title={`来源溯源 · ${traceTitle}`} width={720}>
        {trace && (
          <div className="max-h-[70vh] space-y-3 overflow-auto pr-1 text-[12px]">
            <div className="rounded-lg border border-line p-2.5">
              <p className="font-medium">试卷 / 批次</p>
              <p className="mt-1 text-sub">
                {trace.paper ? `${trace.paper.title}（${trace.paper.year ?? '—'} · ${PAPER_KIND_LABELS[trace.paper.paper_kind as keyof typeof PAPER_KIND_LABELS] || trace.paper.paper_kind}）` : '—'}
                {' · '}发布状态：{trace.paper?.publish_status === 'published' ? '已发布' : '试点中（未发布）'}
              </p>
              <p className="mt-0.5 text-sub">
                来源：{trace.paper?.source_note || '—'}
                {' · '}版权：{trace.paper ? COPYRIGHT_LABELS[trace.paper.copyright_status as keyof typeof COPYRIGHT_LABELS] || trace.paper.copyright_status : '—'}
              </p>
              {trace.batch && (
                <p className="mt-0.5 text-sub">
                  解析批次 #{trace.batch.batch_no} · 模型 {trace.batch.model_id || '默认'} · 提示词 {trace.batch.prompt_version} · {BATCH_PURPOSE_LABELS[trace.batch.purpose] || trace.batch.purpose}
                </p>
              )}
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-line p-2.5">
                <p className="font-medium">题面证据</p>
                {trace.stem_evidence ? (
                  <p className="mt-1 whitespace-pre-wrap text-sub">
                    文件：{trace.stem_evidence.filename || `#${trace.stem_evidence.file_id}`} · 第 {trace.stem_evidence.page_no ?? '—'} 页
                    <br />
                    {trace.stem_evidence.raw_text ? `原文片段：${trace.stem_evidence.raw_text}` : '（缺少原文片段）'}
                  </p>
                ) : (
                  <p className="mt-1 text-sub">无题面证据</p>
                )}
              </div>
              <div className={cx('rounded-lg border p-2.5', ORIGIN_TONE[trace.answer_evidence?.origin || 'missing'] || ORIGIN_TONE.missing)}>
                <p className="font-medium">答案证据（{ANSWER_ORIGIN_LABELS[trace.answer_evidence?.origin || 'missing'] || trace.answer_evidence?.origin}）</p>
                {trace.answer_evidence ? (
                  <p className="mt-1 whitespace-pre-wrap text-[11px] opacity-90">
                    答案：{trace.answer_evidence.answer || '—'}
                    {trace.answer_evidence.suggested_answer ? ` · AI 推测：${trace.answer_evidence.suggested_answer}` : ''}
                    <br />
                    出处：{trace.answer_evidence.filename ? `${trace.answer_evidence.filename}（${trace.answer_evidence.role === 'answer' ? '答案卷' : '题目卷'}）` : '未标注文件'}
                    {' · '}第 {trace.answer_evidence.page_no ?? '—'} 页
                    {trace.answer_evidence.raw_text ? (
                      <>
                        <br />
                        原文片段：{trace.answer_evidence.raw_text}
                      </>
                    ) : null}
                  </p>
                ) : (
                  <p className="mt-1 text-[11px] opacity-90">无答案证据</p>
                )}
              </div>
            </div>
            {trace.snapshot?.raw_question && (
              <details className="rounded-lg border border-line p-2.5">
                <summary className="cursor-pointer font-medium">AI 原始输出快照（不可编辑，用于准确率统计）</summary>
                <pre className="mt-2 overflow-auto whitespace-pre-wrap text-[11px] text-sub">
                  {JSON.stringify(trace.snapshot.raw_question, null, 2)}
                </pre>
              </details>
            )}
            <div className="rounded-lg border border-line p-2.5">
              <p className="font-medium">修订 / 审核时间线（只增不删）</p>
              <div className="mt-1.5 space-y-1">
                {trace.timeline.length === 0 && <p className="text-sub">暂无记录</p>}
                {trace.timeline.map((t, i) => (
                  <div key={i} className="text-[11px] leading-relaxed text-sub">
                    <span className="text-ink">{REVISION_ACTION_LABELS[t.action] || t.action}</span>
                    {' · '}{t.actor_name || '系统'}{' · '}{fmtTime(t.at)}
                    {t.note ? ` · ${t.note}` : ''}
                    {t.diff && <span> · {Object.keys(t.diff).join('、')}</span>}
                  </div>
                ))}
              </div>
            </div>
            {trace.reviews && trace.reviews.length > 0 && (
              <div className="rounded-lg border border-line p-2.5">
                <p className="font-medium">抽样核验记录</p>
                {trace.reviews.map((r) => (
                  <p key={r.id as number} className="mt-1 text-[11px] text-sub">
                    {r.sample_batch_no} · {r.status === 'done' ? '已核验' : '待核验'}
                    {r.verdict ? ` · ${JSON.stringify(r.verdict)}` : ''}
                  </p>
                ))}
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* 抽样核验 */}
      <Modal open={sampleOpen} onClose={() => !saving && setSampleOpen(false)} title="抽样核验" width={480}>
        <div className="space-y-3">
          <p className="text-[12px] leading-relaxed text-sub">
            从当前生效批次已通过候选题中随机抽样，生成待核验记录，随后到「质量与核验」页按原文逐题判分（题干/选项/答案）。
          </p>
          <ErrorBar message={error} />
          <div className="space-y-2">
            <label className="flex items-center gap-2 text-[12px]">
              <input type="radio" checked={sampleMode === 'default'} onChange={() => setSampleMode('default')} />
              默认抽样（每卷 10%、至少 5 题，可配置）
            </label>
            <label className="flex items-center gap-2 text-[12px]">
              <input type="radio" checked={sampleMode === 'n'} onChange={() => setSampleMode('n')} />
              指定数量
              <input
                className="input w-20"
                inputMode="numeric"
                value={sampleN}
                onChange={(e) => setSampleN(e.target.value)}
                disabled={sampleMode !== 'n'}
              />
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button className="btn" disabled={saving} onClick={() => setSampleOpen(false)}>取消</button>
            <button className="btn btn-primary" disabled={saving} onClick={doSample}>
              {saving ? '生成中…' : '生成抽样'}
            </button>
          </div>
        </div>
      </Modal>

    </div>
  )
}
