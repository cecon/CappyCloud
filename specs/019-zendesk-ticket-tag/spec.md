# 019 — Tag no chamado do Zendesk ao abrir a conversa

## Pedido

Alef (admin do PROTHEUS-azure), 2026-11-27, confirmado pelo Rodrigo em
2026-11-30: no início de cada conversa, identificar o número do chamado
informado e adicionar a tag `projeto_agente_ia_nfse` ao ticket do Zendesk,
pelo gateway APIM da TOTVS (WSO2).

## Comportamento

- Conversa nova num workspace com número do chamado e Zendesk configurado: o
  Cappy acrescenta a tag ao ticket.
- Só na criação da conversa, nunca a cada mensagem.
- Só número numérico é enviado (id inteiro do Zendesk). Outro formato é
  ignorado com uma linha de log.
- Roda depois da resposta (tarefa em segundo plano). Erro, timeout (10 s) ou
  gateway fora do ar nunca impedem nem atrasam a conversa; ficam só no log.

## Chamadas ao APIM

1. `POST {host}/token` com `grant_type=client_credentials` e
   `Authorization: Basic base64(consumer_key:consumer_secret)`. O access token
   (3600 s) fica em cache até perto de expirar.
2. `GET {host}/{base_path}/tickets/{id}/tags`: tags atuais.
3. `PUT {host}/{base_path}/tickets/{id}` com `{"ticket": {"tags": [...]}}` =
   atuais + a nossa. O `PUT` do gateway **substitui** a lista inteira, por isso
   o `GET` é obrigatório: se ele falhar, não há `PUT`. Se a tag já está no
   ticket, não há `PUT`.
4. `429`: até 2 novas tentativas.

Hosts: produção `https://apimprod.totvs.com.br/api`, homologação
`https://apimqa.totvs.com.br/api-homologacao`. Base path padrão
`zendesk-totvs-gestao/v1.0`.

## Dados (por workspace)

| Campo                                 | Regra                                              |
|---------------------------------------|----------------------------------------------------|
| `zendesk_apim_host`                   | `https://`, host em `apimprod.totvs.com.br` ou `apimqa.totvs.com.br` |
| `zendesk_base_path`                   | vazio = `zendesk-totvs-gestao/v1.0`                |
| `zendesk_consumer_key`                | sem espaços, até 256                               |
| `zendesk_consumer_secret_encrypted`   | Fernet (`ENCRYPTION_KEY`)                          |
| `zendesk_tag`                         | minúsculas, dígitos, `_`, `-`, `/`                 |

Ativa só com host, consumer key, secret e tag preenchidos. Texto vazio apaga o
campo.

## Segurança

- Quem edita: super admin e admin do workspace (`WORKSPACE_ADMIN_FIELDS`).
- Host restrito aos dois gateways da TOTVS: como o admin de workspace edita o
  host, um host livre mandaria o secret para qualquer servidor.
- O secret só é gravado. A API devolve `zendesk_secret_set: bool`. Vazio ou
  ausente mantém o atual; `zendesk_consumer_secret_clear: true` apaga.
- Secret e access token nunca vão para log, resposta ou sincronização do
  sandbox. Credenciais são cadastradas na tela, nunca enviadas por chat.

## Fora do escopo

- Botão de "testar conexão".
- Tirar a tag, mudar status ou comentar no chamado.
- Tag em conversa fora de workspace ou quando o número do chamado muda depois.

## Implementação

- Migration `791a04f94673`: colunas nulas em `workspaces`.
- Port `app/ports/ticket_tags.py`, adapter
  `app/adapters/secondary/zendesk_client.py`, fake em `tests/conftest.py`.
- Regra: `app/application/use_cases/zendesk_ticket_tag.py`; validação em
  `app/domain/value_objects.py`.
- Disparo: `conversation_zendesk_tag.py`, agendado no `POST /api/conversations`.
- Admin: `admin_workspaces_zendesk.py`, schemas em `schemas_workspace_zendesk.py`.
- Web: `pages/admin-workspaces/ZendeskSection.tsx` no `WorkspaceFormModal.tsx`.
