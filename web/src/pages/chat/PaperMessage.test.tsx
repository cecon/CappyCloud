import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { hasLongLine } from './formatting'
import { PaperMessage } from './PaperMessage'

describe('hasLongLine', () => {
  it('detects a pasted line longer than the limit', () => {
    expect(hasLongLine('curta\n' + 'x'.repeat(120))).toBe(true)
    expect(hasLongLine('uma pergunta normal\ncom duas linhas')).toBe(false)
  })
})

describe('PaperMessage', () => {
  it('renders a long user line as scrollable preformatted text', () => {
    const { container } = render(
      <PaperMessage role="user" content={'"wsdl_prod": "' + 'a'.repeat(150) + '"'} />
    )
    expect(container.querySelector('pre')).not.toBeNull()
  })

  it('keeps short user messages as wrapped text', () => {
    const { container } = render(
      <PaperMessage role="user" content="pergunta curta" />
    )
    expect(container.querySelector('pre')).toBeNull()
  })
})
