import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { authApi } from '../api/auth'
import {
  getWord,
  readingApi,
  type ArticleDetail,
  type ArticleListItem,
  type Highlight,
  type PreviewItem,
  type PreviewResult,
  type WordDetail,
} from '../api/reading'
import VocabTabs from '../components/VocabTabs'
import { Card, cx, Empty, ErrorBar, Icon, ICONS, Loader, Modal, SectionTitle, Stat } from '../components/ui'

const DIFF_LABEL: Record<string, string> = { easy: '易', medium: '中', hard: '难', '易': '易', '中': '中', '难': '难' }
const READ_LABEL: Record<string, string> = { unread: '未读', reading: '阅读中', read: '已读' }
const READ_CLS: Record<string, string> = {
  unread: 'text-sub', reading: 'text-warn', read: 'text-ok',
}

type View = { kind: 'list' } | { kind: 'detail'; id: number }

export default function Reading() {
  const [view, setView] = useState<View>({ kind: 'list' })
  return (
    <div>
      <VocabTabs />
      {view.kind === 'list' ? (
        <ArticleList onOpen={(id) => setView({ kind: 'detail', id })} />
      ) : (
        <ArticleDetailView id={view.id} onBack={() => setView({ kind: 'list' })} />
      )}
    </div>
  )
}

// ============================================================ 文章列表

function ArticleList({ onOpen }: { onOpen: (id: number) => void }) {
  const [items, setItems] = useState<ArticleListItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [isAdmin, setIsAdmin] = useState(false)
  const [adminArticles, setAdminArticles] = useState<ArticleListItem[]>([])
  const [importOpen, setImportOpen] = useState(false)

  const load = useCallback(() => {
    setLoading(true)
    Promise.all([
      readingApi.list(),
      authApi.status().then((s) => s.user?.role === 'admin').catch(() => false),
    ])
      .then(([list, admin]) => {
        setItems(list)
        setIsAdmin(admin)
        if (admin) return readingApi.admin.list().then(setAdminArticles)
      })
      .then(() => setError(''))
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => { load() }, [load])

  if (loading) return <Loader />
  if (error) return <ErrorBar message={error} />

  return (
    <div>
      <SectionTitle title="英语阅读训练" desc="淡色标记为本篇目标词；其他考纲词无样式但同样可点击查词" />
      {isAdmin && (
        <div className="mb-3 flex items-center justify-between rounded-lg border border-line bg-raise/40 px-3 py-2">
          <span className="text-[12px] text-sub">管理员：共 {adminArticles.length} 篇（含未发布），可导入/预览/发布</span>
          <button className="btn btn-primary" onClick={() => setImportOpen(true)}>
            <Icon d={ICONS.plus} /> 导入文章
          </button>
        </div>
      )}
      {items.length === 0 ? (
        <Empty text="暂无已发布的阅读文章" />
      ) : (
        <Card className="overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]">
              <thead className="bg-raise/60 text-[12px] text-sub">
                <tr>
                  <th className="px-3 py-2 text-left">编号</th>
                  <th className="px-3 py-2 text-left">标题</th>
                  <th className="px-3 py-2 text-left">主题</th>
                  <th className="px-3 py-2 text-left">难度</th>
                  <th className="px-3 py-2 text-right" title="本片目标词命中数 / 目标词总数">目标词</th>
                  <th className="px-3 py-2 text-right">考纲词</th>
                  <th className="px-3 py-2 text-right">出现</th>
                  <th className="px-3 py-2 text-left">阅读状态</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {items.map((a) => (
                  <tr key={a.id} className="border-t border-line/60 hover:bg-raise/40">
                    <td className="px-3 py-2 text-sub">{a.no || `#${a.id}`}</td>
                    <td className="px-3 py-2 font-medium">{a.title}</td>
                    <td className="px-3 py-2 text-sub">{a.topic || '—'}</td>
                    <td className="px-3 py-2">{a.difficulty ? (DIFF_LABEL[a.difficulty] || a.difficulty) : '—'}</td>
                    <td className="px-3 py-2 text-right">
                      {a.target_count > 0 ? `${a.target_hit_count}/${a.target_count}` : '—'}
                    </td>
                    <td className="px-3 py-2 text-right">{a.confirmed_word_count}</td>
                    <td className="px-3 py-2 text-right text-sub">{a.occurrence_count}</td>
                    <td className={cx('px-3 py-2', READ_CLS[a.read_status])}>{READ_LABEL[a.read_status]}</td>
                    <td className="px-3 py-2 text-right">
                      <button className="btn btn-ghost" onClick={() => onOpen(a.id)}>阅读 <Icon d={ICONS.arrowRight} /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      {isAdmin && <AdminPanel articles={adminArticles} refresh={load} importOpen={importOpen} setImportOpen={setImportOpen} />}
    </div>
  )
}

// ============================================================ 文章详情 + 高亮 + 查词弹窗

function ArticleDetailView({ id, onBack }: { id: number; onBack: () => void }) {
  const [data, setData] = useState<ArticleDetail | null>(null)
  const [error, setError] = useState('')
  const [picked, setPicked] = useState<Highlight | null>(null)
  const [showTrans, setShowTrans] = useState(false)
  const [showQuestions, setShowQuestions] = useState(false)
  const [showTargets, setShowTargets] = useState(false)
  const [statusBusy, setStatusBusy] = useState(false)

  const load = useCallback(() => {
    readingApi.detail(id).then(setData).catch((e: Error) => setError(e.message))
  }, [id])
  useEffect(() => { load() }, [load])

  const setStatus = async (status: 'unread' | 'reading' | 'read') => {
    setStatusBusy(true)
    try {
      await readingApi.setReadStatus(id, status)
      load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setStatusBusy(false)
    }
  }

  // 按段落建立高亮索引：para_index -> 排序后的高亮（必须放在任何条件 return 之前，保证 hooks 调用顺序稳定）
  const byPara = useMemo(() => {
    const map = new Map<number, Highlight[]>()
    if (!data) return map
    for (const h of data.highlights) {
      const arr = map.get(h.para_index) || []
      arr.push(h)
      map.set(h.para_index, arr)
    }
    for (const arr of map.values()) arr.sort((a, b) => a.start_offset - b.start_offset)
    return map
  }, [data])

  if (error) return <div><button className="btn btn-ghost mb-3" onClick={onBack}><Icon d={ICONS.arrowLeft} /> 返回</button><ErrorBar message={error} /></div>
  if (!data) return <Loader />

  const renderParagraph = (text: string, pi: number) => {
    const hs = byPara.get(pi) || []
    const nodes: React.ReactNode[] = []
    let cursor = 0
    for (const h of hs) {
      if (h.start_offset < cursor) continue  // 跳过重叠，避免重复渲染
      if (h.start_offset > cursor) nodes.push(text.slice(cursor, h.start_offset))
      nodes.push(
        <button
          key={h.id}
          className={h.is_target ? 'reading-word' : 'reading-gloss'}
          title={h.is_target ? `${h.surface_norm}（本篇目标词，点击查词）` : `${h.surface_norm}（考纲词，点击查词）`}
          onClick={() => setPicked(h)}
        >{text.slice(h.start_offset, h.end_offset)}</button>,
      )
      cursor = h.end_offset
    }
    if (cursor < text.length) nodes.push(text.slice(cursor))
    return <p key={pi} className="mb-3 leading-7 text-[15px]">{nodes}</p>
  }

  return (
    <div>
      <button className="btn btn-ghost mb-3" onClick={onBack}><Icon d={ICONS.arrowLeft} /> 返回列表</button>
      <SectionTitle
        title={data.title}
        desc={[data.no ? `编号 ${data.no}` : '', data.topic, data.difficulty ? (DIFF_LABEL[data.difficulty] || data.difficulty) : ''].filter(Boolean).join(' · ')}
        right={
          <div className="flex items-center gap-1.5">
            {(['unread', 'reading', 'read'] as const).map((s) => (
              <button
                key={s}
                disabled={statusBusy}
                className={cx('btn btn-sm', data.read_status === s ? 'btn-primary' : 'btn-ghost')}
                onClick={() => setStatus(s)}
              >{READ_LABEL[s]}</button>
            ))}
          </div>
        }
      />
      <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
        <Stat
          label="目标词命中"
          value={data.target_count > 0 ? `${data.target_hit_count}/${data.target_count}` : '—'}
          hint={data.target_count > 0 ? '淡色高亮' : '未提供目标词表，全文考纲词高亮'}
        />
        <Stat label="考纲词数" value={data.confirmed_word_count} />
        <Stat label="出现次数" value={data.occurrence_count} />
        <Stat label="待审核" value={data.pending_count} />
        <Stat label="未匹配" value={data.unmatched_count} />
      </div>
      <Card className="p-4 sm:p-6">
        <div className="mb-2 text-[12px] text-sub">
          <span className="mr-1 rounded-sm bg-[var(--reading-target-bg)] px-1 py-0.5 text-[11px] text-ink">淡色标记</span>
          为本篇目标词；其他考纲词不带标记，悬停或点击仍可查词。
        </div>
        {data.paragraphs.map((p, pi) => renderParagraph(p, pi))}
      </Card>
      {(data.translation.length > 0 || data.questions.length > 0 || data.targets.length > 0) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {data.targets.length > 0 && (
            <button className="btn btn-ghost" onClick={() => setShowTargets((v) => !v)}>
              {showTargets ? '收起' : '查看'}本篇目标词（{data.targets.length}）
            </button>
          )}
          {data.translation.length > 0 && (
            <button className="btn btn-ghost" onClick={() => setShowTrans((v) => !v)}>
              {showTrans ? '收起' : '查看'}中文翻译
            </button>
          )}
          {data.questions.length > 0 && (
            <button className="btn btn-ghost" onClick={() => setShowQuestions((v) => !v)}>
              {showQuestions ? '收起' : '查看'}阅读理解题
            </button>
          )}
        </div>
      )}
      {showTargets && data.targets.length > 0 && (
        <Card className="mt-2 p-4">
          <div className="mb-2 text-[12px] font-medium text-sub">
            本篇目标词（{data.target_hit_count}/{data.target_count} 已在正文命中；只读展示训练册释义）
          </div>
          <div className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2 lg:grid-cols-3">
            {data.targets.map((t) => (
              <div key={t.id} className="flex items-baseline gap-1.5 text-[13px]">
                <span className={cx('h-1.5 w-1.5 shrink-0 rounded-full', t.hit ? 'bg-warn' : 'bg-line')} />
                <span className="font-medium">{t.word}</span>
                {t.pos && <span className="text-[11px] text-sub">{t.pos}</span>}
                <span className="truncate text-[12px] text-sub">{t.meaning || ''}</span>
                {!t.hit && <span className="text-[11px] text-sub">（未在正文命中）</span>}
              </div>
            ))}
          </div>
        </Card>
      )}
      {showTrans && data.translation.length > 0 && (
        <Card className="mt-2 p-4">
          <div className="mb-2 text-[12px] font-medium text-sub">中文翻译（只读）</div>
          {data.translation.map((t, i) => <p key={i} className="mb-2 text-[14px] leading-6">{String(t)}</p>)}
        </Card>
      )}
      {showQuestions && data.questions.length > 0 && (
        <Card className="mt-2 p-4">
          <div className="mb-2 text-[12px] font-medium text-sub">阅读理解题（只读，暂不支持作答）</div>
          {data.questions.map((q, i) => <QuestionBlock key={i} q={q} />)}
          {data.answer.length > 0 && (
            <div className="mt-3 border-t border-line pt-3 text-[13px]">
              <span className="font-medium">答案：</span>{data.answer.map(formatAnswer).join('；')}
            </div>
          )}
          {data.analysis.length > 0 && (
            <div className="mt-2 text-[13px] text-sub">
              <div className="font-medium">解析：</div>
              {data.analysis.map((a, i) => <AnalysisBlock key={i} a={a} />)}
            </div>
          )}
        </Card>
      )}
      {picked && <WordPopup highlight={picked} bookId={data.book_id} onClose={() => setPicked(null)} />}
    </div>
  )
}

// 结构化题目/答案/解析（兼容旧数据：非结构化内容回退为通用 JSON 展示）

function QuestionBlock({ q }: { q: unknown }) {
  if (q && typeof q === 'object' && !Array.isArray(q)) {
    const o = q as { no?: number; stem?: string; options?: Record<string, string> }
    if (typeof o.stem === 'string') {
      const opts = o.options && typeof o.options === 'object' ? Object.entries(o.options) : []
      return (
        <div className="mb-3 text-[14px] leading-6">
          <div>{o.no != null ? `${o.no}. ` : ''}{o.stem}</div>
          {opts.map(([k, v]) => (
            <div key={k} className="pl-5 text-[13px] text-sub">{k}. {String(v)}</div>
          ))}
        </div>
      )
    }
  }
  return <div className="mb-3 text-[14px] leading-6">{renderJsonBlock(q)}</div>
}

function formatAnswer(a: unknown): string {
  if (a && typeof a === 'object' && !Array.isArray(a)) {
    const o = a as { no?: number; answer?: string }
    if (typeof o.answer === 'string') return o.no != null ? `${o.no}. ${o.answer}` : o.answer
  }
  return String(a)
}

function AnalysisBlock({ a }: { a: unknown }) {
  if (a && typeof a === 'object' && !Array.isArray(a)) {
    const o = a as { no?: number; text?: string }
    if (typeof o.text === 'string') {
      return (
        <div className="mb-1.5 text-[13px] leading-6">
          {o.no != null && <span className="mr-1 font-medium">{o.no}.</span>}{o.text}
        </div>
      )
    }
  }
  return <div className="mb-1.5">{renderJsonBlock(a)}</div>
}

function renderJsonBlock(v: unknown): React.ReactNode {
  if (typeof v === 'string') return v
  if (Array.isArray(v)) return v.map((x, i) => <div key={i}>{renderJsonBlock(x)}</div>)
  if (v && typeof v === 'object') {
    const o = v as Record<string, unknown>
    return Object.entries(o).map(([k, val], i) => (
      <div key={i}><span className="text-sub">{k}：</span>{renderJsonBlock(val)}</div>
    ))
  }
  return String(v)
}

// ============================================================ 目标词屈折变形确认（B+）

function TargetInflectionManager() {
  const [items, setItems] = useState<Record<string, unknown>[]>([])
  const [total, setTotal] = useState(0)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)

  const load = useCallback(() => {
    readingApi.admin.reviews('auto', undefined, 'target_inflection')
      .then((r) => { setItems(r.items as Record<string, unknown>[]); setTotal(r.total) })
      .catch((e: Error) => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  const act = async (id: number, action: 'confirm' | 'reject') => {
    setBusyId(id)
    try { await readingApi.admin.review(id, action); load() }
    catch (e) { setError((e as Error).message) } finally { setBusyId(null) }
  }

  return (
    <div>
      {error && <ErrorBar message={error} />}
      <p className="mb-2 text-[12px] text-sub">
        目标词的屈折变形（如 found→find、left→leave、lay→lie、toughest→tough）已按本篇目标词表临时关联并允许高亮；请逐条确认是否属于该目标词，忽略后该处不再高亮且不建词。
      </p>
      {items.length === 0 ? <Empty text="暂无待确认的目标词变形" /> : (
        <Card className="overflow-hidden p-0">
          <div className="divide-y divide-line/60">
            {items.map((o) => (
              <div key={String(o.id)} className="flex items-center justify-between gap-2 px-3 py-2 text-[13px]">
                <div className="min-w-0">
                  <span className="font-medium">{String(o.surface_form)}</span>
                  <span className="mx-1 text-sub">→</span>
                  <span className="font-medium text-warn">{String(o.word || `#${o.word_id}`)}</span>
                  <span className="ml-2 text-[11px] text-sub">文章 #{String(o.article_id)} · 置信 {Number(o.confidence).toFixed(2)}</span>
                  {String(o.sentence_context || '') && <div className="truncate text-[11px] text-sub">{String(o.sentence_context)}</div>}
                </div>
                <div className="flex shrink-0 gap-1.5">
                  <button className="btn btn-sm btn-ghost" disabled={busyId === o.id} onClick={() => act(Number(o.id), 'reject')}>忽略</button>
                  <button className="btn btn-sm btn-primary" disabled={busyId === o.id} onClick={() => act(Number(o.id), 'confirm')}>确认</button>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}
      <p className="mt-2 text-[11px] text-sub">共 {total} 条待确认。</p>
    </div>
  )
}

// ============================================================ 查词弹窗：复用三个现有接口

function WordPopup({ highlight, bookId, onClose }: { highlight: Highlight; bookId: number; onClose: () => void }) {
  const nav = useNavigate()
  const [word, setWord] = useState<WordDetail | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')

  useEffect(() => {
    if (!highlight.word_id) return
    getWord(highlight.word_id).then(setWord).catch((e: Error) => setError(e.message))
  }, [highlight])

  const favorite = async () => {
    if (!word) return
    setBusy('fav')
    try {
      await api.post(`/vocab/words/${word.id}/favorite`, { is_favorite: true })
      setWord({ ...word, progress: { ...word.progress, is_favorite: true } })
    } catch (e) { setError((e as Error).message) } finally { setBusy('') }
  }
  const addMistake = async () => {
    if (!word) return
    setBusy('mistake')
    try {
      // 严格只传 book_id + word_id，绝不传 word/meaning 自由文本（防止自动新建词）
      await api.post('/vocab/mistakes', { book_id: bookId, word_id: word.id })
    } catch (e) { setError((e as Error).message) } finally { setBusy('') }
  }
  const practice = () => {
    if (!word) return
    nav(`/vocab/study?words=${word.id}&book=${bookId}`)
  }

  return (
    <Modal open onClose={onClose} title="查词">
      <div className="text-[12px] text-sub">文中词形：<b className="text-ink">{highlight.surface_form}</b></div>
      {error && <ErrorBar message={error} />}
      {!highlight.word_id ? (
        <p className="mt-3 text-[13px] text-sub">该词未关联到考纲词库，暂不提供释义。</p>
      ) : !word ? (
        <Loader />
      ) : (
        <div className="mt-3">
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-semibold">{word.word}</span>
            {word.phonetic && <span className="text-[13px] text-sub">{word.phonetic}</span>}
          </div>
          {word.meaning && <p className="mt-2 text-[14px]">{word.meaning}</p>}
          {word.definition && <p className="mt-1 text-[13px] text-sub">{word.definition}</p>}
          {word.part_of_speech && <p className="mt-1 text-[12px] text-sub">词性：{word.part_of_speech}</p>}
          {word.example && (
            <p className="mt-2 border-l-2 border-brand/40 pl-2 text-[13px] italic">{word.example}
              {word.example_translation && <span className="block not-italic text-sub">{word.example_translation}</span>}
            </p>
          )}
          <div className="mt-3 flex flex-wrap gap-2 border-t border-line pt-3">
            <button className="btn btn-ghost" onClick={favorite} disabled={!!busy}>
              {word.progress.is_favorite ? '已收藏' : '收藏'}
            </button>
            <button className="btn btn-ghost" onClick={addMistake} disabled={!!busy}>加入错词本</button>
            <button className="btn btn-primary" onClick={practice}><Icon d={ICONS.play} /> 立即练这个词</button>
          </div>
          <p className="mt-2 text-[11px] text-sub">加入错词本仅使用现有词库条目；立即练习将跳转到背单词页。</p>
        </div>
      )}
    </Modal>
  )
}

// ============================================================ 管理端：导入预览/确认 + 审核 + 发布

function AdminPanel({
  articles, refresh, importOpen, setImportOpen,
}: {
  articles: ArticleListItem[]
  refresh: () => void
  importOpen: boolean
  setImportOpen: (v: boolean) => void
}) {
  const [tab, setTab] = useState<'import' | 'review' | 'inflection'>('import')
  return (
    <div className="mt-6 border-t border-line pt-5">
      <SectionTitle title="管理后台" desc="导入文章、审核低置信匹配、确认目标词变形、发布/下架" />
      <div className="mb-3 flex flex-wrap gap-1.5">
        <button className={cx('btn btn-sm', tab === 'import' ? 'btn-primary' : 'btn-ghost')} onClick={() => setTab('import')}>导入与发布</button>
        <button className={cx('btn btn-sm', tab === 'review' ? 'btn-primary' : 'btn-ghost')} onClick={() => setTab('review')}>匹配审核</button>
        <button className={cx('btn btn-sm', tab === 'inflection' ? 'btn-primary' : 'btn-ghost')} onClick={() => setTab('inflection')}>目标词变形</button>
      </div>
      {tab === 'import' ? (
        <ImportManager articles={articles} refresh={refresh} open={importOpen} setOpen={setImportOpen} />
      ) : tab === 'review' ? (
        <ReviewManager />
      ) : (
        <TargetInflectionManager />
      )}
    </div>
  )
}

function ImportManager({
  articles, refresh, open, setOpen,
}: {
  articles: ArticleListItem[]
  refresh: () => void
  open: boolean
  setOpen: (v: boolean) => void
}) {
  const [raw, setRaw] = useState('[\n  {\n    "title": "示例文章标题",\n    "no": "1",\n    "topic": "教育",\n    "difficulty": "易",\n    "paragraphs": ["第一段英文正文。", "第二段英文正文。"],\n    "translation": [],\n    "questions": [], "answer": [], "analysis": []\n  }\n]')
  const [preview, setPreview] = useState<PreviewResult | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const doPreview = async () => {
    setBusy(true); setError(''); setPreview(null)
    try {
      const parsed = JSON.parse(raw)
      if (!Array.isArray(parsed)) throw new Error('顶层必须是文章数组 []')
      setPreview(await readingApi.admin.preview(null, parsed))
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  const doCommit = async (publish: boolean) => {
    if (!preview) return
    setBusy(true); setError('')
    try {
      const parsed = JSON.parse(raw)
      const res = await readingApi.admin.commit(preview.book_id, parsed, publish)
      setOpen(false); setPreview(null); refresh()
      alert(`导入完成：新增 ${res.created_count} 篇，跳过 ${res.skipped.length} 篇，出现记录 ${res.occurrence_count} 条（待审核 ${res.pending_count}${res.target_inflection_count ? `，目标词变形待确认 ${res.target_inflection_count}` : ''}）`)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  return (
    <div>
      <Card className="p-4">
        <div className="mb-2 text-[13px] font-medium">已导入文章（{articles.length}）</div>
        {articles.length === 0 ? <p className="text-[12px] text-sub">暂无文章</p> : (
          <div className="space-y-1.5">
            {articles.map((a) => (
              <div key={a.id} className="flex items-center justify-between rounded border border-line px-2.5 py-1.5 text-[13px]">
                <span className="truncate">{a.no ? `[${a.no}] ` : ''}{a.title} <span className="ml-1 text-[11px] text-sub">考纲词 {a.confirmed_word_count} · 待审 {a.pending_count}</span></span>
                <span className="flex items-center gap-1.5">
                  <span className={cx('text-[11px]', a.publish_status === 'published' ? 'text-ok' : 'text-sub')}>
                    {a.publish_status === 'published' ? '已发布' : a.publish_status === 'unpublished' ? '已下架' : '草稿'}
                  </span>
                  {a.publish_status === 'published' ? (
                    <button className="btn btn-sm btn-ghost" onClick={() => readingApi.admin.unpublish(a.id).then(refresh)}>下架</button>
                  ) : (
                    <button className="btn btn-sm btn-ghost" onClick={() => readingApi.admin.publish(a.id).then(refresh)}>发布</button>
                  )}
                </span>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Modal open={open} onClose={() => setOpen(false)} title="导入文章（先预览再确认，不自动写库）" width={720}>
        <p className="mb-2 text-[12px] text-sub">粘贴 JSON 文章数组；字段：title / no / topic / difficulty / paragraphs（数组）/ translation / questions / answer / analysis，可选 targets（目标词表，元素含 word / pos / meaning；有则仅目标词加高亮，无则全文考纲词高亮）。预览只做归一化与本地匹配，不写数据库。</p>
        <textarea className="input min-h-[180px] w-full font-mono text-[12px]" value={raw} onChange={(e) => setRaw(e.target.value)} />
        <div className="mt-2 flex gap-2">
          <button className="btn btn-primary" onClick={doPreview} disabled={busy}>生成预览与匹配报告</button>
        </div>
        {error && <ErrorBar message={error} />}
        {preview && (
          <div className="mt-3">
            <div className="mb-2 text-[12px] text-sub">词书：{preview.book_name}（{preview.dictionary_size} 词）· 共 {preview.count} 篇</div>
            <div className="space-y-2">
              {preview.items.map((it, i) => <PreviewRow key={i} item={it} />)}
            </div>
            <div className="mt-3 flex gap-2 border-t border-line pt-3">
              <button className="btn btn-primary" onClick={() => doCommit(false)} disabled={busy}>确认导入（草稿）</button>
              <button className="btn btn-ghost" onClick={() => doCommit(true)} disabled={busy}>确认导入并发布</button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}

function PreviewRow({ item }: { item: PreviewItem }) {
  if (item.error) return <div className="rounded border border-danger/40 bg-danger/5 p-2 text-[12px] text-danger">第 {item.index + 1} 篇：{item.error}</div>
  const r = item.match_report
  return (
    <div className="rounded border border-line p-2.5 text-[12px]">
      <div className="flex items-center justify-between">
        <span className="font-medium">第 {item.index + 1} 篇：{item.title}</span>
        {item.duplicate && <span className="text-warn">重复指纹，将跳过</span>}
      </div>
      {r && (
        <div className="mt-1.5 grid grid-cols-2 gap-1 text-sub sm:grid-cols-4">
          <span>词元 {r.token_total}</span>
          <span>考纲词 {r.confirmed_word_count}</span>
          <span>覆盖率 {(r.coverage * 100).toFixed(1)}%</span>
          <span>待审 {r.pending_count} / 未匹配 {r.unmatched_count}</span>
        </div>
      )}
      {r && (r.target_count ?? 0) > 0 && (
        <div className="mt-1.5 text-sub">
          目标词命中 {r.target_hit_count ?? 0}/{r.target_count}
          {r.target_missed_words && r.target_missed_words.length > 0 ? `（未命中：${r.target_missed_words.join('、')}）` : ''}
          {(r.target_inflection_count ?? 0) > 0 ? ` · 屈折变形待确认 ${r.target_inflection_count}` : ''}
        </div>
      )}
      {r && r.unmatched_words.length > 0 && (
        <div className="mt-1.5 text-sub">未匹配高频：{r.unmatched_words.slice(0, 12).map((w) => `${w.surface_norm}(${w.count})`).join('、')}</div>
      )}
      {r && r.low_confidence_words.length > 0 && (
        <div className="mt-1 text-sub">低置信：{r.low_confidence_words.slice(0, 8).map((w) => w.surface_norm).join('、')}</div>
      )}
    </div>
  )
}

function ReviewManager() {
  const [status, setStatus] = useState<'pending' | 'none'>('pending')
  const [items, setItems] = useState<Record<string, unknown>[]>([])
  const [total, setTotal] = useState(0)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)

  const load = useCallback(() => {
    readingApi.admin.reviews(status).then((r) => { setItems(r.items as Record<string, unknown>[]); setTotal(r.total) }).catch((e: Error) => setError(e.message))
  }, [status])
  useEffect(() => { load() }, [load])

  const review = async (id: number, action: 'confirm' | 'reject') => {
    setBusyId(id)
    try { await readingApi.admin.review(id, action); load() }
    catch (e) { setError((e as Error).message) } finally { setBusyId(null) }
  }

  return (
    <div>
      <div className="mb-3 flex gap-1.5">
        <button className={cx('btn btn-sm', status === 'pending' ? 'btn-primary' : 'btn-ghost')} onClick={() => setStatus('pending')}>低置信待审</button>
        <button className={cx('btn btn-sm', status === 'none' ? 'btn-primary' : 'btn-ghost')} onClick={() => setStatus('none')}>未匹配</button>
      </div>
      {error && <ErrorBar message={error} />}
      <p className="mb-2 text-[12px] text-sub">共 {total} 条。低置信项由规则生成候选，确认后进入高亮；未匹配项不存释义、不新建词库。</p>
      {items.length === 0 ? <Empty text="暂无待审核项" /> : (
        <Card className="overflow-hidden p-0">
          <div className="divide-y divide-line/60">
            {items.map((o) => (
              <div key={String(o.id)} className="flex items-center justify-between px-3 py-2 text-[13px]">
                <div className="min-w-0">
                  <span className="font-medium">{String(o.surface_form)}</span>
                  <span className="ml-2 text-[11px] text-sub">{String(o.surface_norm)} · 置信 {Number(o.confidence).toFixed(2)}</span>
                  {String(o.sentence_context || '') && <div className="truncate text-[11px] text-sub">{String(o.sentence_context)}</div>}
                </div>
                {status === 'pending' && (
                  <div className="flex shrink-0 gap-1.5">
                    <button className="btn btn-sm btn-ghost" disabled={busyId === o.id} onClick={() => review(Number(o.id), 'reject')}>忽略</button>
                    <button className="btn btn-sm btn-primary" disabled={busyId === o.id} onClick={() => review(Number(o.id), 'confirm')}>确认关联</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}
