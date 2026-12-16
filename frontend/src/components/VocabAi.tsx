import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { VocabAiNote } from '../api/types'
import Markdown from './Markdown'
import { cx, ErrorBar, Modal } from './ui'

export const AI_KIND_OPTIONS = [
  { key: 'roots', label: '词根词缀' },
  { key: 'mnemonic', label: '记忆技巧' },
  { key: 'synonyms', label: '近义词辨析' },
  { key: 'confused', label: '易混词辨析' },
  { key: 'examples', label: '造句示例' },
  { key: 'quiz', label: '生成练习' },
  { key: 'reinforce', label: '遗忘强化' },
]

export function kindLabel(kind: string): string {
  return AI_KIND_OPTIONS.find((k) => k.key === kind)?.label || kind
}

export default function VocabAi({
  wordId,
  word,
  open,
  onClose,
}: {
  wordId: number
  word: string
  open: boolean
  onClose: () => void
}) {
  const [notes, setNotes] = useState<VocabAiNote[]>([])
  const [kind, setKind] = useState('mnemonic')
  const [instruction, setInstruction] = useState('')
  const [loading, setLoading] = useState(false)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState('')
  const [editingId, setEditingId] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  const [manualKind, setManualKind] = useState('mnemonic')
  const [manualText, setManualText] = useState('')
  const [savingManual, setSavingManual] = useState(false)

  const loadNotes = () => {
    setLoading(true)
    api
      .get<VocabAiNote[]>(`/vocab/words/${wordId}/ai-notes`)
      .then(setNotes)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    if (!open) return
    setError('')
    setEditingId(null)
    setManualText('')
    setInstruction('')
    loadNotes()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, wordId])

  const generate = async () => {
    setGenerating(true)
    setError('')
    try {
      await api.post<VocabAiNote>(`/vocab/words/${wordId}/ai/${kind}`, {
        instruction: instruction.trim() || null,
      })
      loadNotes()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setGenerating(false)
    }
  }

  const saveNote = async (id: number) => {
    setError('')
    try {
      await api.put<VocabAiNote>(`/vocab/ai-notes/${id}`, { content_md: draft })
      setEditingId(null)
      loadNotes()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const removeNote = async (id: number) => {
    if (!window.confirm('删除这条笔记？')) return
    try {
      await api.del(`/vocab/ai-notes/${id}`)
      loadNotes()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const createManual = async () => {
    if (!manualText.trim()) {
      setError('先写点内容再保存')
      return
    }
    setSavingManual(true)
    setError('')
    try {
      await api.post<VocabAiNote>(`/vocab/words/${wordId}/ai-notes`, {
        kind: manualKind,
        content_md: manualText,
      })
      setManualText('')
      loadNotes()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSavingManual(false)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={`AI 单词助手 · ${word}`} width={720}>
      <ErrorBar message={error} />
      <div className="space-y-4">
        <div className="rounded-lg border border-line bg-raise/50 p-3">
          <p className="mb-2 text-[12px] text-sub">
            使用系统现有 AI 模型接口；生成内容会保存下来，可随时修改后再保存。
          </p>
          <div className="flex flex-wrap gap-1.5">
            {AI_KIND_OPTIONS.map((k) => (
              <button
                key={k.key}
                className={cx(
                  'rounded-md border px-2 py-1 text-[12px] transition-colors',
                  kind === k.key
                    ? 'border-brand bg-brandsoft text-brand'
                    : 'border-line bg-surface text-sub hover:bg-raise',
                )}
                onClick={() => setKind(k.key)}
              >
                {k.label}
              </button>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              className="input min-w-[160px] flex-1"
              placeholder="补充要求（可选，如：多用表格 / 结合专升本常考义项）"
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
            />
            <button className="btn btn-primary" disabled={generating} onClick={generate}>
              {generating ? '生成中…' : '生成'}
            </button>
          </div>
        </div>

        {loading ? (
          <p className="py-4 text-center text-[12px] text-sub">加载笔记中…</p>
        ) : notes.length === 0 ? (
          <p className="py-2 text-center text-[12px] text-sub">
            还没有保存的笔记。可以让 AI 生成，也可以在下面自己写一条。
          </p>
        ) : (
          <div className="space-y-2.5">
            {notes.map((n) => (
              <div key={n.id} className="rounded-lg border border-line p-3">
                <div className="mb-1.5 flex flex-wrap items-center gap-2">
                  <span className="chip">{kindLabel(n.kind)}</span>
                  {n.is_edited && <span className="chip">已编辑</span>}
                  {n.model && <span className="text-[11px] text-sub">{n.model}</span>}
                  <div className="ml-auto flex items-center gap-1">
                    {editingId === n.id ? (
                      <>
                        <button className="btn btn-primary px-2 py-1 text-[12px]" onClick={() => saveNote(n.id)}>
                          保存
                        </button>
                        <button
                          className="btn px-2 py-1 text-[12px]"
                          onClick={() => setEditingId(null)}
                        >
                          取消
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          className="btn px-2 py-1 text-[12px]"
                          onClick={() => {
                            setEditingId(n.id)
                            setDraft(n.content_md)
                          }}
                        >
                          编辑
                        </button>
                        <button
                          className="btn btn-ghost px-2 py-1 text-[12px] text-danger"
                          onClick={() => removeNote(n.id)}
                        >
                          删除
                        </button>
                      </>
                    )}
                  </div>
                </div>
                {editingId === n.id ? (
                  <textarea
                    className="input min-h-[140px] font-mono text-[12px] leading-relaxed"
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                  />
                ) : (
                  <Markdown className="text-[13px]">{n.content_md}</Markdown>
                )}
              </div>
            ))}
          </div>
        )}

        <div className="rounded-lg border border-dashed border-line p-3">
          <p className="mb-2 text-[12px] font-medium">手动笔记（自己整理并保存）</p>
          <div className="mb-2 flex flex-wrap gap-2">
            <select
              className="input w-auto"
              value={manualKind}
              onChange={(e) => setManualKind(e.target.value)}
            >
              {AI_KIND_OPTIONS.map((k) => (
                <option key={k.key} value={k.key}>
                  {k.label}
                </option>
              ))}
            </select>
          </div>
          <textarea
            className="input min-h-[90px]"
            placeholder="写下你的记忆方法、易混点、例句……支持 Markdown"
            value={manualText}
            onChange={(e) => setManualText(e.target.value)}
          />
          <div className="mt-2 flex justify-end">
            <button className="btn" disabled={savingManual} onClick={createManual}>
              {savingManual ? '保存中…' : '保存笔记'}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}
