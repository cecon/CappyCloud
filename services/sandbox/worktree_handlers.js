'use strict'
// ──────────────────────────────────────────────────────────────
// POST /worktree/* — ls-files, read-file, diff, push, current-branch
// Exporta `tryHandle(req, res, { json, readBody })` → true se tratou.
// ──────────────────────────────────────────────────────────────

const fs = require('fs')
const path = require('path')
const { execFile } = require('child_process')
const { promisify } = require('util')

const execFileAsync = promisify(execFile)
const { assertInsideSession, sessionRootInfo, workspaceRepoPath } = require('./session_paths')

function resolveSafeWorktree(raw) {
  if (!raw || typeof raw !== 'string') {
    throw new Error('worktree_path é obrigatório')
  }
  const resolved = path.resolve(raw.trim())
  // Aceita a raiz da sessão (legada ou de workspace) ou qualquer caminho dentro dela.
  try {
    return sessionRootInfo(resolved).root
  } catch {
    try {
      return assertInsideSession(resolved)
    } catch {
      throw new Error('worktree_path tem de estar numa sessão (/repos/sessions/ ou /repos/workspaces/<ws>/sessions/)')
    }
  }
}

// Leitura (ls-files, read-file, search) também aceita repos somente leitura do workspace.
function resolveReadableWorktree(raw) {
  try {
    return resolveSafeWorktree(raw)
  } catch (err) {
    try {
      return workspaceRepoPath(String(raw || '').trim())
    } catch {
      throw err
    }
  }
}

function resolveSafeFileInWorktree(worktreeRaw, relPath) {
  if (!relPath || typeof relPath !== 'string') {
    throw new Error('path é obrigatório')
  }
  if (relPath.includes('..') || path.isAbsolute(relPath)) {
    throw new Error('path inválido')
  }
  const wt = resolveReadableWorktree(worktreeRaw)
  const full = path.resolve(path.join(wt, relPath))
  const prefix = wt.endsWith('/') ? wt : wt + '/'
  if (full !== wt && !full.startsWith(prefix)) {
    throw new Error('path fora do worktree')
  }
  return full
}

// Anexo da conversa gravado na raiz da sessão, em anexos/<nome>, para o agente
// procurar nele com Grep/Read. Só a raiz da sessão (nunca repo do workspace) e
// só o nome do arquivo, sem subpastas.
function attachmentPathInSession(worktreeRaw, filename) {
  const root = resolveSafeWorktree(worktreeRaw)
  const name = path.basename(String(filename || '').replace(/\\/g, '/'))
  if (!name || name === '.' || name === '..' || name.startsWith('.')) {
    throw new Error('filename inválido')
  }
  return path.join(root, 'anexos', name)
}

async function resolveBaseRef(worktreePath, baseBranch) {
  const candidates = [
    `refs/remotes/origin/${baseBranch}`,
    `origin/${baseBranch}`,
    baseBranch,
  ]
  for (const candidate of candidates) {
    try {
      await execFileAsync('git', ['-C', worktreePath, 'rev-parse', '--verify', candidate], {
        timeout: 30_000,
        maxBuffer: 1024 * 1024,
      })
      return candidate
    } catch {}
  }
  return baseBranch
}

/**
 * Tenta tratar POST /worktree/*. Retorna true se tratou.
 * @param {import('http').IncomingMessage} req
 * @param {import('http').ServerResponse} res
 * @param {{ json: Function, readBody: Function }} helpers
 */
async function tryHandle(req, res, { json, readBody }) {
  if (req.method !== 'POST' || !req.url) return false
  const pathname = new URL(req.url, 'http://localhost').pathname

  if (pathname === '/worktree/ls-files') {
    try {
      const body = await readBody(req)
      const wt = resolveReadableWorktree(body.worktree_path)
      const { stdout } = await execFileAsync('git', ['-C', wt, 'ls-files'], {
        timeout: 120_000,
        maxBuffer: 50 * 1024 * 1024,
      })
      const raw = ((stdout || '') + '').trimEnd()
      const files = raw.split(/\r?\n/).map(l => l.trim()).filter(Boolean)
      await json(res, 200, { worktree_path: wt, files })
    } catch (err) {
      const detail = (err.stderr && String(err.stderr)) || err.message || String(err)
      console.error('[worktree/ls-files]', detail)
      await json(res, 500, { error: 'git ls-files falhou', detail })
    }
    return true
  }

  if (pathname === '/worktree/read-file') {
    try {
      const body = await readBody(req)
      const full = resolveSafeFileInWorktree(body.worktree_path, body.path || '')
      const content = fs.readFileSync(full, 'utf8')
      await json(res, 200, { path: body.path, content })
    } catch (err) {
      await json(res, (err.code === 'ENOENT' ? 404 : 500), {
        error: err.code === 'ENOENT' ? 'Ficheiro não encontrado' : 'Erro ao ler ficheiro',
        detail: err.message,
      })
    }
    return true
  }

  if (pathname === '/worktree/search') {
    const body = await readBody(req)
    try {
      const wt = resolveReadableWorktree(body.worktree_path)
      const query = String(body.query || '').trim()
      const limit = Math.max(1, Math.min(Number(body.limit || 20), 50))
      if (!query) {
        await json(res, 400, { error: 'query é obrigatório' })
        return true
      }
      const { stdout } = await execFileAsync(
        'rg',
        ['--line-number', '--ignore-case', '--fixed-strings', '--max-count', '3', '--', query, wt],
        { timeout: 45_000, maxBuffer: 2 * 1024 * 1024 },
      ).catch((err) => {
        if (err.code === 1) return { stdout: '' }
        throw err
      })
      const matches = String(stdout || '')
        .split(/\r?\n/)
        .filter(Boolean)
        .slice(0, limit)
        .map((line) => {
          const parts = line.split(':')
          const file = parts.shift() || ''
          const lineNo = Number(parts.shift() || 0)
          const rel = path.relative(wt, file)
          return {
            path: rel && !rel.startsWith('..') ? rel : file,
            line: lineNo,
            text: parts.join(':').trim().slice(0, 500),
          }
        })
      await json(res, 200, { worktree_path: wt, query, matches })
    } catch (err) {
      const detail = (err.stderr && String(err.stderr)) || err.message || String(err)
      console.error('[worktree/search]', detail)
      await json(res, 500, { error: 'busca no worktree falhou', detail })
    }
    return true
  }

  if (pathname === '/worktree/diff') {
    try {
      const body = await readBody(req)
      const baseBranch = (body.base_branch || 'main').trim()
      const wt = resolveSafeWorktree(body.worktree_path)
      const baseRef = await resolveBaseRef(wt, baseBranch)
      const { stdout } = await execFileAsync(
        'git',
        ['-C', wt, 'diff', `${baseRef}..HEAD`],
        { timeout: 120_000, maxBuffer: 50 * 1024 * 1024 },
      )
      const diffText = ((stdout || '') + '').toString()
      await json(res, 200, { diff_text: diffText, base_branch: baseBranch })
    } catch (err) {
      const detail = (err.stderr && String(err.stderr)) || err.message || String(err)
      console.error('[worktree/diff]', detail)
      await json(res, 500, { error: 'git diff falhou', detail })
    }
    return true
  }

  if (pathname === '/worktree/push-origin-head') {
    try {
      const body = await readBody(req)
      const wt = resolveSafeWorktree(body.worktree_path)
      await execFileAsync(
        'git',
        ['-C', wt, 'push', '--set-upstream', 'origin', 'HEAD', '--quiet'],
        { timeout: 120_000, maxBuffer: 10 * 1024 * 1024 },
      ).catch((e) => {
        console.warn('[worktree/push-origin-head]', e.message || e)
      })
      await json(res, 200, { ok: true })
    } catch (err) {
      await json(res, 500, { error: 'push falhou', detail: err.message })
    }
    return true
  }

  if (pathname === '/worktree/current-branch') {
    try {
      const body = await readBody(req)
      const wt = resolveSafeWorktree(body.worktree_path)
      const { stdout } = await execFileAsync(
        'git',
        ['-C', wt, 'rev-parse', '--abbrev-ref', 'HEAD'],
        { timeout: 60_000, maxBuffer: 1024 * 1024 },
      )
      const branch = ((stdout || '') + '').toString().trim()
      if (!branch) {
        await json(res, 500, { error: 'branch vazio' })
      } else {
        await json(res, 200, { branch })
      }
    } catch (err) {
      const detail = (err.stderr && String(err.stderr)) || err.message || String(err)
      await json(res, 500, { error: 'rev-parse falhou', detail })
    }
    return true
  }

  if (pathname === '/worktree/write-attachment') {
    try {
      const body = await readBody(req)
      const full = attachmentPathInSession(body.worktree_path, body.filename)
      fs.mkdirSync(path.dirname(full), { recursive: true })
      fs.writeFileSync(full, Buffer.from(String(body.content_base64 || ''), 'base64'))
      await json(res, 200, { path: full })
    } catch (err) {
      await json(res, 400, { error: 'Não foi possível gravar o anexo', detail: err.message })
    }
    return true
  }

  return false
}

module.exports = {
  tryHandle,
  resolveReadableWorktree,
  resolveSafeFileInWorktree,
  attachmentPathInSession,
}
