import { apiFetch, formatApiErrorPayload } from './http'

// ── Admin · Importar zip de artefatos para um repositório espelho (spec 024) ──

export type ArtifactImportMode = 'upsert' | 'update_only'

export interface ArtifactImportRule {
  source: string
  target: string
  mode: ArtifactImportMode
}

export interface ArtifactImportConfig {
  rules: ArtifactImportRule[]
  ignore: string[]
  branch: string
  commit_message: string
}

export interface ArtifactImportRepository {
  repository_id: string
  slug: string
  name: string
  alias: string
  branch: string
  has_sandbox: boolean
  config: ArtifactImportConfig | null
}

export type ArtifactImportStatus = 'previewed' | 'no_changes' | 'applied' | 'failed' | 'discarded'

export interface ArtifactImportSummary {
  written?: number
  unchanged?: number
  skipped_missing?: number
  ignored?: number
  unmapped?: number
  unmapped_sample?: string[]
  added?: number
  modified?: number
  commit_message?: string
}

export interface ArtifactImport {
  id: string
  repository_id: string
  user_email: string
  filename: string
  size_bytes: number
  status: ArtifactImportStatus
  summary: ArtifactImportSummary
  base_commit: string | null
  commit_sha: string | null
  error: string | null
  created_at: string | null
  finished_at: string | null
}

export interface ArtifactImportPanel {
  can_configure: boolean
  max_mb: number
  repositories: ArtifactImportRepository[]
  imports: ArtifactImport[]
}

export interface ArtifactFileList {
  total: number
  files: string[]
}

export interface ArtifactImportPreview {
  import: ArtifactImport
  added: ArtifactFileList
  modified: ArtifactFileList
}

async function request<T>(token: string, workspaceId: string, path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` }
  if (typeof init.body === 'string') headers['Content-Type'] = 'application/json'
  const res = await apiFetch(`/api/admin/workspaces/${workspaceId}/artifact-imports${path}`, { ...init, headers })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    if (res.status === 413 && !('detail' in err)) throw new Error('O zip passa do limite de tamanho.')
    throw new Error(formatApiErrorPayload(err) || 'Falha na importação de artefatos')
  }
  return (await res.json()) as T
}

export function fetchArtifactImportPanel(token: string, workspaceId: string): Promise<ArtifactImportPanel> {
  return request(token, workspaceId, '')
}

export function saveArtifactImportConfig(
  token: string,
  workspaceId: string,
  repositoryId: string,
  config: ArtifactImportConfig | null,
): Promise<{ config: ArtifactImportConfig | null }> {
  return request(token, workspaceId, `/repositories/${repositoryId}/config`, {
    method: 'PUT',
    body: JSON.stringify(config),
  })
}

export function uploadArtifactZip(
  token: string,
  workspaceId: string,
  repositoryId: string,
  file: File,
): Promise<ArtifactImportPreview> {
  const form = new FormData()
  form.append('file', file)
  return request(token, workspaceId, `/repositories/${repositoryId}`, { method: 'POST', body: form })
}

export function applyArtifactImport(
  token: string,
  workspaceId: string,
  importId: string,
): Promise<{ import: ArtifactImport; warning: string | null }> {
  return request(token, workspaceId, `/${importId}/apply`, { method: 'POST' })
}

export function discardArtifactImport(token: string, workspaceId: string, importId: string): Promise<{ import: ArtifactImport }> {
  return request(token, workspaceId, `/${importId}`, { method: 'DELETE' })
}
