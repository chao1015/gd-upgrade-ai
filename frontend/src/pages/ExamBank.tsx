import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../api/auth'
import { api } from '../api/client'
import {
  COPYRIGHT_LABELS,
  type AuditResp,
  type CopyrightStatus,
  ExamPaper,
  examBankApi,
  formatBytes,
  PAPER_KIND_LABELS,
  PAPER_STATUS_LABELS,
  PUBLISH_LABELS,
  type PaperKind,
  type StorageInfo,
} from '../api/examBank'
import type { Subject } from '../api/types'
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
} from '../components/ui'

const ACCEPT = '.pdf,.docx,.png,.jpg,.jpeg,.webp,.bmp'
const PAGE_SIZE = 20

interface UploadForm {
  subject_id: string
  title: string
  year: string
  paper_kind: PaperKind
  exam_name: string
  province: string
  source_note: string
  source_url: string
  source_org: string
  obtained_at: string
  obtained_via: string
  copyright_status: CopyrightStatus
  rights_holder: string
  license_note: string
  total_score: string
  duration_min: string
}

const blankForm = (subjectId = ''): UploadForm => ({
  subject_id: subjectId,
  title: '',
  year: '',
  paper_kind: 'official',
  exam_name: '',
  province: '广东',
  source_note: '',
  source_url: '',
  source_org: '',
  obtained_at: '',
  obtained_via: '',
  copyright_status: 'internal_use',
  rights_holder: '',
  license_note: '',
  total_score: '',
  duration_min: '',
})

const KIND_TONE: Record<string, string> = {
  official: 'border-brand/40 text-brand',
  mock: 'border-warn/40 text-warn',
  ai_generated: 'border-line text-sub',
}

const COPYRIGHT_TONE: Record<string, string> = {
  public_domain: 'border-ok/40 text-ok',
  authorized: 'border-ok/40 text-ok',
  internal_use: 'border-brand/40 text-brand',
  unknown: 'border-warn/40 text-warn',
  restricted: 'border-danger/40 text-danger',
}

const AUDIT_LABELS: Record<string, string> = {
  upload: '上传试卷',
  upload_files: '追加文件',
  download: '下载原始文件',
  preview: '预览原始文件',
  update: '修改元数据',
  archive: '归档试卷',
  soft_delete: '软删除试卷',
}

function fmtTime(s: string | null | undefined) {
  if (!s) return '—'
  try {
    return new Date(s).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return s
  }
}

export default function ExamBank() {
  const navigate = useNavigate()
  const [isAdmin, setIsAdmin] = useState<boolean | null>(null)
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [papers, setPapers] = useState<ExamPaper[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [storage, setStorage] = useState<StorageInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [warnings, setWarnings] = useState<string[]>([])

  const [subjectFilter, setSubjectFilter] = useState('')
  const [yearFilter, setYearFilter] = useState('')
  const [kindFilter, setKindFilter] = useState('')
  const [publishFilter, setPublishFilter] = useState('')
  const [keyword, setKeyword] = useState('')

  const [uploadOpen, setUploadOpen] = useState(false)
  const [form, setForm] = useState<UploadForm>(() => blankForm())
  const [paperFiles, setPaperFiles] = useState<File[]>([])
  const [answerFiles, setAnswerFiles] = useState<File[]>([])
  const [fileInputKey, setFileInputKey] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [formError, setFormError] = useState('')

  const [auditOpen, setAuditOpen] = useState(false)
  const [auditData, setAuditData] = useState<AuditResp | null>(null)
  const [auditTitle, setAuditTitle] = useState('')

  const loadList = useCallback(async () => {
    const data = await examBankApi.list({
      subject_id: subjectFilter || undefined,
      year: yearFilter || undefined,
      paper_kind: kindFilter || undefined,
      publish_status: publishFilter || undefined,
      q: keyword.trim() || undefined,
      page,
      size: PAGE_SIZE,
    })
    setPapers(data.items)
    setTotal(data.total)
  }, [subjectFilter, yearFilter, kindFilter, publishFilter, keyword, page])

  const refreshAll = useCallback(async () => {
    try {
      setError('')
      const [list, st] = await Promise.all([loadList(), examBankApi.storage()])
      setStorage(st)
    } catch (e) {
      setError((e as Error).message)
    }
  }, [loadList])

  useEffect(() => {
    authApi
      .status()
      .then((s) => {
        const ok = s.user?.role === 'admin'
        setIsAdmin(ok)
        if (ok) {
          return api.get<Subject[]>('/subjects').then((subs) => {
            setSubjects(subs)
            setForm((f) => ({ ...f, subject_id: f.subject_id || String(subs[0]?.id ?? '') }))
          })
        }
        return undefined
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  useEffect(() => {
    if (isAdmin !== true) return
    refreshAll().finally(() => setLoading(false))
  }, [isAdmin, refreshAll])

  const years = useMemo(() => {
    const set = new Set<number>()
    papers.forEach((p) => p.year && set.add(p.year))
    return Array.from(set).sort((a, b) => b - a)
  }, [papers])

  const openUpload = () => {
    setFormError('')
    setMsg('')
    setWarnings([])
    setForm(blankForm(String(subjects[0]?.id ?? '')))
    setPaperFiles([])
    setAnswerFiles([])
    setFileInputKey((k) => k + 1)
    setUploadOpen(true)
  }

  const submitUpload = async () => {
    const title = form.title.trim()
    const sourceNote = form.source_note.trim()
    if (!form.subject_id) return setFormError('请选择科目')
    if (!title) return setFormError('请填写试卷标题')
    if (!sourceNote) return setFormError('请填写来源说明')
    if (form.copyright_status === 'authorized' && !form.rights_holder.trim())
      return setFormError('版权状态为「已获授权」时必须填写权利人')
    if (form.source_url.trim() && !/^https?:\/\//i.test(form.source_url.trim()))
      return setFormError('来源链接只允许 http:// 或 https:// 开头')
    if (paperFiles.length + answerFiles.length === 0)
      return setFormError('至少选择一个文件（题目卷或答案卷）')

    const fd = new FormData()
    fd.append('subject_id', form.subject_id)
    fd.append('title', title)
    fd.append('paper_kind', form.paper_kind)
    fd.append('source_note', sourceNote)
    fd.append('copyright_status', form.copyright_status)
    fd.append('province', form.province.trim() || '广东')
    const optional: Array<[string, string]> = [
      ['year', form.year],
      ['exam_name', form.exam_name.trim()],
      ['source_url', form.source_url.trim()],
      ['source_org', form.source_org.trim()],
      ['obtained_at', form.obtained_at],
      ['obtained_via', form.obtained_via.trim()],
      ['rights_holder', form.rights_holder.trim()],
      ['license_note', form.license_note.trim()],
      ['total_score', form.total_score],
      ['duration_min', form.duration_min],
    ]
    optional.forEach(([k, v]) => {
      if (v) fd.append(k, v)
    })
    paperFiles.forEach((f) => fd.append('files', f))
    answerFiles.forEach((f) => fd.append('answer_files', f))

    setUploading(true)
    setFormError('')
    setWarnings([])
    try {
      const res = await examBankApi.create(fd)
      setUploadOpen(false)
      setMsg(
        `已上传「${res.paper.title}」（${res.paper.file_count} 个文件，当前为试点状态，仅管理员可见）`,
      )
      setWarnings(res.warnings)
      setPage(1)
      await refreshAll()
    } catch (e) {
      setFormError((e as Error).message)
    } finally {
      setUploading(false)
    }
  }

  const archive = async (p: ExamPaper) => {
    if (
      !window.confirm(
        `确定归档「${p.title}」吗？归档后该卷题目全部下架、退出统计与检索，但文件和记录保留，且不能再追加文件。`,
      )
    )
      return
    setError('')
    try {
      await examBankApi.archive(p.id)
      setMsg(`已归档「${p.title}」`)
      await refreshAll()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const remove = async (p: ExamPaper) => {    if (
      !window.confirm(
        `确定删除「${p.title}」吗？仅零候选、零批次、零审计记录的干净卷允许删除；删除为软删除，文件与记录仍保留在库中。`,
      )
    )
      return
    setError('')
    try {
      await examBankApi.remove(p.id)
      setMsg(`已删除「${p.title}」`)
      await refreshAll()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const openAudit = async (p: ExamPaper) => {
    setAuditTitle(p.title)
    setAuditData(null)
    setAuditOpen(true)
    try {
      setAuditData(await examBankApi.audit(p.id))
    } catch (e) {
      setError((e as Error).message)
      setAuditOpen(false)
    }
  }

  const publish = async (p: ExamPaper) => {
    if (
      !window.confirm(
        `确定发布「${p.title}」吗？发布后该卷已转正题目将立即对普通用户可见并进入官方真题统计/检索；若曾在题库手工停用某题，重新发布整卷会再次启用。`,
      )
    )
      return
    setError('')
    setMsg('')
    try {
      await examBankApi.publishPaper(p.id, true)
      setMsg(`已发布「${p.title}」，该卷已转正题目对普通用户可见`)
      await refreshAll()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const unpublish = async (p: ExamPaper) => {
    if (
      !window.confirm(
        `确定取消发布「${p.title}」吗？该卷将回到试点态，已转正题目全部下架（不删题、不回退审核记录），并退出统计与检索。`,
      )
    )
      return
    setError('')
    setMsg('')
    try {
      await examBankApi.unpublishPaper(p.id)
      setMsg(`已取消发布「${p.title}」，回到试点态`)
      await refreshAll()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  if (isAdmin === null) return <Loader />

  if (!isAdmin) {
    return (
      <div className="space-y-4">
        <SectionTitle title="真题资料库" />
        <Empty text="真题资料库仅管理员可用；普通账号可在题库中练习已发布的题目。" />
      </div>
    )
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <div className="space-y-4">
      <SectionTitle
        title="真题资料库"
        desc="管理员上传历年真题（题目卷 / 答案卷），记录来源与版权；默认试点态不向普通用户开放"
        right={
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn" onClick={() => navigate('/exam-bank/quality')}>
              质量与核验
            </button>
            <button className="btn" onClick={() => navigate('/exam-bank/stats')}>
              真题分析
            </button>
            <button className="btn btn-primary" onClick={openUpload}>
              <Icon d={ICONS.plus} className="h-3.5 w-3.5" />
              上传试卷
            </button>
          </div>
        }
      />

      {storage && (
        <Card className="space-y-2">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-sub">
            <span>存储后端：{storage.backend}</span>
            <span>
              已用 {formatBytes(storage.storage_usage_bytes)} / 配额 {formatBytes(storage.quota_bytes)}
            </span>
            <span>试卷 {storage.paper_count} 份</span>
            <span>文件 {storage.file_count} 个</span>
            {storage.quota_exceeded && <span className="text-danger">配额已满</span>}
          </div>
          <Progress
            value={storage.quota_bytes ? storage.storage_usage_bytes / storage.quota_bytes : 0}
            tone={storage.quota_exceeded ? 'danger' : 'brand'}
          />
        </Card>
      )}

      <ErrorBar message={error} />
      {msg && <p className="text-[12px] text-ok">{msg}</p>}
      {warnings.length > 0 && (
        <div className="rounded-lg border border-warn/40 bg-warn/5 px-3 py-2 text-[12px] text-warn">
          {warnings.map((w, i) => (
            <p key={i}>{w}</p>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          className="input max-w-[240px] flex-1"
          placeholder="搜索试卷标题"
          value={keyword}
          onChange={(e) => {
            setKeyword(e.target.value)
            setPage(1)
          }}
        />
        <select
          className="input w-auto"
          value={subjectFilter}
          onChange={(e) => {
            setSubjectFilter(e.target.value)
            setPage(1)
          }}
        >
          <option value="">全部科目</option>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <select
          className="input w-auto"
          value={yearFilter}
          onChange={(e) => {
            setYearFilter(e.target.value)
            setPage(1)
          }}
        >
          <option value="">全部年份</option>
          {years.map((y) => (
            <option key={y} value={y}>
              {y}
            </option>
          ))}
        </select>
        <select
          className="input w-auto"
          value={kindFilter}
          onChange={(e) => {
            setKindFilter(e.target.value)
            setPage(1)
          }}
        >
          <option value="">全部来源</option>
          <option value="official">官方真题</option>
          <option value="mock">模拟题</option>
          <option value="ai_generated">AI 生成题</option>
        </select>
        <select
          className="input w-auto"
          value={publishFilter}
          onChange={(e) => {
            setPublishFilter(e.target.value)
            setPage(1)
          }}
        >
          <option value="">全部发布状态</option>
          <option value="pilot">试点中（未发布）</option>
          <option value="published">已发布</option>
        </select>
      </div>

      {loading ? (
        <Loader />
      ) : papers.length === 0 ? (
        <Empty
          text="还没有试卷资料，点右上角「上传试卷」放入第一份真题（题目卷 / 答案卷）"
          action={
            <button className="btn btn-primary" onClick={openUpload}>
              上传试卷
            </button>
          }
        />
      ) : (
        <div className="space-y-3">
          {papers.map((p) => (
            <Card key={p.id} className="space-y-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className={cx('chip', KIND_TONE[p.paper_kind])}>
                  {PAPER_KIND_LABELS[p.paper_kind]}
                </span>
                <span className={cx('chip', COPYRIGHT_TONE[p.copyright_status])}>
                  {COPYRIGHT_LABELS[p.copyright_status]}
                </span>
                <span
                  className={cx(
                    'chip',
                    p.publish_status === 'published'
                      ? 'border-ok/40 text-ok'
                      : 'border-warn/40 text-warn',
                  )}
                >
                  {PUBLISH_LABELS[p.publish_status]}
                </span>
                {p.status === 'archived' && <span className="chip text-sub">已归档</span>}
                {p.status === 'failed' && <span className="chip text-danger">失败</span>}
                <span className="flex-1" />
                <button
                  className="btn-ghost rounded px-2 py-1 text-[12px] text-brand hover:bg-raise"
                  onClick={() => navigate(`/exam-bank/papers/${p.id}/review`)}
                >
                  <Icon d={ICONS.edit} className="mr-1 inline h-3.5 w-3.5" />
                  审核工作台
                </button>
                {p.publish_status === 'pilot' && p.status !== 'archived' ? (
                  <button
                    className="btn-ghost rounded px-2 py-1 text-[12px] text-ok hover:bg-raise"
                    onClick={() => publish(p)}
                  >
                    发布
                  </button>
                ) : p.publish_status === 'published' ? (
                  <button
                    className="btn-ghost rounded px-2 py-1 text-[12px] text-warn hover:bg-raise"
                    onClick={() => unpublish(p)}
                  >
                    取消发布
                  </button>
                ) : null}
                <button
                  className="btn-ghost rounded px-2 py-1 text-[12px] text-sub hover:bg-raise hover:text-ink"
                  onClick={() => openAudit(p)}
                >
                  <Icon d={ICONS.clock} className="mr-1 inline h-3.5 w-3.5" />
                  审计
                </button>
                {p.status !== 'archived' && (
                  <button
                    className="btn-ghost rounded px-2 py-1 text-[12px] text-sub hover:bg-raise hover:text-ink"
                    onClick={() => archive(p)}
                  >
                    归档
                  </button>
                )}
                <button
                  className="btn-ghost rounded px-2 py-1 text-[12px] text-sub hover:bg-raise hover:text-danger"
                  onClick={() => remove(p)}
                >
                  <Icon d={ICONS.trash} className="mr-1 inline h-3.5 w-3.5" />
                  删除
                </button>
              </div>

              <div>
                <h3 className="text-[14px] font-medium leading-snug">
                  {p.title}
                  {p.year ? `（${p.year}）` : ''}
                </h3>
                <p className="mt-1 text-[12px] text-sub">
                  {p.subject_name || `科目 #${p.subject_id}`} · {PAPER_STATUS_LABELS[p.status] || p.status}
                  {p.source_org ? ` · 来源：${p.source_org}` : ''}
                  {p.exam_name ? ` · ${p.exam_name}` : ''}
                </p>
                <p className="mt-1 whitespace-pre-wrap text-[12px] leading-relaxed text-sub">
                  来源说明：{p.source_note}
                  {p.source_url && (
                    <>
                      {' '}
                      ·{' '}
                      <a
                        className="text-brand underline"
                        href={p.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        来源链接
                      </a>
                    </>
                  )}
                  {p.rights_holder ? ` · 权利人：${p.rights_holder}` : ''}
                  {p.license_note ? ` · 授权说明：${p.license_note}` : ''}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-sub">
                <span>文件 {p.file_count} 个</span>
                <span>候选题 {p.candidate_count}</span>
                <span>已转正 {p.approved_count}</span>
                <span>批次 {p.batch_count}</span>
                <span>上传于 {fmtTime(p.created_at)}</span>
              </div>

              {p.files && p.files.length > 0 && (
                <div className="flex flex-wrap gap-2 border-t border-line pt-2">
                  {p.files.map((f) => (
                    <a
                      key={f.id}
                      className="flex items-center gap-1.5 rounded-md border border-line px-2 py-1 text-[12px] text-sub hover:bg-raise hover:text-ink"
                      href={`/api/exam-bank/files/${f.id}?inline=1`}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={`${f.filename} · ${formatBytes(f.size)} · sha256 ${f.sha256.slice(0, 12)}…`}
                    >
                      <Icon d={ICONS.paper} className="h-3.5 w-3.5" />
                      <span className="chip">{f.role === 'answer' ? '答案卷' : '题目卷'}</span>
                      <span className="max-w-[220px] truncate">{f.filename}</span>
                      <span>{formatBytes(f.size)}</span>
                    </a>
                  ))}
                </div>
              )}
            </Card>
          ))}

          {pageCount > 1 && (
            <div className="flex items-center justify-center gap-3 pt-1 text-[12px] text-sub">
              <button
                className="btn"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                上一页
              </button>
              <span>
                第 {page} / {pageCount} 页（共 {total} 份）
              </span>
              <button
                className="btn"
                disabled={page >= pageCount}
                onClick={() => setPage((p) => Math.min(pageCount, p + 1))}
              >
                下一页
              </button>
            </div>
          )}
        </div>
      )}

      <Modal open={uploadOpen} onClose={() => !uploading && setUploadOpen(false)} title="上传试卷" width={680}>
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">科目 *</span>
              <select
                className="input w-full"
                value={form.subject_id}
                onChange={(e) => setForm({ ...form, subject_id: e.target.value })}
              >
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">来源类型 *</span>
              <select
                className="input w-full"
                value={form.paper_kind}
                onChange={(e) => setForm({ ...form, paper_kind: e.target.value as PaperKind })}
              >
                <option value="official">官方真题</option>
                <option value="mock">模拟题</option>
                <option value="ai_generated">AI 生成题</option>
              </select>
            </label>
          </div>

          <label className="block">
            <span className="mb-1 block text-[12px] text-sub">试卷标题 *</span>
            <input
              className="input w-full"
              placeholder="如：2024 年广东省普通专升本 高等数学 真题"
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
            />
          </label>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">年份</span>
              <input
                className="input w-full"
                inputMode="numeric"
                placeholder="2024"
                value={form.year}
                onChange={(e) => setForm({ ...form, year: e.target.value.replace(/[^\d]/g, '') })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">卷面总分</span>
              <input
                className="input w-full"
                inputMode="decimal"
                placeholder="100"
                value={form.total_score}
                onChange={(e) => setForm({ ...form, total_score: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">考试时长（分钟）</span>
              <input
                className="input w-full"
                inputMode="numeric"
                placeholder="120"
                value={form.duration_min}
                onChange={(e) => setForm({ ...form, duration_min: e.target.value.replace(/[^\d]/g, '') })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">考试全称</span>
              <input
                className="input w-full"
                placeholder="广东省普通专升本招生考试"
                value={form.exam_name}
                onChange={(e) => setForm({ ...form, exam_name: e.target.value })}
              />
            </label>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">版权状态 *</span>
              <select
                className="input w-full"
                value={form.copyright_status}
                onChange={(e) =>
                  setForm({ ...form, copyright_status: e.target.value as CopyrightStatus })
                }
              >
                <option value="public_domain">官方公开发布</option>
                <option value="authorized">已获授权</option>
                <option value="internal_use">内部学习使用</option>
                <option value="unknown">未确认授权（不可转正）</option>
                <option value="restricted">受限禁用（仅存档）</option>
              </select>
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">
                权利人{form.copyright_status === 'authorized' ? ' *' : ''}
              </span>
              <input
                className="input w-full"
                placeholder="如：广东省教育考试院"
                value={form.rights_holder}
                onChange={(e) => setForm({ ...form, rights_holder: e.target.value })}
              />
            </label>
          </div>

          <label className="block">
            <span className="mb-1 block text-[12px] text-sub">来源说明 *（写清出处；用于版权与追溯）</span>
            <textarea
              className="input min-h-[64px] w-full"
              placeholder="如：广东省教育考试院官网公开发布；或某公众号/网盘收集，仅内部学习使用"
              value={form.source_note}
              onChange={(e) => setForm({ ...form, source_note: e.target.value })}
            />
          </label>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">来源机构</span>
              <input
                className="input w-full"
                placeholder="如：广东省教育考试院"
                value={form.source_org}
                onChange={(e) => setForm({ ...form, source_org: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">来源链接（http/https）</span>
              <input
                className="input w-full"
                placeholder="https://…"
                value={form.source_url}
                onChange={(e) => setForm({ ...form, source_url: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">获取渠道</span>
              <input
                className="input w-full"
                placeholder="考试院官网 / 学校 / 公众号 / 网盘 / 其他"
                value={form.obtained_via}
                onChange={(e) => setForm({ ...form, obtained_via: e.target.value })}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">获取日期</span>
              <input
                className="input w-full"
                type="date"
                value={form.obtained_at}
                onChange={(e) => setForm({ ...form, obtained_at: e.target.value })}
              />
            </label>
          </div>

          <label className="block">
            <span className="mb-1 block text-[12px] text-sub">授权/使用说明</span>
            <input
              className="input w-full"
              placeholder="如：仅站内学习使用，不对外分发原文"
              value={form.license_note}
              onChange={(e) => setForm({ ...form, license_note: e.target.value })}
            />
          </label>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">
                题目卷（可多选，PDF / DOCX / 图片）
              </span>
              <input
                key={`paper-${fileInputKey}`}
                className="input w-full p-1.5 text-[12px]"
                type="file"
                multiple
                accept={ACCEPT}
                onChange={(e) => setPaperFiles(Array.from(e.target.files || []))}
              />
              <span className="mt-1 block text-[11px] text-sub">
                已选 {paperFiles.length} 个：{paperFiles.map((f) => f.name).join('、') || '—'}
              </span>
            </label>
            <label className="block">
              <span className="mb-1 block text-[12px] text-sub">答案卷（可多选，选填）</span>
              <input
                key={`answer-${fileInputKey}`}
                className="input w-full p-1.5 text-[12px]"
                type="file"
                multiple
                accept={ACCEPT}
                onChange={(e) => setAnswerFiles(Array.from(e.target.files || []))}
              />
              <span className="mt-1 block text-[11px] text-sub">
                已选 {answerFiles.length} 个：{answerFiles.map((f) => f.name).join('、') || '—'}
              </span>
            </label>
          </div>

          <p className="text-[11px] text-sub">
            单文件 ≤ 50 MB、单卷 ≤ 200 MB、单卷 ≤ 30 个文件、全库配额 5 GB；上传后默认为「试点中（未发布）」，普通用户不可见，需后续显式发布。
          </p>

          {formError && <p className="text-[12px] text-danger">{formError}</p>}

          <div className="flex justify-end gap-2 pt-1">
            <button className="btn" disabled={uploading} onClick={() => setUploadOpen(false)}>
              取消
            </button>
            <button className="btn btn-primary" disabled={uploading} onClick={submitUpload}>
              {uploading ? '上传中…' : '上传'}
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={auditOpen} onClose={() => setAuditOpen(false)} title={`审计时间线 · ${auditTitle}`} width={620}>
        {!auditData ? (
          <Loader />
        ) : auditData.events.length === 0 ? (
          <Empty text="暂无审计记录" />
        ) : (
          <div className="space-y-2">
            {auditData.events.map((e, i) => (
              <div key={i} className="rounded-md border border-line px-2.5 py-2 text-[12px]">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="chip">{AUDIT_LABELS[e.action] || e.action}</span>
                  <span className="text-sub">{fmtTime(e.at)}</span>
                  <span className="text-sub">
                    操作人：{e.actor_name || '系统'}（#{e.actor_id ?? '—'}）
                  </span>
                  {e.ip && <span className="text-sub">IP {e.ip}</span>}
                </div>
                {e.filename ? (
                  <p className="mt-1 text-sub">
                    文件：{String(e.filename)}
                    {e.file_id ? `（#${String(e.file_id)}）` : ''}
                  </p>
                ) : null}
                {Array.isArray(e.fields) ? (
                  <p className="mt-1 text-sub">字段：{(e.fields as string[]).join('、')}</p>
                ) : null}
                {Array.isArray(e.files) ? (
                  <p className="mt-1 text-sub">
                    共 {e.files.length} 个文件：
                    {(e.files as Array<{ filename: string }>).map((f) => f.filename).join('、')}
                  </p>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </Modal>
    </div>
  )
}
