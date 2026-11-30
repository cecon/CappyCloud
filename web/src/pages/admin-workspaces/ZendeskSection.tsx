import { Badge, Checkbox, Divider, Group, PasswordInput, Stack, Text, TextInput } from '@/components/ui/legacy'
import type { AdminWorkspace } from '../../api'
import type { ZendeskForm } from './formState'

type Props = {
  editing: AdminWorkspace | null
  value: ZendeskForm
  onChange: (next: ZendeskForm) => void
}

/** Integração com o Zendesk pelo APIM da TOTVS: tag no ticket quando a conversa abre. */
export function ZendeskSection({ editing, value, onChange }: Props) {
  const set = (patch: Partial<ZendeskForm>) => onChange({ ...value, ...patch })
  const secretSet = !!editing?.zendesk_secret_set

  return (
    <Stack gap="sm">
      <Divider />
      <Group justify="space-between">
        <Text fw={600} size="sm">
          Zendesk
        </Text>
        {editing && (
          <Badge color={editing.zendesk_active ? 'green' : 'gray'}>
            {editing.zendesk_active ? 'Ativo' : 'Desligado'}
          </Badge>
        )}
      </Group>
      <Text size="xs" c="dimmed">
        Com tudo preenchido, a conversa nova põe a tag no ticket do número do chamado informado. Use com
        "Exigir número do chamado" ligado.
      </Text>
      <Group grow align="flex-start">
        <TextInput
          label="Host do APIM"
          description="https://apimprod.totvs.com.br/api ou https://apimqa.totvs.com.br/api-homologacao"
          placeholder="https://apimprod.totvs.com.br/api"
          value={value.apim_host}
          onChange={(e) => set({ apim_host: e.currentTarget.value })}
        />
        <TextInput
          label="Base path"
          description="Vazio usa zendesk-totvs-gestao/v1.0"
          placeholder="zendesk-totvs-gestao/v1.0"
          value={value.base_path}
          onChange={(e) => set({ base_path: e.currentTarget.value })}
        />
      </Group>
      <Group grow align="flex-start">
        <TextInput
          label="Consumer key"
          autoComplete="off"
          value={value.consumer_key}
          onChange={(e) => set({ consumer_key: e.currentTarget.value })}
        />
        <PasswordInput
          label="Consumer secret"
          autoComplete="new-password"
          placeholder={secretSet ? 'Cadastrado: deixe em branco para manter' : 'Consumer secret'}
          value={value.consumer_secret}
          disabled={value.clear_secret}
          onChange={(e) => set({ consumer_secret: e.currentTarget.value })}
        />
      </Group>
      {secretSet && (
        <Checkbox
          label="Remover o secret cadastrado (desliga a integração)"
          checked={value.clear_secret}
          onChange={(e) => set({ clear_secret: e.currentTarget.checked, consumer_secret: '' })}
        />
      )}
      <TextInput
        label="Tag"
        description="Minúsculas, números, _ / -. Ex.: projeto_agente_ia_nfse"
        placeholder="projeto_agente_ia_nfse"
        value={value.tag}
        onChange={(e) => set({ tag: e.currentTarget.value })}
      />
    </Stack>
  )
}
