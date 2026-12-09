'use strict'
//   node --test services/sandbox/tests/patch_openclaude_shim_usage.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')

const {
  patchCacheMetricsSource,
  patchServerSource,
  patchProtoSource,
  ENV_KEY,
} = require('../patch_openclaude_shim_usage')

// Trechos com os mesmos needles do openclaude (commit 88baafe) depois dos
// patches de cache usage e raw usage log.
const METRICS = [
  'function asNumber(value) { return typeof value === "number" && Number.isFinite(value) ? value : 0 }',
  'function pickPath(usage, path) { let cur = usage; for (const k of path) cur = cur?.[k]; return cur }',
  'function extractCacheReadFromRawUsage(raw) {',
  '  return asNumber(raw?.cache_read_input_tokens) || asNumber(raw?.prompt_tokens_details?.cached_tokens)',
  '}',
  'export function buildAnthropicUsageFromRawUsage(',
  '  raw: RawUsage,',
  '): NormalizedShimUsage {',
  '  const cacheRead = extractCacheReadFromRawUsage(raw)',
  '  const u = (raw ?? {}) as Record<string, unknown>',
  '  const rawInput =',
  '    asNumber(u.input_tokens) || asNumber(u.prompt_tokens)',
  '  const fresh = rawInput >= cacheRead ? rawInput - cacheRead : rawInput',
  '  const output =',
  '    asNumber(u.output_tokens) || asNumber(u.completion_tokens)',
  '  return {',
  '    input_tokens: fresh,',
  '    output_tokens: output,',
  '    cache_creation_input_tokens: 0,',
  '    cache_read_input_tokens: cacheRead,',
  '  }',
  '}',
].join('\n')

const SERVER = [
  'const MAX_SESSIONS = 1000',
  'function handle(result, call) {',
  '          let promptTokens = 0',
  '          let completionTokens = 0',
  '          let cappycloudCacheReadTokens = 0',
  '          let cappycloudCacheWriteTokens = 0',
  '          result.run()',
  '          promptTokens = result.prompt',
  '          completionTokens = result.completion',
  '          cappycloudCacheReadTokens = result.read',
  '            call.write({',
  '              done: {',
  '                prompt_tokens: promptTokens,',
  '                completion_tokens: completionTokens,',
  '                cache_read_tokens: cappycloudCacheReadTokens,',
  '                cache_write_tokens: cappycloudCacheWriteTokens',
  '              }',
  '            })',
  '}',
].join('\n')

const PROTO = [
  'message FinalResponse {',
  '  uint32 cache_read_tokens  = 4; // CappyCloud cache usage',
  '  uint32 cache_write_tokens = 5;',
  '}',
].join('\n')

// Tira a sintaxe TypeScript dos trechos para executar no Node 20.
function asJs(source) {
  return source
    .replace(/export function/g, 'function')
    .replace(/raw: RawUsage/g, 'raw')
    .replace(/\): NormalizedShimUsage \{/g, ') {')
    .replace(/ as Record<string, unknown>/g, '')
    .replace(/: number/g, '')
    .replace(/\): void \{/g, ') {')
}

// Usage real do proxy Lynn (09/12/2026), sem o resto dos campos.
const LYNN_FIRST = {
  completion_tokens: 400,
  prompt_tokens: 50274,
  prompt_tokens_details: { cached_tokens: 0, cache_write_tokens: 50270 },
  cost: 0.259366,
  cache_creation_input_tokens: 50270,
  cache_read_input_tokens: 0,
}
const LYNN_SECOND = {
  completion_tokens: 439,
  prompt_tokens: 57446,
  prompt_tokens_details: { cached_tokens: 50270, cache_write_tokens: 7174 },
  cost: 0.054712,
  cache_creation_input_tokens: 7174,
  cache_read_input_tokens: 50270,
}

test('aplica uma vez em cada arquivo', () => {
  for (const [patch, source] of [
    [patchCacheMetricsSource, METRICS],
    [patchServerSource, SERVER],
    [patchProtoSource, PROTO],
  ]) {
    const first = patch(source)
    assert.equal(first.status, 'applied')
    assert.equal(patch(first.source).status, 'present')
  }
  assert.match(patchProtoSource(PROTO).source, /double cost_usd = 6;/)
  assert.equal(patchServerSource('const x = 1').status, 'missing-helper')
})

test('shim separa a gravação de cache e soma as chamadas do stream', () => {
  const env = { [ENV_KEY]: '{}' }
  const ctx = { process: { env }, JSON, console }
  vm.runInNewContext(asJs(patchCacheMetricsSource(METRICS).source), ctx)

  const first = ctx.buildAnthropicUsageFromRawUsage(LYNN_FIRST)
  assert.deepEqual({ ...first }, {
    input_tokens: 4,
    output_tokens: 400,
    cache_creation_input_tokens: 50270,
    cache_read_input_tokens: 0,
  })
  ctx.buildAnthropicUsageFromRawUsage(LYNN_FIRST) // chunk repetido não conta de novo
  ctx.buildAnthropicUsageFromRawUsage(LYNN_SECOND)

  const acc = JSON.parse(env[ENV_KEY])
  assert.equal(acc.calls, 2)
  assert.equal(acc.input, 50274 + 57446)
  assert.equal(acc.output, 839)
  assert.equal(acc.read, 50270)
  assert.equal(acc.write, 50270 + 7174)
  assert.equal(acc.costCalls, 2)
  assert.ok(Math.abs(acc.cost - 0.314078) < 1e-9)
})

test('fora de um stream Chat não guarda nada', () => {
  const env = {}
  const ctx = { process: { env }, JSON, console }
  vm.runInNewContext(asJs(patchCacheMetricsSource(METRICS).source), ctx)
  ctx.buildAnthropicUsageFromRawUsage(LYNN_FIRST)
  assert.equal(env[ENV_KEY], undefined)
})

function runServer(accumulated, result) {
  const env = {}
  const ctx = { process: { env }, JSON, Math, module: {} }
  vm.runInNewContext(`${asJs(patchServerSource(SERVER).source)}\nmodule.exports = handle`, ctx)
  const written = []
  ctx.module.exports(
    { ...result, run: () => { if (accumulated) env[ENV_KEY] = JSON.stringify(accumulated) } },
    { write: (msg) => written.push(msg) },
  )
  return JSON.parse(JSON.stringify(written[0].done))
}

test('done usa a soma do shim e o custo do provedor quando ela cobre o resultado', () => {
  const done = runServer(
    { calls: 12, input: 761003, output: 10369, read: 469375, write: 291598, cost: 1.7594, costCalls: 12 },
    { prompt: 698927, completion: 5060, read: 469375 },
  )
  assert.deepEqual(done, {
    prompt_tokens: 761003,
    completion_tokens: 10369,
    cache_read_tokens: 469375,
    cache_write_tokens: 291598,
    cost_usd: 1.7594,
  })
})

test('done sem custo quando alguma chamada não trouxe custo', () => {
  const done = runServer(
    { calls: 3, input: 3000, output: 30, read: 0, write: 0, cost: 0.2, costCalls: 2 },
    { prompt: 3000, completion: 30, read: 0 },
  )
  assert.equal(done.cost_usd, 0)
  assert.equal(done.prompt_tokens, 3000)
})

test('done fica com o resultado sem soma, com soma menor ou inflada', () => {
  const result = { prompt: 1000, completion: 10, read: 400 }
  const fromResult = { prompt_tokens: 1000, completion_tokens: 10, cache_read_tokens: 400, cache_write_tokens: 0 }
  assert.deepEqual(runServer(null, result), fromResult)
  assert.deepEqual(runServer({ calls: 1, input: 900, output: 10 }, result), fromResult)
  assert.deepEqual(runServer({ calls: 9, input: 5000, output: 90 }, result), fromResult)
})
