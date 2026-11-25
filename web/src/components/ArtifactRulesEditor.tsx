import { useState } from 'react'
import { IconPlus, IconTrash } from '@tabler/icons-react'
import { Alert, Button, Group, Select, Stack, Table, Text, TextInput } from '@/components/ui/legacy'
import type { ArtifactImportConfig, ArtifactImportMode, ArtifactImportRule } from '../api'
import { RowActionIcon } from './TableActions'

const MODE_LABEL: Record<ArtifactImportMode, string> = {
  upsert: 'Sobrescreve e adiciona',
  update_only: 'Só atualiza os que já existem',
}

const MODE_OPTIONS = (Object.keys(MODE_LABEL) as ArtifactImportMode[]).map((value) => ({ value, label: MODE_LABEL[value] }))

const EMPTY_RULE: ArtifactImportRule = { source: '', target: '', mode: 'upsert' }

const DEFAULT_MESSAGE = 'Atualiza artefatos a partir do {zip} ({date})'

function draftFrom(config: ArtifactImportConfig | null): ArtifactImportConfig {
  return config
    ? { ...config, rules: config.rules.map((rule) => ({ ...rule })) }
    : { rules: [{ ...EMPTY_RULE }], ignore: ['$tf'], branch: '', commit_message: DEFAULT_MESSAGE }
}

/** Regras só para leitura (admin do workspace). */
function RulesView({ config, branch }: { config: ArtifactImportConfig; branch: string }) {
  return (
    <Stack gap="xs">
      <Table verticalSpacing="xs">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Pasta no zip</Table.Th>
            <Table.Th>Pasta no repositório</Table.Th>
            <Table.Th>Modo</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {config.rules.map((rule, index) => (
            <Table.Tr key={index}>
              <Table.Td className="font-mono text-xs">{rule.source}</Table.Td>
              <Table.Td className="font-mono text-xs">{rule.target}</Table.Td>
              <Table.Td>
                <Text size="xs">{MODE_LABEL[rule.mode]}</Text>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Text size="xs" c="dimmed">
        Pastas ignoradas: {config.ignore.length ? config.ignore.join(', ') : 'nenhuma'} · branch {branch} · nada é
        apagado do repositório.
      </Text>
    </Stack>
  )
}

type Props = {
  config: ArtifactImportConfig | null
  branch: string
  canConfigure: boolean
  saving: boolean
  /** Resolve true quando salvou; só então o editor fecha (num erro, o rascunho fica). */
  onSave: (config: ArtifactImportConfig | null) => Promise<boolean>
}

/**
 * Regras de importação de um repositório: pasta do zip → pasta do repositório.
 * Só o super admin edita; o admin do workspace vê as regras que valem.
 */
export function ArtifactRulesEditor({ config, branch, canConfigure, saving, onSave }: Props) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<ArtifactImportConfig>(() => draftFrom(config))

  if (!canConfigure) {
    return config ? (
      <RulesView config={config} branch={branch} />
    ) : (
      <Alert color="yellow">Este repositório ainda não aceita importação. Peça ao super admin para cadastrar as regras.</Alert>
    )
  }

  if (!editing) {
    return (
      <Stack gap="xs">
        {config ? (
          <RulesView config={config} branch={branch} />
        ) : (
          <Text size="sm" c="dimmed">
            Sem regras: a importação está desligada para este repositório.
          </Text>
        )}
        <Group gap="xs">
          <Button
            size="xs"
            variant="light"
            onClick={() => {
              setDraft(draftFrom(config))
              setEditing(true)
            }}
          >
            {config ? 'Editar regras' : 'Cadastrar regras'}
          </Button>
          {config && (
            <Button size="xs" variant="subtle" color="red" loading={saving} onClick={() => void onSave(null)}>
              Desligar importação
            </Button>
          )}
        </Group>
      </Stack>
    )
  }

  const setRule = (index: number, patch: Partial<ArtifactImportRule>) =>
    setDraft((d) => ({ ...d, rules: d.rules.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)) }))

  return (
    <Stack gap="sm">
      {draft.rules.map((rule, index) => (
        <div key={index} className="grid grid-cols-[1fr_1.4fr_auto_auto] items-end gap-2">
          <TextInput
            label={index === 0 ? 'Pasta no zip' : undefined}
            placeholder="ARTEFATOS/PROTHEUS"
            value={rule.source}
            onChange={(e) => setRule(index, { source: e.currentTarget.value })}
            className="font-mono"
          />
          <TextInput
            label={index === 0 ? 'Pasta no repositório' : undefined}
            placeholder="NFSEXMLENV_IA_LIMPO/PROTHEUS"
            value={rule.target}
            onChange={(e) => setRule(index, { target: e.currentTarget.value })}
            className="font-mono"
          />
          <Select
            label={index === 0 ? 'Modo' : undefined}
            data={MODE_OPTIONS}
            value={rule.mode}
            onChange={(value) => setRule(index, { mode: (value as ArtifactImportMode) || 'upsert' })}
          />
          <RowActionIcon
            label="Remover regra"
            color="red"
            disabled={draft.rules.length === 1}
            onClick={() => setDraft((d) => ({ ...d, rules: d.rules.filter((_, i) => i !== index) }))}
          >
            <IconTrash size={16} />
          </RowActionIcon>
        </div>
      ))}
      <Group>
        <Button
          size="xs"
          variant="subtle"
          leftSection={<IconPlus size={14} />}
          onClick={() => setDraft((d) => ({ ...d, rules: [...d.rules, { ...EMPTY_RULE }] }))}
        >
          Adicionar regra
        </Button>
      </Group>
      <Group gap="xs" align="flex-start" grow>
        <TextInput
          label="Pastas ignoradas"
          description="Nomes separados por vírgula, em qualquer nível (ex.: $tf)."
          value={draft.ignore.join(', ')}
          onChange={(e) => {
            const ignore = e.currentTarget.value.split(',').map((s) => s.trim())
            setDraft((d) => ({ ...d, ignore }))
          }}
        />
        <TextInput
          label="Branch"
          description={`Vazio = ${branch}.`}
          value={draft.branch}
          onChange={(e) => {
            const branch = e.currentTarget.value
            setDraft((d) => ({ ...d, branch }))
          }}
        />
      </Group>
      <TextInput
        label="Mensagem do commit"
        description="{zip} vira o nome do arquivo e {date} a data do envio."
        value={draft.commit_message}
        onChange={(e) => {
          const commit_message = e.currentTarget.value
          setDraft((d) => ({ ...d, commit_message }))
        }}
      />
      <Group gap="xs" justify="flex-end">
        <Button size="xs" variant="subtle" onClick={() => setEditing(false)} disabled={saving}>
          Cancelar
        </Button>
        <Button
          size="xs"
          loading={saving}
          onClick={() => {
            void onSave({ ...draft, ignore: draft.ignore.filter(Boolean) }).then((ok) => ok && setEditing(false))
          }}
        >
          Salvar regras
        </Button>
      </Group>
    </Stack>
  )
}
