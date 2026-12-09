'use strict'
// Patch do openclaude: marca cache_control nas chamadas chat_completions de modelos Claude.
//
// O proxy Lynn (OpenAI-compatível, repassa para a Anthropic) só cacheia o
// prompt quando a requisição marca cache_control, como na API da Anthropic.
// O shim do openclaude não marca nada nesse formato, e o log do uso bruto
// mostrou cache lido e gravado zerados em todas as chamadas: cada passo do
// agente pagava ~50k tokens a preço cheio. O patch marca o prompt de sistema e
// as duas últimas mensagens (a Anthropic aceita até 4 marcações) e deixa de
// comprimir o histórico de ferramentas, que reescrevia o meio do prefixo a
// cada turno e invalidaria o cache. CAPPYCLOUD_OPENAI_CACHE_CONTROL=0 desliga.
//   node /patch_openclaude_cache_control.js /openclaude/src/grpc/server.ts

const fs = require('fs')
const path = require('path')

const MARKER = 'CappyCloud claude cache_control'

const HELPERS = [
  `// ${MARKER}: o cache da Anthropic atrás de proxy OpenAI só liga com a marcação.`,
  'function cappycloudUsesClaudeCacheControl(',
  '  model: string | undefined,',
  '  transport: string,',
  '): boolean {',
  "  if (transport !== 'chat_completions') return false",
  "  if (process.env.CAPPYCLOUD_OPENAI_CACHE_CONTROL === '0') return false",
  "  return /claude/i.test(String(model ?? ''))",
  '}',
  '',
  'function cappycloudMarkCache(message: Record<string, unknown>): boolean {',
  "  const mark = { type: 'ephemeral' }",
  '  const content = message.content',
  "  if (typeof content === 'string') {",
  '    if (!content) return false',
  "    message.content = [{ type: 'text', text: content, cache_control: mark }]",
  '    return true',
  '  }',
  '  if (Array.isArray(content)) {',
  '    for (let i = content.length - 1; i >= 0; i--) {',
  '      const part = content[i] as Record<string, unknown> | null',
  "      if (part && part.type === 'text' && typeof part.text === 'string' && part.text) {",
  '        part.cache_control = mark',
  '        return true',
  '      }',
  '    }',
  '  }',
  '  return false',
  '}',
  '',
  'function cappycloudAddCacheControl(messages: Array<Record<string, unknown>>): void {',
  "  const system = messages.find(m => m.role === 'system')",
  '  if (system) cappycloudMarkCache(system)',
  '  let marked = 0',
  '  for (let i = messages.length - 1; i >= 0 && marked < 2; i--) {',
  "    if (messages[i].role === 'system') continue",
  '    if (cappycloudMarkCache(messages[i])) marked++',
  '  }',
  '}',
  '',
  '',
].join('\n')

const PATCHES = [
  {
    label: 'helpers',
    needle: 'export function prepareOpenAIRequest({\n',
    replacement: `${HELPERS}export function prepareOpenAIRequest({\n`,
  },
  {
    label: 'compressão',
    needle:
      '  const skipCompressionForPrefixCache = providerUsesImplicitPrefixCaching(\n' +
      '    runtimeShimContext.routeId,\n' +
      '    request.baseUrl,\n' +
      '  )\n',
    replacement:
      '  const skipCompressionForPrefixCache = providerUsesImplicitPrefixCaching(\n' +
      '    runtimeShimContext.routeId,\n' +
      '    request.baseUrl,\n' +
      '  ) || cappycloudUsesClaudeCacheControl(request.resolvedModel, effectiveTransport)\n',
  },
  {
    label: 'marcação',
    needle: '\n  return {\n    fastPath,\n',
    replacement:
      '\n  if (\n' +
      '    cappycloudUsesClaudeCacheControl(request.resolvedModel, effectiveTransport) &&\n' +
      '    Array.isArray(body.messages)\n' +
      '  ) {\n' +
      '    cappycloudAddCacheControl(body.messages as Array<Record<string, unknown>>)\n' +
      '  }\n' +
      '  return {\n    fastPath,\n',
  },
]

/** requestPreparation.ts: ``{ source, status }``; status é applied, present ou missing-<parte>. */
function patchRequestPreparationSource(source) {
  if (source.includes(MARKER)) return { source, status: 'present' }
  for (const { label, needle } of PATCHES) {
    if (source.split(needle).length !== 2) return { source, status: `missing-${label}` }
  }
  const patched = PATCHES.reduce(
    (current, { needle, replacement }) => current.replace(needle, () => replacement),
    source,
  )
  return { source: patched, status: 'applied' }
}

function main(grpcServerFile) {
  const file = path.join(
    path.dirname(grpcServerFile),
    '..',
    'services',
    'api',
    'openaiShim',
    'requestPreparation.ts',
  )
  const result = patchRequestPreparationSource(fs.readFileSync(file, 'utf8'))
  if (result.status === 'applied') fs.writeFileSync(file, result.source)
  console.log(`[env_init] claude cache_control patch: ${result.status}.`)
}

if (require.main === module) main(process.argv[2])

module.exports = { patchRequestPreparationSource, MARKER, HELPERS }
