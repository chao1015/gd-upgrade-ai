import { useEffect, useMemo, useState } from 'react'
import { authApi } from '../api/auth'
import { api } from '../api/client'
import type { StudyMaterial } from '../api/types'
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

const PROVIDERS = ['夸克网盘', '百度网盘', '阿里云盘', '天翼云盘', '123云盘', '蓝奏云', '其他网盘']

const PROVIDER_TONE: Record<string, string> = {
  夸克网盘: 'border-brand/40 text-brand',
  百度网盘: 'border-brand/40 text-brand',
  阿里云盘: 'border-ok/40 text-ok',
  天翼云盘: 'border-warn/40 text-warn',
}

interface FormState {
  id?: number
  title: string
  url: string
  provider: string
  category: string
  description: string
  sort_order: number
  is_active: boolean
}

const blankForm = (): FormState => ({
  title: '',
  url: '',
  provider: '',
  category: '',
  description: '',
  sort_order: 0,
  is_active: true,
})

function hostOf(url: string) {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

export default function Materials() {
  const [items, setItems] = useState<StudyMaterial[]>([])
  const [isAdmin, setIsAdmin] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')
  const [keyword, setKeyword] = useState('')
  const [provider, setProvider] = useState('全部')
  const [form, setForm] = useState<FormState | null>(null)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')

  const load = (admin: boolean) => {
    api
      .get<StudyMaterial[]>(`/materials${admin ? '?include_inactive=true' : ''}`)
      .then(setItems)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    authApi
      .status()
      .then((s) => {
        const admin = s.user?.role === 'admin'
        setIsAdmin(admin)
        load(admin)
      })
      .catch((e: Error) => {
        setError(e.message)
        setLoading(false)
      })
  }, [])

  const providerTabs = useMemo(() => {
    const set = new Set(items.map((m) => m.provider).filter(Boolean))
    return ['全部', ...Array.from(set)]
  }, [items])

  const visible = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    return items.filter((m) => {
      if (provider !== '全部' && m.provider !== provider) return false
      if (!kw) return true
      return [m.title, m.provider, m.category || '', m.description || '']
        .join(' ')
        .toLowerCase()
        .includes(kw)
    })
  }, [items, keyword, provider])

  const openCreate = () => {
    setFormError('')
    setMsg('')
    setForm(blankForm())
  }

  const openEdit = (m: StudyMaterial) => {
    setFormError('')
    setMsg('')
    setForm({
      id: m.id,
      title: m.title,
      url: m.url,
      provider: '',
      category: m.category || '',
      description: m.description || '',
      sort_order: m.sort_order,
      is_active: m.is_active,
    })
  }

  const submit = async () => {
    if (!form) return
    const title = form.title.trim()
    const url = form.url.trim()
    if (!title) {
      setFormError('请填写资料名称')
      return
    }
    if (!/^https?:\/\//i.test(url)) {
      setFormError('链接必须以 http:// 或 https:// 开头')
      return
    }
    setSaving(true)
    setFormError('')
    try {
      const payload = {
        title,
        url,
        provider: form.provider || null,
        category: form.category.trim() || null,
        description: form.description.trim() || null,
        sort_order: Number(form.sort_order) || 0,
        is_active: form.is_active,
      }
      if (form.id) await api.patch<StudyMaterial>(`/materials/${form.id}`, payload)
      else await api.post<StudyMaterial>('/materials', payload)
      setMsg(form.id ? '已保存修改' : '已添加资料')
      setForm(null)
      load(isAdmin)
    } catch (e) {
      setFormError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const remove = async (m: StudyMaterial) => {
    if (!window.confirm(`确定删除「${m.title}」吗？删除后用户将无法看到该资料。`)) return
    setError('')
    try {
      await api.del(`/materials/${m.id}`)
      setMsg(`已删除「${m.title}」`)
      load(isAdmin)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const editing = form?.id ? items.find((m) => m.id === form.id) : undefined

  return (
    <div className="space-y-4">
      <SectionTitle
        title="网盘资料"
        desc="管理员整理的网盘资料，点击「打开资料」直接跳转到对应的夸克 / 百度等网盘"
        right={
          isAdmin ? (
            <button className="btn btn-primary" onClick={openCreate}>
              <Icon d={ICONS.plus} className="h-3.5 w-3.5" />
              添加资料
            </button>
          ) : undefined
        }
      />

      <ErrorBar message={error} />
      {msg && <p className="text-[12px] text-ok">{msg}</p>}

      {loading ? (
        <Loader />
      ) : items.length === 0 ? (
        <Empty
          text={
            isAdmin
              ? '还没有网盘资料，点右上角「添加资料」放入第一条网盘链接'
              : '管理员还没有上传网盘资料，稍后再来看看'
          }
          action={
            isAdmin ? (
              <button className="btn btn-primary" onClick={openCreate}>
                添加资料
              </button>
            ) : undefined
          }
        />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <input
              className="input max-w-[260px] flex-1"
              placeholder="搜索资料名称、分类或说明"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
            />
            <div className="flex flex-wrap gap-1.5">
              {providerTabs.map((p) => (
                <button
                  key={p}
                  className={cx(
                    'rounded-md border px-2 py-1 text-[11.5px] transition-colors',
                    provider === p
                      ? 'border-brand/50 bg-brand/10 text-brand'
                      : 'border-line text-sub hover:bg-raise',
                  )}
                  onClick={() => setProvider(p)}
                >
                  {p}
                </button>
              ))}
            </div>
          </div>

          {visible.length === 0 ? (
            <Empty text="没有找到匹配的资料" />
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {visible.map((m) => (
                <Card
                  key={m.id}
                  className={cx('flex flex-col gap-2.5', !m.is_active && 'opacity-70')}
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className={cx('chip', PROVIDER_TONE[m.provider])}>{m.provider}</span>
                    {m.category && <span className="chip">{m.category}</span>}
                    {!m.is_active && <span className="chip text-warn">已下架</span>}
                    <span className="flex-1" />
                    {isAdmin && (
                      <>
                        <button
                          className="btn-ghost rounded p-1 text-sub hover:bg-raise hover:text-ink"
                          title="编辑"
                          onClick={() => openEdit(m)}
                        >
                          <Icon d={ICONS.edit} />
                        </button>
                        <button
                          className="btn-ghost rounded p-1 text-sub hover:bg-raise hover:text-danger"
                          title="删除"
                          onClick={() => remove(m)}
                        >
                          <Icon d={ICONS.trash} />
                        </button>
                      </>
                    )}
                  </div>
                  <div>
                    <h3 className="text-[14px] font-medium leading-snug">{m.title}</h3>
                    {m.description && (
                      <p className="mt-1 whitespace-pre-wrap text-[12px] leading-relaxed text-sub">
                        {m.description}
                      </p>
                    )}
                  </div>
                  <div className="mt-auto flex flex-wrap items-center gap-2 pt-1">
                    <a
                      className="btn btn-primary"
                      href={m.url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <Icon d={ICONS.external} className="h-3.5 w-3.5" />
                      打开资料
                    </a>
                    <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-sub" title={m.url}>
                      {hostOf(m.url)}
                    </span>
                  </div>
                </Card>
              ))}
            </div>
          )}
        </>
      )}

      <p className="rounded-lg bg-raise p-2.5 text-[11.5px] leading-relaxed text-sub">
        资料链接由管理员统一维护，点击后会在新标签页打开对应网盘，需要登录你自己的网盘账号保存或下载。
        如果链接失效，请联系管理员更新。
      </p>

      <Modal
        open={form !== null}
        onClose={() => setForm(null)}
        title={form?.id ? '编辑资料' : '添加资料'}
        width={520}
      >
        {form && (
          <div className="space-y-3">
            <ErrorBar message={formError} />
            <div>
              <label className="label">资料名称</label>
              <input
                className="input"
                placeholder="例如：2027 政治理论考前冲刺背诵手册"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
              />
            </div>
            <div>
              <label className="label">网盘链接</label>
              <input
                className="input"
                placeholder="粘贴夸克 / 百度 / 阿里云盘等分享链接（http:// 或 https:// 开头）"
                value={form.url}
                onChange={(e) => setForm({ ...form, url: e.target.value })}
              />
              <p className="mt-1 text-[11px] text-sub">只支持 http:// 或 https:// 链接</p>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="label">网盘类型</label>
                <select
                  className="input"
                  value={form.provider}
                  onChange={(e) => setForm({ ...form, provider: e.target.value })}
                >
                  <option value="">自动识别</option>
                  {PROVIDERS.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
                {editing && (
                  <p className="mt-1 text-[11px] text-sub">当前识别为：{editing.provider}</p>
                )}
              </div>
              <div>
                <label className="label">分类（选填）</label>
                <input
                  className="input"
                  placeholder="如 政治 / 英语 / 高数 / 计算机"
                  value={form.category}
                  onChange={(e) => setForm({ ...form, category: e.target.value })}
                />
              </div>
            </div>
            <div>
              <label className="label">说明（选填）</label>
              <textarea
                className="input min-h-[72px] resize-y"
                placeholder="资料内容简介、提取码、使用建议等（不要填写任何账号密码）"
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
              />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="label">排序（数字越小越靠前）</label>
                <input
                  className="input"
                  type="number"
                  value={form.sort_order}
                  onChange={(e) =>
                    setForm({ ...form, sort_order: Number(e.target.value) || 0 })
                  }
                />
              </div>
              <div className="flex items-end pb-2">
                <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px]">
                  <input
                    type="checkbox"
                    checked={form.is_active}
                    onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
                  />
                  上架展示给所有用户
                </label>
              </div>
            </div>
            <div className="flex items-center gap-2 pt-1">
              <button className="btn btn-primary" onClick={submit} disabled={saving}>
                {saving ? '保存中…' : form.id ? '保存修改' : '确认添加'}
              </button>
              <button className="btn" onClick={() => setForm(null)} disabled={saving}>
                取消
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}
