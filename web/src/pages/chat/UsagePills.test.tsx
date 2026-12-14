import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import type { ConversationUsage } from '../../api'
import { costPillTitle } from './formatting'
import { CostAlert, UsagePills } from './UsagePills'

const usage = (extra: Partial<ConversationUsage>): ConversationUsage => ({
  total_prompt_tokens: 50000,
  total_completion_tokens: 800,
  total_cost_usd: 1.1,
  ...extra,
})

describe('UsagePills', () => {
  it('marks the cost pill with the level against the workspace average', () => {
    const { container } = render(
      <UsagePills convUsage={usage({ average_cost_usd: 1.35, cost_level: 'medium' })} liveUsage={null} />,
    )
    expect(container.querySelector('[data-cost-level="medium"]')).not.toBeNull()
  })

  it('keeps the plain pill when the API sends no average', () => {
    const { container } = render(<UsagePills convUsage={usage({})} liveUsage={null} />)
    expect(container.querySelector('[data-cost-level]')).toBeNull()
  })
})

describe('costPillTitle', () => {
  it('explains the comparison', () => {
    expect(costPillTitle(usage({ average_cost_usd: 1.35, cost_level: 'high' }))).toContain(
      'acima da média do workspace ($1.35 por conversa',
    )
  })
})

describe('CostAlert', () => {
  it('warns only when the conversation is well above the average', () => {
    render(<CostAlert convUsage={usage({ total_cost_usd: 4.05, average_cost_usd: 1.35, cost_level: 'alert' })} />)
    expect(screen.getByRole('alert').textContent).toContain('3x a média do workspace')
  })

  it('stays hidden below the alert level', () => {
    const { container } = render(
      <CostAlert convUsage={usage({ average_cost_usd: 1.35, cost_level: 'high' })} />,
    )
    expect(container.firstChild).toBeNull()
  })
})
