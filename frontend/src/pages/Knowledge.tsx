import { useEffect, useMemo, useState } from 'react'
import { api, qs } from '../api/client'
import type { Node, Subject } from '../api/types'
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

const STATUS_OPTIONS = ['未学习', '学习中', '基本掌握', '熟练掌握', '需要复习']

function buildTree(nodes: Node[]): Node[] {
  const map = new Map<number, Node>()
  nodes.forEach((n) => map.set(n.id, { ...n, children: [] }))
  const roots: Node[] = []
  map.forEach((n) => {
    if (n.parent_id && map.has(n.parent_id)) map.get(n.parent_id)!.children!.push(n)
    else roots.push(n)
  })
  const sortRec = (arr: Node[]) => {
    arr.sort((a, b) => a.sort_order - b.sort_order || a.id - b.id)
    arr.forEach((x) => sortRec(x.children!))
  }
  sortRec(roots)
  return roots
}

export default function Knowledge() {
  const [subjects, setSubjects] = useState<Subject[]>([])
  const [subjectId, setSubjectId] = useState<number | null>(null)
  const [nodes, setNodes] = useState<Node[]>([])
  const [selected, setSelected] = useState<Node | null>(null)
  const [expanded, setExpanded] = useState<Set<number>>(new Set())
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [showAdd, setShowAdd] = useState(false)
  const [addTitle, setAddTitle] = useState('')
  const [addParent, setAddParent] = useState<number | null>(null)

  const [form, setForm] = useState({
    title: '',
    importance: 3,
    mastery: 0,
    status: '未学习',
    summary: '',
  })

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

  const loadNodes = () => {
    if (!subjectId) return
    api
      .get<Node[]>(`/knowledge${qs({ subject_id: subjectId })}`)
      .then((list) => {
        setNodes(list)
        setExpanded(new Set(list.filter((n) => n.level < 3).map((n) => n.id)))
      })
      .catch((e: Error) => setError(e.message))
  }

  useEffect(loadNodes, [subjectId])

  useEffect(() => {
    if (!selected) return
    setForm({
      title: selected.title,
      importance: selected.importance,
      mastery: selected.mastery,
      status: selected.status,
      summary: selected.summary || '',
    })
  }, [selected])

  const tree = useMemo(() => buildTree(nodes), [nodes])
  const subject = subjects.find((s) => s.id === subjectId)

  const openAdd = (parent: Node | null) => {
    if (parent && parent.level >= 3) return
    setAddParent(parent ? parent.id : null)
    setAddTitle('')
    setShowAdd(true)
  }

  const doAdd = async () => {
    if (!subjectId || !addTitle.trim()) return
    try {
      await api.post('/knowledge', {
        subject_id: subjectId,
        parent_id: addParent,
        title: addTitle.trim(),
      })
      setShowAdd(false)
      if (addParent) setExpanded((prev) => new Set(prev).add(addParent))
      loadNodes()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const save = async () => {
    if (!selected) return
    try {
      const updated = await api.patch<Node>(`/knowledge/${selected.id}`, form)
      setSelected(updated)
      loadNodes()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const remove = async () => {
    if (!selected) return
    if (!confirm(`删除「${selected.title}」及其下级节点？已关联的题目不会被删。`)) return
    try {
      await api.del(`/knowledge/${selected.id}`)
      setSelected(null)
      loadNodes()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const toggle = (id: number) => {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const renderNode = (node: Node, depth: number) => {
    const isOpen = expanded.has(node.id)
    const hasChildren = (node.children?.length || 0) > 0
    return (
      <div key={node.id}>
        <div
          className={cx(
            'group flex items-center gap-1 rounded-md py-1 pr-1.5 text-[13px] hover:bg-raise',
            selected?.id === node.id && 'bg-raise',
          )}
          style={{ paddingLeft: 6 + depth * 14 }}
        >
          <button
            className={cx('flex h-4 w-4 items-center justify-center', !hasChildren && 'opacity-0')}
            onClick={() => toggle(node.id)}
            aria-label="展开"
          >
            <Icon d={isOpen ? 'M6 9l6 6 6-6' : ICONS.arrowRight} className="h-3 w-3 text-sub" />
          </button>
          <button className="min-w-0 flex-1 truncate text-left" onClick={() => setSelected(node)}>
            {node.title}
          </button>
          {node.question_count > 0 && (
            <span className="shrink-0 text-[10px] text-sub">{node.question_count} 题</span>
          )}
          {node.level === 3 && (
            <span
              className={cx(
                'h-1.5 w-1.5 shrink-0 rounded-full',
                node.mastery >= 2.4 ? 'bg-ok' : node.mastery > 0 ? 'bg-warn' : 'bg-line',
              )}
              title={`掌握度 ${node.mastery.toFixed(1)}`}
            />
          )}
          {node.level < 3 && (
            <button
              className="invisible shrink-0 rounded p-0.5 text-sub group-hover:visible hover:bg-surface"
              onClick={() => openAdd(node)}
              title="添加下级"
            >
              <Icon d={ICONS.plus} className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
        {isOpen && node.children?.map((c) => renderNode(c, depth + 1))}
      </div>
    )
  }

  if (loading) return <Loader />

  return (
    <div className="space-y-4">
      <ErrorBar message={error} />
      <SectionTitle
        title="知识点"
        desc="三级结构：模块 → 章节 → 知识点。第三级才计入掌握率。"
        right={
          <button className="btn btn-primary" onClick={() => openAdd(null)}>
            <Icon d={ICONS.plus} className="h-3.5 w-3.5" /> 新增模块
          </button>
        }
      />

      <div className="flex flex-wrap gap-1.5">
        {subjects.map((s) => (
          <button
            key={s.id}
            onClick={() => {
              setSubjectId(s.id)
              setSelected(null)
            }}
            className={cx(
              'rounded-md border px-2.5 py-1 text-[12px] transition-colors',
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

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          {tree.length === 0 ? (
            <Empty
              text="这个科目还没有知识点。先建一级模块，再往下建章节和知识点。"
              action={
                <button className="btn btn-primary" onClick={() => openAdd(null)}>
                  新增一级模块
                </button>
              }
            />
          ) : (
            <div className="-mx-1">{tree.map((n) => renderNode(n, 0))}</div>
          )}
        </Card>

        <Card className="lg:col-span-2">
          {!selected ? (
            <div className="flex h-full min-h-[200px] items-center justify-center">
              <p className="text-[12px] text-sub">选择左侧节点查看与编辑</p>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="text-[11px] text-sub">
                    第 {selected.level} 级 ·{' '}
                    {selected.level === 1 ? '模块' : selected.level === 2 ? '章节' : '知识点'}
                  </p>
                  <h3 className="text-[15px] font-medium leading-snug">{selected.title}</h3>
                </div>
                <button className="btn btn-ghost text-danger" onClick={remove}>
                  <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                </button>
              </div>

              <div>
                <label className="label">标题</label>
                <input
                  className="input"
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label">重要程度</label>
                  <select
                    className="input"
                    value={form.importance}
                    onChange={(e) => setForm({ ...form, importance: Number(e.target.value) })}
                  >
                    {[1, 2, 3, 4, 5].map((v) => (
                      <option key={v} value={v}>
                        {v} 星
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="label">掌握状态</label>
                  <select
                    className="input"
                    value={form.status}
                    onChange={(e) => setForm({ ...form, status: e.target.value })}
                  >
                    {STATUS_OPTIONS.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {selected.level === 3 && (
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label className="label mb-0">掌握度</label>
                    <span className="text-[11px] text-sub">{form.mastery.toFixed(1)} / 4</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={4}
                    step={0.1}
                    value={form.mastery}
                    onChange={(e) => setForm({ ...form, mastery: Number(e.target.value) })}
                    className="w-full"
                  />
                  <Progress value={form.mastery / 4} className="mt-1" />
                </div>
              )}

              <div>
                <label className="label">笔记（Markdown，支持公式）</label>
                <textarea
                  className="input min-h-[110px] resize-y font-mono text-[12px]"
                  value={form.summary}
                  onChange={(e) => setForm({ ...form, summary: e.target.value })}
                  placeholder={'例如：\n- 关键结论\n- 易错点\n公式 $a^2+b^2=c^2$'}
                />
              </div>

              <div className="flex gap-2">
                <button className="btn btn-primary" onClick={save}>
                  保存
                </button>
                {selected.level < 3 && (
                  <button className="btn" onClick={() => openAdd(selected)}>
                    在此添加下级
                  </button>
                )}
              </div>

              <p className="text-[11px] text-sub">
                关联题目 {selected.question_count} 道 · 下级节点 {selected.child_count} 个
                {subject ? ` · ${subject.name}` : ''}
              </p>
            </div>
          )}
        </Card>
      </div>

      <Modal open={showAdd} onClose={() => setShowAdd(false)} title={addParent ? '新增下级节点' : '新增一级模块'} width={460}>
        <div className="space-y-3">
          <div>
            <label className="label">标题</label>
            <input
              className="input"
              autoFocus
              value={addTitle}
              onChange={(e) => setAddTitle(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && doAdd()}
              placeholder="例如：函数与极限 / 数据类型与运算符"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button className="btn" onClick={() => setShowAdd(false)}>
              取消
            </button>
            <button className="btn btn-primary" onClick={doAdd} disabled={!addTitle.trim()}>
              创建
            </button>
          </div>
        </div>
      </Modal>
    </div>
  )
}
