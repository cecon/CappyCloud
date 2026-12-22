'use strict'
// Precisa de git, flock e python3 (roda no container do sandbox):
//   node --test services/sandbox/tests/artifact_import_handler.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const { execFileSync } = require('child_process')

const handler = require('../artifact_import_handler')

const posix = process.platform !== 'win32'
const injectToken = (url) => url
const RULES = {
  rules: [
    { source: 'ARTEFATOS/PROTHEUS', target: 'NFSE/PROTHEUS', mode: 'upsert' },
    { source: 'ARTEFATOS/TSS', target: 'ABRASF/TSS', mode: 'update_only' },
  ],
  ignore: ['$tf'],
}
let counter = 0

function git(cwd, ...args) {
  return execFileSync('git', ['-C', cwd, ...args], { encoding: 'utf8' }).trim()
}

/** Remoto bare com main (NFSE/PROTHEUS/a.prw, ABRASF/TSS/x.prx) e clone em <root>/proteus. */
function setup() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'cappy-ai-'))
  const remote = path.join(base, 'remote.git')
  const seed = path.join(base, 'seed')
  const reposRoot = path.join(base, 'repos')
  execFileSync('git', ['init', '--quiet', '--bare', '--initial-branch=main', remote])
  execFileSync('git', ['init', '--quiet', '--initial-branch=main', seed])
  fs.mkdirSync(path.join(seed, 'NFSE/PROTHEUS'), { recursive: true })
  fs.mkdirSync(path.join(seed, 'ABRASF/TSS'), { recursive: true })
  fs.writeFileSync(path.join(seed, 'NFSE/PROTHEUS/a.prw'), 'velho\r\n')
  fs.writeFileSync(path.join(seed, 'ABRASF/TSS/x.prx'), 'x\r\n')
  fs.writeFileSync(path.join(seed, '.gitattributes'), '* -text\n')
  git(seed, 'add', '-A')
  git(seed, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '--quiet', '-m', 'inicial')
  git(seed, 'push', '--quiet', remote, 'main')
  fs.mkdirSync(reposRoot)
  execFileSync('git', ['clone', '--quiet', remote, path.join(reposRoot, 'proteus')])
  return { base, remote, seed, reposRoot, clone: path.join(reposRoot, 'proteus') }
}

function zipWith(env, files) {
  const id = `00000000-0000-4000-8000-${String(++counter).padStart(12, '0')}`
  const p = handler.paths(env.reposRoot, 'proteus', id)
  fs.mkdirSync(p.dir, { recursive: true })
  execFileSync('python3', ['-c', [
    'import json, sys, zipfile',
    'z = zipfile.ZipFile(sys.argv[1], "w")',
    '[z.writestr(k, v) for k, v in json.loads(sys.argv[2]).items()]',
    'z.close()',
  ].join('\n'), p.zip, JSON.stringify(files)])
  return id
}

function preview(env, id, extra = {}) {
  return handler.preview({ reposRoot: env.reposRoot, slug: 'proteus', id, injectToken, config: { ...RULES, branch: 'main', clone_url: env.remote, ...extra } })
}

function apply(env, id) {
  return handler.apply({
    reposRoot: env.reposRoot, slug: 'proteus', id, injectToken,
    body: { message: 'Atualiza artefatos a partir do A.zip (25/11/2026)', author_name: 'alef', author_email: 'alef@totvs.com', clone_url: env.remote },
  })
}

test('parseNameStatus separa novos e alterados', () => {
  assert.deepEqual(handler.parseNameStatus('A\0n/a.prw\0M\0n/b.prw\0'), { added: ['n/a.prw'], modified: ['n/b.prw'] })
  assert.deepEqual(handler.parseNameStatus(''), { added: [], modified: [] })
})

test('prévia, commit e push no remoto; clone avança', { skip: !posix }, async () => {
  const env = setup()
  const id = zipWith(env, {
    'ARTEFATOS/PROTHEUS/a.prw': 'novo\r\n',
    'ARTEFATOS/PROTHEUS/b.prw': 'b\r\n',
    'ARTEFATOS/TSS/x.prx': 'x2\r\n',
    'ARTEFATOS/TSS/y.prx': 'y\r\n',
    'ARTEFATOS/PROTHEUS/$tf/1/cache': 'c',
  })

  const result = await preview(env, id)

  assert.equal(result.status, 'previewed')
  assert.deepEqual(result.added, { total: 1, files: ['NFSE/PROTHEUS/b.prw'] })
  assert.deepEqual(result.modified, { total: 2, files: ['ABRASF/TSS/x.prx', 'NFSE/PROTHEUS/a.prw'] })
  assert.equal(result.summary.ignored, 1)
  assert.equal(result.summary.skipped_missing, 1)
  // O clone das conversas não muda na prévia.
  assert.equal(fs.readFileSync(path.join(env.clone, 'NFSE/PROTHEUS/a.prw'), 'utf8'), 'velho\r\n')

  const applied = await apply(env, id)

  assert.equal(applied.status, 'applied')
  assert.equal(git(env.remote, 'rev-parse', 'main'), applied.commit_sha)
  assert.equal(git(env.remote, 'log', '-1', '--format=%an <%ae>|%s', 'main'), 'alef <alef@totvs.com>|Atualiza artefatos a partir do A.zip (25/11/2026)')
  assert.equal(git(env.remote, 'show', 'main:NFSE/PROTHEUS/a.prw'), 'novo\r\n'.trim())
  assert.equal(fs.readFileSync(path.join(env.clone, 'NFSE/PROTHEUS/a.prw'), 'utf8'), 'novo\r\n')
  assert.equal(applied.warning, null)
  assert.equal(fs.existsSync(handler.paths(env.reposRoot, 'proteus', id).dir), false)
  await assert.rejects(apply(env, id), (err) => err.status === 410)
})

test('zip sem mudança não deixa prévia pendente', { skip: !posix }, async () => {
  const env = setup()
  const id = zipWith(env, { 'ARTEFATOS/PROTHEUS/a.prw': 'velho\r\n' })

  const result = await preview(env, id)

  assert.equal(result.status, 'no_changes')
  assert.equal(fs.existsSync(handler.paths(env.reposRoot, 'proteus', id).dir), false)
})

test('main andou depois da prévia: push recusado sem forçar', { skip: !posix }, async () => {
  const env = setup()
  const id = zipWith(env, { 'ARTEFATOS/PROTHEUS/b.prw': 'b' })
  await preview(env, id)
  fs.writeFileSync(path.join(env.seed, 'outro.txt'), 'o')
  git(env.seed, 'add', '-A')
  git(env.seed, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '--quiet', '-m', 'outro')
  git(env.seed, 'push', '--quiet', env.remote, 'main')
  const before = git(env.remote, 'rev-parse', 'main')

  await assert.rejects(apply(env, id), (err) => err.status === 409 && /mudou/.test(err.message))
  assert.equal(git(env.remote, 'rev-parse', 'main'), before)
})

test('zip slip é recusado e a prévia é limpa', { skip: !posix }, async () => {
  const env = setup()
  const id = zipWith(env, { 'ARTEFATOS/PROTHEUS/../../../fora.txt': 'x' })

  await assert.rejects(preview(env, id), (err) => err.status === 422 && /'\.\.'/.test(err.message))
  assert.equal(fs.existsSync(handler.paths(env.reposRoot, 'proteus', id).dir), false)
  assert.equal(git(env.clone, 'worktree', 'list').split('\n').length, 1)
})

test('repositório não clonado e branch inválida', { skip: !posix }, async () => {
  const env = setup()
  const id = zipWith(env, { 'ARTEFATOS/PROTHEUS/b.prw': 'b' })
  await assert.rejects(
    handler.preview({ reposRoot: env.reposRoot, slug: 'nada', id, injectToken, config: RULES }),
    (err) => err.status === 409,
  )
  await assert.rejects(preview(env, id, { branch: '--upload-pack=x' }), (err) => err.status === 400)
})

test('descarta e limpa prévias com mais de 24 h', { skip: !posix }, async () => {
  const env = setup()
  const id = zipWith(env, { 'ARTEFATOS/PROTHEUS/b.prw': 'b' })
  await preview(env, id)

  assert.equal(await handler.pruneStale(env.reposRoot), 0)
  assert.equal(await handler.pruneStale(env.reposRoot, undefined, Date.now() + 25 * 3600_000), 1)
  assert.equal(fs.existsSync(handler.paths(env.reposRoot, 'proteus', id).dir), false)
  assert.equal(git(env.clone, 'worktree', 'list').split('\n').length, 1)
})
