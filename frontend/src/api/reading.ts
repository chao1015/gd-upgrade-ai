import { api } from './client'

export interface ArticleListItem {
  id: number
  no: string | null
  title: string
  topic: string | null
  difficulty: string | null
  confirmed_word_count: number
  occurrence_count: number
  pending_count: number
  unmatched_count: number
  target_count: number
  target_hit_count: number
  read_status: 'unread' | 'reading' | 'read'
  publish_status: string
}

export interface Highlight {
  id: number
  word_id: number | null
  surface_form: string
  surface_norm: string
  para_index: number
  start_offset: number
  end_offset: number
  sentence_context: string | null
  match_method: string
  confidence: number
  review_status: string
  /** B+：是否属于本篇目标词（仅目标词加高亮样式，其余考纲词无样式但可点击查词） */
  is_target: boolean
}

export interface TargetWord {
  id: number
  word: string
  surface_norm: string
  word_id: number | null
  pos: string | null
  meaning: string | null
  hit: boolean
}

export interface ArticleDetail {
  id: number
  no: string | null
  title: string
  topic: string | null
  difficulty: string | null
  book_id: number
  paragraphs: string[]
  translation: unknown[]
  questions: unknown[]
  answer: unknown[]
  analysis: unknown[]
  highlights: Highlight[]
  targets: TargetWord[]
  confirmed_word_count: number
  occurrence_count: number
  pending_count: number
  unmatched_count: number
  target_count: number
  target_hit_count: number
  read_status: 'unread' | 'reading' | 'read'
  publish_status: string
}

export interface MatchReport {
  token_total: number
  confirmed_word_count: number
  confirmed_occurrence_count: number
  coverage: number
  pending_count: number
  unmatched_count: number
  target_count?: number
  target_hit_count?: number
  target_missed_words?: string[]
  target_inflection_count?: number
  unmatched_words: { surface_norm: string; count: number }[]
  low_confidence_words: { surface_norm: string; candidates: number[]; count: number }[]
}

export interface PreviewItem {
  index: number
  title?: string
  error?: string
  fingerprint?: string
  duplicate?: boolean
  word_count?: number
  match_report?: MatchReport
  targets?: { word: string; pos: string; meaning: string }[]
  sample_highlights?: { surface_form: string; word_id: number | null; review_status: string }[]
}

export interface PreviewResult {
  book_id: number
  book_name: string
  dictionary_size: number
  count: number
  items: PreviewItem[]
}

export const readingApi = {
  list: () => api.get<ArticleListItem[]>('/reading/articles'),
  detail: (id: number) => api.get<ArticleDetail>(`/reading/articles/${id}`),
  setReadStatus: (id: number, status: 'unread' | 'reading' | 'read') =>
    api.post(`/reading/articles/${id}/read-status`, { status }),

  admin: {
    list: () => api.get<ArticleListItem[]>('/reading/admin/articles'),
    preview: (bookId: number | null, articles: unknown[]) =>
      api.post<PreviewResult>('/reading/admin/preview', { book_id: bookId, articles }),
    commit: (bookId: number | null, articles: unknown[], publish: boolean) =>
      api.post<{
        book_id: number
        created: number[]
        created_count: number
        skipped: { title: string; reason: string }[]
        occurrence_count: number
        confirmed_count: number
        pending_count: number
        target_inflection_count?: number
      }>('/reading/admin/import', { book_id: bookId, articles, publish }),
    publish: (id: number) => api.post(`/reading/admin/articles/${id}/publish`),
    unpublish: (id: number) => api.post(`/reading/admin/articles/${id}/unpublish`),
    reviews: (status: string, articleId?: number, matchMethod?: string) => {
      const qs = new URLSearchParams({ status })
      if (articleId) qs.set('article_id', String(articleId))
      if (matchMethod) qs.set('match_method', matchMethod)
      return api.get<{ items: unknown[]; total: number }>(`/reading/admin/reviews?${qs.toString()}`)
    },
    unmatchedHighfreq: () =>
      api.get<{ items: { surface_norm: string; count: number }[] }>('/reading/admin/unmatched-highfreq'),
    review: (occId: number, action: 'confirm' | 'reject' | 'link', wordId?: number) =>
      api.post(`/reading/admin/occurrences/${occId}/review`, { action, word_id: wordId }),
  },
}

/** 查词：复用现有词库数据与进度（只读 GET /vocab/words/{id}）。 */
export interface WordDetail {
  id: number
  word: string
  word_norm: string
  phonetic: string | null
  meaning: string | null
  definition: string | null
  part_of_speech: string | null
  example: string | null
  example_translation: string | null
  audio_url: string | null
  book_id: number
  book_name: string | null
  mistake_count: number
  progress: {
    state: string
    is_favorite: boolean
    due_at: string | null
    last_reviewed_at: string | null
  }
}

export const getWord = (id: number) => api.get<WordDetail>(`/vocab/words/${id}`)
