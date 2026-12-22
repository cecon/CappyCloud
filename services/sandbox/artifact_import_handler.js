'use strict'
// Importação de zip de artefatos para um repositório espelho (spec 024).
//
//   POST   /repos/:slug/artifact-imports/:id          → prévia (corpo = zip)
//   POST   /repos/:slug/artifact-imports/:id/apply    → commit + push
//   DELETE /repos/:slug/artifact-imports/:id          → descarta a prévia
//
// A prévia roda num worktree próprio (/repos/.artifact-imports/<id>/wt), criado a
// partir de origin/<branch> recém-baixado: o clone usado pelas conversas não muda
// até o push dar certo. O zip é aplicado por artifact_import.py (regras, $tf, caixa,
// zip slip). O cabeçalho X-Artifact-Import leva, em base64, o JSON
// { rules, ignore, branch, clone_url, token, provider_type }.

const fs = require('fs')
const path = require('path').posix
const { execFile } = require('child_process')
const { promisify } = require('util')
const { redactCredentials } = require('./git_urls')

const run = promisify(execFile)
const ROUTE = /^\/repos\/([A-Za-z0-9._-]+)\/artifact-imports\/([0-9a-f-]{36})(\/apply)?$/
const MAX_BYTES = Number(process.env.ARTIFACT_IMPORT_MAX_BYTES) || 210 * 1024 * 1024
const MAX_LIST = 500
const STALE_MS = 24 * 3600_000
const SCRIPT = path.join(__dirname.replace(/\\/g, '/'), 'artifact_import.py')
const BRANCH = /^[A-Za-z0-9._/-]{1,200}$/
const GIT_ENV = { ...process.env, GIT_TERMINAL_PROMPT: '0' }

class ImportError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

function paths(reposRoot, slug, id) {
  const dir = path.join(reposRoot, '.artifact-imports', id)
  return {
    clone: path.join(reposRoot, slug),
    lock: path.join(reposRoot, '.locks', `${slug}.lock`),
    dir,
    wt: path.join(dir, 'wt'),
    zip: path.join(dir, 'upload.zip'),
    rules: path.join(dir, 'rules.json'),
    meta: path.join(dir, 'meta.json'),
  }
}

function safeBranch(branch) {
  const value = String(branch || '').trim()
  if (!BRANCH.test(value) || value.includes('..') || value.startsWith('-')) throw new ImportError(400, `branch inválida: ${branch}`)
  return value
}

function gitError(err) {
  return redactCredentials(String(err.stderr || err.stdout || err.message || err).trim()).slice(-800)
}

/** Lista "A\0path\0M\0path\0" do `git diff --name-status -z`. */
function parseNameStatus(output) {
  const parts = String(output || '').split('\0').filter(Boolean)
  const changes = { added: [], modified: [] }
  for (let i = 0; i + 1 < parts.length; i += 2) {
    const kind = parts[i][0] === 'A' ? 'added' : 'modified'
    changes[kind].push(parts[i + 1])
  }
  return changes
}

function capped(list) {
  return { total: list.length, files: list.slice(0, MAX_LIST) }
}

async function removeImport(p, exec = run) {
  if (fs.existsSync(p.wt) && fs.existsSync(path.join(p.clone, '.git'))) {
    await exec('git', ['-C', p.clone, 'worktree', 'remove', '--force', p.wt], { timeout: 60_000 }).catch(() => {})
  }
  fs.rmSync(p.dir, { recursive: true, force: true })
  if (fs.existsSync(path.join(p.clone, '.git'))) {
    await exec('git', ['-C', p.clone, 'worktree', 'prune'], { timeout: 30_000 }).catch(() => {})
  }
}

/** Apaga prévias esquecidas (mais de 24 h). */
async function pruneStale(reposRoot, exec = run, now = Date.now()) {
  const root = path.join(reposRoot, '.artifact-imports')
  if (!fs.existsSync(root)) return 0
  let removed = 0
  for (const id of fs.readdirSync(root)) {
    const dir = path.join(root, id)
    let meta = {}
    try { meta = JSON.parse(fs.readFileSync(path.join(dir, 'meta.json'), 'utf8')) } catch {}
    const created = Date.parse(meta.created_at || '') || fs.statSync(dir).mtimeMs
    if (now - created < STALE_MS) continue
    await removeImport({ ...paths(reposRoot, meta.slug || '_', id), dir }, exec)
    removed += 1
  }
  return removed
}

function saveUpload(req, file, limit = MAX_BYTES) {
  return new Promise((resolve, reject) => {
    let size = 0
    let over = false
    const out = fs.createWriteStream(file)
    req.on('data', (chunk) => {
      size += chunk.length
      if (size > limit && !over) {
        // Para de gravar, mas lê o resto do corpo para conseguir responder 413.
        over = true
        req.unpipe(out)
        out.destroy()
        req.resume()
      }
    })
    req.on('end', () => {
      if (over) reject(new ImportError(413, `zip maior que o limite de ${Math.round(limit / 1024 / 1024)} MB`))
    })
    req.pipe(out)
    out.on('finish', () => { if (!over) resolve(size) })
    out.on('error', (err) => { if (!over) reject(err) })
    req.on('error', reject)
  })
}

function decodeConfig(header) {
  try {
    return JSON.parse(Buffer.from(String(header || ''), 'base64').toString('utf8'))
  } catch {
    throw new ImportError(400, 'cabeçalho X-Artifact-Import inválido')
  }
}

/** Prévia: aplica o zip (já salvo em p.zip) num worktree de origin/<branch>. */
async function preview({ reposRoot = '/repos', slug, id, config, injectToken, exec = run }) {
  const p = paths(reposRoot, slug, id)
  if (!fs.existsSync(path.join(p.clone, '.git'))) throw new ImportError(409, `repositório ${slug} não está clonado no sandbox`)
  const branch = safeBranch(config.branch || 'main')
  const remote = config.clone_url ? injectToken(config.clone_url, config.token || '', config.provider_type || '') : 'origin'
  const locked = (args, timeout) => exec('flock', ['-w', '600', p.lock, 'git', '-C', p.clone, ...args], { env: GIT_ENV, timeout })
  fs.mkdirSync(path.dirname(p.lock), { recursive: true })
  fs.writeFileSync(p.rules, JSON.stringify({ rules: config.rules, ignore: config.ignore || [] }))
  fs.writeFileSync(p.meta, JSON.stringify({ slug, branch, created_at: new Date().toISOString() }))
  try {
    await locked(['fetch', '--quiet', remote, `+refs/heads/${branch}:refs/remotes/origin/${branch}`], 300_000)
    await locked(['worktree', 'add', '--detach', '--quiet', p.wt, `refs/remotes/origin/${branch}`], 300_000)
  } catch (err) {
    await removeImport(p, exec)
    throw new ImportError(502, `não foi possível preparar o repositório: ${gitError(err)}`)
  }
  let summary, diff, head
  try {
    try {
      const { stdout } = await exec('python3', [SCRIPT, p.zip, p.wt, p.rules], { timeout: 600_000, maxBuffer: 10 * 1024 * 1024 })
      summary = JSON.parse(stdout)
    } catch (err) {
      let message = gitError(err)
      try { message = JSON.parse(err.stdout).error || message } catch {}
      throw new ImportError(422, message)
    }
    fs.rmSync(p.zip, { force: true })
    await exec('git', ['-C', p.wt, 'add', '-A'], { timeout: 300_000 })
    diff = (await exec('git', ['-C', p.wt, 'diff', '--cached', '--name-status', '--no-renames', '-z'], {
      timeout: 120_000, maxBuffer: 50 * 1024 * 1024,
    })).stdout
    head = (await exec('git', ['-C', p.wt, 'rev-parse', 'HEAD'], { timeout: 10_000 })).stdout
  } catch (err) {
    await removeImport(p, exec)
    throw err
  }
  const changes = parseNameStatus(diff)
  const empty = changes.added.length + changes.modified.length === 0
  if (empty) await removeImport(p, exec)
  return {
    status: empty ? 'no_changes' : 'previewed',
    base_commit: head.trim(),
    branch,
    summary,
    added: capped(changes.added),
    modified: capped(changes.modified),
  }
}

/** Commit e push da prévia; depois avança o clone principal (só fast-forward). */
async function apply({ reposRoot = '/repos', slug, id, body, injectToken, exec = run }) {
  const p = paths(reposRoot, slug, id)
  if (!fs.existsSync(p.wt) || !fs.existsSync(p.meta)) throw new ImportError(410, 'prévia expirada ou já finalizada; envie o zip de novo')
  const meta = JSON.parse(fs.readFileSync(p.meta, 'utf8'))
  const branch = safeBranch(meta.branch)
  const message = String(body.message || '').trim()
  if (!message) throw new ImportError(400, 'mensagem de commit vazia')
  const author = `${String(body.author_name || 'CappyCloud').replace(/[<>\n]/g, '')} <${String(body.author_email || 'cappycloud@localhost').replace(/[<>\s]/g, '')}>`
  const remote = body.clone_url ? injectToken(body.clone_url, body.token || '', body.provider_type || '') : 'origin'
  const env = { ...GIT_ENV, GIT_COMMITTER_NAME: 'CappyCloud', GIT_COMMITTER_EMAIL: process.env.CAPPY_GIT_EMAIL || 'cappycloud@localhost' }
  let sha
  try {
    await exec('git', ['-C', p.wt, '-c', 'user.name=CappyCloud', '-c', 'user.email=cappycloud@localhost', 'commit', '--quiet', '--no-verify', '--author', author, '-m', message], { env, timeout: 120_000 })
    sha = (await exec('git', ['-C', p.wt, 'rev-parse', 'HEAD'], { timeout: 10_000 })).stdout
    await exec('git', ['-C', p.wt, 'push', '--quiet', remote, `HEAD:refs/heads/${branch}`], { env: GIT_ENV, timeout: 300_000 })
  } catch (err) {
    const detail = gitError(err)
    await removeImport(p, exec)
    if (/rejected|non-fast-forward|fetch first/i.test(detail)) {
      throw new ImportError(409, `o branch ${branch} mudou depois da prévia; envie o zip de novo`)
    }
    throw new ImportError(502, `push recusado: ${detail}`)
  }
  let warning = null
  const locked = (args) => exec('flock', ['-w', '600', p.lock, 'git', '-C', p.clone, ...args], { env: GIT_ENV, timeout: 300_000 })
  try {
    await locked(['update-ref', `refs/remotes/origin/${branch}`, sha.trim()])
    const { stdout: current } = await exec('git', ['-C', p.clone, 'symbolic-ref', '--quiet', '--short', 'HEAD'], { timeout: 10_000 })
    if (current.trim() === branch) await locked(['merge', '--ff-only', '--quiet', `refs/remotes/origin/${branch}`])
  } catch (err) {
    warning = `clone do sandbox não avançou: ${gitError(err)}`
  }
  await removeImport(p, exec)
  return { status: 'applied', commit_sha: sha.trim(), branch, warning }
}

async function tryHandle(req, res, { json, readBody, injectToken, reposRoot = '/repos' }) {
  const match = new URL(req.url || '/', 'http://localhost').pathname.match(ROUTE)
  if (!match) return false
  const [, slug, id, isApply] = match
  try {
    if (req.method === 'POST' && !isApply) {
      const config = decodeConfig(req.headers['x-artifact-import'])
      await pruneStale(reposRoot).catch(() => {})
      const p = paths(reposRoot, slug, id)
      if (fs.existsSync(p.dir)) throw new ImportError(409, 'importação já existe')
      fs.mkdirSync(p.dir, { recursive: true })
      try {
        await saveUpload(req, p.zip)
      } catch (err) {
        fs.rmSync(p.dir, { recursive: true, force: true })
        throw err
      }
      json(res, 200, await preview({ reposRoot, slug, id, config, injectToken }))
    } else if (req.method === 'POST' && isApply) {
      json(res, 200, await apply({ reposRoot, slug, id, body: await readBody(req), injectToken }))
    } else if (req.method === 'DELETE' && !isApply) {
      await removeImport(paths(reposRoot, slug, id))
      json(res, 200, { discarded: true })
    } else {
      return false
    }
  } catch (err) {
    const status = err instanceof ImportError ? err.status : 500
    if (status === 500) console.error(`[artifact-import] ${slug}/${id}: ${gitError(err)}`)
    json(res, status, { error: err instanceof ImportError ? err.message : gitError(err) })
  }
  return true
}

module.exports = { apply, parseNameStatus, paths, preview, pruneStale, removeImport, saveUpload, tryHandle }
