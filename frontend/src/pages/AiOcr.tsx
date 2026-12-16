import { useEffect, useRef, useState } from 'react'
import { aiApi, type AiPanelContext } from '../api/ai'
import { api } from '../api/client'
import type { AiOcrResponse, Subject } from '../api/types'
import AiPanel from '../components/AiPanel'
import { Card, cx, ErrorBar, Icon, ICONS, SectionTitle } from '../components/ui'

const TYPES = [
  { value: 'single', label: '单项选择题' },
  { value: 'multiple', label: '多项选择题' },
  { value: 'judge', label: '判断题' },
  { value: 'fill', label: '填空题' },
  { value: 'code', label: '编程 / 程序阅读题' },
  { value: 'subjective', label: '简答 / 主观题' },
]

const JUDGE_OPTIONS = [
  { key: 'T', text: '正确' },
  { key: 'F', text: '错误' },
]

const GUESS_MAP: Record<string, string> = {
  politics: 'politics',
  english: 'english',
  math: 'math',
  cs: 'cs',
}

const ENGINE_LABEL: Record<string, string> = {
  vision: '视觉模型识别',
  'local_ocr+model': '本地 OCR + 文本模型整理',
  local_ocr: '本地 OCR 提取文字',
}

const CONF_LABEL: Record<string, string> = {
  high: '识别把握较高',
  medium: '识别把握一般',
  low: '识别把握较低，请重点核对',
}

interface OptionRow {
  key: string
  text: string
}

function nextKey(rows: OptionRow[]): string {
  for (let i = 0; i < 26; i++) {
    const k = String.fromCharCode(65 + i)
    if (!rows.some((r) => r.key.toUpperCase() === k)) return k
  }
  return ''
}

export default function AiOcr() {
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<AiOcrResponse | null>(null)
  const [typeUnknown, setTypeUnknown] = useState(false)

  // 可编辑的题目草稿
  const [subjectId, setSubjectId] = useState<number | ''>('')
  const [qtype, setQtype] = useState('single')
  const [stem, setStem] = useState('')
  const [options, setOptions] = useState<OptionRow[]>([])
  const [answer, setAnswer] = useState('')
  const [analysis, setAnalysis] = useState('')
  const [originalRaw, setOriginalRaw] = useState('')

  const [aiOpen, setAiOpen] = useState(false)
  const [aiCtx, setAiCtx] = useState<AiPanelContext | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const reqSeq = useRef(0)

  useEffect(() => {
    api.get<Subject[]>('/subjects').then(setSubjects).catch(() => undefined)
  }, [])

  // 支持直接 Ctrl+V 粘贴剪贴板里的截图
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const items = e.clipboardData?.items
      if (!items) return
      for (const it of Array.from(items)) {
        if (it.type.startsWith('image/')) {
          const f = it.getAsFile()
          if (f) {
            e.preventDefault()
            pickFile(f)
            break
          }
        }
      }
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [])

  useEffect(() => {
    return () => {
      if (preview) URL.revokeObjectURL(preview)
    }
  }, [preview])

  const pickFile = (f: File) => {
    setError('')
    if (!f.type.startsWith('image/')) {
      setError('请选择图片文件（PNG / JPG / WEBP / BMP）')
      return
    }
    if (f.size > 8 * 1024 * 1024) {
      setError('图片超过 8 MB，请压缩或只截取题目区域后再上传')
      return
    }
    setResult(null)
    setFile(f)
    setPreview(URL.createObjectURL(f))
  }

  const resetAll = () => {
    setFile(null)
    setPreview('')
    setResult(null)
    setError('')
    setStem('')
    setOptions([])
    setAnswer('')
    setAnalysis('')
    setOriginalRaw('')
    setTypeUnknown(false)
    if (inputRef.current) inputRef.current.value = ''
  }

  const applyDraft = (res: AiOcrResponse) => {
    const d = res.draft
    setResult(res)
    setOriginalRaw(d.raw_text || '')
    setTypeUnknown(!d.type || d.type === 'unknown')
    const t = d.type && d.type !== 'unknown' ? d.type : 'single'
    setQtype(t)
    setStem(d.stem || '')
    const opts = (d.options || []).map((o, i) => ({
      key: (o.key || String.fromCharCode(65 + i)).toUpperCase(),
      text: o.text || '',
    }))
    if ((t === 'single' || t === 'multiple') && opts.length < 2) {
      setOptions(
        opts.length ? opts : [
          { key: 'A', text: '' },
          { key: 'B', text: '' },
          { key: 'C', text: '' },
          { key: 'D', text: '' },
        ],
      )
    } else {
      setOptions(opts)
    }
    setAnswer(d.answer || '')
    setAnalysis(d.analysis || '')
    const code = GUESS_MAP[d.subject_guess || '']
    const subj = code ? subjects.find((s) => s.code === code) : undefined
    setSubjectId(subj ? subj.id : '')
  }

  const recognize = async () => {
    if (!file || busy) return
    const seq = ++reqSeq.current
    setBusy(true)
    setError('')
    try {
      const res = await aiApi.ocr(file)
      if (seq !== reqSeq.current) return
      applyDraft(res)
    } catch (e) {
      if (seq !== reqSeq.current) return
      setError((e as Error).message)
    } finally {
      if (seq === reqSeq.current) setBusy(false)
    }
  }

  const changeType = (t: string) => {
    setQtype(t)
    if ((t === 'single' || t === 'multiple') && options.length < 2) {
      setOptions([
        { key: 'A', text: '' },
        { key: 'B', text: '' },
        { key: 'C', text: '' },
        { key: 'D', text: '' },
      ])
    }
  }

  const submitToAi = () => {
    setError('')
    const text = stem.trim()
    if (!text) {
      setError('题干为空：请先校对或填写题干，再交给 AI 分析')
      return
    }
    let finalOptions: OptionRow[] | null = null
    if (qtype === 'single' || qtype === 'multiple') {
      finalOptions = options
        .map((o, i) => ({ key: (o.key || String.fromCharCode(65 + i)).toUpperCase().trim(), text: o.text.trim() }))
        .filter((o) => o.text)
      if (finalOptions.length < 2) {
        setError('选择题至少需要 2 个有内容的选项，请补全选项后再分析')
        return
      }
      const keys = finalOptions.map((o) => o.key)
      if (new Set(keys).size !== keys.length || keys.some((k) => !k)) {
        setError('选项编号不能重复或为空（应为 A/B/C/D…）')
        return
      }
    } else if (qtype === 'judge') {
      finalOptions = JUDGE_OPTIONS
    }
    const draft = {
      type: qtype,
      stem: text,
      options: finalOptions,
      answer: answer.trim() || null,
      analysis: analysis.trim() || null,
      source: '图片识题',
      subject_id: subjectId === '' ? null : subjectId,
    }
    setAiCtx({
      mode: 'solve',
      question: draft,
      subjectId: subjectId === '' ? null : subjectId,
      hint: text.slice(0, 90),
    })
    setAiOpen(true)
  }

  return (
    <div className="space-y-4">
      <SectionTitle
        title="图片识题"
        desc="上传题目截图 → 识别成可编辑的题目 → 校对后交给 AI 分析。识别结果仅供参考，务必先核对再提问。"
      />
      <ErrorBar message={error} />

      <Card className="space-y-3">
        <div
          className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-line px-4 py-5 text-center"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const f = e.dataTransfer.files?.[0]
            if (f) pickFile(f)
          }}
        >
          <Icon d={ICONS.image} className="h-6 w-6 text-sub" />
          <p className="text-[13px]">把题目截图拖到这里，或直接 Ctrl+V 粘贴，或</p>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <button className="btn btn-primary" onClick={() => inputRef.current?.click()} disabled={busy}>
              <Icon d={ICONS.camera} className="h-3.5 w-3.5" /> 选择图片
            </button>
            {file && (
              <button className="btn" onClick={recognize} disabled={busy}>
                {busy ? '识别中…' : result ? '重新识别' : '开始识别'}
              </button>
            )}
            {file && (
              <button className="btn" onClick={resetAll} disabled={busy}>
                清空重来
              </button>
            )}
          </div>
          <p className="text-[11px] text-sub">支持 PNG / JPG / WEBP / BMP，单张不超过 8 MB</p>
          <input
            ref={inputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/bmp"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) pickFile(f)
            }}
          />
        </div>

        {preview && (
          <div className="flex justify-center rounded-lg bg-raise p-2">
            <img src={preview} alt="题目截图预览" className="max-h-[300px] max-w-full rounded object-contain" />
          </div>
        )}

        {busy && (
          <p className="text-center text-[12.5px] text-sub">
            <span className="mr-2 inline-block h-3 w-3 animate-spin rounded-full border-2 border-brand border-t-transparent align-[-2px]" />
            正在识别图片中的文字、选项与公式（视觉模型 / 本地 OCR），请稍候…
          </p>
        )}
      </Card>

      {result && (
        <Card className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-sub">
            <span className="chip">识别方式：{ENGINE_LABEL[result.engine] || result.engine}</span>
            {result.model && <span className="chip">模型：{result.model}</span>}
            <span className={cx('chip', result.draft.confidence === 'low' && 'text-warn')}>
              {CONF_LABEL[result.draft.confidence] || result.draft.confidence}
            </span>
            {!result.vision_available && (
              <span className="chip text-warn">未配置视觉模型，当前为 OCR 兜底识别</span>
            )}
          </div>

          {result.draft.caveats.length > 0 && (
            <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-[12px] leading-relaxed">
              <p className="mb-1 font-medium">识别时需要留意</p>
              <ul className="list-disc space-y-0.5 pl-4">
                {result.draft.caveats.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="space-y-2.5">
            <p className="text-[13px] font-medium">识别结果（可直接修改，确认后才会交给 AI）</p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <label className="label">所属科目</label>
                <select
                  className="input"
                  value={subjectId}
                  onChange={(e) => setSubjectId(e.target.value ? Number(e.target.value) : '')}
                >
                  <option value="">未指定（使用通用分析模板）</option>
                  {subjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label">题型 {typeUnknown && <span className="text-warn">（未自动判定，请手动选择）</span>}</label>
                <select className="input" value={qtype} onChange={(e) => changeType(e.target.value)}>
                  {TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="label">题干{originalRaw && <span className="ml-1 text-sub">（请重点核对公式、上下标与代码缩进）</span>}</label>
              <textarea
                className={cx('input min-h-[120px]', qtype === 'code' && 'font-mono text-[12.5px]')}
                value={stem}
                onChange={(e) => setStem(e.target.value)}
                placeholder="题目题干"
              />
            </div>

            {(qtype === 'single' || qtype === 'multiple') && (
              <div className="space-y-1.5">
                <label className="label">选项</label>
                {options.map((o, i) => (
                  <div key={i} className="flex items-start gap-1.5">
                    <input
                      className="input w-[52px] text-center"
                      value={o.key}
                      maxLength={6}
                      onChange={(e) => {
                        const next = [...options]
                        next[i] = { ...o, key: e.target.value.toUpperCase() }
                        setOptions(next)
                      }}
                    />
                    <input
                      className="input flex-1"
                      value={o.text}
                      placeholder={`选项 ${o.key} 内容`}
                      onChange={(e) => {
                        const next = [...options]
                        next[i] = { ...o, text: e.target.value }
                        setOptions(next)
                      }}
                    />
                    <button
                      className="btn btn-ghost px-1.5 py-1 text-danger"
                      title="删除该选项"
                      onClick={() => setOptions(options.filter((_, j) => j !== i))}
                    >
                      <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
                {options.length < 8 && (
                  <button
                    className="btn py-1 text-[12px]"
                    onClick={() => setOptions([...options, { key: nextKey(options), text: '' }])}
                  >
                    <Icon d={ICONS.plus} className="h-3.5 w-3.5" /> 添加选项
                  </button>
                )}
              </div>
            )}

            {qtype === 'judge' && (
              <p className="rounded-lg bg-raise px-3 py-2 text-[12px] text-sub">
                判断题固定选项：T 正确 / F 错误；参考答案请填 T 或 F。
              </p>
            )}

            <div>
              <label className="label">参考答案（可选，截图里有才填；选择题如 A 或 AB）</label>
              <input
                className="input"
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                placeholder={qtype === 'judge' ? 'T / F，可留空' : '可留空'}
              />
            </div>

            <details className="rounded-lg bg-raise px-3 py-2">
              <summary className="cursor-pointer text-[12px] text-sub">识别原文 / 解析（可选，点击展开）</summary>
              <div className="mt-2 space-y-2">
                {originalRaw && (
                  <div>
                    <p className="mb-1 text-[11px] text-sub">OCR / 模型识别原文</p>
                    <pre className="max-h-[160px] overflow-auto whitespace-pre-wrap rounded bg-surface p-2 text-[12px] leading-relaxed">
                      {originalRaw}
                    </pre>
                  </div>
                )}
                <div>
                  <label className="label">题目解析（可选）</label>
                  <textarea
                    className="input min-h-[80px]"
                    value={analysis}
                    onChange={(e) => setAnalysis(e.target.value)}
                    placeholder="可留空"
                  />
                </div>
              </div>
            </details>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button className="btn btn-primary" onClick={submitToAi} disabled={busy}>
              <Icon d={ICONS.sparkle} className="h-3.5 w-3.5" /> 确认无误，交给 AI 分析
            </button>
            <span className="text-[11.5px] text-sub">
              不会自动存进题库；分析结果可继续追问，历史会保留在 AI 对话里。
            </span>
          </div>
        </Card>
      )}

      <Card className="text-[12px] leading-relaxed text-sub">
        <p className="mb-1 text-[13px] font-medium text-ink">使用提示</p>
        <p>· 截图尽量只包含一道题，避免手写批注遮挡题干；模糊、反光或截断的图片请重新拍。</p>
        <p>· 识别后请核对：公式上下标、负号、选项字母、代码缩进——这些最容易识别错。</p>
        <p>· 识别结果不确定时，AI 会在回答中明确提示，不会硬猜答案。</p>
      </Card>

      <AiPanel open={aiOpen} context={aiCtx} onClose={() => setAiOpen(false)} />
    </div>
  )
}
