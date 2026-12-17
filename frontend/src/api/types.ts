export type QuestionType = 'single' | 'multiple' | 'judge' | 'fill' | 'code' | 'subjective'

export interface StudyMaterial {
  id: number
  title: string
  url: string
  provider: string
  category?: string | null
  description?: string | null
  sort_order: number
  is_active: boolean
  created_at?: string | null
  updated_at?: string | null
}

export interface Subject {
  id: number
  name: string
  code?: string | null
  color: string
  exam_weight: number
  full_score: number
  target_score: number
  exam_duration_min: number
  is_active: boolean
  sort_order: number
  note?: string | null
  node_count: number
  question_count: number
  mastered_ratio: number
}

export interface Node {
  id: number
  subject_id: number
  parent_id: number | null
  level: number
  title: string
  code?: string | null
  importance: number
  mastery: number
  status: string
  summary?: string | null
  sort_order: number
  question_count: number
  child_count: number
  children?: Node[]
}

export interface QuestionOption {
  key: string
  text: string
}

export interface Question {
  id: number
  subject_id: number
  type: QuestionType
  stem: string
  options?: QuestionOption[] | null
  answer: string
  answer_alt?: string | null
  analysis?: string | null
  source?: string | null
  difficulty: number
  score: number
  tags?: string[] | null
  node_ids: number[]
  is_active: boolean
}

export interface QuestionPublic {
  id: number
  subject_id: number
  type: QuestionType
  stem: string
  options?: QuestionOption[] | Record<string, unknown> | null
  difficulty: number
  score: number
  source?: string | null
  tags?: string[] | null
}

export interface SessionItem {
  id: number
  order_index: number
  question: QuestionPublic
  user_answer?: string | null
  is_correct?: boolean | null
  score_awarded: number
  time_spent_ms: number
}

export interface Session {
  id: number
  mode: string
  title?: string | null
  subject_id?: number | null
  status: string
  total_count: number
  correct_count: number
  score: number
  duration_sec: number
  started_at?: string | null
  ended_at?: string | null
  limit_min?: number | null
  items: SessionItem[]
}

export interface AnswerResult {
  item_id: number
  is_correct: boolean | null
  correct_answer: string
  analysis?: string | null
  score_awarded: number
  mastery_delta: number
  mistake_created: boolean
  pending_self_review: boolean
  mistake_id?: number | null
}

export interface MistakeItem {
  id: number
  question_id: number
  subject_id: number
  node_id?: number | null
  last_wrong_answer?: string | null
  error_reason?: string | null
  status: string
  wrong_count: number
  first_wrong_at: string
  last_wrong_at: string
  note?: string | null
  question?: QuestionPublic | null
}

export interface SubjectProgress {
  subject_id: number
  name: string
  color: string
  node_total: number
  node_mastered: number
  mastery_ratio: number
  minutes_7d: number
  questions_7d: number
  accuracy_7d: number | null
}

export interface Dashboard {
  exam_date: string
  days_left: number
  today_minutes: number
  today_goal_minutes: number
  week_minutes: number
  week_goal_minutes: number
  today_questions: number
  today_correct: number
  today_accuracy: number | null
  review_due: number
  mistake_open: number
  total_questions: number
  streak_days: number
  has_data: boolean
  subject_progress: SubjectProgress[]
  recent_mistakes: Array<{
    id: number
    question_id: number
    subject_id: number
    stem: string
    wrong_count: number
    error_reason?: string | null
    last_wrong_at: string
  }>
  due_reviews: Array<{
    id: number
    item_type: string
    title: string
    state: string
    interval_days: number
    due_at: string
  }>
  today_tasks: Array<{
    id: number
    title: string
    task_type: string
    subject_id?: number | null
    target_minutes: number
    actual_minutes: number
    status: string
  }>
  plan_summary: { planned_minutes: number; task_count: number }
}

export interface Stats {
  range_days: number
  trend: Array<{ date: string; minutes: number; questions: number; correct: number }>
  subject_minutes: Array<{ subject_id: number; minutes: number }>
  subject_accuracy: Array<{
    subject_id: number
    questions: number
    correct: number
    accuracy: number | null
  }>
  mastery_distribution: Array<{ status: string; count: number }>
  mistake_trend: Array<{ date: string; minutes: number; questions: number; correct: number }>
  exam_trend: Array<{
    id: number
    title: string
    score: number
    total_score: number
    submitted_at?: string | null
  }>
  weak_nodes: Array<{
    node_id: number
    title: string
    subject_id: number
    mastery: number
    importance: number
  }>
  repeated_mistake_nodes: Array<{
    node_id: number
    title: string
    mistake_count: number
    wrong_total: number
  }>
}

export interface ReviewItem {
  id: number
  item_type: string
  ref_id: number
  subject_id: number
  due_at: string
  state: string
  interval_days: number
  reps: number
  lapses: number
  title: string
  subtitle: string
}

export interface AppConfig {
  exam: { date?: string; name?: string; total_score?: number; note?: string }
  goal: {
    daily_minutes_weekday?: number
    daily_minutes_weekend?: number
    target_school?: string
  }
  grading: { multiple_mode?: string; fill_ignore_case?: boolean; fill_ignore_space?: boolean }
  ai: {
    provider: string
    base_url: string
    model: string
    has_key: boolean
    key_masked: string
    temperature: number
  }
}

// ---------- 学习计划 ----------
export type PlanTaskType = 'learn' | 'review' | 'mistake' | 'practice'

export interface PlanTask {
  id: number
  plan_date: string
  subject_id: number | null
  node_id: number | null
  task_type: PlanTaskType
  title: string
  target_minutes: number
  target_count: number
  actual_minutes: number
  actual_count: number
  status: 'pending' | 'done' | 'done_late' | 'skipped' | 'dropped' | string
  priority: number
  carry_over_from: string | null
  note: string | null
  completed_at: string | null
  timer_started_at: string | null
  timer_elapsed_sec: number
  subject_name: string | null
  subject_color: string | null
  node_title: string | null
}

export interface PlanSummary {
  total: number
  done: number
  total_minutes: number
  done_minutes: number
  progress: number
}

export interface PlanDay {
  date: string
  tasks: PlanTask[]
  summary: PlanSummary
  advice: string
}

export interface PlanWeek {
  start: string
  days: PlanDay[]
  total_minutes: number
  done_minutes: number
}

// ---------- 模拟考试 ----------
export interface BlueprintItem {
  type: string
  count: number
  per_score: number
}

export interface SuggestItem extends BlueprintItem {
  label: string
  available: number
}

export interface BlueprintSuggest {
  subject_id: number
  subject_name: string
  subject_full_score: number
  duration_min: number
  items: SuggestItem[]
  raw_total: number
  notes: string[]
}

export interface ExamMeta {
  id: number
  title: string
  subject_id: number
  status: 'draft' | 'ongoing' | 'graded' | 'abandoned' | string
  total_score: number
  duration_min: number
  score: number
  question_count: number
  answered_count: number
  started_at?: string | null
  submitted_at?: string | null
  created_at?: string | null
  seconds_left?: number | null
}

export interface ExamItem {
  question_id: number
  order_index: number
  section?: string | null
  score: number
  question?: QuestionPublic | null
  user_answer?: string | null
}

export interface ExamTypeStat {
  type: string
  label: string
  count: number
  correct: number
  score: number
  full_score: number
}

export interface ExamNodeStat {
  node_id: number
  title: string
  subject_id: number
  count: number
  wrong: number
  score: number
  full_score: number
}

export interface ExamWrongItem {
  question_id: number
  type: string
  label: string
  stem: string
  user_answer: string
  answer: string
  analysis?: string | null
  score_lost: number
}

export interface ExamReport {
  score: number
  total_score: number
  rate: number
  correct_count: number
  question_count: number
  answered_count: number
  duration_sec: number
  duration_limit_sec: number
  overtime: boolean
  pending_subjective: number
  by_type: ExamTypeStat[]
  by_node: ExamNodeStat[]
  wrong_items: ExamWrongItem[]
  compare?: { exam_id: number; title: string; rate: number; delta: number } | null
  advice: string
}

export interface ExamDetail extends ExamMeta {
  items: ExamItem[]
  report?: ExamReport | null
  reveal?: Array<{
    question_id: number
    answer: string
    analysis?: string | null
    is_correct: boolean | null
    score_awarded: number
    score: number
  }> | null
}

// ---------- 月度计划 ----------
export interface MonthDay {
  date: string
  day: number
  weekday: number
  task_count: number
  done_count: number
  target_minutes: number
  done_minutes: number
  study_minutes: number
  is_today: boolean
  is_past: boolean
  is_weekend: boolean
  is_exam_day: boolean
}

export interface MonthView {
  month: string
  first_day: string
  last_day: string
  days: MonthDay[]
  totals: {
    task_count: number
    done_count: number
    target_minutes: number
    done_minutes: number
    study_minutes: number
    active_days: number
    completion: number
  }
  by_subject: Array<{
    subject_id: number | null
    name: string
    color: string
    plan_minutes: number
    tasks: number
    done: number
    study_minutes: number
  }>
  milestone: {
    days_left: number
    weeks_left: number
    leaf_total: number
    leaf_mastered: number
    leaf_remaining: number
    important_remaining: number
    need_per_week: number
    need_per_week_important: number
    month_due: number
    weeks_in_month_left: number
    feasible: boolean
    mastered_line: number
  }
  advice: string
}

// ---------- 导入与备份 ----------
export interface ImportResult {
  created: number
  skipped: number
  failed: number
  messages: string[]
}

export interface BackupItem {
  name: string
  size: number
  created_at: string
  kind: string
}

// ---------- 英语单词学习系统 ----------
export interface VocabProgress {
  state: string
  ease: number
  interval_days: number
  reps: number
  lapses: number
  correct_count: number
  wrong_count: number
  last_rating: number | null
  is_favorite: boolean
  due_at: string | null
  last_reviewed_at: string | null
  mastered_at: string | null
}

export interface VocabBook {
  id: number
  name: string
  description?: string | null
  color: string
  source?: string | null
  sort_order: number
  is_active: boolean
  created_at?: string | null
  updated_at?: string | null
  word_count: number
  learned_count: number
  mastered_count: number
  unmastered_count: number
  learning_count: number
  due_count: number
  progress: number
  today_new: number
  today_review: number
}

export interface VocabWord {
  id: number
  book_id: number
  book_name?: string | null
  word: string
  word_norm?: string
  phonetic?: string | null
  meaning?: string | null
  definition?: string | null
  part_of_speech?: string | null
  example?: string | null
  example_translation?: string | null
  synonyms?: string | null
  antonyms?: string | null
  audio_url?: string | null
  created_at?: string | null
  updated_at?: string | null
  progress: VocabProgress
  mistake_count: number
}

export interface VocabColumn {
  index: number
  name: string
  label: string
}

export interface VocabImportPreview {
  token: string
  filename: string
  format: string
  size: number
  total_rows: number
  has_header: boolean
  headers: string[]
  columns: VocabColumn[]
  mapping: Record<string, number | null>
  field_labels: Record<string, string>
  sample: string[][]
  duplicate_in_file: number
  duplicate_existing: number
  invalid: { row: number; reason: string }[]
  notes: string[]
}

export interface VocabImportResult {
  book_id: number
  total: number
  created: number
  updated: number
  skipped: number
  failed: number
  duplicate_in_file: number
  errors: { row: number; word: string; reason: string }[]
}

export interface VocabQueueItem {
  word_id: number
  book_id: number
  book_name?: string | null
  mode: string
  word: string
  phonetic?: string | null
  meaning?: string | null
  definition?: string | null
  part_of_speech?: string | null
  example?: string | null
  example_translation?: string | null
  synonyms?: string | null
  antonyms?: string | null
  audio_url?: string | null
  options: { key: string; text: string }[]
  is_new: boolean
  state: string
  due_at?: string | null
  is_favorite: boolean
  wrong_count: number
}

export interface VocabAnswerResult {
  word_id: number
  mode: string
  rating: number
  is_correct: boolean
  correct_answer: string
  user_answer?: string | null
  was_new: boolean
  progress: VocabProgress
  word: {
    id: number
    word: string
    phonetic?: string | null
    meaning?: string | null
    definition?: string | null
    part_of_speech?: string | null
    example?: string | null
    example_translation?: string | null
    synonyms?: string | null
    antonyms?: string | null
    audio_url?: string | null
  }
  mistake?: { id: number; word_id: number; wrong_count: number; status: string; last_wrong_at?: string | null } | null
}

export interface VocabPlanWord {
  word_id: number
  book_id: number
  book_name?: string | null
  word: string
  phonetic?: string | null
  meaning?: string | null
  audio_url?: string | null
  state: string
  due_at?: string | null
  wrong_count: number
  mistake_id?: number | null
}

export interface VocabPlan {
  date: string
  daily_new: number
  daily_review: number
  today_new: number
  today_review: number
  new_remaining: number
  review_remaining: number
  counts: {
    words: number
    learned: number
    mastered: number
    due: number
    overdue: number
    new_available: number
    mistakes: number
  }
  new_words: VocabPlanWord[]
  review_words: VocabPlanWord[]
  overdue_words: VocabPlanWord[]
  mistake_words: VocabPlanWord[]
}

export interface VocabMistakeHistory {
  mode: string
  rating: number
  is_correct: boolean
  user_answer?: string | null
  reviewed_at?: string | null
}

export interface VocabMistakeItem {
  id: number
  book_id: number
  book_name: string
  word_id: number
  word: string
  phonetic?: string | null
  meaning?: string | null
  definition?: string | null
  part_of_speech?: string | null
  example?: string | null
  example_translation?: string | null
  audio_url?: string | null
  wrong_count: number
  first_wrong_at?: string | null
  last_wrong_at?: string | null
  source: string
  status: string
  mastered_at?: string | null
  note?: string | null
  state: string
  is_favorite: boolean
  history: VocabMistakeHistory[]
}

export interface VocabStatsOverview {
  total_words: number
  learned_words: number
  mastered_words: number
  learning_words: number
  review_words: number
  unmastered_words: number
  due_words: number
  overdue_words: number
  favorite_words: number
  mistake_words: number
  total_reviews: number
  total_correct: number
  accuracy: number
  today_total: number
  today_correct: number
  today_accuracy: number
  today_new: number
  today_review: number
  streak_days: number
  state_dist: { new: number; learning: number; review: number; mastered: number }
  books: VocabBook[]
}

export interface VocabDaily {
  days: number
  items: {
    date: string
    new_count: number
    review_count: number
    total: number
    correct: number
    accuracy: number | null
  }[]
}

export interface VocabAiNote {
  id: number
  word_id: number
  kind: string
  content_md: string
  model?: string | null
  is_edited: boolean
  created_at?: string | null
  updated_at?: string | null
}

// ---------------------------------------------------------------- AI 智能学习
export interface AiModelInfo {
  id: string
  label: string
  provider: string
  model: string
  vision: boolean
  configured: boolean
  price_in: number
  price_out: number
  max_output_tokens: number
  is_default: boolean
  source: string
  key_masked?: string
  custom?: boolean
}

export interface AiCustomModel {
  id: number
  slug: string
  label: string
  provider: string
  base_url: string
  model: string
  vision: boolean
  price_in: number
  price_out: number
  max_output_tokens: number
  enabled: boolean
  has_key: boolean
  key_masked: string
  created_at: string | null
  updated_at: string | null
}

export interface AiCustomModelPreset {
  id: string
  label: string
  base_url: string
  model: string
  provider: string
  vision?: boolean
}

export interface AiCustomModelsResponse {
  items: AiCustomModel[]
  providers: { value: string; label: string }[]
  presets: AiCustomModelPreset[]
  encryption: boolean
}

export interface AiUsageToday {
  date: string
  calls: number
  tokens: number
  cost: number
  errors: number
}

export type AiThinkingLevel = 'off' | 'fast' | 'standard' | 'deep'

export interface AiModelsResponse {
  configured: boolean
  vision_available: boolean
  default_model: string
  fallback_models: string[]
  vision_model: string | null
  models: AiModelInfo[]
  limits: { daily_token_limit: number; daily_cost_limit: number }
  thinking_level: AiThinkingLevel
  model_thinking_levels: Record<string, AiThinkingLevel>
  usage: AiUsageToday
  runtime_overrides: {
    default_model: string | null
    fallback_models: string[] | null
    vision_model: string | null
    daily_token_limit: number | null
    daily_cost_limit: number | null
    thinking_level: AiThinkingLevel | null
    model_thinking_levels: Record<string, AiThinkingLevel> | null
  }
}

export interface AiLinkedNode {
  id: number
  title: string
  path?: string
}

export interface AiStructured {
  subject?: string
  knowledge_points?: string[]
  difficulty?: number | null
  difficulty_reason?: string
  answer?: string
  answer_consistent_with_bank?: boolean | null
  confidence?: 'high' | 'medium' | 'low'
  caveats?: string[]
  weak_node_ids?: number[]
  common_mistakes?: Array<{ mistake: string; reason: string }>
  similar_questions?: Array<{ stem: string; answer: string; explanation: string }>
  subject_specific?: Record<string, unknown>
  linked_nodes?: AiLinkedNode[]
  error_categories?: string[]
  error_summary?: string
  weak_points?: string[]
  review_advice?: string[]
}

export interface AiFailedAttempt {
  model_id: string
  model: string
  ok?: boolean
  error?: string
  latency_ms?: number
}

export interface AiUsageInfo {
  model: string
  model_id: string
  tokens_in: number
  tokens_out: number
  latency_ms: number
  cost: number
  fallback_used: boolean
  failed_attempts: AiFailedAttempt[]
}

export interface AiMessage {
  id: number
  role: 'user' | 'assistant' | string
  content_md: string
  model?: string | null
  tokens_in?: number
  tokens_out?: number
  latency_ms?: number
  hidden?: boolean
  structured?: AiStructured | null
  meta?: Record<string, unknown> | null
  created_at?: string | null
}

export interface AiThreadSummary {
  subject_name?: string | null
  type?: string | null
  stem?: string
  user_answer?: string | null
  has_bank_answer?: boolean
}

export interface AiThread {
  id: number
  title: string
  kind: string
  subject_id?: number | null
  node_id?: number | null
  question_id?: number | null
  mistake_id?: number | null
  model_id?: string | null
  created_at?: string | null
  updated_at?: string | null
  context_summary?: AiThreadSummary | null
  messages: AiMessage[]
  preview?: string
}

export interface AiThreadListResponse {
  total: number
  items: AiThread[]
}

export interface AiSolveResponse {
  thread: AiThread
  reply: AiMessage
  structured: AiStructured | null
  linked_nodes: AiLinkedNode[]
  usage: AiUsageInfo
}

export interface AiMistakeResponse extends AiSolveResponse {
  mistake: { id: number; node_id?: number | null; node_linked_now?: AiLinkedNode | null }
}

export interface AiAskResponse {
  thread_id: number
  user_message: AiMessage
  reply: AiMessage
  usage: AiUsageInfo
}

export interface AiOcrDraft {
  stem: string
  type: string
  options: Array<{ key: string; text: string }>
  answer?: string | null
  analysis?: string | null
  subject_guess: string
  raw_text: string
  confidence: 'high' | 'medium' | 'low'
  caveats: string[]
}

export interface AiOcrResponse {
  draft: AiOcrDraft
  engine: string
  model?: string | null
  usage?: AiUsageInfo | null
  vision_available: boolean
}

export interface AiUsageResponse {
  today: AiUsageToday
  trend: Array<{ date: string; calls: number; tokens: number; cost: number; errors: number }>
  breakdown: {
    days: number
    by_purpose: Array<{ key: string; calls: number; tokens: number; cost: number; errors: number }>
    by_model: Array<{ key: string; calls: number; tokens: number; cost: number; errors: number }>
    total: { calls: number; tokens: number; cost: number }
  }
  limits: { daily_token_limit: number; daily_cost_limit: number }
  note: string
}

export interface AiQuestionDraft {
  type: string
  stem: string
  options?: Array<{ key: string; text: string }> | null
  answer?: string | null
  analysis?: string | null
  source?: string | null
  subject_id?: number | null
  node_ids?: number[] | null
}
