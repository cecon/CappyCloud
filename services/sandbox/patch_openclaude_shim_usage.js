'use strict'
// Patch do openclaude: uso e custo de todas as chamadas do shim OpenAI no done.
//
// Duas falhas apareceram com o cache do Lynn ligado (09/12/2026):
// - o shim zerava a gravação de cache (cache_creation_input_tokens: 0) mesmo
//   com o provedor informando, e a Cappy cobrava esses tokens a 1x em vez de
//   1,25x;
// - o done usa o uso do resultado do loop principal, que deixa de fora
//   chamadas fora dele (uma de 62k tokens de entrada e 5k de saída numa
//   pergunta), e a Cappy registrou US$ 1,11 contra US$ 1,76 cobrados.
//
// O patch lê a gravação de cache em cacheMetrics.ts e soma, por stream Chat,
// os tokens e o custo que o provedor devolve em cada chamada. A soma fica numa
// variável CAPPYCLOUD_ANTHROPIC_*, que o patch provider scope guarda no escopo
// da conversa (AsyncLocalStorage). No done, se a soma cobre pelo menos o uso do
// resultado, ela substitui o uso e vai junto o custo informado pelo provedor
// (campo 6 cost_usd, igual ao proto/openclaude.proto do CappyCloud).
//   node /patch_openclaude_shim_usage.js /openclaude/src/grpc/server.ts

const fs = require('fs')
const path = require('path')

const MARKER = 'CappyCloud shim usage totals'
const ENV_KEY = 'CAPPYCLOUD_ANTHROPIC_SHIM_USAGE'

const METRICS_NEEDLE =
  '  const fresh = rawInput >= cacheRead ? rawInput - cacheRead : rawInput\n' +
  '  const output =\n' +
  '    asNumber(u.output_tokens) || asNumber(u.completion_tokens)\n' +
  '  return {\n' +
  '    input_tokens: fresh,\n' +
  '    output_tokens: output,\n' +
  '    cache_creation_input_tokens: 0,\n' +
  '    cache_read_input_tokens: cacheRead,\n' +
  '  }\n'

const METRICS_REPLACEMENT =
  `  // ${MARKER}: gravação de cache do provedor e soma por conversa.\n` +
  '  // Só no formato OpenAI (prompt_tokens/input_tokens_details), em que o cache\n' +
  '  // está dentro do total; no formato Anthropic o input já vem sem ele.\n' +
  '  const cacheInsideInput =\n' +
  "    u.prompt_tokens !== undefined || u.input_tokens_details !== undefined\n" +
  '  const cacheWrite = !cacheInsideInput ? 0 :\n' +
  '    asNumber(u.cache_creation_input_tokens) ||\n' +
  "    asNumber(pickPath(raw, ['prompt_tokens_details', 'cache_write_tokens'])) ||\n" +
  "    asNumber(pickPath(raw, ['prompt_tokens_details', 'cache_creation_tokens'])) ||\n" +
  "    asNumber(pickPath(raw, ['input_tokens_details', 'cache_write_tokens']))\n" +
  '  const afterRead = rawInput >= cacheRead ? rawInput - cacheRead : rawInput\n' +
  '  const fresh = afterRead >= cacheWrite ? afterRead - cacheWrite : afterRead\n' +
  '  const cacheCreation = afterRead >= cacheWrite ? cacheWrite : 0\n' +
  '  const output =\n' +
  '    asNumber(u.output_tokens) || asNumber(u.completion_tokens)\n' +
  '  cappycloudAddShimUsage(raw, fresh + cacheRead + cacheCreation, output, cacheRead, cacheCreation, asNumber(u.cost))\n' +
  '  return {\n' +
  '    input_tokens: fresh,\n' +
  '    output_tokens: output,\n' +
  '    cache_creation_input_tokens: cacheCreation,\n' +
  '    cache_read_input_tokens: cacheRead,\n' +
  '  }\n'

const METRICS_HELPER_NEEDLE = 'export function buildAnthropicUsageFromRawUsage(\n'
const METRICS_HELPER = [
  `// ${MARKER}: soma do stream Chat atual (a variável só existe dentro de um).`,
  'function cappycloudAddShimUsage(',
  '  raw: RawUsage,',
  '  input: number,',
  '  output: number,',
  '  read: number,',
  '  write: number,',
  '  cost: number,',
  '): void {',
  '  try {',
  `    const current = process.env.${ENV_KEY}`,
  '    if (!current) return',
  '    const acc = JSON.parse(current)',
  '    // Alguns provedores repetem o mesmo usage em dois chunks do stream.',
  '    const signature = JSON.stringify(raw)',
  '    if (acc.last === signature) return',
  '    acc.last = signature',
  '    acc.calls = (acc.calls ?? 0) + 1',
  '    acc.input = (acc.input ?? 0) + input',
  '    acc.output = (acc.output ?? 0) + output',
  '    acc.read = (acc.read ?? 0) + read',
  '    acc.write = (acc.write ?? 0) + write',
  '    if (cost > 0) {',
  '      acc.cost = (acc.cost ?? 0) + cost',
  '      acc.costCalls = (acc.costCalls ?? 0) + 1',
  '    }',
  `    process.env.${ENV_KEY} = JSON.stringify(acc)`,
  '  } catch {}',
  '}',
  '',
  '',
].join('\n')

const SERVER_HELPER_NEEDLE = 'const MAX_SESSIONS = 1000\n'
const SERVER_HELPER = [
  'const MAX_SESSIONS = 1000',
  '',
  `// ${MARKER}: uso e custo somados pelo shim em todas as chamadas do stream.`,
  'function cappycloudShimDone(prompt: number, completion: number, read: number, write: number) {',
  '  const fromResult = {',
  '    prompt_tokens: prompt,',
  '    completion_tokens: completion,',
  '    cache_read_tokens: read,',
  '    cache_write_tokens: write,',
  '  }',
  '  try {',
  `    const acc = JSON.parse(process.env.${ENV_KEY} || '{}')`,
  '    // Só confia na soma quando ela cobre o resultado e não passa de 3x dele',
  '    // (provedor que repete usage cumulativo em todo chunk inflaria a soma).',
  '    if (!acc.calls || acc.input < prompt || (prompt > 0 && acc.input > prompt * 3)) return fromResult',
  '    return {',
  '      prompt_tokens: acc.input,',
  '      completion_tokens: Math.max(completion, acc.output ?? 0),',
  '      cache_read_tokens: acc.read ?? 0,',
  '      cache_write_tokens: acc.write ?? 0,',
  '      cost_usd: acc.costCalls === acc.calls ? acc.cost ?? 0 : 0,',
  '    }',
  '  } catch {',
  '    return fromResult',
  '  }',
  '}',
  '',
].join('\n')

const RESET_NEEDLE = '          let cappycloudCacheWriteTokens = 0\n'
const RESET_REPLACEMENT =
  '          let cappycloudCacheWriteTokens = 0\n' +
  `          // ${MARKER}: começa a soma deste pedido.\n` +
  `          process.env.${ENV_KEY} = '{}'\n`

const DONE_NEEDLE =
  '                prompt_tokens: promptTokens,\n' +
  '                completion_tokens: completionTokens,\n' +
  '                cache_read_tokens: cappycloudCacheReadTokens,\n' +
  '                cache_write_tokens: cappycloudCacheWriteTokens\n'
const DONE_REPLACEMENT =
  '                ...cappycloudShimDone(\n' +
  '                  promptTokens,\n' +
  '                  completionTokens,\n' +
  '                  cappycloudCacheReadTokens,\n' +
  '                  cappycloudCacheWriteTokens,\n' +
  '                ),\n'

const PROTO_NEEDLE = '  uint32 cache_write_tokens = 5;\n}'
const PROTO_REPLACEMENT =
  '  uint32 cache_write_tokens = 5;\n' + `  double cost_usd = 6; // ${MARKER}\n}`

function applyAll(source, parts) {
  if (source.includes(MARKER)) return { source, status: 'present' }
  for (const { label, needle } of parts) {
    if (source.split(needle).length !== 2) return { source, status: `missing-${label}` }
  }
  const patched = parts.reduce(
    (current, { needle, replacement }) => current.replace(needle, () => replacement),
    source,
  )
  return { source: patched, status: 'applied' }
}

/** cacheMetrics.ts do openclaude. */
function patchCacheMetricsSource(source) {
  return applyAll(source, [
    { label: 'helper', needle: METRICS_HELPER_NEEDLE, replacement: METRICS_HELPER + METRICS_HELPER_NEEDLE },
    { label: 'conversão', needle: METRICS_NEEDLE, replacement: METRICS_REPLACEMENT },
  ])
}

/** server.ts do gRPC (depois do patch de cache usage). */
function patchServerSource(source) {
  return applyAll(source, [
    { label: 'helper', needle: SERVER_HELPER_NEEDLE, replacement: SERVER_HELPER },
    { label: 'início', needle: RESET_NEEDLE, replacement: RESET_REPLACEMENT },
    { label: 'done', needle: DONE_NEEDLE, replacement: DONE_REPLACEMENT },
  ])
}

/** openclaude.proto do sandbox (depois do patch de cache usage). */
function patchProtoSource(source) {
  return applyAll(source, [{ label: 'proto', needle: PROTO_NEEDLE, replacement: PROTO_REPLACEMENT }])
}

function main(grpcServerFile) {
  const src = path.join(path.dirname(grpcServerFile), '..')
  const files = {
    metrics: [path.join(src, 'services', 'api', 'cacheMetrics.ts'), patchCacheMetricsSource],
    server: [grpcServerFile, patchServerSource],
    proto: [path.join(src, 'proto', 'openclaude.proto'), patchProtoSource],
  }
  const results = {}
  for (const [name, [file, patch]] of Object.entries(files)) {
    results[name] = { file, ...patch(fs.readFileSync(file, 'utf8')) }
  }
  const statuses = Object.entries(results).map(([name, r]) => `${name}=${r.status}`).join(' ')
  // As três partes andam juntas: sem uma delas o done mandaria campos sem soma ou sem proto.
  if (Object.values(results).some(r => r.status.startsWith('missing'))) {
    console.log(`[env_init] shim usage patch: ${statuses}, skipping.`)
    return
  }
  for (const r of Object.values(results)) {
    if (r.status === 'applied') fs.writeFileSync(r.file, r.source)
  }
  console.log(`[env_init] shim usage patch: ${statuses}.`)
}

if (require.main === module) main(process.argv[2])

module.exports = { patchCacheMetricsSource, patchServerSource, patchProtoSource, MARKER, ENV_KEY }
