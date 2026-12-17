import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, qs } from '../api/client'
import type {
  VocabAnswerResult,
  VocabBook,
  VocabPlan,
  VocabPlanWord,
  VocabQueueItem,
} from '../api/types'
import { fmtDateTime, shuffleQueue, speakWord } from '../api/vocab'
import VocabAi from '../components/VocabAi'
import VocabTabs from '../components/VocabTabs'
import {
  Card,
  cx,
  ErrorBar,
  Icon,
  ICONS,
  Loader,
  Progress,
  SectionTitle,
} from '../components/ui'

const MODES = [
  { key: 'en2zh', label: '英文选中文', desc: '看单词选释义' },
  { key: 'zh2en', label: '中文选英文', desc: '看释义选单词' },
  { key: 'spell', label: '拼写单词', desc: '看释义拼写' },
  { key: 'listen', label: '听音辨词', desc: '听发音选单词' },
  { key: 'card', label: '单词卡片', desc: '翻面自评' },
  { key: 'random', label: '随机抽查', desc: '混合题型' },
  { key: 'mistake', label: '错词专项', desc: '只练错词' },
]

const MODE_LABEL: Record<string, string> = Object.fromEntries(MODES.map((m) => [m.key, m.label]))

const RATINGS = [
  { value: 0, label: '不认识', hint: '重新学习', cls: 'text-danger' },
  { value: 1, label: '模糊', hint: '很快再见', cls: 'text-warn' },
  { value: 2, label: '记住', hint: '正常复习', cls: 'text-ok' },
  { value: 3, label: '简单', hint: '拉长间隔', cls: 'text-brand' },
]

const SCOPES = [
  { value: 'smart', label: '智能推荐（到期复习 + 新词）' },
  { value: 'review', label: '仅待复习' },
  { value: 'new', label: '仅新词' },
  { value: 'all', label: '全部单词（不限额度）' },
]

function PlanWordList({ title, words, empty }: { title: string; words: VocabPlanWord[]; empty: string }) {
  return (
    <div className="rounded-lg border border-line p-2.5">
      <p className="mb-1.5 text-[12px] font-medium">
        {title}
        <span className="ml-1.5 font-normal text-sub">{words.length}</span>
      </p>
      {words.length === 0 ? (
        <p className="text-[12px] text-sub">{empty}</p>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {words.slice(0, 12).map((w) => (
            <span
              key={w.word_id}
              className="chip"
              title={[w.meaning, w.due_at ? `到期 ${fmtDateTime(w.due_at)}` : '', w.wrong_count ? `错 ${w.wrong_count} 次` : '']
                .filter(Boolean)
                .join(' · ')}
            >
              {w.word}
            </span>
          ))}
          {words.length > 12 && <span className="text-[12px] text-sub">+{words.length - 12}</span>}
        </div>
      )}
    </div>
  )
}

export default function VocabStudy() {
  const nav = useNavigate()
  const [search] = useSearchParams()
  const [books, setBooks] = useState<VocabBook[]>([])
  const [bookId, setBookId] = useState(search.get('book') || '')
  const [mode, setMode] = useState(search.get('mode') || 'en2zh')
  const [scope, setScope] = useState('smart')
  const [count, setCount] = useState(20)
  // 「打乱单词顺序」偏好：默认关闭（保持后端原有顺序），跨轮次记住用户选择
  const [shuffle, setShuffle] = useState(() => {
    try {
      return localStorage.getItem('zb:vocab:shuffle') === '1'
    } catch {
      return false
    }
  })
  const [plan, setPlan] = useState<VocabPlan | null>(null)
  const [planLoading, setPlanLoading] = useState(true)
  const [planNonce, setPlanNonce] = useState(0)
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)

  const [phase, setPhase] = useState<'setup' | 'study' | 'done'>('setup')
  const [queue, setQueue] = useState<VocabQueueItem[]>([])
  const [idx, setIdx] = useState(0)
  const [answer, setAnswer] = useState<VocabAnswerResult | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [input, setInput] = useState('')
  const [revealed, setRevealed] = useState(false)
  const [stats, setStats] = useState({ answered: 0, correct: 0 })
  const [itemStart, setItemStart] = useState(() => Date.now())
  const [aiOpen, setAiOpen] = useState(false)
  const [favoriteBusy, setFavoriteBusy] = useState(false)

  const item = phase === 'study' ? queue[idx] : null

  useEffect(() => {
    try {
      localStorage.setItem('zb:vocab:shuffle', shuffle ? '1' : '0')
    } catch {
      /* 隐私模式下 localStorage 不可用时忽略，开关仍在本页生效 */
    }
  }, [shuffle])

  useEffect(() => {
    api
      .get<VocabBook[]>('/vocab/books')
      .then(setBooks)
      .catch(() => undefined)
  }, [])

  useEffect(() => {
    setPlanLoading(true)
    api
      .get<VocabPlan>(`/vocab/study/plan${qs({ book_id: bookId || undefined })}`)
      .then(setPlan)
      .catch((e: Error) => setError(e.message))
      .finally(() => setPlanLoading(false))
  }, [bookId, planNonce])

  const begin = (items: VocabQueueItem[]) => {
    // 开启时仅重排本轮顺序；关闭时原样使用后端队列（如按到期时间/错次排序）
    setQueue(shuffle ? shuffleQueue(items) : items)
    setIdx(0)
    setAnswer(null)
    setInput('')
    setRevealed(false)
    setStats({ answered: 0, correct: 0 })
    setItemStart(Date.now())
    setError('')
    setPhase('study')
  }

  // 错词本「重测 / 批量重测」跳转过来时直接开局
  useEffect(() => {
    const idsParam = search.get('ids')
    if (!idsParam) return
    const ids = idsParam
      .split(',')
      .map((x) => Number(x))
      .filter((n) => Number.isFinite(n) && n > 0)
    if (!ids.length) return
    setMode('mistake')
    api
      .post<{ items: VocabQueueItem[] }>('/vocab/mistakes/retest', {
        ids,
        count: Math.max(20, ids.length),
      })
      .then((res) => {
        if (res.items.length) begin(res.items)
        else setError('没有找到可重测的错词')
      })
      .catch((e: Error) => setError(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 阅读弹窗「立即练这个词」跳转过来时直接开局：走 study/queue 传 word_ids
  useEffect(() => {
    const wordsParam = search.get('words')
    if (!wordsParam) return
    const wordIds = wordsParam
      .split(',')
      .map((x) => Number(x))
      .filter((n) => Number.isFinite(n) && n > 0)
    if (!wordIds.length) return
    api
      .post<{ items: VocabQueueItem[] }>('/vocab/study/queue', {
        book_id: bookId ? Number(bookId) : null,
        word_ids: wordIds,
        mode: 'en2zh',
        scope: 'all',
        count: Math.max(20, wordIds.length),
      })
      .then((res) => {
        if (res.items.length) begin(res.items)
        else setError('没有找到要练习的单词')
      })
      .catch((e: Error) => setError(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const start = async () => {
    setStarting(true)
    setError('')
    try {
      const res = await api.post<{ items: VocabQueueItem[] }>('/vocab/study/queue', {
        book_id: bookId ? Number(bookId) : null,
        mode,
        count,
        scope: mode === 'random' || mode === 'mistake' ? 'all' : scope,
      })
      if (!res.items.length) {
        setError(
          mode === 'mistake'
            ? '错词本里没有待强化的单词。'
            : '当前没有可学习的单词：可能今日新学 / 复习额度已用完，或该词书暂无单词。可以切换范围为「全部单词」或调整每日额度。',
        )
        return
      }
      begin(res.items)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setStarting(false)
    }
  }

  const submitAnswer = async (payload: { user_answer?: string; rating?: number }) => {
    if (!item || answer || submitting) return
    setSubmitting(true)
    setError('')
    try {
      const res = await api.post<VocabAnswerResult>('/vocab/study/answer', {
        word_id: item.word_id,
        mode: item.mode,
        response_ms: Math.max(0, Date.now() - itemStart),
        ...payload,
      })
      setAnswer(res)
      setStats((s) => ({
        answered: s.answered + 1,
        correct: s.correct + (res.is_correct ? 1 : 0),
      }))
      setQueue((prev) =>
        prev.map((x, i) =>
          i === idx
            ? { ...x, state: res.progress.state, due_at: res.progress.due_at }
            : x,
        ),
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  const next = () => {
    if (idx + 1 >= queue.length) {
      setPhase('done')
      setPlanNonce((n) => n + 1)
      return
    }
    setIdx((i) => i + 1)
    setAnswer(null)
    setInput('')
    setRevealed(false)
    setItemStart(Date.now())
  }

  const exitStudy = () => {
    if (stats.answered > 0 && !window.confirm('退出本次学习？已作答的记录会保留。')) return
    setPhase('setup')
    setPlanNonce((n) => n + 1)
  }

  const toggleFavorite = async () => {
    if (!item || favoriteBusy) return
    setFavoriteBusy(true)
    try {
      await api.post(`/vocab/words/${item.word_id}/favorite`, {
        is_favorite: !item.is_favorite,
      })
      setQueue((prev) =>
        prev.map((x, i) => (i === idx ? { ...x, is_favorite: !x.is_favorite } : x)),
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setFavoriteBusy(false)
    }
  }

  const accuracy = useMemo(
    () => (stats.answered ? Math.round((stats.correct / stats.answered) * 100) : 0),
    [stats],
  )

  // ------------------------------------------------------------ 渲染：学习界面
  if (phase === 'study' && item) {
    const modeLabel = MODE_LABEL[item.mode] || item.mode
    const isChoice = ['en2zh', 'zh2en', 'listen'].includes(item.mode)
    const showWordFront = item.mode === 'en2zh' || item.mode === 'card'
    const showMeaningFront = item.mode === 'zh2en' || item.mode === 'spell'

    return (
      <div className="space-y-4">
        <ErrorBar message={error} />
        <Card className="flex flex-wrap items-center gap-2 py-2.5">
          <button className="btn px-2" onClick={exitStudy} aria-label="退出学习">
            <Icon d={ICONS.arrowLeft} />
          </button>
          <span className="text-[13px] font-medium">
            第 {idx + 1} / {queue.length} 题
          </span>
          <span className="chip">{modeLabel}</span>
          {shuffle && <span className="chip text-brand">已打乱顺序</span>}
          {item.book_name && <span className="chip">{item.book_name}</span>}
          {item.is_new && <span className="chip text-brand">新词</span>}
          {item.wrong_count > 0 && <span className="chip text-danger">曾错 {item.wrong_count} 次</span>}
          <div className="ml-auto flex items-center gap-2">
            <span className="text-[12px] text-sub">
              正确 {stats.correct} / {stats.answered}
            </span>
            <button
              className={cx('btn px-2', item.is_favorite && 'text-warn')}
              disabled={favoriteBusy}
              onClick={toggleFavorite}
              title={item.is_favorite ? '取消收藏' : '收藏单词'}
            >
              {item.is_favorite ? '★ 已收藏' : '☆ 收藏'}
            </button>
          </div>
        </Card>
        <Progress value={(idx + (answer ? 1 : 0)) / queue.length} />

        <Card className="space-y-4">
          {/* 题目区 */}
          {showWordFront && (
            <div className="space-y-2 py-3 text-center">
              <p className="text-[30px] font-medium leading-tight tracking-wide md:text-[36px]">
                {item.word}
              </p>
              {item.phonetic && <p className="text-[14px] text-sub">{item.phonetic}</p>}
              <div className="flex items-center justify-center gap-2">
                <button className="btn" onClick={() => speakWord(item.word, item.audio_url)}>
                  🔊 发音
                </button>
                {item.part_of_speech && <span className="chip">{item.part_of_speech}</span>}
              </div>
            </div>
          )}

          {showMeaningFront && (
            <div className="space-y-2 py-3 text-center">
              <p className="text-[13px] text-sub">根据中文释义作答</p>
              <p className="text-[22px] font-medium leading-snug md:text-[26px]">
                {item.meaning || item.definition || '（暂无释义）'}
              </p>
              <div className="flex items-center justify-center gap-2">
                {item.phonetic && <span className="text-[13px] text-sub">{item.phonetic}</span>}
                {item.part_of_speech && <span className="chip">{item.part_of_speech}</span>}
              </div>
            </div>
          )}

          {item.mode === 'listen' && (
            <div className="space-y-2 py-3 text-center">
              <p className="text-[13px] text-sub">听发音，选出正确的单词</p>
              <button
                className="btn btn-primary mx-auto px-5 py-3 text-[15px]"
                onClick={() => speakWord(item.word, item.audio_url)}
              >
                🔊 点击播放 / 重播
              </button>
              {item.phonetic && <p className="text-[14px] text-sub">{item.phonetic}</p>}
            </div>
          )}

          {item.mode === 'card' && !revealed && !answer && (
            <div className="flex justify-center">
              <button className="btn btn-primary" onClick={() => setRevealed(true)}>
                显示释义
              </button>
            </div>
          )}

          {item.mode === 'card' && (revealed || answer) && !answer && (
            <div className="space-y-2 rounded-lg border border-line p-3">
              <p className="text-[15px] font-medium">{item.meaning || item.definition || '（暂无释义）'}</p>
              {item.meaning && item.definition && (
                <p className="text-[13px] text-sub">{item.definition}</p>
              )}
              {item.example && (
                <div className="text-[13px]">
                  <p>{item.example}</p>
                  {item.example_translation && (
                    <p className="text-sub">{item.example_translation}</p>
                  )}
                </div>
              )}
              {item.synonyms && <p className="text-[12px] text-sub">同义词：{item.synonyms}</p>}
              {item.antonyms && <p className="text-[12px] text-sub">反义词：{item.antonyms}</p>}
            </div>
          )}

          {/* 选择题 */}
          {isChoice && (
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
              {item.options.map((opt) => {
                const isCorrectOpt = !!answer && opt.text === answer.correct_answer
                const isPicked = !!answer && answer.user_answer === opt.text
                return (
                  <button
                    key={opt.key}
                    className={cx(
                      'flex items-start gap-2 rounded-lg border border-line px-3 py-2.5 text-left text-[13px] transition-colors',
                      !answer && 'hover:bg-raise',
                      answer && !isCorrectOpt && !isPicked && 'opacity-60',
                    )}
                    style={
                      isCorrectOpt
                        ? { borderColor: 'var(--ok)' }
                        : isPicked && !isCorrectOpt
                          ? { borderColor: 'var(--danger)' }
                          : undefined
                    }
                    disabled={!!answer || submitting}
                    onClick={() => submitAnswer({ user_answer: opt.text })}
                  >
                    <span className="chip shrink-0">{opt.key}</span>
                    <span className="min-w-0 flex-1">{opt.text}</span>
                    {isCorrectOpt && <span className="shrink-0 text-ok">✓</span>}
                    {isPicked && !isCorrectOpt && <span className="shrink-0 text-danger">✕</span>}
                  </button>
                )
              })}
            </div>
          )}

          {/* 拼写 */}
          {item.mode === 'spell' && !answer && (
            <div className="flex flex-wrap items-center gap-2">
              <input
                className="input min-w-[180px] flex-1"
                placeholder="输入英文单词"
                autoFocus
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && input.trim()) submitAnswer({ user_answer: input.trim() })
                }}
              />
              <button
                className="btn btn-primary"
                disabled={submitting || !input.trim()}
                onClick={() => submitAnswer({ user_answer: input.trim() })}
              >
                提交
              </button>
            </div>
          )}

          {/* 卡片自评 */}
          {item.mode === 'card' && revealed && !answer && (
            <div className="space-y-2">
              <p className="text-center text-[12px] text-sub">这次记得怎么样？</p>
              <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                {RATINGS.map((r) => (
                  <button
                    key={r.value}
                    className="flex flex-col items-center gap-0.5 rounded-lg border border-line px-2 py-2.5 transition-colors hover:bg-raise"
                    disabled={submitting}
                    onClick={() => submitAnswer({ rating: r.value })}
                  >
                    <span className={cx('text-[13px] font-medium', r.cls)}>{r.label}</span>
                    <span className="text-[11px] text-sub">{r.hint}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* 作答反馈 */}
          {answer && (
            <div className="space-y-3 border-t border-line pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={cx(
                    'rounded-md border border-line px-2 py-1 text-[12px] font-medium',
                    answer.mode === 'card'
                      ? 'text-brand'
                      : answer.is_correct
                        ? 'text-ok'
                        : 'text-danger',
                  )}
                >
                  {answer.mode === 'card'
                    ? `已记录：${RATINGS.find((r) => r.value === answer.rating)?.label || answer.rating}`
                    : answer.is_correct
                      ? '✓ 回答正确'
                      : '✕ 回答错误'}
                </span>
                <span className="text-[12px] text-sub">
                  评分：{RATINGS.find((r) => r.value === answer.rating)?.label || answer.rating}
                  {' · '}下次复习 {fmtDateTime(answer.progress.due_at)}
                  {answer.mistake && !answer.is_correct
                    ? ` · 已加入错词本（第 ${answer.mistake.wrong_count} 次出错）`
                    : ''}
                </span>
              </div>
              {!answer.is_correct && (
                <p className="text-[13px]">
                  正确答案：<span className="font-medium">{answer.correct_answer}</span>
                </p>
              )}
              <div className="rounded-lg border border-line bg-raise/50 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[16px] font-medium">{answer.word.word}</span>
                  {answer.word.phonetic && (
                    <span className="text-[12px] text-sub">{answer.word.phonetic}</span>
                  )}
                  <button
                    className="btn px-2 py-0.5 text-[12px]"
                    onClick={() => speakWord(answer.word.word, answer.word.audio_url)}
                  >
                    🔊
                  </button>
                  {answer.word.part_of_speech && (
                    <span className="chip">{answer.word.part_of_speech}</span>
                  )}
                </div>
                <p className="mt-1.5 text-[13px]">
                  {answer.word.meaning || answer.word.definition || '（暂无释义）'}
                </p>
                {answer.word.meaning && answer.word.definition && (
                  <p className="mt-0.5 text-[12px] text-sub">{answer.word.definition}</p>
                )}
                {answer.word.example && (
                  <div className="mt-2 text-[13px]">
                    <p>{answer.word.example}</p>
                    {answer.word.example_translation && (
                      <p className="text-sub">{answer.word.example_translation}</p>
                    )}
                  </div>
                )}
                {(answer.word.synonyms || answer.word.antonyms) && (
                  <p className="mt-1.5 text-[12px] text-sub">
                    {answer.word.synonyms ? `同义词：${answer.word.synonyms}` : ''}
                    {answer.word.synonyms && answer.word.antonyms ? ' · ' : ''}
                    {answer.word.antonyms ? `反义词：${answer.word.antonyms}` : ''}
                  </p>
                )}
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <button className="btn" onClick={() => setAiOpen(true)}>
                  AI 助记 / 辨析 / 出题
                </button>
                <button className="btn btn-primary" onClick={next}>
                  {idx + 1 >= queue.length ? '完成本次学习' : '下一题'}
                  <Icon d={ICONS.arrowRight} />
                </button>
              </div>
            </div>
          )}
        </Card>

        {aiOpen && (
          <VocabAi
            wordId={item.word_id}
            word={item.word}
            open={aiOpen}
            onClose={() => setAiOpen(false)}
          />
        )}
      </div>
    )
  }

  // ------------------------------------------------------------ 渲染：完成页
  if (phase === 'done') {
    return (
      <div className="space-y-4">
        <SectionTitle title="背单词" desc="本次学习完成" />
        <VocabTabs />
        <Card className="space-y-4 py-6 text-center">
          <p className="text-[18px] font-medium">本次学习完成 🎉</p>
          <div className="mx-auto grid max-w-[420px] grid-cols-3 gap-2">
            <div className="rounded-lg bg-raise/60 py-3">
              <p className="text-[22px] font-medium leading-none">{stats.answered}</p>
              <p className="mt-1 text-[11px] text-sub">作答单词</p>
            </div>
            <div className="rounded-lg bg-raise/60 py-3">
              <p className="text-[22px] font-medium leading-none text-ok">{stats.correct}</p>
              <p className="mt-1 text-[11px] text-sub">答对</p>
            </div>
            <div className="rounded-lg bg-raise/60 py-3">
              <p className="text-[22px] font-medium leading-none text-brand">{accuracy}%</p>
              <p className="mt-1 text-[11px] text-sub">正确率</p>
            </div>
          </div>
          <p className="text-[12px] text-sub">
            答错的单词已自动进入错词本，不认识的词会在几分钟后再次出现。
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            <button
              className="btn btn-primary"
              onClick={() => {
                setPhase('setup')
                setPlanNonce((n) => n + 1)
              }}
            >
              再来一组
            </button>
            <button className="btn" onClick={() => nav('/vocab/mistakes')}>
              查看错词本
            </button>
            <button className="btn" onClick={() => nav('/vocab')}>
              返回词书管理
            </button>
          </div>
        </Card>
      </div>
    )
  }

  // ------------------------------------------------------------ 渲染：准备页
  const singleMode = mode !== 'random' && mode !== 'mistake'

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="背单词"
        desc="间隔重复记忆：不认识的词会更早回到复习队列，熟悉的词复习间隔会逐渐拉长。"
        right={
          <button className="btn" onClick={() => setPlanNonce((n) => n + 1)}>
            刷新计划
          </button>
        }
      />
      <VocabTabs />

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[14px] font-medium">
            今日计划
            {plan && <span className="ml-2 text-[12px] font-normal text-sub">{plan.date}</span>}
          </h3>
          {plan && (
            <span className="text-[12px] text-sub">
              每日新学 {plan.daily_new} · 每日复习 {plan.daily_review}
            </span>
          )}
        </div>
        {planLoading || !plan ? (
          <Loader />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              <div className="rounded-lg border border-line p-3">
                <p className="text-[12px] text-sub">今日新学</p>
                <p className="mt-1 text-[20px] font-medium leading-none">
                  {plan.today_new}
                  <span className="text-[12px] font-normal text-sub"> / {plan.daily_new}</span>
                </p>
                <Progress className="mt-2" value={plan.daily_new ? plan.today_new / plan.daily_new : 1} />
              </div>
              <div className="rounded-lg border border-line p-3">
                <p className="text-[12px] text-sub">今日复习</p>
                <p className="mt-1 text-[20px] font-medium leading-none">
                  {plan.today_review}
                  <span className="text-[12px] font-normal text-sub"> / {plan.daily_review}</span>
                </p>
                <Progress
                  className="mt-2"
                  value={plan.daily_review ? plan.today_review / plan.daily_review : 1}
                  tone="ok"
                />
              </div>
              <div className="rounded-lg border border-line p-3">
                <p className="text-[12px] text-sub">待复习 / 逾期</p>
                <p className="mt-1 text-[20px] font-medium leading-none text-warn">
                  {plan.counts.due}
                  <span className="text-[12px] font-normal text-sub"> / {plan.counts.overdue}</span>
                </p>
              </div>
              <div className="rounded-lg border border-line p-3">
                <p className="text-[12px] text-sub">错词本（待强化）</p>
                <p className="mt-1 text-[20px] font-medium leading-none text-danger">
                  {plan.counts.mistakes}
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
              <PlanWordList
                title="今日新学单词（待学）"
                words={plan.new_words}
                empty={plan.new_remaining === 0 ? '今日新学额度已用完' : '没有待学的新词'}
              />
              <PlanWordList
                title="今日待复习单词"
                words={plan.review_words}
                empty={plan.review_remaining === 0 ? '今日复习额度已用完' : '暂无到期的复习词'}
              />
              <PlanWordList title="逾期未复习" words={plan.overdue_words} empty="没有逾期单词" />
              <PlanWordList title="今日错词（待强化）" words={plan.mistake_words} empty="错词本为空" />
            </div>
          </>
        )}
      </Card>

      <Card className="space-y-3">
        <h3 className="text-[14px] font-medium">选择学习方式</h3>
        <div className="flex flex-wrap items-center gap-2">
          <select
            className="input w-auto"
            value={bookId}
            onChange={(e) => setBookId(e.target.value)}
          >
            <option value="">全部词书</option>
            {books.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}（{b.word_count} 词）
              </option>
            ))}
          </select>
          {singleMode ? (
            <select
              className="input w-auto"
              value={scope}
              onChange={(e) => setScope(e.target.value)}
            >
              {SCOPES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          ) : (
            <span className="chip">
              {mode === 'mistake' ? '错词本中待强化的单词' : '从词书中随机抽取'}
            </span>
          )}
          <select
            className="input w-auto"
            value={count}
            onChange={(e) => setCount(Number(e.target.value))}
          >
            {[10, 20, 30, 50].map((n) => (
              <option key={n} value={n}>
                每组 {n} 词
              </option>
            ))}
          </select>
          <label
            className="flex cursor-pointer items-center gap-1.5 text-[12px] text-sub"
            title="开启后本轮按随机顺序显示；每个单词仍只出现一次且全部覆盖，不影响进度记录"
          >
            <input
              type="checkbox"
              checked={shuffle}
              onChange={(e) => setShuffle(e.target.checked)}
            />
            打乱单词顺序
          </label>
        </div>

        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          {MODES.map((m) => (
            <button
              key={m.key}
              className={cx(
                'rounded-lg border px-3 py-2.5 text-left transition-colors',
                mode === m.key
                  ? 'border-brand bg-brandsoft'
                  : 'border-line hover:bg-raise',
              )}
              onClick={() => setMode(m.key)}
            >
              <p className={cx('text-[13px] font-medium', mode === m.key && 'text-brand')}>
                {m.label}
              </p>
              <p className="mt-0.5 text-[11px] text-sub">{m.desc}</p>
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-[12px] text-sub">
            学习过程中会自动记录答题结果与用时；答错自动进入错词本，不认识的词缩短复习间隔。
            {shuffle && ' 已开启打乱顺序：本轮每个单词只出现一次且全部覆盖，进度不受显示顺序影响。'}
          </p>
          <button className="btn btn-primary" disabled={starting} onClick={start}>
            <Icon d={ICONS.play} /> {starting ? '准备中…' : '开始学习'}
          </button>
        </div>
      </Card>
    </div>
  )
}
