'use strict'
// node --test services/sandbox/tests/worktree_attachments.test.js  (Linux: caminhos POSIX)
const test = require('node:test')
const assert = require('node:assert/strict')

const { attachmentPathInSession } = require('../worktree_handlers')

const SESSION = '/repos/workspaces/protheus-azure-sped/sessions/2c7aa4ee6fb5'

test('grava o anexo em anexos/ na raiz da sessão', () => {
  assert.equal(attachmentPathInSession(SESSION, 'sped_nov_2026.txt'), `${SESSION}/anexos/sped_nov_2026.txt`)
})

test('ignora subpastas e barras invertidas no nome', () => {
  assert.equal(attachmentPathInSession(SESSION, '../../etc/passwd'), `${SESSION}/anexos/passwd`)
  assert.equal(attachmentPathInSession(SESSION, 'C:\\temp\\sped.txt'), `${SESSION}/anexos/sped.txt`)
})

test('recusa nome vazio ou oculto e caminho fora de sessão', () => {
  assert.throws(() => attachmentPathInSession(SESSION, ''))
  assert.throws(() => attachmentPathInSession(SESSION, '.env'))
  assert.throws(() => attachmentPathInSession('/etc', 'a.txt'))
  assert.throws(() => attachmentPathInSession('/repos/workspaces/protheus-azure-sped/repos/PROTEUS', 'a.txt'))
})
