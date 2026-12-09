'use strict'
//   node --test services/sandbox/tests/patch_openclaude_cache_control.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')

const { patchRequestPreparationSource, HELPERS } = require('../patch_openclaude_cache_control')

// Trecho com os mesmos needles do requestPreparation.ts do openclaude (commit 88baafe).
const SOURCE = [
  'export function prepareOpenAIRequest({',
  '}) {',
  '  const skipCompressionForPrefixCache = providerUsesImplicitPrefixCaching(',
  '    runtimeShimContext.routeId,',
  '    request.baseUrl,',
  '  )',
  '',
  '  return {',
  '    fastPath,',
  '  }',
  '}',
].join('\n')

// Tira as anotações de tipo dos helpers (Node 20 não executa TypeScript).
function helpersAsJs(env = {}) {
  const js = HELPERS.replace(/: string \| undefined/g, '')
    .replace(/transport: string/g, 'transport')
    .replace(/\): boolean \{/g, ') {')
    .replace(/\): void \{/g, ') {')
    .replace(/message: Record<string, unknown>/g, 'message')
    .replace(/messages: Array<Record<string, unknown>>/g, 'messages')
    .replace(/ as Record<string, unknown> \| null/g, '')
  const sandbox = { process: { env }, String }
  vm.runInNewContext(js, sandbox)
  return sandbox
}

test('aplica uma vez as três partes', () => {
  const first = patchRequestPreparationSource(SOURCE)
  assert.equal(first.status, 'applied')
  assert.match(first.source, /\) \|\| cappycloudUsesClaudeCacheControl\(request\.resolvedModel, effectiveTransport\)/)
  assert.match(first.source, /cappycloudAddCacheControl\(body\.messages/)
  assert.equal(patchRequestPreparationSource(first.source).status, 'present')
})

test('sem um dos needles não mexe no arquivo', () => {
  const result = patchRequestPreparationSource(SOURCE.replace('    fastPath,', '    other,'))
  assert.equal(result.status, 'missing-marcação')
  assert.equal(result.source, SOURCE.replace('    fastPath,', '    other,'))
})

test('só liga em chat_completions com modelo Claude e respeita o desligamento', () => {
  const h = helpersAsJs()
  assert.equal(h.cappycloudUsesClaudeCacheControl('claude-opus-5-5', 'chat_completions'), true)
  assert.equal(h.cappycloudUsesClaudeCacheControl('gpt-5.4', 'chat_completions'), false)
  assert.equal(h.cappycloudUsesClaudeCacheControl('claude-opus-5-5', 'responses'), false)
  const off = helpersAsJs({ CAPPYCLOUD_OPENAI_CACHE_CONTROL: '0' })
  assert.equal(off.cappycloudUsesClaudeCacheControl('claude-opus-5-5', 'chat_completions'), false)
})

test('marca o sistema e as duas últimas mensagens com texto', () => {
  const h = helpersAsJs()
  const messages = [
    { role: 'system', content: 'regras' },
    { role: 'user', content: 'pergunta' },
    { role: 'assistant', content: null, tool_calls: [{ id: 't1' }] },
    { role: 'tool', tool_call_id: 't1', content: 'resultado da ferramenta' },
    { role: 'user', content: [{ type: 'text', text: 'segue' }, { type: 'image_url', image_url: {} }] },
  ]
  h.cappycloudAddCacheControl(messages)

  const mark = { type: 'ephemeral' }
  assert.deepEqual(JSON.parse(JSON.stringify(messages[0].content)), [
    { type: 'text', text: 'regras', cache_control: mark },
  ])
  assert.equal(messages[1].content, 'pergunta')
  assert.equal(messages[2].content, null)
  assert.deepEqual(JSON.parse(JSON.stringify(messages[3].content)), [
    { type: 'text', text: 'resultado da ferramenta', cache_control: mark },
  ])
  assert.deepEqual(JSON.parse(JSON.stringify(messages[4].content[0].cache_control)), mark)
  assert.equal(messages[4].content[1].cache_control, undefined)
})
