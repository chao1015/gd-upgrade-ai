import { api, qs } from './client'

export type PaperKind = 'official' | 'mock' | 'ai_generated'
export type CopyrightStatus =
  | 'public_domain'
  | 'authorized'
  | 'internal_use'
  | 'unknown'
  | 'restricted'
export type FileRole = 'paper' | 'answer'

export interface PaperFile {
  id: number
  paper_id: number
  role: FileRole
  file_kind: string
  filename: string
  mime: string | null
  size: number
  sha256: string
  page_count: number
  sort_order: number
  storage_backend: string
  storage_key: string
  created_at: string | null
}

export interface ExamPaper {
  id: number
  subject_id: number
  subject_name: string | null
  title: string
  year: number | null
  paper_kind: PaperKind
  exam_name: string | null
  province: string
  source_note: string
  source_url: string | null
  source_org: string | null
  obtained_at: string | null
  obtained_via: string | null
  copyright_status: CopyrightStatus
  rights_holder: string | null
  license_note: string | null
  status: string
  publish_status: 'pilot' | 'published'
  published_at: string | null
  current_batch_id: number | null
  parse_meta: Record<string, unknown> | null
  question_count: number
  approved_count: number
  total_score: number | null
  duration_min: number | null
  created_by: number | null
  deleted_at: string | null
  created_at: string | null
  updated_at: string | null
  file_count: number
  candidate_count: number
  batch_count: number
  files?: PaperFile[]
}

export interface PaperList {
  total: number
  page: number
  size: number
  items: ExamPaper[]
}

export interface UploadResult {
  paper: ExamPaper
  files: PaperFile[]
  warnings: string[]
}

export interface AuditEvent {
  at: string
  action: string
  paper_id: number | null
  actor_id: number | null
  actor_name: string | null
  ip: string | null
  [key: string]: unknown
}

export interface AuditResp {
  paper_id: number
  total: number
  events: AuditEvent[]
}

export interface StorageInfo {
  backend: string
  storage_usage_bytes: number
  quota_bytes: number
  quota_exceeded: boolean
  paper_count: number
  file_count: number
}

async function readError(res: Response): Promise<string> {
  let msg = `请求失败（${res.status}）`
  try {
    const data = await res.json()
    if (typeof data.detail === 'string') msg = data.detail
    else if (Array.isArray(data.detail))
      msg = data.detail.map((d: { msg?: string }) => d.msg ?? '').filter(Boolean).join('；')
  } catch {
    /* ignore */
  }
  return msg
}

/** multipart 上传不设置 Content-Type，交给浏览器自动带 boundary。 */
async function multipart<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(`/api${path}`, { method: 'POST', body: form })
  if (res.status === 401) window.dispatchEvent(new CustomEvent('zb:unauthorized'))
  if (!res.ok) throw new Error(await readError(res))
  return (await res.json()) as T
}

export const examBankApi = {
  list: (params: Record<string, unknown> = {}) =>
    api.get<PaperList>(`/exam-bank/papers${qs(params)}`),
  get: (id: number) => api.get<ExamPaper>(`/exam-bank/papers/${id}`),
  create: (form: FormData) => multipart<UploadResult>('/exam-bank/papers', form),
  update: (id: number, body: Record<string, unknown>) =>
    api.patch<ExamPaper>(`/exam-bank/papers/${id}`, body),
  archive: (id: number) => api.post<ExamPaper>(`/exam-bank/papers/${id}/archive`),
  remove: (id: number) =>
    api.del<{ deleted: boolean; soft_deleted: boolean }>(`/exam-bank/papers/${id}`),
  appendFiles: (id: number, form: FormData) =>
    multipart<{ paper_id: number; files: PaperFile[]; warnings: string[] }>(
      `/exam-bank/papers/${id}/files`,
      form,
    ),
  audit: (id: number) => api.get<AuditResp>(`/exam-bank/papers/${id}/audit`),
  storage: () => api.get<StorageInfo>('/exam-bank/storage'),
}

export const PAPER_KIND_LABELS: Record<PaperKind, string> = {
  official: '官方真题',
  mock: '模拟题',
  ai_generated: 'AI 生成题',
}

export const COPYRIGHT_LABELS: Record<CopyrightStatus, string> = {
  public_domain: '官方公开发布',
  authorized: '已获授权',
  internal_use: '内部学习使用',
  unknown: '未确认授权',
  restricted: '受限禁用',
}

export const PUBLISH_LABELS: Record<string, string> = {
  pilot: '试点中（未发布）',
  published: '已发布',
}

export const PAPER_STATUS_LABELS: Record<string, string> = {
  uploaded: '已上传',
  extracting: '原文提取中',
  extracted: '已提取',
  parsing: '解析中',
  parsed: '已解析',
  completed: '已完成',
  archived: '已归档',
  failed: '失败',
}

export function formatBytes(n: number): string {
  if (!n) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`
}
