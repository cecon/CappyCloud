import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { AdminWorkspace } from '../../api'
import { EMPTY_ZENDESK, zendeskPayload } from './formState'
import { ZendeskSection } from './ZendeskSection'

const WS = { zendesk_secret_set: true, zendesk_active: true } as AdminWorkspace

describe('zendeskPayload', () => {
  it('não manda secret vazio (mantém o cadastrado)', () => {
    const payload = zendeskPayload({ ...EMPTY_ZENDESK, apim_host: ' https://apimprod.totvs.com.br/api ', tag: 'x' })
    expect(payload.zendesk_apim_host).toBe('https://apimprod.totvs.com.br/api')
    expect('zendesk_consumer_secret' in payload).toBe(false)
    expect('zendesk_consumer_secret_clear' in payload).toBe(false)
  })

  it('manda o secret digitado ou o pedido de remover', () => {
    expect(zendeskPayload({ ...EMPTY_ZENDESK, consumer_secret: ' s ' }).zendesk_consumer_secret).toBe('s')
    const cleared = zendeskPayload({ ...EMPTY_ZENDESK, consumer_secret: 's', clear_secret: true })
    expect(cleared.zendesk_consumer_secret_clear).toBe(true)
    expect(cleared.zendesk_consumer_secret).toBeUndefined()
  })
})

describe('ZendeskSection', () => {
  it('mostra status e permite remover o secret cadastrado', () => {
    const onChange = vi.fn()
    render(<ZendeskSection editing={WS} value={{ ...EMPTY_ZENDESK, consumer_secret: 'abc' }} onChange={onChange} />)
    expect(screen.getByText('Ativo')).toBeTruthy()
    fireEvent.click(screen.getByLabelText(/Remover o secret/))
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ clear_secret: true, consumer_secret: '' }))
  })

  it('sem workspace salvo não mostra status nem remover', () => {
    render(<ZendeskSection editing={null} value={EMPTY_ZENDESK} onChange={() => {}} />)
    expect(screen.queryByText('Ativo')).toBeNull()
    expect(screen.queryByLabelText(/Remover o secret/)).toBeNull()
  })
})
