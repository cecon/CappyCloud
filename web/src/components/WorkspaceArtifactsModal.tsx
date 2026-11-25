import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Badge, Button, Divider, Group, Loader, Modal, Select, Stack, Text } from '@/components/ui/legacy'
import {
  type AdminWorkspace,
  applyArtifactImport,
  type ArtifactImportConfig,
  type ArtifactImportPanel,
  type ArtifactImportPreview,
  discardArtifactImport,
  errorToUserMessage,
  fetchArtifactImportPanel,
  getToken,
  saveArtifactImportConfig,
  uploadArtifactZip,
} from '../api'
import { ArtifactImportHistory, ArtifactPreviewCard } from './ArtifactImportResult'
import { ArtifactRulesEditor } from './ArtifactRulesEditor'

type Done = { commit: string; warning: string | null }

/**
 * Importar zip de artefatos (spec 024): o admin do workspace envia o zip, vê o
 * que muda no repositório espelho e confirma; a Cappy commita, faz push e
 * sincroniza os repositórios do mesmo remoto.
 */
export function WorkspaceArtifactsModal({ workspace, onClose }: { workspace: AdminWorkspace | null; onClose: () => void }) {
  const workspaceId = workspace?.id
  const [panel, setPanel] = useState<ArtifactImportPanel | null>(null)
  const [repoId, setRepoId] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ArtifactImportPreview | null>(null)
  const [done, setDone] = useState<Done | null>(null)
  const [busy, setBusy] = useState<'upload' | 'apply' | 'discard' | 'rules' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => {
    const token = getToken()
    if (!token || !workspaceId) return
    try {
      const next = await fetchArtifactImportPanel(token, workspaceId)
      setPanel(next)
      setRepoId((current) => current ?? (next.repositories.find((r) => r.config) ?? next.repositories[0])?.repository_id ?? null)
    } catch (err) {
      setError(errorToUserMessage(err))
    }
  }, [workspaceId])

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0)
    return () => window.clearTimeout(timer)
  }, [load])

  const repo = panel?.repositories.find((r) => r.repository_id === repoId) ?? null

  async function run<T>(kind: NonNullable<typeof busy>, action: (token: string) => Promise<T>): Promise<T | undefined> {
    const token = getToken()
    if (!token) return undefined
    setBusy(kind)
    setError(null)
    try {
      return await action(token)
    } catch (err) {
      setError(errorToUserMessage(err))
      return undefined
    } finally {
      setBusy(null)
      void load()
    }
  }

  function resetFile() {
    setFile(null)
    if (input.current) input.current.value = ''
  }

  async function analyze() {
    if (!workspaceId || !repo || !file) return
    setDone(null)
    const result = await run('upload', (t) => uploadArtifactZip(t, workspaceId, repo.repository_id, file))
    if (result) {
      setPreview(result)
      resetFile()
    }
  }

  async function confirm() {
    if (!workspaceId || !preview) return
    const result = await run('apply', (t) => applyArtifactImport(t, workspaceId, preview.import.id))
    setPreview(null)
    if (result) setDone({ commit: result.import.commit_sha ?? '', warning: result.warning })
  }

  async function discard() {
    if (!workspaceId || !preview) return
    await run('discard', (t) => discardArtifactImport(t, workspaceId, preview.import.id))
    setPreview(null)
  }

  async function saveRules(config: ArtifactImportConfig | null): Promise<boolean> {
    if (!workspaceId || !repo) return false
    const saved = await run('rules', (t) => saveArtifactImportConfig(t, workspaceId, repo.repository_id, config))
    if (saved) await load()
    return saved !== undefined
  }

  const tooBig = file !== null && panel !== null && file.size > panel.max_mb * 1024 * 1024
  const pending = preview?.import.status === 'previewed'

  return (
    <Modal opened={workspace !== null} onClose={onClose} title={`Importar artefatos · ${workspace?.name ?? ''}`} size="xl">
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          Envie o zip de fontes (ex.: ARTEFATOS_25_11.zip). A Cappy aplica as regras do repositório numa cópia do
          último commit, mostra o que muda e, depois da sua confirmação, faz o commit e o push. Nada é apagado.
        </Text>
        {error && (
          <Alert color="red" withCloseButton onClose={() => setError(null)}>
            {error}
          </Alert>
        )}
        {!panel && !error && <Loader size="sm" />}
        {panel && panel.repositories.length === 0 && (
          <Alert color="yellow">Este workspace não tem repositórios.</Alert>
        )}
        {panel && panel.repositories.length > 0 && (
          <>
            <Select
              label="Repositório"
              data={panel.repositories.map((r) => ({
                value: r.repository_id,
                label: `${r.alias} (${r.name})${r.config ? '' : ' · sem regras'}`,
              }))}
              value={repoId}
              onChange={(value) => {
                setRepoId(value)
                setPreview(null)
                setDone(null)
              }}
              disabled={pending || busy !== null}
            />
            {repo && (
              <ArtifactRulesEditor
                key={repo.repository_id}
                config={repo.config}
                branch={repo.branch}
                canConfigure={panel.can_configure}
                saving={busy === 'rules'}
                onSave={saveRules}
              />
            )}
            {repo?.config && !pending && (
              <>
                <Divider />
                <Group gap="sm" align="flex-end">
                  <Stack gap={4} className="min-w-0 flex-1">
                    <Text size="sm" fw={500}>
                      Arquivo zip (até {panel.max_mb} MB)
                    </Text>
                    <input
                      ref={input}
                      type="file"
                      accept=".zip,application/zip"
                      aria-label="Arquivo zip de artefatos"
                      onChange={(e) => setFile(e.currentTarget.files?.[0] ?? null)}
                      className="text-sm file:mr-3 file:rounded file:border file:border-border file:bg-muted file:px-3 file:py-1 file:text-sm"
                    />
                  </Stack>
                  <Button onClick={() => void analyze()} loading={busy === 'upload'} disabled={!file || tooBig || !repo.has_sandbox}>
                    Analisar zip
                  </Button>
                </Group>
                {tooBig && <Text size="xs" c="red">O arquivo passa de {panel.max_mb} MB.</Text>}
                {!repo.has_sandbox && <Text size="xs" c="red">O repositório não está em nenhum sandbox.</Text>}
                {busy === 'upload' && (
                  <Text size="xs" c="dimmed">
                    Enviando e aplicando no repositório… pode levar um minuto.
                  </Text>
                )}
              </>
            )}
            {preview && (
              <ArtifactPreviewCard
                preview={preview}
                branch={repo?.branch ?? 'main'}
                busy={busy}
                onConfirm={() => void confirm()}
                onDiscard={() => void discard()}
                onClose={() => setPreview(null)}
              />
            )}
            {done && (
              <Alert color={done.warning ? 'yellow' : 'green'} title="Enviado" withCloseButton onClose={() => setDone(null)}>
                Commit <code>{done.commit.slice(0, 8)}</code> publicado em {repo?.branch}. Os repositórios desse remoto
                foram colocados na fila de sincronização.
                {done.warning && <Text size="xs">{done.warning}</Text>}
              </Alert>
            )}
            <Divider />
            <Group gap="xs">
              <Text fw={600}>Histórico</Text>
              <Badge variant="light" color="gray">
                {panel.imports.length}
              </Badge>
            </Group>
            <ArtifactImportHistory imports={panel.imports} repositories={panel.repositories} />
          </>
        )}
      </Stack>
    </Modal>
  )
}
