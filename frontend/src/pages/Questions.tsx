import { useEffect, useMemo, useState } from 'react'
import { type AiPanelContext } from '../api/ai'
import { api, qs } from '../api/client'
import type { ImportResult, Node, Question, Subject } from '../api/types'
import AiPanel from '../components/AiPanel'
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
  subjectColor,
} from '../components/ui'

const TYPES: Array<{ value: string; label: string }> = [
  { value: 'single', label: '单选' },
  { value: 'multiple', label: '多选' },
  { value: 'judge', label: '判断' },
  { value: 'fill', label: '填空' },
  { value: 'code', label: '编程' },
  { value: 'subjective', label: '主观' },
]

const TYPE_LABEL: Record<string, string> = Object.fromEntries(
  TYPES.map((t) => [t.value, t.label]),
)

interface OptionItem {
  key: string
  text: string
}

interface FormState {
  id?: number
  subject_id: number
  type: string
  stem: string
  options: OptionItem[]
  answer: string
  answer_alt: string
  analysis: string
  source: string
  difficulty: number
  score: number
  node_ids: number[]
  test_cases: string
}

function blankForm(subjectId: number): FormState {
  return {
    subject_id: subjectId,
    type: 'single',
    stem: '',
    options: [
      { key: 'A', text: '' },
      { key: 'B', text: '' },
      { key: 'C', text: '' },
      { key: 'D', text: '' },
    ],
    answer: '',
    answer_alt: '',
    analysis: '',
    source: '',
    difficulty: 3,
    score: 2,
    node_ids: [],
    test_cases: '[\n  {"input": "1 2\\n", "output": "3\\n"}\n]',
  }
}

export default function Questions() {
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [subjectId, setSubjectId] = useState<number | null>(null)
  const [nodes, setNodes] = useState<Node[]>([])
  const [items, setItems] = useState<Question[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState({ type: '', keyword: '', difficulty: '' })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [form, setForm] = useState<FormState | null>(null)
  const [showImport, setShowImport] = useState(
    () => new URLSearchParams(window.location.search).get('panel') === 'import',
  )
  const [importText, setImportText] = useState('')
  const [importMsg, setImportMsg] = useState('')
  const [importMode, setImportMode] = useState<'json' | 'file'>('file')
  const [fileResult, setFileResult] = useState<ImportResult | null>(null)
  const [uploading, setUploading] = useState(false)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiCtx, setAiCtx] = useState<AiPanelContext | null>(null)

  const size = 15

  useEffect(() => {
    api
      .get<Subject[]>('/subjects')
      .then((list) => {
        setSubjects(list)
        if (list.length) setSubjectId(list[0].id)
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    if (!subjectId) return
    api.get<Node[]>(`/knowledge${qs({ subject_id: subjectId })}`).then(setNodes).catch(() => undefined)
  }, [subjectId])

  const load = () => {
    if (!subjectId) return
    const params: Record<string, unknown> = {
      subject_id: subjectId,
      type: filters.type,
      keyword: filters.keyword,
      page,
      size,
    }
    if (filters.difficulty) params.difficulty_min = Number(filters.difficulty)
    if (filters.difficulty) params.difficulty_max = Number(filters.difficulty)
    api
      .get<{ total: number; items: Question[] }>(`/questions${qs(params)}`)
      .then((res) => {
        setItems(res.items)
        setTotal(res.total)
      })
      .catch((e: Error) => setError(e.message))
  }

  useEffect(load, [subjectId, page, filters])

  const uploadTable = async (file: File) => {
    if (!subjectId) {
      setImportMsg('先选一个科目')
      return
    }
    setUploading(true)
    setFileResult(null)
    setImportMsg('')
    try {
      const fd = new FormData()
      fd.append('file', file)
      // 走裸 fetch：api.post 会强行加 application/json，multipart 的 boundary 就没了
      const res = await fetch(`/api/questions/import-file?subject_id=${subjectId}`, {
        method: 'POST',
        body: fd,
        credentials: 'same-origin',
      })
      if (res.status === 401) window.dispatchEvent(new CustomEvent('zb:unauthorized'))
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        throw new Error(typeof data.detail === 'string' ? data.detail : `导入失败（${res.status}）`)
      }
      setFileResult(data as ImportResult)
      load()
    } catch (e) {
      setImportMsg((e as Error).message)
    } finally {
      setUploading(false)
    }
  }

  const nodeName = useMemo(() => {
    const map = new Map(nodes.map((n) => [n.id, n.title]))
    return (id: number) => map.get(id) || `#${id}`
  }, [nodes])

  const openNew = () => {
    if (!subjectId) return
    setForm(blankForm(subjectId))
  }

  const openAi = (q: Question) => {
    setAiCtx({ mode: 'solve', questionId: q.id, hint: q.stem.slice(0, 90) })
    setAiOpen(true)
  }

  const openEdit = (q: Question) => {
    let testCases = '[\n  {"input": "", "output": ""}\n]'
    const opt = q.options as OptionItem[] | null
    const raw = opt as unknown as { test_cases?: unknown } | null
    if (q.type === 'code' && raw && typeof raw === 'object' && 'test_cases' in raw) {
      testCases = JSON.stringify(raw.test_cases, null, 2)
    }
    setForm({
      id: q.id,
      subject_id: q.subject_id,
      type: q.type,
      stem: q.stem,
      options:
        q.type === 'judge'
          ? [
              { key: 'T', text: '正确' },
              { key: 'F', text: '错误' },
            ]
          : Array.isArray(opt)
            ? opt.filter((o) => o && o.key)
            : [],
      answer: q.answer || '',
      answer_alt: q.answer_alt || '',
      analysis: q.analysis || '',
      source: q.source || '',
      difficulty: q.difficulty,
      score: q.score,
      node_ids: q.node_ids || [],
      test_cases: testCases,
    })
  }

  const changeType = (type: string) => {
    if (!form) return
    let options = form.options
    if (type === 'judge') options = [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }]
    else if (['single', 'multiple'].includes(type) && options.length < 2)
      options = [
        { key: 'A', text: '' },
        { key: 'B', text: '' },
        { key: 'C', text: '' },
        { key: 'D', text: '' },
      ]
    setForm({ ...form, type, options, answer: '' })
  }

  const submit = async () => {
    if (!form) return
    if (!form.stem.trim()) {
      setError('题干不能为空')
      return
    }
    let options: unknown = form.options
    if (form.type === 'code') {
      try {
        options = { test_cases: JSON.parse(form.test_cases || '[]') }
      } catch {
        setError('测试用例不是合法 JSON')
        return
      }
    }
    const payload = {
      subject_id: form.subject_id,
      type: form.type,
      stem: form.stem.trim(),
      options,
      answer: form.answer,
      answer_alt: form.answer_alt || null,
      analysis: form.analysis || null,
      source: form.source || null,
      difficulty: form.difficulty,
      score: form.score,
      node_ids: form.node_ids,
    }
    try {
      if (form.id) await api.patch(`/questions/${form.id}`, payload)
      else await api.post('/questions', payload)
      setForm(null)
      setError('')
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const remove = async (q: Question) => {
    if (!confirm('删除这道题？相关作答记录会一起消失。')) return
    try {
      await api.del(`/questions/${q.id}`)
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const doImport = async () => {
    if (!subjectId) return
    try {
      const parsed = JSON.parse(importText)
      const list = Array.isArray(parsed) ? parsed : parsed.questions
      if (!Array.isArray(list)) throw new Error('需要是题目数组，或带 questions 字段的对象')
      const res = await api.post<{
        created: number
        skipped: number
        failed: number
        messages: string[]
      }>(`/questions/import${qs({ subject_id: subjectId })}`, list)
      setImportMsg(
        `成功 ${res.created}，重复跳过 ${res.skipped}，失败 ${res.failed}${
          res.messages.length ? `｜${res.messages.join('；')}` : ''
        }`,
      )
      load()
    } catch (e) {
      setImportMsg((e as Error).message)
    }
  }

  const pickFile = async (file: File) => {
    const text = await file.text()
    setImportText(text)
  }

  if (loading) return <Loader />

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="题库"
        desc="六种题型都支持。判断题用 T/F，填空多个可接受答案用 | 分隔。"
        right={
          <div className="flex gap-2">
            <button className="btn" onClick={() => setShowImport(true)}>
              批量导入
            </button>
            <button className="btn btn-primary" onClick={openNew} disabled={!subjectId}>
              <Icon d={ICONS.plus} className="h-3.5 w-3.5" /> 新增题目
            </button>
          </div>
        }
      />

      <div className="flex flex-wrap gap-1.5">
        {subjects.map((s) => (
          <button
            key={s.id}
            onClick={() => {
              setSubjectId(s.id)
              setPage(1)
            }}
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

      <Card className="flex flex-wrap items-center gap-2 py-2.5">
        <select
          className="input w-auto"
          value={filters.type}
          onChange={(e) => {
            setFilters({ ...filters, type: e.target.value })
            setPage(1)
          }}
        >
          <option value="">全部题型</option>
          {TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
        <select
          className="input w-auto"
          value={filters.difficulty}
          onChange={(e) => {
            setFilters({ ...filters, difficulty: e.target.value })
            setPage(1)
          }}
        >
          <option value="">全部难度</option>
          {[1, 2, 3, 4, 5].map((d) => (
            <option key={d} value={d}>
              难度 {d}
            </option>
          ))}
        </select>
        <input
          className="input w-auto min-w-[180px] flex-1"
          placeholder="搜索题干关键词"
          value={filters.keyword}
          onChange={(e) => {
            setFilters({ ...filters, keyword: e.target.value })
            setPage(1)
          }}
        />
        <span className="text-[12px] text-sub">共 {total} 题</span>
      </Card>

      {items.length === 0 ? (
        <Empty
          text="这个科目还没有题目。可以手录，也可以批量导入 JSON。"
          action={
            <button className="btn btn-primary" onClick={() => setShowImport(true)}>
              导入题库
            </button>
          }
        />
      ) : (
        <Card className="p-0">
          <table className="w-full">
            <thead>
              <tr>
                <th className="th w-[64px]">题型</th>
                <th className="th">题干</th>
                <th className="th w-[70px]">难度</th>
                <th className="th w-[80px]">知识点</th>
                <th className="th w-[120px]">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((q) => (
                <tr key={q.id} className="hover:bg-raise/60">
                  <td className="td">
                    <span className="chip">{TYPE_LABEL[q.type]}</span>
                  </td>
                  <td className="td">
                    <p className="line-clamp-2 cursor-pointer leading-snug" onClick={() => openEdit(q)}>
                      {q.stem}
                    </p>
                    <p className="mt-0.5 flex flex-wrap gap-1 text-[11px] text-sub">
                      {q.source && <span>来源：{q.source}</span>}
                      {q.node_ids.slice(0, 2).map((id) => (
                        <span key={id}>· {nodeName(id)}</span>
                      ))}
                    </p>
                  </td>
                  <td className="td text-sub">{q.difficulty}</td>
                  <td className="td text-sub">{q.node_ids.length}</td>
                  <td className="td">
                    <div className="flex gap-1">
                      <button
                        className="btn btn-ghost px-1.5 py-1 text-brand"
                        title="AI 帮我分析"
                        onClick={() => openAi(q)}
                      >
                        <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" />
                      </button>
                      <button className="btn btn-ghost px-1.5 py-1" title="编辑" onClick={() => openEdit(q)}>
                        <Icon d={ICONS.edit} className="h-3.5 w-3.5" />
                      </button>
                      <button
                        className="btn btn-ghost px-1.5 py-1 text-danger"
                        onClick={() => remove(q)}
                      >
                        <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-between px-3 py-2 text-[12px] text-sub">
            <span>
              第 {page} / {Math.max(1, Math.ceil(total / size))} 页
            </span>
            <div className="flex gap-2">
              <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                上一页
              </button>
              <button
                className="btn"
                disabled={page >= Math.ceil(total / size)}
                onClick={() => setPage(page + 1)}
              >
                下一页
              </button>
            </div>
          </div>
        </Card>
      )}

      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? '编辑题目' : '新增题目'} width={720}>
        {form && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="label">题型</label>
                <select
                  className="input"
                  value={form.type}
                  onChange={(e) => changeType(e.target.value)}
                >
                  {TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">难度（1-5）</label>
                <select
                  className="input"
                  value={form.difficulty}
                  onChange={(e) => setForm({ ...form, difficulty: Number(e.target.value) })}
                >
                  {[1, 2, 3, 4, 5].map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="label">题干（支持 Markdown 与 $公式$）</label>
              <textarea
                className="input min-h-[80px]"
                value={form.stem}
                onChange={(e) => setForm({ ...form, stem: e.target.value })}
              />
            </div>

            {['single', 'multiple', 'judge'].includes(form.type) && (
              <div>
                <div className="mb-1 flex items-center justify-between">
                  <label className="label mb-0">
                    选项（点字母设为正确答案{form.type === 'multiple' ? '，可多选' : ''}）
                  </label>
                  {form.type !== 'judge' && (
                    <button
                      className="text-[12px] text-brand"
                      onClick={() =>
                        setForm({
                          ...form,
                          options: [
                            ...form.options,
                            {
                              key: String.fromCharCode(65 + form.options.length),
                              text: '',
                            },
                          ],
                        })
                      }
                    >
                      + 加选项
                    </button>
                  )}
                </div>
                <div className="space-y-1.5">
                  {form.options.map((o, idx) => {
                    const chosen = form.answer.includes(o.key)
                    return (
                      <div key={o.key} className="flex items-center gap-2">
                        <button
                          className={cx(
                            'flex h-6 w-6 shrink-0 items-center justify-center rounded-md border text-[12px]',
                            chosen
                              ? 'border-brand bg-brand text-white'
                              : 'border-line text-sub hover:bg-raise',
                          )}
                          onClick={() => {
                            if (form.type === 'multiple') {
                              const set = new Set(form.answer.split('').filter(Boolean))
                              if (set.has(o.key)) set.delete(o.key)
                              else set.add(o.key)
                              setForm({ ...form, answer: [...set].sort().join('') })
                            } else {
                              setForm({ ...form, answer: o.key })
                            }
                          }}
                        >
                          {o.key}
                        </button>
                        <input
                          className="input flex-1"
                          value={o.text}
                          onChange={(e) => {
                            const next = [...form.options]
                            next[idx] = { ...o, text: e.target.value }
                            setForm({ ...form, options: next })
                          }}
                        />
                        {form.type !== 'judge' && form.options.length > 2 && (
                          <button
                            className="text-sub"
                            onClick={() =>
                              setForm({ ...form, options: form.options.filter((x) => x.key !== o.key) })
                            }
                          >
                            <Icon d={ICONS.x} className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    )
                  })}
                </div>
                <p className="mt-1 text-[11px] text-sub">当前答案：{form.answer || '未设置'}</p>
              </div>
            )}

            {form.type === 'fill' && (
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label">标准答案</label>
                  <input
                    className="input"
                    value={form.answer}
                    onChange={(e) => setForm({ ...form, answer: e.target.value })}
                  />
                </div>
                <div>
                  <label className="label">其他可接受答案（| 分隔）</label>
                  <input
                    className="input"
                    value={form.answer_alt}
                    onChange={(e) => setForm({ ...form, answer_alt: e.target.value })}
                  />
                </div>
              </div>
            )}

            {form.type === 'code' && (
              <div>
                <label className="label">测试用例（JSON 数组，input 走 stdin，output 比对 stdout）</label>
                <textarea
                  className="input min-h-[110px] font-mono text-[12px]"
                  value={form.test_cases}
                  onChange={(e) => setForm({ ...form, test_cases: e.target.value })}
                />
              </div>
            )}

            {['code', 'subjective'].includes(form.type) && (
              <div>
                <label className="label">参考答案 / 评分要点</label>
                <textarea
                  className="input min-h-[60px]"
                  value={form.answer}
                  onChange={(e) => setForm({ ...form, answer: e.target.value })}
                />
              </div>
            )}

            <div>
              <label className="label">解析（讲思路、考点、易错点）</label>
              <textarea
                className="input min-h-[80px]"
                value={form.analysis}
                onChange={(e) => setForm({ ...form, analysis: e.target.value })}
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="label">来源</label>
                <input
                  className="input"
                  placeholder="如 2026 真题 / 自编"
                  value={form.source}
                  onChange={(e) => setForm({ ...form, source: e.target.value })}
                />
              </div>
              <div>
                <label className="label">分值</label>
                <input
                  type="number"
                  step="0.5"
                  className="input"
                  value={form.score}
                  onChange={(e) => setForm({ ...form, score: Number(e.target.value) })}
                />
              </div>
            </div>

            <div>
              <label className="label">关联知识点（可多选）</label>
              <div className="max-h-[140px] overflow-y-auto rounded-lg border border-line p-2">
                {nodes.length === 0 && (
                  <p className="text-[12px] text-sub">该科目还没有知识点，先去「知识点」页建</p>
                )}
                {nodes.map((n) => (
                  <label
                    key={n.id}
                    className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 hover:bg-raise"
                    style={{ paddingLeft: 4 + (n.level - 1) * 12 }}
                  >
                    <input
                      type="checkbox"
                      checked={form.node_ids.includes(n.id)}
                      onChange={(e) => {
                        const next = e.target.checked
                          ? [...form.node_ids, n.id]
                          : form.node_ids.filter((x) => x !== n.id)
                        setForm({ ...form, node_ids: next })
                      }}
                    />
                    <span className="text-[12px]">{n.title}</span>
                    <span className="text-[10px] text-sub">L{n.level}</span>
                  </label>
                ))}
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              {form.id && (
                <button
                  className="btn mr-auto text-brand"
                  onClick={() => {
                    const q = items.find((x) => x.id === form.id)
                    if (!q) return
                    setForm(null)
                    openAi(q)
                  }}
                >
                  <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" /> AI 帮我分析
                </button>
              )}
              <button className="btn" onClick={() => setForm(null)}>
                取消
              </button>
              <button className="btn btn-primary" onClick={submit}>
                保存
              </button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={showImport} onClose={() => setShowImport(false)} title="批量导入题目" width={700}>
        <div className="space-y-3">
          <div className="flex w-fit items-center gap-0.5 rounded-lg bg-raise p-0.5">
            {[
              { v: 'file' as const, t: '表格文件' },
              { v: 'json' as const, t: 'JSON' },
            ].map((b) => (
              <button
                key={b.v}
                onClick={() => {
                  setImportMode(b.v)
                  setImportMsg('')
                }}
                className={`rounded-md px-3 py-1 text-[12px] ${
                  importMode === b.v ? 'bg-surface font-medium text-ink shadow-sm' : 'text-sub'
                }`}
              >
                {b.t}
              </button>
            ))}
          </div>

          {importMode === 'file' ? (
            <>
              <p className="text-[12px] leading-relaxed text-sub">
                支持 <span className="text-ink">.csv</span> 和{' '}
                <span className="text-ink">.xlsx</span>。列名认中英文都行（题型/题干/选项A/答案/解析/分值/难度），
                选项可以拆成 A、B、C、D 四列，也可以挤在一列写成「A.甲；B.乙」。重复题干自动跳过。
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <a className="btn" href="/api/questions/template.csv" download>
                  下载 CSV 模板
                </a>
                <input
                  type="file"
                  accept=".csv,.xlsx,text/csv"
                  className="text-[12px]"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) void uploadTable(f)
                    e.target.value = ''
                  }}
                />
                {uploading && <span className="text-[12px] text-sub">上传中…</span>}
              </div>
              {fileResult && (
                <div className="space-y-1 rounded-lg bg-raise p-3 text-[12px]">
                  <p>
                    新增 <span className="font-medium text-ok">{fileResult.created}</span> 条 ·
                    跳过重复 <span className="font-medium">{fileResult.skipped}</span> 条 · 失败{' '}
                    <span className={fileResult.failed ? 'font-medium text-danger' : 'font-medium'}>
                      {fileResult.failed}
                    </span>{' '}
                    条
                  </p>
                  {fileResult.messages.length > 0 && (
                    <ul className="max-h-[160px] space-y-0.5 overflow-y-auto text-[11px] text-sub">
                      {fileResult.messages.map((m, i) => (
                        <li key={i}>· {m}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              <ErrorBar message={importMsg} />
              <div className="flex justify-end">
                <button className="btn" onClick={() => setShowImport(false)}>
                  关闭
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="text-[12px] text-sub">
                粘贴 JSON 数组，或用「导入题库」文件导出后的格式。重复题干会自动跳过（按题干去重）。
              </p>
              <input
                type="file"
                accept=".json,application/json"
                className="text-[12px]"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) pickFile(f)
                }}
              />
              <textarea
                className="input min-h-[220px] font-mono text-[12px]"
                placeholder={`[
  {
    "type": "single",
    "stem": "题干",
    "options": [{"key":"A","text":"选项A"},{"key":"B","text":"选项B"}],
    "answer": "A",
    "analysis": "解析",
    "difficulty": 2,
    "score": 2,
    "node_ids": [1]
  }
]`}
                value={importText}
                onChange={(e) => setImportText(e.target.value)}
              />
              {importMsg && <p className="text-[12px] text-sub">{importMsg}</p>}
              <div className="flex justify-end gap-2">
                <button className="btn" onClick={() => setShowImport(false)}>
                  关闭
                </button>
                <button className="btn btn-primary" onClick={doImport} disabled={!importText.trim()}>
                  开始导入
                </button>
              </div>
            </>
          )}
        </div>
      </Modal>

      <AiPanel open={aiOpen} context={aiCtx} onClose={() => setAiOpen(false)} />
    </div>
  )
}
