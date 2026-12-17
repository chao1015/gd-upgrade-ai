import { api, qs } from './client'
import type {
  AiAskResponse,
  AiCustomModel,
  AiCustomModelsResponse,
  AiMistakeResponse,
  AiModelsResponse,
  AiOcrResponse,
  AiQuestionDraft,
  AiSolveResponse,
  AiThread,
  AiThreadListResponse,
  AiThinkingLevel,
  AiUsageResponse,
} from './types'

export type AiPanelContext =
  | {
      mode: 'solve'
      questionId?: number
      question?: AiQuestionDraft
      userAnswer?: string
      subjectId?: number | null
      hint?: string
    }
  | { mode: 'mistake'; mistakeId: number; hint?: string }
  | { mode: 'thread'; threadId: number }

export interface AiSettingsPatch {
  default_model?: string | null
  fallback_models?: string[] | null
  vision_model?: string | null
  daily_token_limit?: number | null
  daily_cost_limit?: number | null
  thinking_level?: AiThinkingLevel | null
  model_thinking_levels?: Record<string, AiThinkingLevel> | null
}

export interface AiCustomModelInput {
  label?: string
  provider?: string
  base_url: string
  model: string
  api_key: string
  vision?: boolean
  price_in?: number
  price_out?: number
  max_output_tokens?: number | null
}

export interface AiCustomModelPatch {
  label?: string | null
  provider?: string | null
  base_url?: string | null
  model?: string | null
  api_key?: string | null
  vision?: boolean | null
  price_in?: number | null
  price_out?: number | null
  max_output_tokens?: number | null
  enabled?: boolean | null
}

async function upload<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch('/api' + path, { method: 'POST', body: form })
  if (res.status === 401) window.dispatchEvent(new CustomEvent('zb:unauthorized'))
  if (!res.ok) {
    let msg = `请求失败（${res.status}）`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') msg = data.detail
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  return (await res.json()) as T
}

export const aiApi = {
  models: () => api.get<AiModelsResponse>('/ai/models'),
  updateSettings: (patch: AiSettingsPatch) => api.put<AiModelsResponse>('/ai/settings', patch),
  usage: (days = 7) => api.get<AiUsageResponse>(`/ai/usage${qs({ days })}`),
  customModels: () => api.get<AiCustomModelsResponse>('/ai/custom-models'),
  createCustomModel: (payload: AiCustomModelInput) =>
    api.post<{ item: AiCustomModel; models: AiModelsResponse }>('/ai/custom-models', payload),
  updateCustomModel: (id: number, patch: AiCustomModelPatch) =>
    api.patch<{ item: AiCustomModel; models: AiModelsResponse }>(`/ai/custom-models/${id}`, patch),
  deleteCustomModel: (id: number) =>
    api.del<{ deleted: boolean; models: AiModelsResponse }>(`/ai/custom-models/${id}`),
  probeCustomModel: (id: number) =>
    api.post<{ ok: boolean; model: string; latency_ms: number; message: string }>(
      `/ai/custom-models/${id}/probe`,
    ),
  solve: (payload: {
    question_id?: number
    question?: AiQuestionDraft
    subject_id?: number | null
    user_answer?: string | null
    model?: string | null
  }) => api.post<AiSolveResponse>('/ai/solve', payload),
  mistakeAnalysis: (mistakeId: number, model?: string | null) =>
    api.post<AiMistakeResponse>('/ai/mistake-analysis', { mistake_id: mistakeId, model: model || null }),
  ask: (threadId: number, content: string, model?: string | null) =>
    api.post<AiAskResponse>(`/ai/threads/${threadId}/messages`, { content, model: model || null }),
  threads: (params: {
    kind?: string
    subject_id?: number
    question_id?: number
    mistake_id?: number
    limit?: number
  }) => api.get<AiThreadListResponse>(`/ai/threads${qs(params)}`),
  thread: (id: number) => api.get<AiThread>(`/ai/threads/${id}`),
  removeThread: (id: number) => api.del<{ deleted: boolean }>(`/ai/threads/${id}`),
  ocr: (file: File, hint?: string) => {
    const form = new FormData()
    form.append('file', file)
    if (hint) form.append('hint', hint)
    return upload<AiOcrResponse>('/ai/ocr', form)
  },
}
