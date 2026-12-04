import { afterEach, describe, expect, it, vi } from 'vitest'

import { attachToRun, fetchConversationRun, type StreamHandlers } from '../api'
import { fetchUntilAnswered } from '../pages/chat/useRunReattach'

function streamFromEvents(events: Array<Record<string, unknown>>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      for (const event of events) controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`))
      controller.close()
    },
  })
}

function handlers(overrides: Partial<StreamHandlers> = {}): StreamHandlers {
  return {
    onText: vi.fn(), onToolStart: vi.fn(), onToolResult: vi.fn(), onActionRequired: vi.fn(),
    onStatus: vi.fn(), onError: vi.fn(), ...overrides,
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('fetchConversationRun', () => {
  it('reads the active flag and treats failures as not running', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ active: true })))
    expect(await fetchConversationRun('t', 'c')).toBe(true)
    vi.stubGlobal('fetch', vi.fn(async () => new Response('x', { status: 404 })))
    expect(await fetchConversationRun('t', 'c')).toBe(false)
  })
})

describe('attachToRun', () => {
  it('replays the run from the start with GET and no message body', async () => {
    const fetchMock = vi.fn(async () =>
      new Response(streamFromEvents([
        { type: 'text', content: 'oi', cursor: 3 },
        { type: 'done', cursor: 4 },
      ])),
    )
    vi.stubGlobal('fetch', fetchMock)
    const onText = vi.fn()
    const onDone = vi.fn()

    await attachToRun('t', 'conv', handlers({ onText, onDone }))

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toContain('/api/conversations/conv/run/stream?cursor=0')
    expect(init.method).toBeUndefined()
    expect(init.body).toBeUndefined()
    expect(onText).toHaveBeenCalledWith('oi')
    expect(onDone).toHaveBeenCalledOnce()
  })
})

describe('fetchUntilAnswered', () => {
  it('polls until the run has saved its final answer', async () => {
    vi.useFakeTimers()
    const user = { id: 'u', role: 'user', content: 'p', created_at: '' }
    const answer = { id: 'a', role: 'assistant', content: 'r', created_at: '' }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json([user]))
      .mockResolvedValueOnce(Response.json([user, answer]))
    vi.stubGlobal('fetch', fetchMock)

    const pending = fetchUntilAnswered('t', 'conv')
    await vi.runAllTimersAsync()

    expect((await pending).at(-1)).toEqual(answer)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
})
