'use strict'
// Patch do openclaude: loga o uso bruto que o provedor OpenAI-compatível devolve.
//
// O shim converte o ``usage`` do provedor para o formato da Anthropic e só
// reconhece o cache em campos conhecidos (prompt_tokens_details.cached_tokens,
// cached_tokens, prompt_cache_hit_tokens...). O proxy Lynn cobra com cache, mas
// chega aqui com cache zerado, e a Cappy precifica tudo a preço cheio. O log
// mostra os campos que o provedor manda de fato. Só números de tokens e o host
// do provedor; nunca a chave.
//   node /patch_openclaude_usage_log.js /openclaude/src/grpc/server.ts

const fs = require('fs')
const path = require('path')

const MARKER = 'CappyCloud raw usage log'

const NEEDLE =
  'export function buildAnthropicUsageFromRawUsage(\n' +
  '  raw: RawUsage,\n' +
  '): NormalizedShimUsage {\n'

const REPLACEMENT =
  NEEDLE +
  `  // ${MARKER}: campos reais do provedor, para conferir o cache.\n` +
  '  try {\n' +
  "    let host = ''\n" +
  '    try {\n' +
  "      host = new URL(process.env.OPENAI_BASE_URL || '').host\n" +
  '    } catch {}\n' +
  '    if (raw && typeof raw === \'object\') {\n' +
  '      console.log(`[OpenAIShim] raw usage host=${host} ${JSON.stringify(raw).slice(0, 800)}`)\n' +
  '    }\n' +
  '  } catch {}\n'

/** cacheMetrics.ts: ``{ source, status }``; status é applied, present ou missing. */
function patchCacheMetricsSource(source) {
  if (source.includes(MARKER)) return { source, status: 'present' }
  if (!source.includes(NEEDLE)) return { source, status: 'missing' }
  return { source: source.replace(NEEDLE, () => REPLACEMENT), status: 'applied' }
}

function main(grpcServerFile) {
  const file = path.join(path.dirname(grpcServerFile), '..', 'services', 'api', 'cacheMetrics.ts')
  const result = patchCacheMetricsSource(fs.readFileSync(file, 'utf8'))
  if (result.status === 'applied') fs.writeFileSync(file, result.source)
  console.log(`[env_init] raw usage log patch: ${result.status}.`)
}

if (require.main === module) main(process.argv[2])

module.exports = { patchCacheMetricsSource, MARKER }
