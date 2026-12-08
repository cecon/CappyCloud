'use strict'
// Requer git e caminhos POSIX (roda no container do sandbox ou em Linux):
//   node --test services/sandbox/tests/repo_handlers.test.js
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('fs')
const os = require('os')
const path = require('path')
const { execFileSync } = require('child_process')

const { fastForwardCheckout } = require('../repo_handlers')

const posix = process.platform !== 'win32'

function git(cwd, ...args) {
  return execFileSync('git', ['-C', cwd, '-c', 'user.email=t@t', '-c', 'user.name=t', ...args], { encoding: 'utf8' }).trim()
}

/** Remote + clone principal (como /repos/<slug>) + um segundo clone que publica commits novos. */
function scenario() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'cappy-repo-ff-'))
  const remote = path.join(root, 'remote.git')
  execFileSync('git', ['init', '--bare', '-b', 'main', remote])
  const main = path.join(root, 'PROTEUS')
  execFileSync('git', ['clone', remote, main], { stdio: 'ignore' })
  fs.writeFileSync(path.join(main, 'a.txt'), 'v1')
  git(main, 'add', '.')
  git(main, 'commit', '-m', 'v1')
  git(main, 'push', '-q', 'origin', 'main')
  const other = path.join(root, 'other')
  execFileSync('git', ['clone', remote, other], { stdio: 'ignore' })
  fs.writeFileSync(path.join(other, 'a.txt'), 'v2')
  git(other, 'commit', '-am', 'v2')
  git(other, 'push', '-q', 'origin', 'main')
  git(main, 'fetch', '-q', 'origin')
  return { root, main, locksDir: path.join(root, '.locks') }
}

test('avança o checkout até o upstream depois do fetch', { skip: !posix }, async () => {
  const s = scenario()
  const result = await fastForwardCheckout(s.main, 'PROTEUS', { locksDir: s.locksDir })
  assert.match(result, /^checkout em /)
  assert.equal(fs.readFileSync(path.join(s.main, 'a.txt'), 'utf8'), 'v2')
})

test('não mexe em clone com alteração local', { skip: !posix }, async () => {
  const s = scenario()
  fs.writeFileSync(path.join(s.main, 'a.txt'), 'editado')
  const result = await fastForwardCheckout(s.main, 'PROTEUS', { locksDir: s.locksDir })
  assert.equal(result, 'alterações locais, não avançou')
  assert.equal(fs.readFileSync(path.join(s.main, 'a.txt'), 'utf8'), 'editado')
})

test('não força quando o clone divergiu do upstream', { skip: !posix }, async () => {
  const s = scenario()
  fs.writeFileSync(path.join(s.main, 'b.txt'), 'local')
  git(s.main, 'add', '.')
  git(s.main, 'commit', '-m', 'local')
  const result = await fastForwardCheckout(s.main, 'PROTEUS', { locksDir: s.locksDir })
  assert.equal(result, 'não avançou')
  assert.equal(fs.readFileSync(path.join(s.main, 'a.txt'), 'utf8'), 'v1')
})

test('ignora checkout sem upstream', { skip: !posix }, async () => {
  const s = scenario()
  git(s.main, 'checkout', '-q', '--detach')
  assert.equal(await fastForwardCheckout(s.main, 'PROTEUS', { locksDir: s.locksDir }), 'sem upstream')
})
