import { createRef } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { EXPANDED_CHROME_PX, COLLAPSED_MAX_PX, PromptTextarea } from './PromptTextarea'

function mockScrollHeight(px: number) {
  vi.spyOn(HTMLTextAreaElement.prototype, 'scrollHeight', 'get').mockReturnValue(px)
}

function renderBox(value: string) {
  const inputRef = createRef<HTMLTextAreaElement>()
  render(
    <PromptTextarea
      inputRef={inputRef}
      value={value}
      placeholder="Pergunte algo"
      disabled={false}
      onChange={() => {}}
      onPaste={() => {}}
      onKeyDown={() => {}}
    />,
  )
  return screen.getByPlaceholderText('Pergunte algo') as HTMLTextAreaElement
}

describe('PromptTextarea', () => {
  afterEach(() => vi.restoreAllMocks())

  it('cresce até a altura do texto quando cabe', () => {
    mockScrollHeight(120)
    const box = renderBox('prompt curto')
    expect(box.style.height).toBe('120px')
    expect(box.style.overflowY).toBe('hidden')
    expect(screen.queryByRole('button', { name: /expandir/i })).toBeNull()
  })

  it('para no limite recolhido, rola e mostra o botão de expandir', () => {
    mockScrollHeight(900)
    const box = renderBox('prompt modelo longo')
    expect(box.style.height).toBe(`${COLLAPSED_MAX_PX}px`)
    expect(box.style.overflowY).toBe('auto')
    expect(screen.getByRole('button', { name: /expandir/i })).toBeTruthy()
  })

  it('expande e recolhe pelo botão', () => {
    mockScrollHeight(900)
    vi.spyOn(window, 'innerHeight', 'get').mockReturnValue(1000)
    const box = renderBox('prompt modelo longo')

    fireEvent.click(screen.getByRole('button', { name: /expandir/i }))
    expect(box.style.height).toBe(`${1000 - EXPANDED_CHROME_PX}px`)

    fireEvent.click(screen.getByRole('button', { name: /recolher/i }))
    expect(box.style.height).toBe(`${COLLAPSED_MAX_PX}px`)
  })
})
