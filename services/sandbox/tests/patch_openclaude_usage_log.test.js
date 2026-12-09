'use strict'
//   node --test services/sandbox/tests/patch_openclaude_usage_log.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')

const { patchCacheMetricsSource } = require('../patch_openclaude_usage_log')

// Trecho com o mesmo needle do cacheMetrics.ts do openclaude (commit 88baafe).
const SOURCE = [
  'export function buildAnthropicUsageFromRawUsage(',
  '  raw: RawUsage,',
  '): NormalizedShimUsage {',
  '  return { input_tokens: raw?.prompt_tokens ?? 0 }',
  '}',
].join('\n')

function run(source, raw, env) {
  // Tira os tipos e o export para executar o trecho como JS.
  const js = source
    .replace('export function', 'function')
    .replace('raw: RawUsage', 'raw')
    .replace('): NormalizedShimUsage {', ') {')
  const logs = []
  const sandbox = {
    console: { log: (line) => logs.push(line) },
    process: { env },
    URL,
    JSON,
    out: null,
    raw,
  }
  vm.runInNewContext(`${js}\nout = buildAnthropicUsageFromRawUsage(raw)`, sandbox)
  return { out: sandbox.out, logs }
}

test('aplica uma vez e loga o uso bruto com o host do provedor', () => {
  const first = patchCacheMetricsSource(SOURCE)
  assert.equal(first.status, 'applied')
  assert.equal(patchCacheMetricsSource(first.source).status, 'present')

  const { out, logs } = run(
    first.source,
    { prompt_tokens: 38000, cache_read_input_tokens: 30000 },
    { OPENAI_BASE_URL: 'https://proxy.example.com/v1', OPENAI_API_KEY: 'segredo' },
  )
  assert.equal(out.input_tokens, 38000)
  assert.equal(logs.length, 1)
  assert.match(logs[0], /^\[OpenAIShim\] raw usage host=proxy\.example\.com /)
  assert.match(logs[0], /"cache_read_input_tokens":30000/)
  assert.doesNotMatch(logs[0], /segredo/)
})

test('sem base url ou sem usage não quebra a conversão', () => {
  const { source } = patchCacheMetricsSource(SOURCE)
  assert.equal(run(source, { prompt_tokens: 5 }, {}).logs[0], '[OpenAIShim] raw usage host= {"prompt_tokens":5}')
  assert.deepEqual(run(source, undefined, {}).logs, [])
})

test('sem o needle não mexe no arquivo', () => {
  const result = patchCacheMetricsSource('const x = 1')
  assert.equal(result.status, 'missing')
  assert.equal(result.source, 'const x = 1')
})
