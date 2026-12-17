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
  pages: (id: number) =>
    api.get<{ paper_id: number; total: number; items: PaperPage[] }>(
      `/exam-bank/papers/${id}/pages`,
    ),
  startParse: (id: number, body: ParseStartBody) =>
    api.post<ParseStartResult>(`/exam-bank/papers/${id}/parse`, body),
  parseStatus: (id: number) => api.get<ParseStatus>(`/exam-bank/papers/${id}/parse-status`),
  batches: (id: number) =>
    api.get<{ paper_id: number; total: number; items: ParseBatch[] }>(
      `/exam-bank/papers/${id}/batches`,
    ),
  candidates: (params: Record<string, unknown> = {}) =>
    api.get<CandidateList>(`/exam-bank/candidates${qs(params)}`),
  candidate: (id: number) => api.get<CandidateDetail>(`/exam-bank/candidates/${id}`),
  updateCandidate: (id: number, body: Record<string, unknown>) =>
    api.patch<CandidateDetail>(`/exam-bank/candidates/${id}`, body),
  rejectCandidate: (id: number, reason?: string) =>
    api.post<CandidateDetail>(`/exam-bank/candidates/${id}/reject`, {
      reason: reason || null,
    }),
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


// ---------------------------------------------------------------------------
// 阶段二：解析批次 / 候选题
// ---------------------------------------------------------------------------

export interface PaperPage {
  id: number
  paper_id: number
  file_id: number
  page_no: number
  text_content: string | null
  extract_method: string
  ocr_confidence: number | null
  char_count: number
  created_at: string | null
}

export interface ParseBatch {
  id: number
  paper_id: number
  batch_no: number
  purpose: string
  status: string
  is_current: boolean
  model_id: string | null
  model_name: string | null
  prompt_version: string
  schema_version: string
  parent_batch_id: number | null
  trigger_reason: string | null
  triggered_by: number | null
  started_at: string | null
  finished_at: string | null
  error: string | null
  stats: Record<string, unknown> | null
  created_at: string | null
}

export interface ParseStartBody {
  mode?: 'initial' | 'retry' | 'reparse'
  reason?: string
  model_id?: string
  prompt_version?: string
}

export interface ParseStartResult {
  batch: ParseBatch
  message: string
}

export interface ParseStatus {
  paper_id: number
  paper_status: string
  current_batch_id: number | null
  running: boolean
  current_batch: ParseBatch | null
  latest_batch: ParseBatch | null
}

export interface CandidateOption {
  key: string
  text: string
}

export interface Candidate {
  id: number
  paper_id: number
  batch_id: number
  batch_no: number
  seq: string | null
  section: string | null
  subject_id: number | null
  question_type: string
  stem: string
  options: CandidateOption[] | null
  answer: string | null
  answer_origin: 'official' | 'manual' | 'inferred' | 'missing' | string
  ai_suggested_answer: string | null
  analysis: string | null
  analysis_origin: string | null
  score: number | null
  difficulty: number | null
  node_ids: number[] | null
  confidence: string
  review_flags: string[] | null
  status: string
  stem_file_id: number | null
  stem_page_no: number | null
  answer_file_id: number | null
  answer_page_no: number | null
  answer_seq: string | null
  raw_text: string | null
  answer_raw_text: string | null
  norm_hash: string | null
  superseded_by_batch_id: number | null
  reviewed_by: number | null
  reviewed_at: string | null
  review_note: string | null
  created_at: string | null
  updated_at: string | null
  batch_is_current: boolean
}

export interface CandidateRevisionItem {
  id: number
  action: string
  batch_id: number | null
  actor_id: number | null
  actor_name: string | null
  diff: Record<string, { before: unknown; after: unknown }> | null
  note: string | null
  created_at: string | null
}

export interface CandidateDetail extends Candidate {
  parsed_snapshot: Record<string, unknown> | null
  revisions: CandidateRevisionItem[]
}

export interface CandidateList {
  total: number
  page: number
  size: number
  batch_id: number | null
  items: Candidate[]
}

export const CANDIDATE_STATUS_LABELS: Record<string, string> = {
  pending: '待审核',
  needs_review: '待核对',
  approved: '已转正',
  rejected: '已忽略',
  duplicate: '重复',
  superseded: '历史批次（只读）',
}

export const QUESTION_TYPE_LABELS: Record<string, string> = {
  single: '单选',
  multiple: '多选',
  judge: '判断',
  fill: '填空',
  code: '编程',
  subjective: '解答/计算',
  unknown: '题型未识别',
}

export const ANSWER_ORIGIN_LABELS: Record<string, string> = {
  official: '原文答案',
  manual: '管理员核定',
  inferred: 'AI 推测（非官方）',
  missing: '未找到答案',
}

export const BATCH_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '解析中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

export const BATCH_PURPOSE_LABELS: Record<string, string> = {
  initial: '首次解析',
  retry: '重试',
  reparse: '重新解析',
  model_change: '更换模型重解析',
  prompt_change: '更换提示词重解析',
}

export const EXTRACT_METHOD_LABELS: Record<string, string> = {
  text: '文本层提取',
  docx: 'Word 提取',
  vision_ocr: '视觉模型转写',
  none: '未提取到文字',
}
