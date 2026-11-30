import type { AdminWorkspace, WorkspaceRepositoryLink, WorkspaceZendeskFields } from '../../api'

export type RepoChoice = { selected: boolean; alias: string; base_branch: string; read_only: boolean }

export type ZendeskForm = {
  apim_host: string
  base_path: string
  consumer_key: string
  /** Vazio = mantém o secret cadastrado. */
  consumer_secret: string
  clear_secret: boolean
  tag: string
}

export const EMPTY_ZENDESK: ZendeskForm = { apim_host: '', base_path: '', consumer_key: '', consumer_secret: '', clear_secret: false, tag: '' }

export type FormState = {
  slug: string
  name: string
  sandbox_id: string
  claude_md: string
  plan_mode_enabled: boolean
  require_ticket: boolean
  prompt_template: string
  zendesk: ZendeskForm
  repos: Record<string, RepoChoice>
}

export const EMPTY_FORM: FormState = { slug: '', name: '', sandbox_id: '', claude_md: '', plan_mode_enabled: false, require_ticket: false, prompt_template: '', zendesk: EMPTY_ZENDESK, repos: {} }

export const SYNC_COLORS: Record<string, string> = { synced: 'green', pending: 'yellow', error: 'red' }

export function formFromWorkspace(ws: AdminWorkspace): FormState {
  const repos: Record<string, RepoChoice> = {}
  for (const link of ws.repositories) {
    repos[link.repository_id] = {
      selected: true,
      alias: link.alias,
      base_branch: link.base_branch,
      read_only: link.read_only,
    }
  }
  return { slug: ws.slug, name: ws.name, sandbox_id: ws.sandbox_id, claude_md: ws.claude_md, plan_mode_enabled: ws.plan_mode_enabled,
    require_ticket: ws.require_ticket,
    prompt_template: ws.prompt_template ?? '',
    zendesk: {
      apim_host: ws.zendesk_apim_host ?? '',
      base_path: ws.zendesk_base_path ?? '',
      consumer_key: ws.zendesk_consumer_key ?? '',
      consumer_secret: '',
      clear_secret: false,
      tag: ws.zendesk_tag ?? '',
    },
    repos,
  }
}

export function linksFromForm(form: FormState): WorkspaceRepositoryLink[] {
  return Object.entries(form.repos)
    .filter(([, choice]) => choice.selected)
    .map(([repository_id, choice]) => ({
      repository_id,
      alias: choice.alias.trim() || null,
      base_branch: choice.base_branch.trim(),
      read_only: choice.read_only,
    }))
}

/** Campos do Zendesk para a API: o secret só vai quando digitado ou para remover. */
export function zendeskPayload(zendesk: ZendeskForm): WorkspaceZendeskFields {
  const payload: WorkspaceZendeskFields = {
    zendesk_apim_host: zendesk.apim_host.trim(),
    zendesk_base_path: zendesk.base_path.trim(),
    zendesk_consumer_key: zendesk.consumer_key.trim(),
    zendesk_tag: zendesk.tag.trim(),
  }
  if (zendesk.clear_secret) payload.zendesk_consumer_secret_clear = true
  else if (zendesk.consumer_secret.trim()) payload.zendesk_consumer_secret = zendesk.consumer_secret.trim()
  return payload
}
