import { get, post } from '@/utils/request'
import type { BaseResponse } from '@/models/base'

export type Role = 'owner' | 'admin' | 'editor' | 'viewer'
export interface Workspace {
  id: string
  name: string
  role: Role
}
export interface Member {
  id: string
  name: string
  email: string
  avatar: string
  role: Role
}
export interface ProviderConfig {
  provider: string
  label: string
  configured: boolean
  needs_reconfigure: boolean
  base_url: string
  enabled: boolean
  api_key_configured: boolean
  api_mode: string
  assistant_model: string
  utility_model: string
  embedding_model: string
}
export interface ProviderInput {
  base_url: string
  api_key: string
  enabled: boolean
  api_mode: string
  assistant_model: string
  utility_model: string
  embedding_model: string
}
export const getWorkspaces = () => get<BaseResponse<Workspace[]>>('/settings/workspaces')
export const getMembers = () =>
  get<BaseResponse<{ role: Role; workspace_id: string; members: Member[] }>>('/settings/members')
export const changeMember = (email: string, role: Role) =>
  post<BaseResponse<unknown>>('/settings/members', { body: { email, role } })
export const removeMember = (email: string) =>
  post<BaseResponse<unknown>>('/settings/members/remove', { body: { email } })
export const getProviderConfigs = () =>
  get<BaseResponse<{ role: Role; providers: ProviderConfig[] }>>('/settings/providers')
export const saveProviderConfig = (provider: string, body: ProviderInput) =>
  post<BaseResponse<unknown>>(`/settings/providers/${provider}`, { body })
export const testProviderConfig = (provider: string, body: ProviderInput) =>
  post<BaseResponse<{ models: string[] }>>(`/settings/providers/${provider}/test`, { body })
export const deleteProviderConfig = (provider: string) =>
  post<BaseResponse<unknown>>(`/settings/providers/${provider}/delete`)
