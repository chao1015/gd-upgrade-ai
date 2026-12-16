import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, qs } from '../api/client'
import type { VocabBook, VocabMistakeItem } from '../api/types'
import { fmtDateTime, speakWord } from '../api/vocab'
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
  SectionTitle,
} from '../components/ui'

const MODE_TEXT: Record<string, string> = {
  en2zh: '英→中',
  zh2en: '中→英',
  spell: '拼写',
  listen: '听音',
  card: '卡片',
  random: '随机',
  mistake: '错词',
}

export default function VocabMistakes() {
  const nav = useNavigate()
  const [books, setBooks] = useState<VocabBook[]>([])
  const [status, setStatus] = useState('open')
  const [bookId, setBookId] = useState<number | null>(null)
  const [sort, setSort] = useState('wrong_count')
  const [keyword, setKeyword] = useState('')
  const [data, setData] = useState<{ total: number; items: VocabMistakeItem[] }>({
    total: 0,
    items: [],
  })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [picked, setPicked] = useState<number[]>([])
  const [expanded, setExpanded] = useState<number | null>(null)
  const [addOpen, setAddOpen] = useState(false)
  const [addBookId, setAddBookId] = useState<number | null>(null)
  const [addWord, setAddWord] = useState('')
  const [addMeaning, setAddMeaning] = useState('')
  const [addPhonetic, setAddPhonetic] = useState('')
  const [addNote, setAddNote] = useState('')
  const [addBusy, setAddBusy] = useState(false)
  const [addError, setAddError] = useState('')

  useEffect(() => {
    api
      .get<VocabBook[]>('/vocab/books')
      .then(setBooks)
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    setLoading(true)
    const timer = window.setTimeout(
      () => {
        api
          .get<{ total: number; items: VocabMistakeItem[] }>(
            `/vocab/mistakes${qs({
              status,
              book_id: bookId ?? undefined,
              sort,
              keyword: keyword.trim(),
            })}`,
          )
          .then((res) => {
            setData(res)
            setPicked([])
          })
          .catch((e: Error) => setError(e.message))
          .finally(() => setLoading(false))
      },
      keyword ? 250 : 0,
    )
    return () => window.clearTimeout(timer)
  }, [status, bookId, sort, keyword])

  const reload = () => {
    api
      .get<{ total: number; items: VocabMistakeItem[] }>(
        `/vocab/mistakes${qs({
          status,
          book_id: bookId ?? undefined,
          sort,
          keyword: keyword.trim(),
        })}`,
      )
      .then((res) => {
        setData(res)
        setPicked([])
      })
      .catch((e: Error) => setError(e.message))
  }

  const master = async (m: VocabMistakeItem) => {
    try {
      await api.post(`/vocab/mistakes/${m.id}/master`)
      reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const reopen = async (m: VocabMistakeItem) => {
    try {
      await api.patch(`/vocab/mistakes/${m.id}`, { status: 'open' })
      reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const remove = async (m: VocabMistakeItem) => {
    if (!window.confirm(`从错词本移除「${m.word}」？`)) return
    try {
      await api.del(`/vocab/mistakes/${m.id}`)
      reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const retest = (ids: number[]) => {
    const clean = ids.filter((x) => Number.isFinite(x))
    if (!clean.length) return
    nav(`/vocab/study?mode=mistake&ids=${clean.join(',')}`)
  }

  const openAdd = () => {
    setAddBookId(bookId ?? books[0]?.id ?? null)
    setAddWord('')
    setAddMeaning('')
    setAddPhonetic('')
    setAddNote('')
    setAddError('')
    setAddOpen(true)
  }

  const submitAdd = async () => {
    if (!addBookId) {
      setAddError('请先选择词书')
      return
    }
    if (!addWord.trim()) {
      setAddError('请输入英文单词')
      return
    }
    setAddBusy(true)
    setAddError('')
    try {
      await api.post('/vocab/mistakes', {
        book_id: addBookId,
        word: addWord.trim(),
        meaning: addMeaning.trim() || null,
        phonetic: addPhonetic.trim() || null,
        note: addNote.trim() || null,
      })
      setAddOpen(false)
      reload()
    } catch (e) {
      setAddError((e as Error).message)
    } finally {
      setAddBusy(false)
    }
  }

  const togglePick = (id: number) =>
    setPicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="单词错词本"
        desc="答错的单词自动进入；标记「已掌握」会同步更新对应词书的掌握状态。反复出错的词优先强化。"
        right={
          <div className="flex flex-wrap gap-2">
            <button className="btn" onClick={openAdd}>
              <Icon d={ICONS.plus} /> 添加生词
            </button>
            <button
              className="btn btn-primary"
              disabled={!picked.length}
              onClick={() => retest(picked)}
            >
              批量重测（{picked.length}）
            </button>
          </div>
        }
      />
      <VocabTabs />

      <Card className="flex flex-wrap items-center gap-2 py-2.5">
        <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">待强化</option>
          <option value="mastered">已掌握</option>
          <option value="all">全部</option>
        </select>
        <select
          className="input w-auto"
          value={bookId ?? ''}
          onChange={(e) => setBookId(e.target.value ? Number(e.target.value) : null)}
        >
          <option value="">全部词书</option>
          {books.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
        <select className="input w-auto" value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="wrong_count">按错误次数</option>
          <option value="last_wrong">按最近错误时间</option>
          <option value="recent">按加入时间</option>
        </select>
        <input
          className="input min-w-[150px] flex-1"
          placeholder="搜索单词或释义"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
        />
        <span className="text-[12px] text-sub">{data.total} 条</span>
      </Card>

      {loading ? (
        <Loader />
      ) : data.items.length === 0 ? (
        <Empty
          text={
            status === 'open'
              ? '没有待强化的错词。背单词时答错的词会自动出现在这里。'
              : '这里还没有记录。'
          }
        />
      ) : (
        <div className="space-y-2.5">
          {data.items.map((m) => (
            <Card key={m.id} className="space-y-2.5">
              <div className="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  className="mt-1.5"
                  checked={picked.includes(m.id)}
                  onChange={() => togglePick(m.id)}
                  aria-label={`选择 ${m.word}`}
                />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[17px] font-medium">{m.word}</span>
                    {m.phonetic && <span className="text-[12px] text-sub">{m.phonetic}</span>}
                    <button
                      className="btn px-2 py-0.5 text-[12px]"
                      onClick={() => speakWord(m.word, m.audio_url)}
                    >
                      🔊
                    </button>
                    <span className="chip">{m.book_name}</span>
                    <span className={cx('chip', m.status === 'mastered' ? 'text-ok' : 'text-danger')}>
                      {m.status === 'mastered' ? '已掌握' : '待强化'}
                    </span>
                    <span className="chip text-danger">错 {m.wrong_count} 次</span>
                    <span className="chip">{m.source === 'manual' ? '手动添加' : '答题收录'}</span>
                    {m.note && <span className="chip">备注：{m.note}</span>}
                  </div>
                  <p className="text-[13px]">{m.meaning || m.definition || '（暂无释义）'}</p>
                  {m.meaning && m.definition && (
                    <p className="text-[12px] text-sub">{m.definition}</p>
                  )}
                  {m.example && (
                    <p className="text-[12px] text-sub">
                      {m.example}
                      {m.example_translation ? ` —— ${m.example_translation}` : ''}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-sub">
                    <span>最近错误：{fmtDateTime(m.last_wrong_at)}</span>
                    <span>首次收录：{fmtDateTime(m.first_wrong_at)}</span>
                    {m.mastered_at && <span>掌握于：{fmtDateTime(m.mastered_at)}</span>}
                    {m.history.length > 0 && (
                      <button
                        className="text-brand hover:underline"
                        onClick={() => setExpanded(expanded === m.id ? null : m.id)}
                      >
                        {expanded === m.id ? '收起答题历史' : `答题历史（最近 ${m.history.length} 条）`}
                      </button>
                    )}
                  </div>
                  {expanded === m.id && (
                    <div className="space-y-1 rounded-lg border border-line bg-raise/50 p-2.5 text-[12px]">
                      {m.history.map((h, i) => (
                        <div key={i} className="flex flex-wrap items-center gap-2">
                          <span className={h.is_correct ? 'text-ok' : 'text-danger'}>
                            {h.is_correct ? '✓ 对' : '✕ 错'}
                          </span>
                          <span className="text-sub">{MODE_TEXT[h.mode] || h.mode}</span>
                          <span className="text-sub">{fmtDateTime(h.reviewed_at)}</span>
                          {h.user_answer && (
                            <span className="text-sub">作答：{h.user_answer}</span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap justify-end gap-1.5">
                <button className="btn" onClick={() => retest([m.id])}>
                  重测
                </button>
                {m.status === 'mastered' ? (
                  <button className="btn" onClick={() => reopen(m)}>
                    重新打开
                  </button>
                ) : (
                  <button className="btn btn-primary" onClick={() => master(m)}>
                    标记已掌握
                  </button>
                )}
                <button className="btn btn-ghost px-2 text-danger" onClick={() => remove(m)}>
                  <Icon d={ICONS.trash} />
                </button>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal open={addOpen} onClose={() => setAddOpen(false)} title="手动添加生词" width={520}>
        <ErrorBar message={addError} />
        {books.length === 0 ? (
          <Empty text="还没有词书，请先到「词书管理」新建词书。" />
        ) : (
          <div className="space-y-3">
            <div>
              <label className="label">所属词书</label>
              <select
                className="input"
                value={addBookId ?? ''}
                onChange={(e) => setAddBookId(e.target.value ? Number(e.target.value) : null)}
              >
                {books.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">英文单词 *</label>
              <input
                className="input"
                placeholder="例如：accommodate"
                value={addWord}
                onChange={(e) => setAddWord(e.target.value)}
              />
              <p className="mt-1 text-[11px] text-sub">
                词书中已有该词会直接加入错词本；没有则自动创建词条（建议同时填写释义）。
              </p>
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div>
                <label className="label">中文释义</label>
                <input
                  className="input"
                  placeholder="v. 容纳；适应"
                  value={addMeaning}
                  onChange={(e) => setAddMeaning(e.target.value)}
                />
              </div>
              <div>
                <label className="label">音标</label>
                <input
                  className="input"
                  placeholder="/əˈkɒmədeɪt/"
                  value={addPhonetic}
                  onChange={(e) => setAddPhonetic(e.target.value)}
                />
              </div>
            </div>
            <div>
              <label className="label">备注（可选）</label>
              <input
                className="input"
                placeholder="例如：阅读里总认不出"
                value={addNote}
                onChange={(e) => setAddNote(e.target.value)}
              />
            </div>
            <div className="flex justify-end gap-2">
              <button className="btn" onClick={() => setAddOpen(false)}>
                取消
              </button>
              <button className="btn btn-primary" disabled={addBusy} onClick={submitAdd}>
                {addBusy ? '保存中…' : '加入错词本'}
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}
