import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { aiApi, type AiPanelContext } from '../api/ai'
import type {
  AiLinkedNode,
  AiMessage,
  AiModelsResponse,
  AiStructured,
  AiThread,
} from '../api/types'
import Markdown from './Markdown'
import { cx, ErrorBar, Icon, ICONS } from './ui'

const QUICK_ASKS = [
  '为什么这一步要这样做？',
  '能不能用更简单的方法？',
  '这一步为什么这样计算？',
  '有没有类似的题目？',
]

const CONFIDENCE_LABEL: Record<string, string> = {
  high: '把握较高',
  medium: '把握一般',
  low: '把握较低',
}

function NodeChips({ nodes }: { nodes: AiLinkedNode[] }) {
  if (!nodes.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[11px] text-sub">关联知识点：</span>
      {nodes.map((n) => (
        <span key={n.id} className="chip text-[11px]">
          {n.path || n.title}
        </span>
      ))}
    </div>
  )
}

function StructuredSummary({ s }: { s: AiStructured }) {
  const isMistake = Array.isArray(s.error_categories) || Array.isArray(s.review_advice)
  const chips = isMistake
    ? [...(s.error_categories || []), ...(s.weak_points || [])]
    : [...(s.knowledge_points || [])]
  return (
    <div className="space-y-1.5">
      {chips.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-sub">{isMistake ? '错因 / 薄弱点：' : '考查知识点：'}</span>
          {chips.map((c, i) => (
            <span key={i} className="chip text-[11px]">
              {c}
            </span>
          ))}
        </div>
      )}
      {typeof s.difficulty === 'number' && (
        <p className="text-[11.5px] text-sub">
          难度判断：<span className="text-ink">{s.difficulty} / 5</span>
          {s.difficulty_reason ? ` · ${s.difficulty_reason}` : ''}
        </p>
      )}
      {isMistake && s.error_summary && (
        <p className="text-[12px] text-sub">
          一句话错因：<span className="text-ink">{s.error_summary}</span>
        </p>
      )}
      {Array.isArray(s.review_advice) && s.review_advice.length > 0 && (
        <p className="text-[11.5px] text-sub">
          复习建议：{s.review_advice.join('；')}
        </p>
      )}
      {Array.isArray(s.linked_nodes) && s.linked_nodes.length > 0 && <NodeChips nodes={s.linked_nodes} />}
    </div>
  )
}

export default function AiPanel({
  open,
  context,
  onClose,
  onDone,
}: {
  open: boolean
  context: AiPanelContext | null
  onClose: () => void
  onDone?: () => void
}) {
  const [modelsInfo, setModelsInfo] = useState<AiModelsResponse | null>(null)
  const [modelId, setModelId] = useState('')
  const [thread, setThread] = useState<AiThread | null>(null)
  const [history, setHistory] = useState<AiThread[]>([])
  const [loading, setLoading] = useState(false)
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState('')
  const [follow, setFollow] = useState('')
  const [elapsed, setElapsed] = useState(0)
  const startedRef = useRef('')
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const contextKey = useMemo(() => (context ? JSON.stringify(context) : ''), [context])

  // 加载模型清单（每次打开都刷新，额度/用量保持最新）
  useEffect(() => {
    if (!open) return
    aiApi
      .models()
      .then(setModelsInfo)
      .catch(() => undefined)
  }, [open])

  // 关闭时允许下次重新开始
  useEffect(() => {
    if (!open) {
      startedRef.current = ''
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  useEffect(() => {
    if (!loading && !asking) {
      setElapsed(0)
      return
    }
    const t = window.setInterval(() => setElapsed((s) => s + 1), 1000)
    return () => window.clearInterval(t)
  }, [loading, asking])

  useEffect(() => {
    if (!open || !context) return
    if (startedRef.current === contextKey) return
    startedRef.current = contextKey
    setThread(null)
    setHistory([])
    setError('')
    setFollow('')
    if (context.mode === 'thread') {
      void loadThread(context.threadId)
      return
    }
    if (context.mode === 'solve' && context.questionId) {
      aiApi
        .threads({ question_id: context.questionId, limit: 5 })
        .then((r) => setHistory(r.items))
        .catch(() => undefined)
    }
    if (context.mode === 'mistake') {
      aiApi
        .threads({ mistake_id: context.mistakeId, limit: 5 })
        .then((r) => setHistory(r.items))
        .catch(() => undefined)
    }
    void runAnalysis(context)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, contextKey])

  useEffect(() => {
    const el = bodyRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [thread?.messages.length, asking, loading])

  const loadThread = async (id: number) => {
    setLoading(true)
    setError('')
    try {
      const t = await aiApi.thread(id)
      setThread(t)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const runAnalysis = async (ctx: AiPanelContext) => {
    if (ctx.mode === 'thread') return
    setLoading(true)
    setError('')
    setThread(null)
    try {
      if (ctx.mode === 'mistake') {
        const res = await aiApi.mistakeAnalysis(ctx.mistakeId, modelId || null)
        setThread(res.thread)
        if (res.mistake?.node_linked_now) onDone?.()
      } else {
        const payload: Parameters<typeof aiApi.solve>[0] = {
          model: modelId || null,
          user_answer: ctx.userAnswer ? ctx.userAnswer.slice(0, 3800) : null,
        }
        if (ctx.questionId) {
          payload.question_id = ctx.questionId
        } else if (ctx.question) {
          payload.question = ctx.question
          payload.subject_id = ctx.question.subject_id ?? ctx.subjectId ?? null
        } else {
          throw new Error('缺少题目信息，无法分析')
        }
        const res = await aiApi.solve(payload)
        setThread(res.thread)
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const restart = () => {
    if (!context || context.mode === 'thread') return
    setFollow('')
    void runAnalysis(context)
  }

  const send = async () => {
    const text = follow.trim()
    if (!text || asking || !thread) return
    setAsking(true)
    setError('')
    try {
      const res = await aiApi.ask(thread.id, text, modelId || null)
      setThread((prev) =>
        prev && prev.id === res.thread_id
          ? { ...prev, messages: [...prev.messages, res.user_message, res.reply] }
          : prev,
      )
      setFollow('')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setAsking(false)
    }
  }

  if (!open || !context) return null

  const configured = modelsInfo ? modelsInfo.configured : true
  const usableModels = modelsInfo ? modelsInfo.models.filter((m) => m.configured) : []
  const visibleMessages = (thread?.messages || []).filter((m) => !m.hidden)
  const firstAssistant: AiMessage | undefined = visibleMessages.find((m) => m.role === 'assistant')
  const structured: AiStructured | null =
    (firstAssistant?.structured as AiStructured | undefined) ||
    (visibleMessages.find((m) => m.structured)?.structured as AiStructured | undefined) ||
    null
  const parseFailed = firstAssistant?.meta && (firstAssistant.meta as { parse_ok?: boolean }).parse_ok === false
  const caveats = structured?.caveats || []
  const ctxInfo = thread?.context_summary
  const kindLabel =
    thread?.kind === 'mistake' || context.mode === 'mistake'
      ? '错题智能分析'
      : context.mode === 'thread'
        ? '历史分析'
        : 'AI 帮我分析'
  const hintStem =
    ctxInfo?.stem ||
    (context.mode === 'solve'
      ? context.hint || context.question?.stem || ''
      : context.mode === 'mistake'
        ? context.hint || ''
        : '')

  const header = (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
      <div className="flex items-center gap-2">
        <span className="flex h-6 w-6 items-center justify-center rounded bg-brandsoft text-brand">
          <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" />
        </span>
        <div>
          <p className="text-[14px] font-medium leading-tight">{kindLabel}</p>
          <p className="text-[11px] text-sub">
            只基于题目信息与学科知识推理；条件不足会明确说明，不编造考纲范围
          </p>
        </div>
      </div>
      <div className="flex items-center gap-2">
        {usableModels.length > 0 && (
          <select
            className="input w-auto py-1 text-[12px]"
            title="本次调用的模型"
            value={modelId}
            onChange={(e) => setModelId(e.target.value)}
            disabled={loading || asking}
          >
            <option value="">默认模型</option>
            {usableModels.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
                {m.vision ? ' · 视觉' : ''}
              </option>
            ))}
          </select>
        )}
        <button className="btn-ghost rounded p-1 hover:bg-raise" onClick={onClose} aria-label="关闭">
          <Icon d={ICONS.x} />
        </button>
      </div>
    </div>
  )

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/35 p-2 md:p-6"
      onMouseDown={onClose}
    >
      <div
        className="flex w-full max-w-[900px] flex-col overflow-hidden rounded-xl2 border border-line bg-surface shadow-xl"
        style={{ maxHeight: '92vh' }}
        onMouseDown={(e) => e.stopPropagation()}
      >
        {header}

        <div ref={bodyRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3">
          {hintStem && (
            <div className="rounded-lg bg-raise px-3 py-2 text-[12px] leading-relaxed">
              <div className="mb-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-sub">
                {ctxInfo?.subject_name && <span>{ctxInfo.subject_name}</span>}
                {ctxInfo?.type && <span>· {ctxInfo.type}</span>}
                {ctxInfo?.user_answer && <span>· 你的作答：{ctxInfo.user_answer.slice(0, 60)}</span>}
              </div>
              <p className="line-clamp-2 text-sub">{hintStem}</p>
            </div>
          )}

          {!configured && modelsInfo && (
            <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2.5 text-[12.5px] leading-relaxed">
              还没有配置可用的 AI 模型。请在 <code className="font-mono">backend/.env</code> 中设置{' '}
              <code className="font-mono">AI_API_KEY</code>（单模型），或配置多模型{' '}
              <code className="font-mono">AI_MODELS</code> 后重启服务。
            </div>
          )}

          {thread && (context.mode === 'solve' || context.mode === 'mistake') && history.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-sub">
              <span>历史分析（{history.length}）：</span>
              <select
                className="input w-auto max-w-[320px] py-1 text-[12px]"
                value={thread.id}
                onChange={(e) => {
                  const id = Number(e.target.value)
                  if (id === thread.id) return
                  setFollow('')
                  setError('')
                  void loadThread(id)
                }}
                disabled={loading || asking}
              >
                {history.every((h) => h.id !== thread.id) && (
                  <option value={thread.id}>当前：{thread.title.slice(0, 28)}</option>
                )}
                {history.map((h) => (
                  <option key={h.id} value={h.id}>
                    {h.title.slice(0, 30)}（{(h.updated_at || '').slice(5, 16).replace('T', ' ')}）
                  </option>
                ))}
              </select>
            </div>
          )}

          {loading && (
            <div className="space-y-1.5 rounded-lg border border-line bg-raise px-3 py-4 text-center">
              <p className="text-[13px]">
                <span className="mr-2 inline-block h-3 w-3 animate-spin rounded-full border-2 border-brand border-t-transparent align-[-2px]" />
                AI 正在分析… {elapsed > 0 ? `${elapsed}s` : ''}
              </p>
              <p className="text-[11.5px] text-sub">
                正在按科目模板逐项分析（思路 / 步骤 / 易错点 / 举一反三），一般需要 10–40 秒
              </p>
            </div>
          )}

          <ErrorBar message={error} />
          {error && (context.mode === 'solve' || context.mode === 'mistake') && (
            <div>
              <button className="btn" onClick={restart} disabled={loading}>
                重新尝试
              </button>
            </div>
          )}

          {!loading && thread && (
            <>
              {structured && (
                <div className="space-y-2 rounded-lg border border-line px-3 py-2.5">
                  <StructuredSummary s={structured} />
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-sub">
                    <span className={cx('chip', structured.confidence === 'low' && 'text-warn')}>
                      {CONFIDENCE_LABEL[structured.confidence || 'medium'] || '把握一般'}
                    </span>
                    {structured.answer && (
                      <span>
                        结论：<span className="font-medium text-ink">{structured.answer}</span>
                      </span>
                    )}
                    {firstAssistant?.model && <span>模型：{firstAssistant.model}</span>}
                    {typeof firstAssistant?.tokens_in === 'number' && (
                      <span>
                        tokens {firstAssistant.tokens_in}+{firstAssistant.tokens_out}
                      </span>
                    )}
                  </div>
                  {(firstAssistant?.meta as { usage?: { fallback_used?: boolean; failed_attempts?: Array<{ model_id: string; error?: string }> }; fallback_used?: boolean } | undefined)
                    ?.usage?.fallback_used && (
                    <p className="text-[11px] text-warn">主模型调用失败，已自动切换到备用模型完成本次分析。</p>
                  )}
                </div>
              )}
              {parseFailed && (
                <p className="text-[11.5px] text-sub">
                  本次回答未附带结构化摘要，以下为 AI 原始 Markdown 输出。
                </p>
              )}
              {structured?.answer_consistent_with_bank === false && (
                <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-[12px] leading-relaxed">
                  ⚠ AI 的结论与题库参考答案不一致。请对照下方推导过程自行判断，不要直接背答案。
                </div>
              )}
              {caveats.length > 0 && (
                <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-[12px] leading-relaxed">
                  <p className="mb-1 font-medium">需要注意的地方</p>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {caveats.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="space-y-3">
                {visibleMessages.map((m, i) =>
                  m.role === 'user' ? (
                    <div key={m.id ?? `u${i}`} className="flex justify-end">
                      <div className="max-w-[85%] rounded-lg bg-brandsoft px-3 py-2 text-[13px] leading-relaxed">
                        {m.content_md}
                      </div>
                    </div>
                  ) : (
                    <div key={m.id ?? `a${i}`} className="rounded-lg border border-line px-3 py-2.5">
                      <div className="mb-1 flex items-center justify-between text-[11px] text-sub">
                        <span>{i === 0 ? 'AI 解析' : 'AI 追问回答'}</span>
                        {m.model && <span>{m.model}</span>}
                      </div>
                      <Markdown className="text-[13px] leading-relaxed">{m.content_md}</Markdown>
                    </div>
                  ),
                )}
                {asking && (
                  <div className="rounded-lg border border-line px-3 py-2.5 text-[12.5px] text-sub">
                    正在思考… {elapsed > 0 ? `${elapsed}s` : ''}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        {thread && (
          <div className="space-y-2 border-t border-line px-4 py-3">
            <div className="flex flex-wrap gap-1.5">
              {QUICK_ASKS.map((q) => (
                <button
                  key={q}
                  className="rounded-full border border-line px-2.5 py-1 text-[11.5px] text-sub transition-colors hover:bg-raise hover:text-ink"
                  onClick={() => setFollow(q)}
                  disabled={asking || loading}
                >
                  {q}
                </button>
              ))}
            </div>
            <div className="flex items-end gap-2">
              <textarea
                className="input min-h-[44px] flex-1 resize-y text-[13px]"
                rows={2}
                placeholder="继续追问，例如：为什么这一步要这样做？（Ctrl+Enter 发送）"
                value={follow}
                onChange={(e) => setFollow(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                    e.preventDefault()
                    void send()
                  }
                }}
                disabled={asking || loading}
              />
              <div className="flex flex-col gap-1.5">
                <button
                  className="btn btn-primary"
                  onClick={() => void send()}
                  disabled={asking || loading || !follow.trim()}
                >
                  <Icon d={ICONS.send} className="h-3.5 w-3.5" /> 追问
                </button>
                {(context.mode === 'solve' || context.mode === 'mistake') && (
                  <button className="btn py-1 text-[11.5px]" onClick={restart} disabled={asking || loading}>
                    重新分析
                  </button>
                )}
              </div>
            </div>
            <p className="text-[11px] text-sub">
              追问会带上当前题目和之前的对话，不会从头开始；AI 回答仅供学习参考，请以教材与官方要求为准。
            </p>
          </div>
        )}
      </div>
    </div>,
    document.body,
  )
}
