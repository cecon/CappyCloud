import { describe, expect, it } from 'vitest'
import { modelsForWorkspace, type AiModel } from './models'

function model(id: string, workspaceIds?: string[]): AiModel {
  return {
    id,
    provider_id: 'p',
    model_id: id,
    display_name: id,
    capabilities: ['text'],
    is_default: {},
    context_window: 1000,
    input_cost_per_1m_usd: null,
    output_cost_per_1m_usd: null,
    tier: 'unknown',
    active: true,
    created_at: '2026-12-04T00:00:00Z',
    workspace_ids: workspaceIds,
  }
}

describe('modelsForWorkspace', () => {
  const free = model('free')
  const legacy = model('legacy', undefined)
  const azure = model('azure', ['ws-a'])

  it('keeps unrestricted models everywhere', () => {
    expect(modelsForWorkspace([free, legacy], null)).toEqual([free, legacy])
  })

  it('shows a restricted model only in its workspaces', () => {
    expect(modelsForWorkspace([free, azure], 'ws-a')).toEqual([free, azure])
    expect(modelsForWorkspace([free, azure], 'ws-b')).toEqual([free])
  })

  it('hides restricted models in a conversation without workspace', () => {
    expect(modelsForWorkspace([free, azure], null)).toEqual([free])
  })
})
