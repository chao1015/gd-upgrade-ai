import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, qs } from '../api/client'
import type {
  VocabBook,
  VocabImportPreview,
  VocabImportResult,
  VocabWord,
} from '../api/types'
import { uploadFile } from '../api/vocab'
import VocabTabs from '../components/VocabTabs'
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

const BOOK_COLORS = ['blue', 'red', 'amber', 'teal', 'purple', 'pink', 'green', 'gray']

const WORD_FIELD_LABELS: Record<string, string> = {
  word: '英文单词',
  phonetic: '音标',
  meaning: '中文释义',
  definition: '英文释义',
  part_of_speech: '词性',
  example: '英文例句',
  example_translation: '例句翻译',
  synonyms: '同义词',
  antonyms: '反义词',
  audio_url: '发音音频链接',
}

function stateLabel(state: string, learned: boolean) {
  if (!learned) return '未学习'
  if (state === 'learning') return '学习中'
  if (state === 'review') return '复习中'
  if (state === 'mastered') return '已掌握'
  return state
}

function stateClass(state: string, learned: boolean) {
  if (!learned) return 'text-sub'
  if (state === 'learning') return 'text-warn'
  if (state === 'review') return 'text-brand'
  if (state === 'mastered') return 'text-ok'
  return 'text-sub'
}

// ---------------------------------------------------------------- 词书表单

function BookModal({
  open,
  book,
  onClose,
  onSaved,
}: {
  open: boolean
  book: VocabBook | null
  onClose: () => void
  onSaved: () => void
}) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [color, setColor] = useState('blue')
  const [source, setSource] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    setName(book?.name || '')
    setDescription(book?.description || '')
    setColor(book?.color || 'blue')
    setSource(book?.source || '')
    setError('')
  }, [open, book])

  const save = async () => {
    if (!name.trim()) {
      setError('请输入词书名称')
      return
    }
    setSaving(true)
    setError('')
    try {
      const body = {
        name: name.trim(),
        description: description.trim() || null,
        color,
        source: source.trim() || null,
      }
      if (book) await api.patch<VocabBook>(`/vocab/books/${book.id}`, body)
      else await api.post<VocabBook>('/vocab/books', body)
      onSaved()
      onClose()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={book ? '编辑词书' : '新建词书'}>
      <ErrorBar message={error} />
      <div className="space-y-3">
        <div>
          <label className="label">词书名称</label>
          <input
            className="input"
            placeholder="例如：广东专升本核心词汇"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <label className="label">描述（可选）</label>
          <textarea
            className="input min-h-[70px]"
            placeholder="这本词书的范围、来源或复习目标"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div>
          <label className="label">来源 / 备注（可选）</label>
          <input
            className="input"
            placeholder="例如：自己整理的真题高频词"
            value={source}
            onChange={(e) => setSource(e.target.value)}
          />
        </div>
        <div>
          <label className="label">颜色标识</label>
          <div className="flex flex-wrap gap-2">
            {BOOK_COLORS.map((c) => (
              <button
                key={c}
                className={cx(
                  'h-7 w-7 rounded-full border-2 transition-transform',
                  color === c ? 'scale-110 border-ink' : 'border-transparent',
                )}
                style={{ background: subjectColor(c) }}
                onClick={() => setColor(c)}
                aria-label={c}
              />
            ))}
          </div>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <button className="btn" onClick={onClose}>
            取消
          </button>
          <button className="btn btn-primary" disabled={saving} onClick={save}>
            {saving ? '保存中…' : '保存'}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- 单词表单

type WordFormState = {
  word: string
  phonetic: string
  meaning: string
  definition: string
  part_of_speech: string
  example: string
  example_translation: string
  synonyms: string
  antonyms: string
  audio_url: string
}

const EMPTY_WORD: WordFormState = {
  word: '',
  phonetic: '',
  meaning: '',
  definition: '',
  part_of_speech: '',
  example: '',
  example_translation: '',
  synonyms: '',
  antonyms: '',
  audio_url: '',
}

function WordModal({
  open,
  bookId,
  word,
  onClose,
  onSaved,
}: {
  open: boolean
  bookId: number | null
  word: VocabWord | null
  onClose: () => void
  onSaved: () => void
}) {
  const [form, setForm] = useState<WordFormState>(EMPTY_WORD)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    setError('')
    if (word) {
      setForm({
        word: word.word || '',
        phonetic: word.phonetic || '',
        meaning: word.meaning || '',
        definition: word.definition || '',
        part_of_speech: word.part_of_speech || '',
        example: word.example || '',
        example_translation: word.example_translation || '',
        synonyms: word.synonyms || '',
        antonyms: word.antonyms || '',
        audio_url: word.audio_url || '',
      })
    } else {
      setForm(EMPTY_WORD)
    }
  }, [open, word])

  const setField = (key: keyof WordFormState, value: string) =>
    setForm((prev) => ({ ...prev, [key]: value }))

  const save = async () => {
    if (!form.word.trim()) {
      setError('请输入英文单词')
      return
    }
    if (!word && !bookId) {
      setError('请先选择词书')
      return
    }
    setSaving(true)
    setError('')
    try {
      const body: Record<string, unknown> = { ...form }
      if (word) await api.patch<VocabWord>(`/vocab/words/${word.id}`, body)
      else await api.post<VocabWord>('/vocab/words', { ...body, book_id: bookId })
      onSaved()
      onClose()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const fields: { key: keyof WordFormState; label: string; full?: boolean; area?: boolean }[] = [
    { key: 'word', label: '英文单词 *' },
    { key: 'phonetic', label: '音标' },
    { key: 'meaning', label: '中文释义', area: true, full: true },
    { key: 'definition', label: '英文释义', area: true, full: true },
    { key: 'part_of_speech', label: '词性' },
    { key: 'audio_url', label: '发音音频链接（可选）' },
    { key: 'example', label: '英文例句', area: true, full: true },
    { key: 'example_translation', label: '例句翻译', area: true, full: true },
    { key: 'synonyms', label: '同义词' },
    { key: 'antonyms', label: '反义词' },
  ]

  return (
    <Modal open={open} onClose={onClose} title={word ? `编辑单词 · ${word.word}` : '手动添加单词'} width={640}>
      <ErrorBar message={error} />
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {fields.map((f) => (
          <div key={f.key} className={f.full ? 'md:col-span-2' : ''}>
            <label className="label">{f.label}</label>
            {f.area ? (
              <textarea
                className="input min-h-[58px]"
                value={form[f.key]}
                onChange={(e) => setField(f.key, e.target.value)}
              />
            ) : (
              <input
                className="input"
                value={form[f.key]}
                onChange={(e) => setField(f.key, e.target.value)}
              />
            )}
          </div>
        ))}
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button className="btn" onClick={onClose}>
          取消
        </button>
        <button className="btn btn-primary" disabled={saving} onClick={save}>
          {saving ? '保存中…' : '保存'}
        </button>
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- 导入弹窗

function ImportModal({
  open,
  books,
  initialBookId,
  onClose,
  onImported,
}: {
  open: boolean
  books: VocabBook[]
  initialBookId: number | null
  onClose: () => void
  onImported: () => void
}) {
  const [bookId, setBookId] = useState<number | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<VocabImportPreview | null>(null)
  const [mapping, setMapping] = useState<Record<string, number | null>>({})
  const [dedupe, setDedupe] = useState<'skip' | 'update'>('skip')
  const [result, setResult] = useState<VocabImportResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    setFile(null)
    setPreview(null)
    setResult(null)
    setError('')
    setDedupe('skip')
    setBookId(initialBookId ?? books[0]?.id ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialBookId])

  const parseFile = async () => {
    if (!file) {
      setError('请先选择要导入的文件')
      return
    }
    if (!bookId) {
      setError('请先选择目标词书')
      return
    }
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const pv = await uploadFile<VocabImportPreview>(
        `/vocab/import/preview${qs({ book_id: bookId })}`,
        file,
      )
      setPreview(pv)
      setMapping({ ...pv.mapping })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const commit = async () => {
    if (!preview || !bookId) return
    if (mapping.word === null || mapping.word === undefined) {
      setError('请为「英文单词」选择对应的列')
      return
    }
    setBusy(true)
    setError('')
    try {
      const res = await api.post<VocabImportResult>('/vocab/import/commit', {
        token: preview.token,
        book_id: bookId,
        mapping,
        dedupe,
        has_header: preview.has_header,
      })
      setResult(res)
      setPreview(null)
      onImported()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const reset = () => {
    setFile(null)
    setPreview(null)
    setResult(null)
    setError('')
  }

  return (
    <Modal open={open} onClose={onClose} title="导入单词" width={760}>
      <ErrorBar message={error} />
      {books.length === 0 ? (
        <Empty text="还没有词书，请先新建一本词书再导入单词。" />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-[200px] flex-1">
              <label className="label">目标词书</label>
              <select
                className="input"
                value={bookId ?? ''}
                onChange={(e) => setBookId(e.target.value ? Number(e.target.value) : null)}
                disabled={!!preview}
              >
                {books.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}（{b.word_count} 词）
                  </option>
                ))}
              </select>
            </div>
            <div className="min-w-[200px] flex-1">
              <label className="label">选择文件（CSV / XLSX / TXT / Anki APKG）</label>
              <input
                type="file"
                accept=".csv,.xlsx,.txt,.tsv,.apkg"
                className="input py-1"
                onChange={(e) => {
                  setFile(e.target.files?.[0] || null)
                  setPreview(null)
                  setResult(null)
                }}
                disabled={!!preview}
              />
            </div>
            {!preview && (
              <button className="btn btn-primary" disabled={busy || !file} onClick={parseFile}>
                {busy ? '解析中…' : '上传并解析'}
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[12px] text-sub">
            <span>没有现成文件？下载模板：</span>
            <a className="text-brand hover:underline" href="/api/vocab/import/template?format=csv">
              CSV 模板
            </a>
            <a className="text-brand hover:underline" href="/api/vocab/import/template?format=xlsx">
              XLSX 模板
            </a>
          </div>

          {preview && (
            <div className="space-y-4">
              <div className="rounded-lg border border-line bg-raise/50 p-3">
                <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px]">
                  <span className="chip">{preview.format.toUpperCase()}</span>
                  <span className="font-medium">{preview.filename}</span>
                  <span className="text-sub">共 {preview.total_rows} 行数据</span>
                  {preview.duplicate_in_file > 0 && (
                    <span className="text-warn">文件内重复 {preview.duplicate_in_file}</span>
                  )}
                  {preview.duplicate_existing > 0 && (
                    <span className="text-warn">词书中已存在 {preview.duplicate_existing}</span>
                  )}
                  {preview.invalid.length > 0 && (
                    <span className="text-danger">
                      格式有误 {preview.invalid.length} 行（如：第{preview.invalid[0].row}行 {preview.invalid[0].reason}）
                    </span>
                  )}
                  {!preview.has_header && <span className="chip">未识别到表头，按内容自动匹配</span>}
                </div>
                {preview.notes.map((n) => (
                  <p key={n} className="text-[12px] text-sub">
                    · {n}
                  </p>
                ))}
              </div>

              <div>
                <p className="mb-2 text-[13px] font-medium">字段映射（可手动调整）</p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-3">
                  {Object.keys(WORD_FIELD_LABELS).map((field) => (
                    <div key={field}>
                      <label className="label">
                        {WORD_FIELD_LABELS[field]}
                        {field === 'word' ? ' *' : ''}
                      </label>
                      <select
                        className="input"
                        value={mapping[field] ?? ''}
                        onChange={(e) =>
                          setMapping((prev) => ({
                            ...prev,
                            [field]: e.target.value === '' ? null : Number(e.target.value),
                          }))
                        }
                      >
                        <option value="">不导入</option>
                        {preview.columns.map((c) => (
                          <option key={c.index} value={c.index}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <p className="mb-2 text-[13px] font-medium">数据预览（前 {Math.min(8, preview.sample.length)} 行）</p>
                <div className="overflow-x-auto rounded-lg border border-line">
                  <table className="w-full min-w-[600px] text-left">
                    <thead className="bg-raise/60">
                      <tr>
                        <th className="th w-10">#</th>
                        {preview.headers.map((h, i) => (
                          <th key={i} className="th whitespace-nowrap">
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {preview.sample.slice(0, 8).map((row, ri) => (
                        <tr key={ri}>
                          <td className="td text-sub">{ri + 1}</td>
                          {preview.headers.map((_, ci) => (
                            <td key={ci} className="td max-w-[220px] truncate text-[12px]">
                              {row[ci] || ''}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-3">
                <label className="flex items-center gap-2 text-[13px]">
                  <span className="text-sub">重复单词处理：</span>
                  <select
                    className="input w-auto"
                    value={dedupe}
                    onChange={(e) => setDedupe(e.target.value as 'skip' | 'update')}
                  >
                    <option value="skip">跳过（保留原词条）</option>
                    <option value="update">覆盖更新（用非空字段更新）</option>
                  </select>
                </label>
                <div className="flex gap-2">
                  <button className="btn" onClick={reset} disabled={busy}>
                    重新选择
                  </button>
                  <button className="btn btn-primary" disabled={busy} onClick={commit}>
                    {busy ? '导入中…' : `确认导入 ${preview.total_rows} 行`}
                  </button>
                </div>
              </div>
            </div>
          )}

          {result && (
            <div className="space-y-3">
              <div className="rounded-lg border border-line bg-raise/50 p-3">
                <p className="mb-2 text-[13px] font-medium">导入完成</p>
                <div className="grid grid-cols-2 gap-2 text-[13px] md:grid-cols-5">
                  <div>
                    <p className="text-[11px] text-sub">总行数</p>
                    <p className="text-[17px] font-medium">{result.total}</p>
                  </div>
                  <div>
                    <p className="text-[11px] text-sub">新增</p>
                    <p className="text-[17px] font-medium text-ok">{result.created}</p>
                  </div>
                  <div>
                    <p className="text-[11px] text-sub">更新</p>
                    <p className="text-[17px] font-medium text-brand">{result.updated}</p>
                  </div>
                  <div>
                    <p className="text-[11px] text-sub">跳过（重复）</p>
                    <p className="text-[17px] font-medium text-warn">{result.skipped}</p>
                  </div>
                  <div>
                    <p className="text-[11px] text-sub">失败</p>
                    <p className="text-[17px] font-medium text-danger">{result.failed}</p>
                  </div>
                </div>
              </div>
              {result.errors.length > 0 && (
                <div className="rounded-lg border border-line p-3">
                  <p className="mb-1.5 text-[12px] font-medium">未导入的行（最多显示前 100 条）</p>
                  <div className="max-h-[180px] space-y-1 overflow-y-auto text-[12px]">
                    {result.errors.map((er, i) => (
                      <p key={i} className="text-sub">
                        第 {er.row} 行{er.word ? `「${er.word}」` : ''}：{er.reason}
                      </p>
                    ))}
                  </div>
                </div>
              )}
              <div className="flex justify-end gap-2">
                <button className="btn" onClick={reset}>
                  继续导入
                </button>
                <button className="btn btn-primary" onClick={onClose}>
                  完成
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}

// ---------------------------------------------------------------- 主页面

export default function Vocab() {
  const nav = useNavigate()
  const [books, setBooks] = useState<VocabBook[]>([])
  const [booksLoading, setBooksLoading] = useState(true)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [words, setWords] = useState<VocabWord[]>([])
  const [wordTotal, setWordTotal] = useState(0)
  const [wordPage, setWordPage] = useState(1)
  const [wordLoading, setWordLoading] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [status, setStatus] = useState('all')
  const [sort, setSort] = useState('added')
  const [error, setError] = useState('')

  const [bookModalOpen, setBookModalOpen] = useState(false)
  const [editingBook, setEditingBook] = useState<VocabBook | null>(null)
  const [wordModalOpen, setWordModalOpen] = useState(false)
  const [editingWord, setEditingWord] = useState<VocabWord | null>(null)
  const [importOpen, setImportOpen] = useState(false)

  const PAGE_SIZE = 20
  const selectedBook = books.find((b) => b.id === selectedId) || null

  const loadBooks = () => {
    setBooksLoading(true)
    api
      .get<VocabBook[]>('/vocab/books')
      .then((list) => {
        setBooks(list)
        setSelectedId((prev) => {
          if (prev && list.some((b) => b.id === prev)) return prev
          return list[0]?.id ?? null
        })
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setBooksLoading(false))
  }

  useEffect(() => {
    loadBooks()
  }, [])

  useEffect(() => {
    if (!selectedId) {
      setWords([])
      setWordTotal(0)
      return
    }
    let cancelled = false
    setWordLoading(true)
    const timer = window.setTimeout(() => {
      api
        .get<{ total: number; items: VocabWord[] }>(
          `/vocab/books/${selectedId}/words${qs({
            keyword: keyword.trim(),
            status,
            sort,
            page: wordPage,
            size: PAGE_SIZE,
          })}`,
        )
        .then((res) => {
          if (cancelled) return
          setWords(res.items)
          setWordTotal(res.total)
        })
        .catch((e: Error) => {
          if (!cancelled) setError(e.message)
        })
        .finally(() => {
          if (!cancelled) setWordLoading(false)
        })
    }, keyword ? 250 : 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [selectedId, keyword, status, sort, wordPage])

  useEffect(() => {
    setWordPage(1)
  }, [selectedId, keyword, status, sort])

  const removeBook = async (b: VocabBook) => {
    if (
      !window.confirm(
        `删除词书「${b.name}」？其下 ${b.word_count} 个单词及学习记录、错词、AI 笔记都会一并删除，且不可恢复。`,
      )
    )
      return
    try {
      await api.del(`/vocab/books/${b.id}`)
      if (selectedId === b.id) setSelectedId(null)
      loadBooks()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const removeWord = async (w: VocabWord) => {
    if (!window.confirm(`删除单词「${w.word}」及其学习记录？`)) return
    try {
      await api.del(`/vocab/words/${w.id}`)
      loadBooks()
      setWordPage((p) => p)
      // 触发列表刷新
      setKeyword((k) => k)
      if (selectedId) {
        api
          .get<{ total: number; items: VocabWord[] }>(
            `/vocab/books/${selectedId}/words${qs({ keyword: keyword.trim(), status, sort, page: wordPage, size: PAGE_SIZE })}`,
          )
          .then((res) => {
            setWords(res.items)
            setWordTotal(res.total)
          })
          .catch(() => undefined)
      }
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const toggleFavorite = async (w: VocabWord) => {
    try {
      await api.post(`/vocab/words/${w.id}/favorite`, {
        is_favorite: !w.progress.is_favorite,
      })
      setWords((prev) =>
        prev.map((x) =>
          x.id === w.id
            ? { ...x, progress: { ...x.progress, is_favorite: !x.progress.is_favorite } }
            : x,
        ),
      )
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const reloadWords = () => {
    if (!selectedId) return
    api
      .get<{ total: number; items: VocabWord[] }>(
        `/vocab/books/${selectedId}/words${qs({ keyword: keyword.trim(), status, sort, page: wordPage, size: PAGE_SIZE })}`,
      )
      .then((res) => {
        setWords(res.items)
        setWordTotal(res.total)
      })
      .catch((e: Error) => setError(e.message))
  }

  const afterWordChange = () => {
    loadBooks()
    reloadWords()
  }

  const totalPages = Math.max(1, Math.ceil(wordTotal / PAGE_SIZE))

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="英语单词"
        desc="词书管理 · 单词导入 · 背单词 · 错词本 · 学习统计"
        right={
          <div className="flex flex-wrap gap-2">
            <button
              className="btn"
              onClick={() => {
                setEditingBook(null)
                setBookModalOpen(true)
              }}
            >
              <Icon d={ICONS.plus} /> 新建词书
            </button>
            <button className="btn btn-primary" onClick={() => setImportOpen(true)}>
              导入单词
            </button>
          </div>
        }
      />
      <VocabTabs />

      {booksLoading ? (
        <Loader />
      ) : books.length === 0 ? (
        <Empty
          text="还没有词书。先新建一本词书（如「广东专升本核心词汇」），再导入或手动添加单词。"
          action={
            <button
              className="btn btn-primary"
              onClick={() => {
                setEditingBook(null)
                setBookModalOpen(true)
              }}
            >
              新建第一本词书
            </button>
          }
        />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {books.map((b) => (
              <Card
                key={b.id}
                className={cx(
                  'flex cursor-pointer flex-col gap-2.5 transition-colors',
                  selectedId === b.id && 'border-brand ring-1 ring-brand',
                )}
                onClick={() => setSelectedId(b.id)}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ background: subjectColor(b.color) }}
                      />
                      <h3 className="truncate text-[14px] font-medium">{b.name}</h3>
                    </div>
                    <p className="mt-1 line-clamp-2 min-h-[18px] text-[12px] text-sub">
                      {b.description || '暂无描述'}
                    </p>
                  </div>
                  <span className="chip shrink-0">{Math.round(b.progress * 100)}%</span>
                </div>
                <div className="grid grid-cols-4 gap-1 text-center">
                  {[
                    { label: '总词数', v: b.word_count },
                    { label: '已掌握', v: b.mastered_count },
                    { label: '学习中', v: b.learning_count },
                    { label: '待复习', v: b.due_count },
                  ].map((it) => (
                    <div key={it.label} className="rounded-md bg-raise/60 py-1">
                      <p className="text-[15px] font-medium leading-tight">{it.v}</p>
                      <p className="text-[10px] text-sub">{it.label}</p>
                    </div>
                  ))}
                </div>
                <Progress value={b.progress} />
                <div className="flex items-center justify-between text-[11px] text-sub">
                  <span>
                    今日新学 {b.today_new} · 复习 {b.today_review}
                  </span>
                  <span>未掌握 {b.unmastered_count}</span>
                </div>
                <div
                  className="flex flex-wrap items-center gap-1.5"
                  onClick={(e) => e.stopPropagation()}
                >
                  <button
                    className="btn btn-primary flex-1"
                    onClick={() => nav(`/vocab/study?book=${b.id}`)}
                  >
                    背单词
                  </button>
                  <button
                    className="btn"
                    onClick={() => {
                      setEditingBook(b)
                      setBookModalOpen(true)
                    }}
                  >
                    编辑
                  </button>
                  <button
                    className="btn btn-ghost px-2 text-danger"
                    onClick={() => removeBook(b)}
                    aria-label="删除词书"
                  >
                    <Icon d={ICONS.trash} />
                  </button>
                </div>
              </Card>
            ))}
          </div>

          {selectedBook && (
            <Card className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <h3 className="text-[14px] font-medium">
                    {selectedBook.name} · 单词列表
                    <span className="ml-2 text-[12px] font-normal text-sub">
                      共 {selectedBook.word_count} 词 · 已掌握 {selectedBook.mastered_count} · 未掌握{' '}
                      {selectedBook.unmastered_count}
                    </span>
                  </h3>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    className="btn"
                    onClick={() => {
                      setImportOpen(true)
                    }}
                  >
                    导入单词
                  </button>
                  <button
                    className="btn"
                    onClick={() => {
                      setEditingWord(null)
                      setWordModalOpen(true)
                    }}
                  >
                    <Icon d={ICONS.plus} /> 手动添加
                  </button>
                  <a
                    className="btn"
                    href={`/api/vocab/books/${selectedBook.id}/export?format=csv`}
                    onClick={(e) => e.stopPropagation()}
                  >
                    导出 CSV
                  </a>
                  <a
                    className="btn"
                    href={`/api/vocab/books/${selectedBook.id}/export?format=xlsx`}
                  >
                    导出 XLSX
                  </a>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  className="input min-w-[160px] flex-1"
                  placeholder="搜索单词或释义"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                />
                <select
                  className="input w-auto"
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                >
                  <option value="all">全部状态</option>
                  <option value="new">未学习</option>
                  <option value="learning">学习中</option>
                  <option value="review">复习中</option>
                  <option value="mastered">已掌握</option>
                  <option value="due">待复习</option>
                  <option value="favorite">已收藏</option>
                </select>
                <select
                  className="input w-auto"
                  value={sort}
                  onChange={(e) => setSort(e.target.value)}
                >
                  <option value="added">按添加顺序</option>
                  <option value="alphabet">按字母顺序</option>
                  <option value="due">按到期时间</option>
                </select>
                <span className="text-[12px] text-sub">{wordTotal} 词</span>
              </div>

              {wordLoading ? (
                <Loader />
              ) : words.length === 0 ? (
                <Empty
                  text={
                    selectedBook.word_count === 0
                      ? '这本词书还没有单词。点击「导入单词」上传 CSV / XLSX / TXT / APKG，或手动添加。'
                      : '没有符合条件的单词。'
                  }
                />
              ) : (
                <>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[640px] text-left">
                      <thead>
                        <tr>
                          <th className="th">单词</th>
                          <th className="th">释义</th>
                          <th className="th w-[90px]">状态</th>
                          <th className="th w-[70px]">错次</th>
                          <th className="th w-[110px]">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {words.map((w) => {
                          const learned = !!w.progress.last_reviewed_at
                          return (
                            <tr key={w.id}>
                              <td className="td align-top">
                                <div className="flex items-center gap-2">
                                  <button
                                    className={cx(
                                      'text-[13px]',
                                      w.progress.is_favorite ? 'text-warn' : 'text-sub hover:text-ink',
                                    )}
                                    onClick={() => toggleFavorite(w)}
                                    title={w.progress.is_favorite ? '取消收藏' : '收藏'}
                                  >
                                    {w.progress.is_favorite ? '★' : '☆'}
                                  </button>
                                  <div className="min-w-0">
                                    <p className="font-medium">{w.word}</p>
                                    {w.phonetic && (
                                      <p className="text-[11px] text-sub">{w.phonetic}</p>
                                    )}
                                  </div>
                                </div>
                              </td>
                              <td className="td max-w-[340px] align-top">
                                <p className="line-clamp-2 text-[13px]">{w.meaning || w.definition || '—'}</p>
                                {w.meaning && w.definition && (
                                  <p className="mt-0.5 line-clamp-1 text-[11px] text-sub">
                                    {w.definition}
                                  </p>
                                )}
                              </td>
                              <td className="td align-top">
                                <span
                                  className={cx(
                                    'chip whitespace-nowrap',
                                    stateClass(w.progress.state, learned),
                                  )}
                                >
                                  {stateLabel(w.progress.state, learned)}
                                </span>
                              </td>
                              <td className="td align-top">
                                {w.mistake_count > 0 ? (
                                  <span className="text-[12px] text-danger">{w.mistake_count}</span>
                                ) : (
                                  <span className="text-[12px] text-sub">—</span>
                                )}
                              </td>
                              <td className="td align-top">
                                <div className="flex items-center gap-1">
                                  <button
                                    className="btn px-2 py-1 text-[12px]"
                                    onClick={() => {
                                      setEditingWord(w)
                                      setWordModalOpen(true)
                                    }}
                                  >
                                    编辑
                                  </button>
                                  <button
                                    className="btn btn-ghost px-1.5 py-1 text-danger"
                                    onClick={() => removeWord(w)}
                                    aria-label="删除单词"
                                  >
                                    <Icon d={ICONS.trash} />
                                  </button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                  {totalPages > 1 && (
                    <div className="flex items-center justify-center gap-2 text-[12px]">
                      <button
                        className="btn px-2 py-1"
                        disabled={wordPage <= 1}
                        onClick={() => setWordPage((p) => Math.max(1, p - 1))}
                      >
                        上一页
                      </button>
                      <span className="text-sub">
                        {wordPage} / {totalPages}
                      </span>
                      <button
                        className="btn px-2 py-1"
                        disabled={wordPage >= totalPages}
                        onClick={() => setWordPage((p) => Math.min(totalPages, p + 1))}
                      >
                        下一页
                      </button>
                    </div>
                  )}
                </>
              )}
            </Card>
          )}
        </>
      )}

      <BookModal
        open={bookModalOpen}
        book={editingBook}
        onClose={() => setBookModalOpen(false)}
        onSaved={loadBooks}
      />
      <WordModal
        open={wordModalOpen}
        bookId={selectedId}
        word={editingWord}
        onClose={() => setWordModalOpen(false)}
        onSaved={afterWordChange}
      />
      <ImportModal
        open={importOpen}
        books={books}
        initialBookId={selectedId}
        onClose={() => setImportOpen(false)}
        onImported={() => {
          loadBooks()
          reloadWords()
        }}
      />
    </div>
  )
}
