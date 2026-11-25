import { useState } from 'react'
import { Alert, Badge, Button, Group, Paper, Stack, Table, Text } from '@/components/ui/legacy'
import type { ArtifactFileList, ArtifactImport, ArtifactImportPreview, ArtifactImportRepository, ArtifactImportStatus } from '../api'

const STATUS: Record<ArtifactImportStatus, { text: string; color: string }> = {
  previewed: { text: 'Aguardando confirmação', color: 'blue' },
  no_changes: { text: 'Sem mudanças', color: 'gray' },
  applied: { text: 'Enviado', color: 'green' },
  failed: { text: 'Falhou', color: 'red' },
  discarded: { text: 'Descartado', color: 'gray' },
}

function formatWhen(iso: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })
}

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(0)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function Count({ label, value, color }: { label: string; value?: number; color: string }) {
  return (
    <Stack gap={0} className="min-w-[96px] rounded border border-border px-3 py-2">
      <Text size="lg" fw={600} c={value ? color : 'dimmed'}>
        {value ?? 0}
      </Text>
      <Text size="xs" c="dimmed">
        {label}
      </Text>
    </Stack>
  )
}

function FileList({ list }: { list: ArtifactFileList }) {
  if (list.total === 0) return <Text size="sm" c="dimmed">Nenhum.</Text>
  return (
    <Stack gap={2}>
      <div className="max-h-64 overflow-auto rounded border border-border bg-muted p-2 font-mono text-xs leading-5">
        {list.files.map((path) => (
          <div key={path} className="truncate" title={path}>
            {path}
          </div>
        ))}
      </div>
      {list.total > list.files.length && (
        <Text size="xs" c="dimmed">
          Mostrando {list.files.length} de {list.total}.
        </Text>
      )}
    </Stack>
  )
}

type PreviewProps = {
  preview: ArtifactImportPreview
  branch: string
  busy: string | null
  onConfirm: () => void
  onDiscard: () => void
  onClose: () => void
}

/** Resumo do que o zip muda no repositório, antes de confirmar. */
export function ArtifactPreviewCard({ preview, branch, busy, onConfirm, onDiscard, onClose }: PreviewProps) {
  const [tab, setTab] = useState<'added' | 'modified'>(preview.added.total ? 'added' : 'modified')
  const summary = preview.import.summary
  const empty = preview.import.status === 'no_changes'
  return (
    <Paper withBorder p="md" radius="md">
      <Stack gap="sm">
        <Group justify="space-between">
          <Text fw={600}>
            {preview.import.filename} · {formatSize(preview.import.size_bytes)}
          </Text>
          <Text size="xs" c="dimmed">
            sobre <code>{(preview.import.base_commit ?? '').slice(0, 8)}</code> de {branch}
          </Text>
        </Group>
        <Group gap="xs">
          <Count label="novos" value={preview.added.total} color="green" />
          <Count label="alterados" value={preview.modified.total} color="blue" />
          <Count label="sem mudança" value={summary.unchanged} color="gray" />
          <Count label="ignorados" value={summary.ignored} color="gray" />
          <Count label="não existiam (só atualizar)" value={summary.skipped_missing} color="gray" />
          <Count label="fora das regras" value={summary.unmapped} color="yellow" />
        </Group>
        {!!summary.unmapped && (
          <Text size="xs" c="dimmed">
            Fora das regras (não entram): {(summary.unmapped_sample ?? []).slice(0, 5).join(', ')}
            {summary.unmapped > 5 ? '…' : ''}
          </Text>
        )}
        {empty ? (
          <Alert color="gray" withCloseButton onClose={onClose}>
            Nada para enviar: o repositório já está igual ao zip.
          </Alert>
        ) : (
          <>
            <Group gap="xs">
              <Button size="xs" variant={tab === 'added' ? 'light' : 'subtle'} onClick={() => setTab('added')}>
                Novos ({preview.added.total})
              </Button>
              <Button size="xs" variant={tab === 'modified' ? 'light' : 'subtle'} onClick={() => setTab('modified')}>
                Alterados ({preview.modified.total})
              </Button>
            </Group>
            <FileList list={tab === 'added' ? preview.added : preview.modified} />
            <Group justify="flex-end" gap="xs">
              <Button variant="subtle" color="red" onClick={onDiscard} loading={busy === 'discard'} disabled={busy !== null}>
                Descartar
              </Button>
              <Button onClick={onConfirm} loading={busy === 'apply'} disabled={busy !== null}>
                Confirmar e enviar para {branch}
              </Button>
            </Group>
          </>
        )}
      </Stack>
    </Paper>
  )
}

/** Envios do workspace: quem, quando, zip, resultado e commit. */
export function ArtifactImportHistory({ imports, repositories }: { imports: ArtifactImport[]; repositories: ArtifactImportRepository[] }) {
  if (imports.length === 0) return <Text size="sm" c="dimmed">Nenhum envio ainda.</Text>
  const alias = new Map(repositories.map((r) => [r.repository_id, r.alias]))
  return (
    <Table verticalSpacing="xs">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Quando</Table.Th>
          <Table.Th>Zip</Table.Th>
          <Table.Th>Quem</Table.Th>
          <Table.Th>Resultado</Table.Th>
          <Table.Th>Arquivos</Table.Th>
          <Table.Th>Commit</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {imports.map((item) => {
          const status = STATUS[item.status] ?? { text: item.status, color: 'gray' }
          return (
            <Table.Tr key={item.id}>
              <Table.Td>
                <Text size="xs">{formatWhen(item.created_at)}</Text>
              </Table.Td>
              <Table.Td>
                <Text size="xs">{item.filename}</Text>
                <Text size="xs" c="dimmed">
                  {alias.get(item.repository_id) ?? ''}
                </Text>
              </Table.Td>
              <Table.Td>
                <Text size="xs">{item.user_email}</Text>
              </Table.Td>
              <Table.Td>
                <Badge size="xs" variant="light" color={status.color}>
                  {status.text}
                </Badge>
                {item.error && (
                  <Text size="xs" c="red" title={item.error}>
                    {item.error.slice(0, 80)}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>
                <Text size="xs">
                  {item.summary.added !== undefined ? `+${item.summary.added} · ~${item.summary.modified ?? 0}` : '—'}
                </Text>
              </Table.Td>
              <Table.Td>
                <code className="text-xs">{item.commit_sha ? item.commit_sha.slice(0, 8) : '—'}</code>
              </Table.Td>
            </Table.Tr>
          )
        })}
      </Table.Tbody>
    </Table>
  )
}
