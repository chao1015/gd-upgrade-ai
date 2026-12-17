import { api } from './client'

export interface AuthUser {
  id: number
  username: string
  nickname: string
  role: 'admin' | 'user'
}

export interface AuthStatus {
  mode: 'account'
  enabled: boolean
  authed: boolean
  user: AuthUser | null
  /** 本机登录过、可免密切换的账号（最近登录在前） */
  accounts: AuthUser[]
  has_users: boolean
  pin_min_len: number
}

export interface AdminUserItem {
  id: number
  username: string
  nickname: string
  role: 'admin' | 'user'
  is_active: boolean
  created_at: string | null
  last_login_at: string | null
}

export const authApi = {
  status: () => api.get<AuthStatus>('/auth/status'),
  me: () => api.get<AuthUser>('/auth/me'),
  listUsers: () => api.get<{ users: AdminUserItem[]; total: number }>('/auth/users'),
  resetUserPassword: (id: number, new_password: string) =>
    api.post<{ ok: boolean }>(`/auth/users/${id}/reset-password`, { new_password }),
  register: (username: string, password: string, nickname?: string) =>
    api.post<{ ok: boolean; user: AuthUser }>('/auth/register', {
      username,
      password,
      ...(nickname ? { nickname } : {}),
    }),
  login: (username: string, password: string) =>
    api.post<{ ok: boolean; mode: string; user: AuthUser }>('/auth/login', { username, password }),
  logout: () => api.post<{ ok: boolean }>('/auth/logout'),
  switchAccount: (user_id: number) =>
    api.post<{ ok: boolean; user: AuthUser }>('/auth/switch', { user_id }),
  forgetAccount: (user_id: number) => api.post<{ ok: boolean }>('/auth/forget', { user_id }),
  changePassword: (current_password: string, new_password: string) =>
    api.post<{ ok: boolean }>('/auth/password', { current_password, new_password }),
}
