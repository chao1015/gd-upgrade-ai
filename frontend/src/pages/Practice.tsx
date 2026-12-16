import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import type { AiPanelContext } from '../api/ai'
import { api, qs } from '../api/client'
import type { AnswerResult, Node, QuestionPublic, Session, Subject } from '../api/types'
import AiPanel from '../components/AiPanel'
import Markdown from '../components/Markdown'
import {
  Card,
  cx,
  Empty,
  ErrorBar,
  Icon,
  ICONS,
  Loader,
  Progress,
  SectionTitle,
  subjectColor,
} from '../components/ui'

const TYPE_LABEL: Record<string, string> = {
  single: '单选',
  multiple: '多选',
  judge: '判断',
  fill: '填空',
  code: '编程',
  subjective: '主观',
}

type Phase = 'setup' | 'running' | 'result'

interface Answered {
  itemId: number
  question: QuestionPublic
  answer: string
  isCorrect: boolean | null
  correctAnswer: string
  analysis?: string | null
  mistakeId?: number | null
}

export default function Practice() {
  const [phase, setPhase] = useState<Phase>('setup')
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [nodes, setNodes] = useState<Node[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const [subjectId, setSubjectId] = useState<number | null>(null)
  const [nodeIds, setNodeIds] = useState<number[]>([])
  const [types, setTypes] = useState<string[]>([])
  const [difficulty, setDifficulty] = useState<number[]>([])
  const [count, setCount] = useState(10)
  const [limitMin, setLimitMin] = useState<number | ''>('')
  const [onlyMistakes, setOnlyMistakes] = useState(false)
  const [showNodePicker, setShowNodePicker] = useState(false)

  const [session, setSession] = useState<Session | null>(null)
  const [idx, setIdx] = useState(0)
  const [answer, setAnswer] = useState('')
  const [feedback, setFeedback] = useState<AnswerResult | null>(null)
  const [answered, setAnswered] = useState<Answered[]>([])
  const [codeOutput, setCodeOutput] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiCtx, setAiCtx] = useState<AiPanelContext | null>(null)
  const [leftSec, setLeftSec] = useState<number | null>(null)
  const questionStart = useRef<number>(Date.now())
  const timerRef = useRef<number | null>(null)
  const [params] = useSearchParams()
  const nav = useNavigate()

  useEffect(() => {
    const sid = params.get('session')
    if (!sid) return
    api
      .get<Session>(`/practice/sessions/${sid}`)
      .then((s) => {
        if (s.status === 'finished') {
          setPhase('setup')
          setError('这次练习已经结束了，重新组一套吧')
          return
        }
        setSession(s)
        const firstUnanswered = s.items.findIndex((i) => i.is_correct === null && !i.user_answer)
        setIdx(firstUnanswered >= 0 ? firstUnanswered : 0)
        setAnswer('')
        setFeedback(null)
        setAnswered([])
        setLeftSec(null)
        questionStart.current = Date.now()
        setPhase('running')
      })
      .catch((e: Error) => setError(e.message))
  }, [params])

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
    setNodeIds([])
  }, [subjectId])

  useEffect(() => {
    if (phase !== 'running' || leftSec === null) return
    if (leftSec <= 0) {
      void finish()
      return
    }
    const t = window.setTimeout(() => setLeftSec((s) => (s === null ? null : s - 1)), 1000)
    return () => window.clearTimeout(t)
  }, [phase, leftSec])

  const leafNodes = useMemo(
    () => nodes.filter((n) => n.level === 3 || n.level === 2),
    [nodes],
  )

  const start = async () => {
    if (!subjectId) return
    setBusy(true)
    setError('')
    try {
      const s = await api.post<Session>('/practice/sessions', {
        mode: 'practice',
        subject_id: subjectId,
        node_ids: nodeIds,
        types,
        difficulty,
        count,
        limit_min: limitMin === '' ? null : Number(limitMin),
        only_mistakes: onlyMistakes,
        order: 'random',
      })
      setSession(s)
      setIdx(0)
      setAnswer('')
      setFeedback(null)
      setAnswered([])
      setCodeOutput(null)
      setLeftSec(limitMin === '' ? null : Number(limitMin) * 60)
      questionStart.current = Date.now()
      setPhase('running')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const current = session?.items[idx]
  const currentType = current?.question.type

  const submit = async () => {
    if (!current || busy) return
    if (currentType !== 'subjective' && !answer.trim()) {
      setError('先作答再提交')
      return
    }
    setBusy(true)
    setError('')
    try {
      const res = await api.post<AnswerResult>(
        `/practice/sessions/${session!.id}/answer`,
        {
          item_id: current.id,
          answer,
          time_spent_ms: Date.now() - questionStart.current,
        },
      )
      setFeedback(res)
      setAnswered((prev) => [
        ...prev,
        {
          itemId: current.id,
          question: current.question,
          answer,
          isCorrect: res.is_correct,
          correctAnswer: res.correct_answer,
          analysis: res.analysis,
          mistakeId: res.mistake_id ?? null,
        },
      ])
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const selfRate = async (rating: number) => {
    if (!current) return
    try {
      const res = await api.post<AnswerResult>(
        `/practice/sessions/${session!.id}/self-rating`,
        { item_id: current.id, rating },
      )
      setFeedback(res)
      setAnswered((prev) =>
        prev.map((a) =>
          a.itemId === current.id
            ? { ...a, isCorrect: res.is_correct, mistakeId: res.mistake_id ?? a.mistakeId ?? null }
            : a,
        ),
      )
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const finish = async () => {
    if (!session) return
    if (timerRef.current) window.clearInterval(timerRef.current)
    try {
      await api.post(`/practice/sessions/${session.id}/finish`)
    } catch {
      /* 已经结束过就算了 */
    }
    setPhase('result')
  }

  const next = () => {
    if (!session) return
    if (idx + 1 >= session.items.length) {
      void finish()
      return
    }
    setIdx(idx + 1)
    setAnswer('')
    setFeedback(null)
    setCodeOutput(null)
    setError('')
    questionStart.current = Date.now()
  }

  const runCode = async () => {
    if (!current) return
    setBusy(true)
    setError('')
    try {
      const res = await api.post(`/practice/code/run`, {
        question_id: current.question.id,
        code: answer,
      })
      setCodeOutput(res)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const resetAll = () => {
    setPhase('setup')
    setSession(null)
    setAnswered([])
    setFeedback(null)
    if (params.get('session')) nav('/practice', { replace: true })
  }

  if (loading) return <Loader />

  if (phase === 'setup') {
    return (
      <div className="space-y-4">
        <ErrorBar message={error} />
        <SectionTitle
          title="刷题"
          desc="按科目 / 知识点 / 题型组卷。答错自动进错题本，并立刻排进今天的复习队列。"
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card className="space-y-4 lg:col-span-2">
            <div>
              <label className="label">科目</label>
              <div className="flex flex-wrap gap-1.5">
                {subjects.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => setSubjectId(s.id)}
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
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between">
                <label className="label mb-0">
                  知识点范围{nodeIds.length > 0 && `（已选 ${nodeIds.length} 个）`}
                </label>
                <button
                  className="text-[12px] text-brand"
                  onClick={() => setShowNodePicker(!showNodePicker)}
                >
                  {showNodePicker ? '收起' : '选择'}
                </button>
              </div>
              {showNodePicker && (
                <div className="max-h-[180px] overflow-y-auto rounded-lg border border-line p-2">
                  {leafNodes.length === 0 && (
                    <p className="text-[12px] text-sub">该科目还没有章节/知识点</p>
                  )}
                  {leafNodes.map((n) => (
                    <label
                      key={n.id}
                      className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 hover:bg-raise"
                      style={{ paddingLeft: 4 + (n.level - 1) * 12 }}
                    >
                      <input
                        type="checkbox"
                        checked={nodeIds.includes(n.id)}
                        onChange={(e) =>
                          setNodeIds(
                            e.target.checked ? [...nodeIds, n.id] : nodeIds.filter((x) => x !== n.id),
                          )
                        }
                      />
                      <span className="text-[12px]">{n.title}</span>
                      <span className="ml-auto text-[10px] text-sub">{n.question_count} 题</span>
                    </label>
                  ))}
                </div>
              )}
              {!showNodePicker && (
                <p className="text-[11px] text-sub">
                  {nodeIds.length ? '仅练选中的知识点' : '不选则整个科目随机出题'}
                </p>
              )}
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="label">题型</label>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(TYPE_LABEL).map(([v, label]) => (
                    <button
                      key={v}
                      onClick={() =>
                        setTypes(types.includes(v) ? types.filter((t) => t !== v) : [...types, v])
                      }
                      className={cx(
                        'rounded-md border px-2 py-0.5 text-[12px]',
                        types.includes(v)
                          ? 'border-brand bg-brandsoft text-brand'
                          : 'border-line text-sub',
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label className="label">难度</label>
                <div className="flex gap-1.5">
                  {[1, 2, 3, 4, 5].map((d) => (
                    <button
                      key={d}
                      onClick={() =>
                        setDifficulty(
                          difficulty.includes(d) ? difficulty.filter((x) => x !== d) : [...difficulty, d],
                        )
                      }
                      className={cx(
                        'h-7 w-7 rounded-md border text-[12px]',
                        difficulty.includes(d)
                          ? 'border-brand bg-brandsoft text-brand'
                          : 'border-line text-sub',
                      )}
                    >
                      {d}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="label">题量</label>
                <input
                  type="number"
                  min={1}
                  max={200}
                  className="input"
                  value={count}
                  onChange={(e) => setCount(Number(e.target.value))}
                />
              </div>
              <div>
                <label className="label">限时（分钟，可空）</label>
                <input
                  type="number"
                  min={1}
                  className="input"
                  placeholder="不限"
                  value={limitMin}
                  onChange={(e) => setLimitMin(e.target.value === '' ? '' : Number(e.target.value))}
                />
              </div>
              <div>
                <label className="label">只刷错题</label>
                <button
                  className={cx(
                    'btn w-full',
                    onlyMistakes && 'border-brand bg-brandsoft text-brand',
                  )}
                  onClick={() => setOnlyMistakes(!onlyMistakes)}
                >
                  {onlyMistakes ? '已开启' : '关闭'}
                </button>
              </div>
            </div>

            <button className="btn btn-primary w-full" onClick={start} disabled={busy || !subjectId}>
              开始练习
            </button>
          </Card>

          <Card>
            <SectionTitle title="说明" />
            <ul className="space-y-2 text-[12px] text-sub">
              <li>· 单选题、判断题、填空题提交后立刻判分并给解析</li>
              <li>· 多选题规则在设置里改（默认全对才得分）</li>
              <li>· 编程题会调用本机 gcc 真实编译运行，按测试用例判分</li>
              <li>· 主观题不机器判分，提交后自评「不会 / 半会 / 会」</li>
              <li>· 中途退出不会丢已答记录，但时长要正常结束才计入</li>
            </ul>
          </Card>
        </div>
      </div>
    )
  }

  if (phase === 'running' && session && current) {
    const q = current.question
    const optionList = Array.isArray(q.options) ? q.options : []
    const mm = leftSec !== null ? Math.floor(leftSec / 60) : 0
    const ss = leftSec !== null ? leftSec % 60 : 0

    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-[12px] text-sub">
            <span className="font-medium text-ink">
              {idx + 1}
              <span className="text-sub">/{session.items.length}</span>
            </span>
            <span className="chip">{TYPE_LABEL[q.type]}</span>
            <span className="chip">难度 {q.difficulty}</span>
            {q.source && <span className="hidden md:inline">来源：{q.source}</span>}
          </div>
          <div className="ml-auto flex items-center gap-3">
            {leftSec !== null && (
              <span
                className={cx(
                  'flex items-center gap-1 text-[12px]',
                  leftSec < 60 ? 'text-danger' : 'text-sub',
                )}
              >
                <Icon d={ICONS.clock} className="h-3.5 w-3.5" />
                {mm}:{String(ss).padStart(2, '0')}
              </span>
            )}
            <button className="btn" onClick={() => void finish()}>
              结束练习
            </button>
          </div>
        </div>
        <Progress value={(idx + (feedback ? 1 : 0)) / session.items.length} />

        <Card className="space-y-4">
          <Markdown className="text-[15px] leading-relaxed">{q.stem}</Markdown>

          {['single', 'multiple', 'judge'].includes(q.type) && (
            <div className="space-y-2">
              {optionList.map((o) => {
                const chosen =
                  q.type === 'multiple' ? answer.split('').includes(o.key) : answer === o.key
                const isRight = feedback && feedback.correct_answer.toUpperCase().includes(o.key)
                return (
                  <button
                    key={o.key}
                    disabled={!!feedback}
                    onClick={() => {
                      if (q.type === 'multiple') {
                        const set = new Set(answer.split('').filter(Boolean))
                        if (set.has(o.key)) set.delete(o.key)
                        else set.add(o.key)
                        setAnswer([...set].sort().join(''))
                      } else {
                        setAnswer(o.key)
                      }
                    }}
                    className={cx(
                      'flex w-full items-start gap-3 rounded-lg border px-3 py-2.5 text-left text-[13px] transition-colors',
                      !feedback && chosen && 'border-brand bg-brandsoft',
                      !feedback && !chosen && 'border-line hover:bg-raise',
                      feedback && isRight && 'border-ok bg-ok/10',
                      feedback && !isRight && chosen && 'border-danger bg-danger/10',
                      feedback && !isRight && !chosen && 'border-line opacity-70',
                    )}
                  >
                    <span
                      className={cx(
                        'mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded text-[11px]',
                        chosen || (feedback && isRight)
                          ? 'bg-brand text-white'
                          : 'bg-raise text-sub',
                      )}
                    >
                      {o.key}
                    </span>
                    <span className="flex-1 leading-relaxed">{o.text}</span>
                  </button>
                )
              })}
            </div>
          )}

          {q.type === 'fill' && (
            <input
              className="input"
              placeholder="输入答案"
              value={answer}
              disabled={!!feedback}
              onChange={(e) => setAnswer(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && !feedback && submit()}
            />
          )}

          {q.type === 'code' && (
            <div className="space-y-2">
              <textarea
                className="input min-h-[220px] font-mono text-[12.5px] leading-relaxed"
                placeholder={'#include <stdio.h>\n\nint main(void) {\n    // 你的代码\n    return 0;\n}'}
                value={answer}
                disabled={!!feedback}
                onChange={(e) => setAnswer(e.target.value)}
              />
              <div className="flex gap-2">
                <button className="btn" onClick={runCode} disabled={busy || !!feedback}>
                  <Icon d={ICONS.play} className="h-3.5 w-3.5" /> 运行测试用例
                </button>
                <span className="text-[11px] text-sub">按 stdin 输入、比对 stdout</span>
              </div>
              {codeOutput !== null && (
                <pre className="max-h-[220px] overflow-auto rounded-lg bg-raise p-3 text-[11.5px] leading-relaxed">
                  {JSON.stringify(codeOutput, null, 2)}
                </pre>
              )}
            </div>
          )}

          {q.type === 'subjective' && (
            <textarea
              className="input min-h-[140px]"
              placeholder="写下你的答案，提交后对照参考答案自评"
              value={answer}
              disabled={!!feedback}
              onChange={(e) => setAnswer(e.target.value)}
            />
          )}

          {feedback && (
            <div className="space-y-2 border-t border-line pt-3">
              {feedback.is_correct === null ? (
                <p className="text-[13px] text-sub">主观题已提交，请对照参考答案自评：</p>
              ) : (
                <p
                  className={cx(
                    'text-[13px] font-medium',
                    feedback.is_correct ? 'text-ok' : 'text-danger',
                  )}
                >
                  {feedback.is_correct ? '答对了' : '答错了'}
                  {feedback.is_correct && feedback.mastery_delta > 0 && (
                    <span className="ml-2 text-[11px] font-normal text-sub">
                      掌握度 +{feedback.mastery_delta.toFixed(1)}
                    </span>
                  )}
                  {!feedback.is_correct && feedback.mistake_created && (
                    <span className="ml-2 text-[11px] font-normal text-sub">已收录进错题本</span>
                  )}
                </p>
              )}
              {feedback.correct_answer && (
                <p className="text-[12px] text-sub">
                  正确答案：<span className="text-ink">{feedback.correct_answer}</span>
                </p>
              )}
              {feedback.analysis && (
                <div className="rounded-lg bg-raise p-3">
                  <p className="mb-1 text-[11px] text-sub">解析</p>
                  <Markdown>{feedback.analysis}</Markdown>
                </div>
              )}
              {feedback.is_correct !== null && (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {feedback.is_correct === false && feedback.mistake_id ? (
                    <button
                      className="btn"
                      onClick={() => {
                        setAiCtx({
                          mode: 'mistake',
                          mistakeId: feedback.mistake_id as number,
                          hint: q.stem.slice(0, 90),
                        })
                        setAiOpen(true)
                      }}
                      title="AI 结合你的错答分析错因、薄弱知识点并给复习建议"
                    >
                      <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" /> AI 错因分析
                    </button>
                  ) : null}
                  <button
                    className="btn"
                    onClick={() => {
                      setAiCtx({
                        mode: 'solve',
                        questionId: q.id,
                        userAnswer: answer,
                        hint: q.stem.slice(0, 90),
                      })
                      setAiOpen(true)
                    }}
                    title="AI 按科目模板逐步讲解这道题，可继续追问"
                  >
                    <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" /> AI 帮我分析
                  </button>
                  <span className="text-[11px] text-sub">AI 会结合题目、你的作答与解析逐步讲解</span>
                </div>
              )}
              {feedback.is_correct === null && (
                <div className="flex gap-2">
                  {[
                    { r: 0, label: '不会' },
                    { r: 1, label: '半会' },
                    { r: 2, label: '会了' },
                  ].map((b) => (
                    <button key={b.r} className="btn" onClick={() => selfRate(b.r)}>
                      {b.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          <ErrorBar message={error} />

          <div className="flex justify-end gap-2">
            {!feedback ? (
              <button className="btn btn-primary" onClick={submit} disabled={busy}>
                提交
              </button>
            ) : (
              <button className="btn btn-primary" onClick={next}>
                {idx + 1 >= session.items.length ? '完成并查看结果' : '下一题'}
                <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </Card>
        <AiPanel open={aiOpen} context={aiCtx} onClose={() => setAiOpen(false)} />
      </div>
    )
  }

  if (phase === 'result') {
    const total = answered.length
    const correct = answered.filter((a) => a.isCorrect === true).length
    const wrong = answered.filter((a) => a.isCorrect === false)
    const accuracy = total ? correct / total : 0
    return (
      <div className="space-y-4">
        <SectionTitle
          title="练习结果"
          right={
            <button className="btn" onClick={resetAll}>
              再练一轮
            </button>
          }
        />
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Card>
            <p className="text-[12px] text-sub">已答</p>
            <p className="mt-1 text-[22px] font-medium">{total} 题</p>
          </Card>
          <Card>
            <p className="text-[12px] text-sub">正确</p>
            <p className="mt-1 text-[22px] font-medium text-ok">{correct} 题</p>
          </Card>
          <Card>
            <p className="text-[12px] text-sub">正确率</p>
            <p className="mt-1 text-[22px] font-medium">{(accuracy * 100).toFixed(0)}%</p>
          </Card>
          <Card>
            <p className="text-[12px] text-sub">答错</p>
            <p className="mt-1 text-[22px] font-medium text-danger">{wrong.length} 题</p>
          </Card>
        </div>

        {wrong.length === 0 ? (
          <Empty text="这一轮没有错题。可以去错题本重做旧的，或者加大题量。" />
        ) : (
          <Card className="space-y-3">
            <SectionTitle title="错题回顾" desc="错题已进错题本，并排进了今天的复习队列" />
            {wrong.map((a, i) => (
              <div key={a.itemId} className="border-b border-line pb-3 last:border-0">
                <p className="text-[12px] text-sub">
                  第 {i + 1} 道 · 你的答案：{a.answer || '空'} · 正确答案：{a.correctAnswer}
                </p>
                <Markdown className="mt-1">{a.question.stem}</Markdown>
                <button
                  className="btn mt-1.5 py-1 text-[12px]"
                  onClick={() => {
                    setAiCtx(
                      a.mistakeId
                        ? { mode: 'mistake', mistakeId: a.mistakeId, hint: a.question.stem.slice(0, 90) }
                        : {
                            mode: 'solve',
                            questionId: a.question.id,
                            userAnswer: a.answer,
                            hint: a.question.stem.slice(0, 90),
                          },
                    )
                    setAiOpen(true)
                  }}
                >
                  <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" /> {a.mistakeId ? 'AI 错因分析' : 'AI 帮我分析'}
                </button>
                {a.analysis && (
                  <div className="mt-2 rounded-lg bg-raise p-2.5">
                    <Markdown className="text-[12.5px]">{a.analysis}</Markdown>
                  </div>
                )}
              </div>
            ))}
          </Card>
        )}
        <AiPanel open={aiOpen} context={aiCtx} onClose={() => setAiOpen(false)} />
      </div>
    )
  }

  return <Loader />
}
